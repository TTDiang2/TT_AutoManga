# -*- coding: utf-8 -*-
"""E-1 job 取消 / E-2 失败项重试 / E-3 prompt dry-run。

验收（审核报告 E-1~E-3）：
- 取消后 pending 项不再执行（标 cancelled）、done 项保留、快照如实反映；重复 cancel 幂等；
- 两失败项重试成功后 job 状态 running→done；重试不影响原成功项；快照回显 prompt（脱敏无 base64）；
- 同一 payload dry-run 的 final_prompt/injected 与真实生成 asset meta 逐字段一致。
"""
import asyncio
import base64
import io
import sys
import threading
import time
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT.parent) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT.parent))

from PIL import Image  # noqa: E402

from backend.tests._fixtures import solid_png  # noqa: E402


def _mkclient(monkeypatch, tmp_path):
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
    return agent_mod


def _wait_terminal(client, job_id, timeout=8.0):
    """Poll until every item is terminal (snapshot status can read
    'cancelled' while a running item is still finishing)."""
    deadline = time.time() + timeout
    snap = None
    while time.time() < deadline:
        snap = client.get(f"/api/agent/jobs/{job_id}").json()
        if all(i["status"] in ("done", "error", "cancelled")
               for i in snap["items"]):
            return snap
        time.sleep(0.05)
    return snap


@pytest.fixture
def env(tmp_path, monkeypatch):
    agent_mod = _mkclient(monkeypatch, tmp_path)
    # entering the client as a context manager runs the lifespan startup,
    # which would touch the real data/ dir — neutralize it for tests
    import backend.main as main_mod
    monkeypatch.setattr(main_mod, "_cleanup_orphan_assets", lambda: None)
    monkeypatch.setattr(main_mod, "seed_examples", lambda: None)
    from fastapi.testclient import TestClient
    from backend.main import app
    tc = TestClient(app)

    # controllable SwarmUI mock
    gate = threading.Event()
    behavior = {"mode": "ok", "fail_prompts": set()}

    async def fake_generate(**kwargs):
        # NOTE: kwargs["prompt"] is the FINAL (injected) prompt, so failures
        # are keyed on the raw "art N" prefix instead of exact match
        prompt = (kwargs.get("prompt") or "").split(",")[0].strip()
        if prompt in behavior["fail_prompts"]:
            return {"success": False, "error": "injected failure"}
        if behavior["mode"] == "block_once" and not gate.is_set():
            # hold the first call (loop-friendly sleep ticks, no threads) so
            # the test can cancel mid-run; give up after ~4 s either way
            for _ in range(80):
                if gate.is_set():
                    break
                await asyncio.sleep(0.05)
        return {"success": True, "image": solid_png((60, 90, 200)), "path": "mock"}

    mock = AsyncMock(side_effect=fake_generate)
    monkeypatch.setattr(agent_mod.swarm_client, "generate_image", mock)
    return {"client": tc, "gate": gate, "behavior": behavior, "mock": mock,
            "agent_mod": agent_mod}


def _mk_project(client):
    r = client.post("/api/agent/projects", json={
        "name": "jobctl",
        "panels": [{"scene": f"s{i}", "characters": [], "dialogue": ""}
                   for i in range(4)]})
    assert r.status_code == 200, r.text
    pid = r.json()["project"]["id"]
    r2 = client.put(f"/api/agent/projects/{pid}/settings",
                    json={"style": "ink wash"})
    assert r2.status_code == 200, r2.text
    return pid


class TestDryRun:
    def test_plan_without_swarm_or_assets(self, env):
        tc, mock = env["client"], env["mock"]
        pid = _mk_project(tc)
        mock.reset_mock()

        r = tc.post("/api/agent/generate", json={
            "project_id": pid, "panel_id": "panel_1",
            "prompt": "1girl, rain", "seed": 5, "dry_run": True})
        assert r.status_code == 200, r.text
        plan = r.json()
        assert plan["dry_run"] is True
        assert plan["final_prompt"].startswith("1girl, rain, ")
        assert "ink wash" in plan["final_prompt"]
        kinds = [i["kind"] for i in plan["injected"]]
        assert "style" in kinds
        assert plan["prompt_format"] == "danbooru"
        assert plan["seed_policy"] == {"requested": 5, "plan": [5]}
        # nothing generated, nothing persisted
        mock.assert_not_called()

    def test_plan_matches_real_generation_meta(self, env):
        """E-3 等价性资格证：dry-run 与真实生成的 meta 逐字段一致。"""
        tc = env["client"]
        pid = _mk_project(tc)
        payload = {"project_id": pid, "panel_id": "panel_2",
                   "prompt": "1girl, rain", "seed": 9}

        plan = tc.post("/api/agent/generate", json=dict(payload, dry_run=True)).json()
        real = tc.post("/api/agent/generate", json=payload).json()
        asset_id = real["assets"][0]["asset_id"]
        meta = tc.get(f"/api/agent/assets/{asset_id}").json()["asset"]

        assert meta["prompt"] == plan["final_prompt"]
        assert meta["injected"] == plan["injected"]
        assert meta["prompt_format"] == plan["prompt_format"]
        assert meta["seed"] == plan["seed_policy"]["plan"][0]

    def test_dry_run_rejected_in_batch(self, env):
        tc = env["client"]
        r = tc.post("/api/agent/generate-batch", json={
            "jobs": [{"prompt": "x", "dry_run": True}]})
        assert r.status_code == 400
        assert "dry_run" in r.json()["detail"]

    def test_dry_run_empty_prompt_400(self, env):
        tc = env["client"]
        r = tc.post("/api/agent/generate", json={"prompt": "  ", "dry_run": True})
        assert r.status_code == 400


