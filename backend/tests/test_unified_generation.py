# -*- coding: utf-8 -*-
"""P0-1 双轨生图统一：UI 生图端点与 Agent 端点同走 _do_generate。

验收（审核报告 P0-1）：
- UI 生成的 panel 图 asset 元数据含 injected[] 与 prompt_format；
- 同一项目同一角色经两条路径生图的最终 prompt 逐字节一致；
- 旧响应契约（success/image/asset_id/path 与 SwarmUI 失败时
  HTTP 200 + {"success": False, "error"}）保持。
"""
import base64
import io
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT.parent) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT.parent))

from PIL import Image  # noqa: E402


def _solid_png() -> str:
    img = Image.new("RGBA", (64, 64), (10, 20, 30, 255))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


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
    import backend.api.assets as assets_mod
    for mod in (agent_mod, assets_mod):
        monkeypatch.setattr(mod, "asset_store", store)
    from backend.render.resolve import make_resolver
    monkeypatch.setattr(agent_mod, "_resolver", make_resolver(store))

    captured = {}

    async def fake_generate(**kwargs):
        captured.update(kwargs)
        return {"success": True, "image": _solid_png(), "path": "mock"}

    mock = AsyncMock(side_effect=fake_generate)
    monkeypatch.setattr(agent_mod.swarm_client, "generate_image", mock)
    monkeypatch.setattr(agent_mod.swarm_client, "fail_next",
                        None, raising=False)

    from backend.main import app
    yield TestClient(app), captured, mock


def _mk_project(client, **settings):
    panels = [
        {"scene": "雨夜街道", "characters": ["小雪"], "dialogue": "小雪：走！",
         "shot": "wide"},
        {"scene": "她的脸", "characters": [], "dialogue": ""},
    ]
    body = {"name": "unify", "panels": panels}
    body["settings"] = dict({"style": "ink wash style"},
                            **settings) if settings else {"style": "ink wash style"}
    r = client.post("/api/agent/projects", json=body)
    assert r.status_code == 200, r.text
    pid = r.json()["project"]["id"]
    # project settings carry a character block via the settings endpoint
    r2 = client.put(f"/api/agent/projects/{pid}/settings", json={
        "style": "ink wash style",
        "characters": [{"name": "小雪",
                        "prompt_block": "1girl, white hair, blue eyes"}]})
    assert r2.status_code == 200, r2.text
    r3 = client.get(f"/api/agent/projects/{pid}")
    panel_id = r3.json()["project"]["panels"][0]["id"]
    return pid, panel_id


