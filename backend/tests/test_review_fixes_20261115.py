# -*- coding: utf-8 -*-
"""P0 批次对抗性复审（2026-11-15）修复项的回归测试。

覆盖：SwarmUI 地址运行时同步、非法 project_id 容错、prompting 缺
characters.json 不炸、角色设定图零注入、test-llm 单例恢复、bible_append
空串、MOSS 纠偏后的实际参数入元数据。
"""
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
    import backend.api.assets as assets_mod
    for mod in (agent_mod, assets_mod):
        monkeypatch.setattr(mod, "asset_store", store)
    from backend.render.resolve import make_resolver
    monkeypatch.setattr(agent_mod, "_resolver", make_resolver(store))

    async def fake_generate(**kwargs):
        return {"success": True, "image": solid_png((60, 90, 200)), "path": "mock"}

    monkeypatch.setattr(agent_mod.swarm_client, "generate_image",
                        AsyncMock(side_effect=fake_generate))

    from backend.main import app
    return TestClient(app)


def _mk_project(tc, style=None, characters=None):
    r = tc.post("/api/agent/projects", json={
        "name": "review-fixes",
        "panels": [{"scene": "s1", "characters": ["小雪"], "dialogue": ""}]})
    assert r.status_code == 200, r.text
    pid = r.json()["project"]["id"]
    body = {}
    if style is not None:
        body["style"] = style
    if characters is not None:
        body["characters"] = characters
    if body:
        r2 = tc.put(f"/api/agent/projects/{pid}/settings", json=body)
        assert r2.status_code == 200, r2.text
    return pid


class TestReviewFixes:
    def test_settings_put_syncs_swarm_address(self, env):
        """P1：改 SwarmUI 地址必须立即生效，不需要重启。"""
        from backend.core.swarmui_client import swarm_client
        old = swarm_client.address
        try:
            r = env.post("/api/settings/", json={
                "swarmui": {"address": "http://127.0.0.1:9999"}})
            assert r.status_code == 200, r.text
            assert swarm_client.address == "http://127.0.0.1:9999"
        finally:
            swarm_client.update_address(old)

    def test_malformed_project_id_tolerated_by_legacy_endpoint(self, env):
        """P2：非法格式 project_id → 照常出图（不绑定），与旧行为一致。"""
        r = env.post("/api/assets/swarmui/generate", json={
            "prompt": "solo", "panel_id": "p1", "project_id": "../evil"})
        assert r.status_code == 200, r.text
        assert r.json()["success"] is True
        assert r.json()["image"].startswith("/api/assets/file/")

    def test_missing_characters_library_does_not_explode(self, env, tmp_path, monkeypatch):
        """P2：全新 clone 无 data/characters.json → except 分支不 NameError。"""
        from backend import prompting
        monkeypatch.setattr(prompting, "_CHARACTERS_FILE",
                            tmp_path / "no_such_characters.json")
        blocks = prompting.resolve_blocks({"settings": {}})
        assert blocks == {}

    def test_character_sheet_no_project_style_injection(self, env):
        """P2：角色设定图显式零注入——传真实 project_id 也不拼 style。"""
        pid = _mk_project(env, style="ink wash style")
        r = env.post("/api/characters/templates/generate-image", json={
            "prompt": "1girl, character sheet", "character_id": "c1",
            "project_id": pid})
        assert r.status_code == 200, r.text
        asset_id = r.json()["asset_id"]
        meta = env.get(f"/api/agent/assets/{asset_id}").json()["asset"]
        assert meta["injected"] == []
        assert "ink wash" not in meta["prompt"]

    def test_test_llm_restores_singleton(self, env):
        """P2：探测的 endpoint 覆盖不残留——探测后单例回到 settings 配置值。"""
        from backend.core.openai_client import client as llm
        llm.reload_from_settings()
        expected = llm.endpoint   # settings-configured value
        r = env.post("/api/settings/test-llm", json={
            "endpoint": "http://127.0.0.1:1/v1"})
        assert r.status_code == 200
        assert llm.endpoint == expected

    def test_bible_append_empty_string_no_hanging_separator(self, env):
        pid = _mk_project(env)
        r = env.put(f"/api/agent/projects/{pid}/settings",
                    json={"bible": "旧设定。"})
        assert r.status_code == 200
        r = env.put(f"/api/agent/projects/{pid}/settings",
                    json={"bible": "", "bible_append": True})
        assert r.status_code == 200
        bible = env.get(f"/api/agent/projects/{pid}").json()["project"][
            "settings"]["bible"]
        assert bible == "旧设定。"

    def test_effective_params_recorded_in_meta(self, env, tmp_path, monkeypatch):
        """P2：SwarmUI 侧纠偏（MOSS SFT steps/cfg）后，asset meta 记录实际值。"""
        import backend.api.agent as agent_mod

        async def corrected(**kwargs):
            return {"success": True, "image": solid_png((1, 2, 3)),
                    "path": "mock", "effective_steps": 30,
                    "effective_cfg_scale": 3.0,
                    "effective_model": "moss_image_sft"}
        monkeypatch.setattr(agent_mod.swarm_client, "generate_image",
                            AsyncMock(side_effect=corrected))

        pid = _mk_project(env)
        r = env.post("/api/agent/generate", json={
            "project_id": pid, "panel_id": "panel_1",
            "prompt": "1girl", "steps": 8, "cfg_scale": 1.0,
            "model": "moss_image_sft"})
        assert r.status_code == 200, r.text
        asset_id = r.json()["assets"][0]["asset_id"]
        meta = env.get(f"/api/agent/assets/{asset_id}").json()["asset"]
        # what actually ran, not what was requested
        assert meta["steps"] == 30
        assert meta["cfg_scale"] == 3.0
        assert meta["model"] == "moss_image_sft"