class TestJobCancel:
    def test_cancel_skips_pending_keeps_done(self, env):
        """Runs inside `with TestClient(...)` — one portal loop for all
        requests, so the background run_job task survives across requests
        (without it, starlette's per-request loop closes and freezes the
        task mid-flight)."""
        gate, behavior = env["gate"], env["behavior"]
        behavior["mode"] = "block_once"
        with env["client"] as tc:
            pid = _mk_project(tc)

            r = tc.post("/api/agent/generate-batch", json={
                "project_id": pid, "concurrency": 1,
                "jobs": [{"panel_id": f"panel_{i}", "prompt": f"art {i}"}
                         for i in range(1, 4)]})
            assert r.status_code == 202
            job_id = r.json()["job_id"]

            # wait until item 0 is running, then cancel
            deadline = time.time() + 5
            while time.time() < deadline:
                snap = tc.get(f"/api/agent/jobs/{job_id}").json()
                if snap["items"][0]["status"] == "running":
                    break
                time.sleep(0.05)
            r = tc.post(f"/api/agent/jobs/{job_id}/cancel")
            assert r.status_code == 200
            # idempotent
            assert tc.post(f"/api/agent/jobs/{job_id}/cancel").status_code == 200

            gate.set()   # release the running item
            snap = _wait_terminal(tc, job_id)
            assert snap["status"] == "cancelled", snap
            assert snap["cancelled"] is True
            assert snap["items"][0]["status"] == "done"      # running item kept
            assert snap["items"][1]["status"] == "cancelled"  # pending skipped
            assert snap["items"][2]["status"] == "cancelled"
            assert snap["done"] == 1

    def test_cancel_unknown_job_404(self, env):
        r = env["client"].post("/api/agent/jobs/nope/cancel")
        assert r.status_code == 404

    def test_cancel_after_done_reports_done(self, env):
        with env["client"] as tc:
            pid = _mk_project(tc)
            r = tc.post("/api/agent/generate-batch", json={
                "project_id": pid,
                "jobs": [{"panel_id": "panel_1", "prompt": "art"}]})
            job_id = r.json()["job_id"]
            _wait_terminal(tc, job_id)
            tc.post(f"/api/agent/jobs/{job_id}/cancel")
            snap = tc.get(f"/api/agent/jobs/{job_id}").json()
            assert snap["status"] == "done"          # nothing was cancelled
            assert snap["cancelled"] is True         # flag still recorded


class TestJobRetry:
    def test_retry_failed_items_subset(self, env):
        tc, behavior, mock = env["client"], env["behavior"], env["mock"]
        pid = _mk_project(tc)
        behavior["fail_prompts"] = {"art 2", "art 4"}

        r = tc.post("/api/agent/generate-batch", json={
            "project_id": pid, "concurrency": 2,
            "jobs": [{"panel_id": f"panel_{i}", "prompt": f"art {i}"}
                     for i in range(1, 5)]})
        job_id = r.json()["job_id"]
        snap = _wait_terminal(tc, job_id)
        assert snap["status"] == "done"
        statuses = [it["status"] for it in snap["items"]]
        assert statuses == ["done", "error", "done", "error"]
        # snapshot echoes prompts (truncated, no base64)
        assert snap["items"][1]["prompt"] == "art 2"

        # retry only index 1 (panel "art 2"); fix the failure first
        behavior["fail_prompts"] = set()
        r = tc.post(f"/api/agent/jobs/{job_id}/retry", json={"indices": [1]})
        assert r.status_code == 200, r.text
        assert r.json()["retried"] == [1]

        snap = tc.get(f"/api/agent/jobs/{job_id}").json()
        assert snap["items"][1]["status"] == "done"
        assert snap["items"][3]["status"] == "error"     # untouched subset
        assert snap["items"][0]["status"] == "done"      # originals untouched

        # retry the remaining one with no indices (= all error items)
        r = tc.post(f"/api/agent/jobs/{job_id}/retry", json={})
        assert r.status_code == 200
        assert r.json()["retried"] == [3]
        snap = tc.get(f"/api/agent/jobs/{job_id}").json()
        assert all(it["status"] == "done" for it in snap["items"])

    def test_retry_non_error_index_400(self, env):
        tc, behavior = env["client"], env["behavior"]
        pid = _mk_project(tc)
        behavior["fail_prompts"] = {"art 1"}
        r = tc.post("/api/agent/generate-batch", json={
            "project_id": pid,
            "jobs": [{"panel_id": "panel_1", "prompt": "art 1"},
                     {"panel_id": "panel_2", "prompt": "art 2"}]})
        job_id = r.json()["job_id"]
        _wait_terminal(tc, job_id)
        r = tc.post(f"/api/agent/jobs/{job_id}/retry", json={"indices": [1]})
        assert r.status_code == 400   # index 1 never failed
        r = tc.post(f"/api/agent/jobs/{job_id}/retry", json={"indices": [0]})
        assert r.status_code == 200

    def test_retry_unknown_job_404(self, env):
        r = env["client"].post("/api/agent/jobs/nope/retry", json={})
        assert r.status_code == 404
