# -*- coding: utf-8 -*-
"""最终对抗性复审（2026-11-15 第二轮）返工回归测试。

覆盖：retry 纳入 cancelled（取消后确定性续跑）、patch_panel composition
校验、fill_by_array（legacy 转录/dyn-hero-3 按阵列序填充且不再触发陷阱
警告）、rows-example 几何端点、expand outline 前置校验、job LRU 淘汰。
"""
import sys
import time
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT.parent) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT.parent))

import base64  # noqa: E402

from backend.tests._fixtures import solid_png  # noqa: E402
from backend.doctor import run_doctor  # noqa: E402
from backend.tests.test_tagger import _fake_labels, _install_fake_session  # noqa: E402


@pytest.fixture
def env(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.storage import asset_store as astore_mod
    from backend.storage import manager as mgr

    (tmp_path / "projects").mkdir()
    monkeypatch.setattr(mgr, "PROJECTS_DIR", tmp_path / "projects")
    store = astore_mod.AssetStore(tmp_path / "assets", tmp_path / "assets" / "index.json")
    monkeypatch.setattr(astore_mod, "asset_store", store)

    import backend.api.agent as agent_mod
    import backend.api.assets as assets_mod
    for mod in (agent_mod, assets_mod):
        monkeypatch.setattr(mod, "asset_store", store)
    from backend.render.resolve import make_resolver
    monkeypatch.setattr(agent_mod, "_resolver", make_resolver(store))

    gate = {"hold_first": False, "released": False}

    async def fake_generate(**kwargs):
        if gate["hold_first"] and not gate["released"]:
            import asyncio
            for _ in range(80):
                if gate["released"]:
                    break
                await asyncio.sleep(0.05)
        return {"success": True, "image": solid_png((60, 90, 200)), "path": "mock"}

    monkeypatch.setattr(agent_mod.swarm_client, "generate_image",
                        AsyncMock(side_effect=fake_generate))

    from backend.main import app
    yield TestClient(app), gate
    from backend import jobs as jobs_mod
    jobs_mod._jobs.clear()
    jobs_mod._semaphores.clear()


def _mk_project(tc, n=3):
    r = tc.post("/api/agent/projects", json={
        "name": "rework", "panels": [
            {"scene": f"s{i}", "characters": [], "dialogue": ""}
            for i in range(n)]})
    assert r.status_code == 200
    return r.json()["project"]["id"]


class TestRetryCancelled:
    def test_cancelled_items_are_retryable(self, env):
        """取消 → 剩余 cancelled 条目可通过 retry 确定性续跑（review P2）。"""
        tc, gate = env
        gate["hold_first"] = True
        with tc:
            pid = _mk_project(tc)
            r = tc.post("/api/agent/generate-batch", json={
                "project_id": pid, "concurrency": 1,
                "jobs": [{"panel_id": f"panel_{i}", "prompt": f"art {i}"}
                         for i in range(1, 4)]})
            job_id = r.json()["job_id"]
            deadline = time.time() + 5
            while time.time() < deadline:
                snap = tc.get(f"/api/agent/jobs/{job_id}").json()
                if snap["items"][0]["status"] == "running":
                    break
                time.sleep(0.05)
            tc.post(f"/api/agent/jobs/{job_id}/cancel")
            gate["released"] = True
            deadline = time.time() + 5
            while time.time() < deadline:
                snap = tc.get(f"/api/agent/jobs/{job_id}").json()
                if all(i["status"] in ("done", "error", "cancelled")
                       for i in snap["items"]):
                    break
                time.sleep(0.05)
            assert snap["status"] == "cancelled"
            assert snap["items"][0]["status"] == "done"
            assert snap["items"][1]["status"] == "cancelled"

            r = tc.post(f"/api/agent/jobs/{job_id}/retry", json={})
            assert r.status_code == 200, r.text
            assert sorted(r.json()["retried"]) == [1, 2]
            snap = tc.get(f"/api/agent/jobs/{job_id}").json()
            assert all(i["status"] == "done" for i in snap["items"]), snap
            assert snap["status"] == "done"   # re-armed to completion


class TestPatchPanelComposition:
    def test_unknown_composition_400(self, env):
        tc, _ = env
        pid = _mk_project(tc, 1)
        r = tc.patch(f"/api/agent/projects/{pid}/panels/panel_1",
                     json={"composition": "bogus"})
        assert r.status_code == 400
        assert "unknown composition" in r.json()["detail"]

    def test_empty_string_clears(self, env):
        tc, _ = env
        pid = _mk_project(tc, 1)
        r = tc.patch(f"/api/agent/projects/{pid}/panels/panel_1",
                     json={"composition": ""})
        assert r.status_code == 200
        panel = tc.get(f"/api/agent/projects/{pid}").json()["project"]["panels"][0]
        assert panel["composition"] == ""

    def test_valid_composition_accepted(self, env):
        tc, _ = env
        pid = _mk_project(tc, 1)
        r = tc.patch(f"/api/agent/projects/{pid}/panels/panel_1",
                     json={"composition": "duo-embrace"})
        assert r.status_code == 200


class TestFillByArray:
    def test_legacy_template_fills_array_order(self, env):
        """album-1vertical-3horizontal：panel_1 → 阵列第一个槽（左竖条）。"""
        tc, _ = env
        pid = _mk_project(tc, 5)
        for i in range(1, 6):
            tc.patch(f"/api/agent/projects/{pid}/panels/panel_{i}",
                     json={"image": f"/api/assets/file/f{i}"})
        r = tc.post(f"/api/agent/projects/{pid}/pages", json={
            "template": {"kind": "builtin", "id": "album-1vertical-3horizontal"},
            "panel_ids": ["panel_1", "panel_2", "panel_3", "panel_4",
                          "panel_5"]})
        assert r.status_code == 200, r.text
        assert r.json()["warnings"] == [], r.json()["warnings"]  # no trap warning
        images = [e for e in r.json()["page"]["elements"] if e["type"] == "image"]
        # array order: first slot is the left vertical strip (x=0, w=25)
        assert images[0]["x"] == 0 and images[0]["width"] == 25
        assert images[0]["src"].endswith("f1")
        # second is the top-right horizontal band
        assert images[1]["y"] == 0 and images[1]["width"] == 75
        assert images[1]["src"].endswith("f2")

    def test_dyn_hero3_fills_hero_first(self, env):
        tc, _ = env
        pid = _mk_project(tc, 2)
        for i in range(1, 3):
            tc.patch(f"/api/agent/projects/{pid}/panels/panel_{i}",
                     json={"image": f"/api/assets/file/h{i}"})
        r = tc.post(f"/api/agent/projects/{pid}/pages", json={
            "template": {"kind": "builtin", "id": "dyn-hero-3"},
            "panel_ids": ["panel_1", "panel_2"]})
        assert r.status_code == 200
        assert r.json()["warnings"] == []
        images = [e for e in r.json()["page"]["elements"] if e["type"] == "image"]
        # hero (label 1, tall left column) gets panel_1
        assert images[0]["width"] == 60
        assert images[0]["src"].endswith("h1")

    def test_regular_templates_still_warn_on_trap(self, env):
        """其他斜切模板的陷阱警告保持原样（不因 fill_by_array 误伤）。"""
        tc, _ = env
        pid = _mk_project(tc, 2)
        custom = {"kind": "custom", "width": 600, "height": 900, "elements": [
            {"type": "image-slot", "x": 2, "y": 16, "width": 46, "height": 40,
             "rotation": 0, "label": "1"},
            {"type": "image-slot", "x": 52, "y": 2, "width": 46, "height": 54,
             "rotation": 0, "label": "2"},
        ]}
        r = tc.post(f"/api/agent/projects/{pid}/pages", json={
            "template": custom, "panel_ids": ["panel_1", "panel_2"]})
        assert any("slot order trap" in w
                   for w in r.json()["warnings"])


class TestMiscFixes:
    def test_rows_example_geometry_endpoint(self, env):
        tc, _ = env
        r = tc.get("/api/agent/templates/rows-example")
        assert r.status_code == 200, r.text
        t = r.json()["template"]
        assert t["id"] == "rows-example"
        assert len(t["elements"]) == 5

    def test_expand_outline_validation_400(self, env):
        tc, _ = env
        pid = _mk_project(tc, 1)
        r = tc.post("/api/agent/storyboard", json={
            "project_id": pid, "mode": "expand",
            "outline": [{"scene": ""}, {"characters": []}]})
        assert r.status_code == 400
        assert "outline[0]" in r.json()["detail"]

    def test_job_lru_eviction(self, env):
        """超过 _MAX_JOBS 后最老的终态 job 被淘汰（payload 含 base64）；
        未终态（运行中）的 job 永不淘汰。"""
        from backend import jobs as jobs_mod
        jobs_mod._jobs.clear()
        jobs_mod._semaphores.clear()
        made = [jobs_mod.create_job([{"prompt": f"j{n}"}], concurrency=1)
                for n in range(jobs_mod._MAX_JOBS)]
        # distinct timestamps so "oldest" is deterministic (real created_at
        # is second-granular and id tie-breaks are random)
        for n, job in enumerate(made):
            job.created_at = f"2026-01-01T00:{n:02d}:00Z"
        # mark all but the newest terminal
        for job in made[:-1]:
            for item in job.items:
                item.status = "done"
        # +4 more: eviction kicks in for the oldest terminal ones
        for n in range(4):
            jobs_mod.create_job([{"prompt": f"x{n}"}], concurrency=1)
        assert len(jobs_mod._jobs) <= jobs_mod._MAX_JOBS
        remaining_ids = set(jobs_mod._jobs)
        evicted = [j for j in made if j.id not in remaining_ids]
        assert evicted, "eviction never happened"
        # only terminal jobs were evicted; the newest survives
        assert all(i.status == "done" for j in evicted for i in j.items)
        assert made[-1].id in remaining_ids
        assert "j0" not in {i.payload["prompt"]
                            for j in jobs_mod._jobs.values()
                            for i in j.items}

    def test_bad_custom_geometry_400_not_500(self, env):
        tc, _ = env
        pid = _mk_project(tc, 1)
        bad = {"kind": "custom", "width": 600, "height": 900, "elements": [
            {"type": "image-slot", "x": 5, "width": 40, "rotation": 0,
             "label": "1"}]}   # missing y/height
        r = tc.post(f"/api/agent/projects/{pid}/pages", json={
            "template": bad, "panel_ids": ["panel_1"]})
        assert r.status_code == 400, r.text
        r = tc.post(f"/api/agent/projects/{pid}/pages/nope/rebuild", json={
            "template": bad})
        assert r.status_code == 404   # unknown page still wins over geometry

    def test_thumbnail_url_carries_content_fingerprint(self, env):
        tc, _ = env
        r = tc.get("/api/agent/templates/thumbnails?scale=0.2")
        entries = r.json()["thumbnails"]
        assert all("&v=" in e["thumbnail_url"] for e in entries)


class TestReviewRound2:
    """第三轮复审（5590374+040785b）返工回归。"""

    def test_doctor_swarmui_probe_hits_getnewsession(self, env, monkeypatch):
        client = env[0]
        """P1：探测必须打 SwarmUI 真实存在的 /API/GetNewSession，
        不得再探测不存在的 /api/health。"""
        import httpx as _httpx
        hit = {"path": None}
        real_post = _httpx.Client.post

        def spy(self, url, **kwargs):
            hit["path"] = url
            return real_post(self, url, **kwargs)
        monkeypatch.setattr(_httpx.Client, "post", spy)
        # point swarmui at a port that is definitely closed
        from backend.core import config as config_mod
        monkeypatch.setattr(config_mod.settings.swarmui, "address",
                            "http://127.0.0.1:1")
        from backend.doctor import run_doctor
        report = run_doctor(probe_network=True, timeout=1.0)
        sw = next(c for c in report["checks"] if c["id"] == "swarmui")
        assert sw["ok"] is False
        assert hit["path"] is not None and "/API/GetNewSession" in hit["path"]
        assert "/api/health" not in hit["path"]

    def test_doctor_vision_check_three_states(self, env, monkeypatch):
        client = env[0]
        from backend.core import config as config_mod
        monkeypatch.setattr(config_mod.settings, "last_vision_probe", None)
        report = run_doctor(probe_network=False)
        v = next(c for c in report["checks"] if c["id"] == "vision")
        assert v["ok"] is True and "not probed" in v["detail"]
        monkeypatch.setattr(config_mod.settings, "last_vision_probe", False)
        report = run_doctor(probe_network=False)
        v = next(c for c in report["checks"] if c["id"] == "vision")
        assert v["ok"] is False and "WD14" in v["fix"]

    def test_malformed_dataurl_returns_none_not_crash(self, env):
        client = env[0]
        """P2：无逗号/坏 base64 的 data: URL → None（不再 IndexError 500）。"""
        from backend.api.agent import _ref_to_dataurl
        assert _ref_to_dataurl("data:image/png") is None
        assert _ref_to_dataurl("data:image/png;base64,") is None
        assert _ref_to_dataurl("data:image/png;base64,!!,") is None
        # well-formed still passes through
        ok = "data:image/png;base64," + base64.b64encode(b"x").decode()
        assert _ref_to_dataurl(ok) == ok

    def test_qc_reports_skipped_panels(self, env, tmp_path, monkeypatch):
        client = env[0]
        """P2：QC 覆盖面可见——不可解析图进 skipped，不与「查过且干净」混淆。"""
        tc = client
        _fake_labels(tmp_path, monkeypatch)
        _install_fake_session(monkeypatch)
        import backend.api.characters as chars_mod
        chars_mod._save_characters([{"id": "c1", "name": "Xue",
                                     "reference_tags": ["tag_g0"]}])
        from backend.tests.test_tagger import _png
        store = __import__("backend.storage.asset_store",
                           fromlist=["x"]).asset_store
        e = store.save_bytes(_png((1, 2, 3)), ext="png", kind="panel")
        img = store.url_for(e["asset_id"])
        pid = tc.post("/api/agent/projects", json={"name": "skip", "panels": [
            {"scene": "ok", "characters": ["Xue"], "image": img},
            {"scene": "broken", "characters": ["Xue"],
             "image": "data:image/png"}]}).json()["project"]["id"]
        r = tc.post(f"/api/agent/projects/{pid}/qc/consistency")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["panels_checked"] == 1
        assert len(body["skipped"]) == 1
        assert body["skipped"][0]["panel_id"] == "panel_2"

    def test_extract_empty_draft_apply_400(self, env, tmp_path, monkeypatch):
        client = env[0]
        """P1（上一轮）：空草稿 apply 必须 400，不得清空手写块。"""
        tc = client
        _fake_labels(tmp_path, monkeypatch)
        _install_fake_session(monkeypatch)
        tc.post("/api/characters/", json=[{"id": "c2", "name": "Hand",
                                           "appearance": "silver hair, blue eyes"}])
        from backend.tests.test_tagger import _png
        store = __import__("backend.storage.asset_store",
                           fromlist=["x"]).asset_store
        e = store.save_bytes(_png((1, 2, 3)), ext="png", kind="panel")
        # every probability below threshold → zero tags → empty draft
        _install_fake_session(
            monkeypatch, probs=[0.1] * 4 + [0.1] * 3 + [0.1] * 2)
        r = tc.post("/api/characters/c2/extract-appearance", json={
            "image": store.url_for(e["asset_id"]), "provider": "wd14",
            "apply": True})
        assert r.status_code == 400, r.text
        assert "refusing to overwrite" in r.json()["detail"]
        chars = tc.get("/api/characters/").json()
        assert next(c for c in chars if c["id"] == "c2")["appearance"] ==             "silver hair, blue eyes"

    def test_default_provider_invalid_400(self, env):
        client = env[0]
        r = client.post("/api/settings/", json={
            "tagger": {"default_provider": "LLM"}})
        assert r.status_code == 400
        assert "wd14|llm" in r.json()["detail"]