class TestLegacyEndpointProxy:
    def test_ui_generation_gets_injection_and_meta(self, client):
        tc, captured, _ = client
        pid, panel_id = _mk_project(tc)

        r = tc.post("/api/assets/swarmui/generate", json={
            "prompt": "1girl, rain, street",
            "negative_prompt": "lowres",
            "seed": 42,
            "panel_id": panel_id,
            "project_id": pid,
        })
        assert r.status_code == 200, r.text
        data = r.json()
        # old response contract preserved
        assert data["success"] is True
        assert data["image"].startswith("/api/assets/file/")
        assert data["asset_id"]
        assert data["path"] == data["image"]

        meta = tc.get(f"/api/agent/assets/{data['asset_id']}").json()["asset"]
        kinds = [i["kind"] for i in meta["injected"]]
        assert "style" in kinds
        assert "shot" in kinds
        assert "character" in kinds
        assert meta["prompt_format"] == "danbooru"
        assert meta["prompt"].startswith("1girl, rain, street, ")
        assert "ink wash style" in meta["prompt"]
        assert "white hair" in meta["prompt"]
        # panel bound server-side (old _save_panel_image behavior)
        proj = tc.get(f"/api/agent/projects/{pid}").json()["project"]
        assert proj["panels"][0]["image"] == data["image"]

    def test_byte_identical_prompt_across_tracks(self, client):
        """审计验收：同一项目同一角色经 UI 与 Agent 生图的最终 prompt 逐字节一致。"""
        tc, captured, _ = client
        pid, panel_id = _mk_project(tc)

        r_legacy = tc.post("/api/assets/swarmui/generate", json={
            "prompt": "1girl, rain", "seed": 7,
            "panel_id": panel_id, "project_id": pid})
        r_agent = tc.post("/api/agent/generate", json={
            "prompt": "1girl, rain", "seed": 8,
            "panel_id": panel_id, "project_id": pid})
        assert r_legacy.status_code == 200 and r_agent.status_code == 200

        legacy_asset_id = r_legacy.json()["asset_id"]
        agent_asset_id = r_agent.json()["assets"][0]["asset_id"]
        m_legacy = tc.get(f"/api/agent/assets/{legacy_asset_id}").json()["asset"]
        m_agent = tc.get(f"/api/agent/assets/{agent_asset_id}").json()["asset"]
        assert m_legacy["prompt"] == m_agent["prompt"]
        assert m_legacy["injected"] == m_agent["injected"]
        assert m_legacy["prompt_format"] == m_agent["prompt_format"]

    def test_swarm_failure_returns_200_with_error(self, client):
        tc, captured, mock = client
        pid, panel_id = _mk_project(tc)
        mock.side_effect = None  # stop the success side_effect

        async def failing(**kwargs):
            return {"success": False, "error": "backend unreachable"}
        mock.side_effect = failing

        r = tc.post("/api/assets/swarmui/generate", json={
            "prompt": "x", "panel_id": panel_id, "project_id": pid})
        # old endpoint never raised on SwarmUI failure: HTTP 200 + success False
        assert r.status_code == 200
        assert r.json()["success"] is False
        assert "backend unreachable" in r.json()["error"]

    def test_missing_project_tolerated(self, client):
        """panel/project 不存在时旧行为=只回图不绑定；代理保持该容错。"""
        tc, captured, _ = client
        r = tc.post("/api/assets/swarmui/generate", json={
            "prompt": "solo", "panel_id": "panel_x",
            "project_id": "no_such_project"})
        assert r.status_code == 200
        data = r.json()
        assert data["success"] is True
        assert data["image"].startswith("/api/assets/file/")
        # asset still tracked, unbound
        meta = tc.get(f"/api/agent/assets/{data['asset_id']}").json()["asset"]
        assert meta["kind"] == "panel"

    def test_empty_prompt_rejected(self, client):
        tc, _, _ = client
        r = tc.post("/api/assets/swarmui/generate", json={
            "prompt": "  ", "panel_id": "p", "project_id": "q"})
        assert r.status_code == 400


class TestCharacterTemplateProxy:
    def test_character_sheet_registers_asset(self, client):
        tc, captured, _ = client
        r = tc.post("/api/characters/templates/generate-image", json={
            "prompt": "1girl, character sheet, front view",
            "negative_prompt": "low quality",
            "seed": 3,
            "character_id": "char_1",
            "project_id": "default",
        })
        assert r.status_code == 200, r.text
        data = r.json()
        assert data["success"] is True
        assert data["image"].startswith("/api/assets/file/")
        meta = tc.get(f"/api/agent/assets/{data['asset_id']}").json()["asset"]
        assert meta["kind"] == "character"
        assert meta["prompt"] == "1girl, character sheet, front view"
        # 'default' project does not exist → no injection, image still returned
        assert meta["injected"] == []

    def test_character_sheet_failure_shape(self, client):
        tc, _, mock = client

        async def failing(**kwargs):
            return {"success": False, "error": "boom"}
        mock.side_effect = failing

        r = tc.post("/api/characters/templates/generate-image", json={
            "prompt": "x", "character_id": "c", "project_id": "default"})
        assert r.status_code == 200
        body = r.json()
        assert body["success"] is False
        assert "boom" in body["error"]
