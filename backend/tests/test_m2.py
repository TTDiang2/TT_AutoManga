# -*- coding: utf-8 -*-
"""M2 验收测试：job 历史 JSONL（持久化/重启只读恢复/不可续跑）、
settings brief=1、doctor 体检、tagger providers 扩展点。"""
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT.parent) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT.parent))

from backend.tests._fixtures import solid_png  # noqa: E402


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
    monkeypatch.setattr(agent_mod, "asset_store", store)

    from backend.core import config as config_mod
    monkeypatch.setattr(config_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config_mod.settings.api, "api_key", "")

    import backend.jobs as jobs_mod
    monkeypatch.setattr(jobs_mod, "_HISTORY_FILE", tmp_path / "jobs" / "history.jsonl")
    monkeypatch.setattr(jobs_mod, "_RESTORED", {})
    jobs_mod._jobs.clear()
    jobs_mod._semaphores.clear()

    async def fake_generate(**kwargs):
        return {"success": True, "image": solid_png((60, 90, 200)), "path": "mock"}
    monkeypatch.setattr(agent_mod.swarm_client, "generate_image",
                        AsyncMock(side_effect=fake_generate))

    from backend.main import app
    yield TestClient(app), tmp_path, jobs_mod
    jobs_mod._jobs.clear()
    jobs_mod._semaphores.clear()


class TestJobHistory:
    def test_terminal_snapshot_persisted(self, env):
        tc, tmp_path, jobs_mod = env
        r = tc.post("/api/agent/generate-batch", json={
            "jobs": [{"prompt": "art"}]})
        job_id = r.json()["job_id"]
        import time
        deadline = time.time() + 5
        while time.time() < deadline:
            snap = tc.get(f"/api/agent/jobs/{job_id}").json()
            if snap["status"] == "done":
                break
            time.sleep(0.05)
        lines = (tmp_path / "jobs" / "history.jsonl").read_text("utf-8").strip().splitlines()
        assert len(lines) == 1
        persisted = json.loads(lines[0])
        assert persisted["job_id"] == job_id
        assert persisted["status"] == "done"
        assert persisted["items"][0]["status"] == "done"

    def test_restored_history_readonly(self, env):
        """重启模拟：内存清空后历史可查但不可续跑（cancel/retry 404）。"""
        tc, tmp_path, jobs_mod = env
        r = tc.post("/api/agent/generate-batch", json={
            "jobs": [{"prompt": "art"}]})
        job_id = r.json()["job_id"]
        import time
        deadline = time.time() + 5
        while time.time() < deadline:
            if tc.get(f"/api/agent/jobs/{job_id}").json()["status"] == "done":
                break
            time.sleep(0.05)

        # simulate restart: live table gone, history restored from JSONL
        jobs_mod._jobs.clear()
        jobs_mod._RESTORED.clear()
        jobs_mod._load_history()

        snap = tc.get(f"/api/agent/jobs/{job_id}").json()
        assert snap["status"] == "done"
        assert snap["restored"] is True
        # not resumable: cancel + retry answer 404, re-submit instead
        assert tc.post(f"/api/agent/jobs/{job_id}/cancel").status_code == 404
        assert tc.post(f"/api/agent/jobs/{job_id}/retry", json={}).status_code == 404


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.storage import asset_store as astore_mod
    from backend.storage import manager as mgr

    (tmp_path / "projects").mkdir()
    monkeypatch.setattr(mgr, "PROJECTS_DIR", tmp_path / "projects")
    store = astore_mod.AssetStore(tmp_path / "assets", tmp_path / "assets" / "index.json")
    monkeypatch.setattr(astore_mod, "asset_store", store)
    import backend.api.agent as agent_mod
    monkeypatch.setattr(agent_mod, "asset_store", store)
    from backend.core import config as config_mod
    monkeypatch.setattr(config_mod, "DATA_DIR", tmp_path)
    monkeypatch.setattr(config_mod, "SETTINGS_FILE", tmp_path / "settings.json")
    # the settings singleton persists across tests — reset the tagger section
    # the previous test's POST mutated it
    monkeypatch.setattr(config_mod.settings, "tagger",
                        config_mod.TaggerConfig())

    from backend.main import app
    return TestClient(app)



class TestSettingsBrief:
    def test_brief_omits_bulky_fields(self, client):
        full = client.get("/api/settings/").json()
        brief = client.get("/api/settings/?brief=1").json()
        for k in ("storyboard_system_prompt", "storyboardPresets",
                  "prompt_system_prompt", "promptPresets", "tags_system_prompt"):
            assert k in full["api"]
            assert k not in brief["api"]
        assert "presets" not in brief["swarmui"]
        assert "presets" in full["swarmui"]
        # config facts survive in brief
        assert "model" in brief["api"] and "endpoint" in brief["api"]
        assert "currentSteps" in brief["swarmui"]

    def test_tagger_providers_reserved(self, client):
        body = client.get("/api/settings/").json()
        assert body["tagger"]["providers"] == []
        # extension point is persisted but uninterpreted
        r = client.post("/api/settings/", json={
            "tagger": {"providers": [{"id": "future"}]}})
        assert r.status_code == 200
        body = client.get("/api/settings/?brief=1").json()
        assert body["tagger"]["providers"] == [{"id": "future"}]


class TestDoctor:
    def test_doctor_endpoint_structure(self, client, monkeypatch):
        from backend.core import config as config_mod
        monkeypatch.setattr(config_mod.settings.api, "api_key", "")
        r = client.get("/api/agent/doctor")
        assert r.status_code == 200, r.text
        body = r.json()
        assert isinstance(body["all_ok"], bool)
        ids = {c["id"] for c in body["checks"]}
        assert {"python", "fonts", "swarmui", "llm", "tagger",
                "dep-onnxruntime"} <= ids
        for c in body["checks"]:
            assert {"name", "ok", "detail", "fix"} <= set(c)

    def test_doctor_reports_missing_optional_dep(self, client, monkeypatch):
        import backend.tagger as tagger_mod
        monkeypatch.setattr(tagger_mod, "available", lambda: False)
        import backend.inference as inference_mod
        monkeypatch.setattr(inference_mod, "available", lambda: False)
        r = client.get("/api/agent/doctor")
        ort_check = next(c for c in r.json()["checks"]
                         if c["id"] == "dep-onnxruntime")
        assert ort_check["ok"] is False
        assert "requirements-inference" in ort_check["fix"]
        tagger_check = next(c for c in r.json()["checks"] if c["id"] == "tagger")
        assert tagger_check["ok"] is False
