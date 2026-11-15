# -*- coding: utf-8 -*-
"""D-3 构图预设库：注入出现在 injected[] 与 asset meta；未知 composition 400；
composition 端点可发现；storyboard 消毒丢弃未知 id。"""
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
    import backend.api.assets as assets_mod
    for mod in (agent_mod, assets_mod):
        monkeypatch.setattr(mod, "asset_store", store)
    from backend.render.resolve import make_resolver
    monkeypatch.setattr(agent_mod, "_resolver", make_resolver(store))

    async def fake_generate(**kwargs):
        return {"success": True, "image": solid_png((60, 90, 200)), "path": "mock"}
    monkeypatch.setattr(agent_mod.swarm_client, "generate_image",
                        AsyncMock(side_effect=fake_generate))

    from backend.core import openai_client as llm_mod

    captured = {}

    async def fake_chat(messages, **kwargs):
        captured["system_prompt"] = kwargs.get("system_prompt") or ""
        return {"choices": [{"message": {"content": json.dumps([
            {"id": "panel_1", "scene": "新场景", "characters": ["小雪"],
             "dialogue": "小雪：嗯。", "composition": "not_a_real_preset"}])}}]}

    monkeypatch.setattr(llm_mod.client, "chat_completion",
                        AsyncMock(side_effect=fake_chat))

    from backend.main import app
    return TestClient(app), captured


def _mk_project(tc, composition=None):
    panels = [{"scene": "雨夜街道", "characters": ["小雪", "阿信"],
               "dialogue": "小雪：走！"}]
    if composition:
        panels[0]["composition"] = composition
    r = tc.post("/api/agent/projects", json={"name": "comp", "panels": panels})
    assert r.status_code == 200, r.text
    pid = r.json()["project"]["id"]
    r = tc.put(f"/api/agent/projects/{pid}/settings", json={
        "characters": [{"name": "小雪", "prompt_block": "1girl, white hair"}]})
    assert r.status_code == 200
    return pid


class TestCompositions:
    def test_list_endpoint(self, env):
        tc, _ = env
        r = tc.get("/api/agent/compositions")
        assert r.status_code == 200
        comps = r.json()["compositions"]
        assert len(comps) >= 30
        by_id = {c["id"] for c in comps}
        assert {"solo-wide", "duo-face-to-face", "duo-chase",
                "trio-line", "crowd-focus"} <= by_id
        # every multi-person preset carries a relationship cue
        duo = next(c for c in comps if c["id"] == "duo-face-to-face")
        assert "2others" in duo["tags"] and "eye contact" in duo["tags"]
        assert duo["person_count"] == 2

    def test_unknown_composition_400(self, env):
        tc, _ = env
        r = tc.post("/api/agent/projects", json={
            "name": "bad", "panels": [
                {"scene": "s", "characters": [], "dialogue": "",
                 "composition": "not-a-preset"}]})
        assert r.status_code == 400
        assert "unknown composition" in r.json()["detail"]

    def test_composition_injected_between_shot_and_characters(self, env):
        tc, _ = env
        pid = _mk_project(tc, composition="duo-face-to-face")
        r = tc.post("/api/agent/generate", json={
            "project_id": pid, "panel_id": "panel_1",
            "prompt": "night street", "seed": 1})
        assert r.status_code == 200, r.text
        asset_id = r.json()["assets"][0]["asset_id"]
        meta = tc.get(f"/api/agent/assets/{asset_id}").json()["asset"]
        kinds = [i["kind"] for i in meta["injected"]]
        assert "composition" in kinds
        # order: style → location → shot → composition → characters
        assert kinds.index("composition") < kinds.index("character")
        comp_block = next(i for i in meta["injected"]
                          if i["kind"] == "composition")
        assert "looking at each other" in comp_block["text"]
        assert "2others" in meta["prompt"]

    def test_composition_in_dry_run_plan(self, env):
        tc, _ = env
        pid = _mk_project(tc, composition="solo-wide")
        r = tc.post("/api/agent/generate", json={
            "project_id": pid, "panel_id": "panel_1",
            "prompt": "street", "dry_run": True})
        plan = r.json()
        comp = next(i for i in plan["injected"] if i["kind"] == "composition")
        assert "wide shot" in comp["text"]

    def test_storyboard_drops_unknown_composition(self, env):
        tc, captured = env
        pid = _mk_project(tc)
        r = tc.post("/api/agent/storyboard", json={
            "project_id": pid, "text": "正文"})
        assert r.status_code == 200, r.text
        panels = r.json()["panels"]
        assert panels[0].get("composition") is None

    def test_prose_format_uses_prose_block(self, env):
        tc, _ = env
        pid = _mk_project(tc, composition="duo-face-to-face")
        r = tc.post("/api/agent/generate", json={
            "project_id": pid, "panel_id": "panel_1",
            "prompt": "夜色中的街道", "prompt_format": "prose",
            "dry_run": True})
        plan = r.json()
        assert plan["prompt_format"] == "prose"
        comp = next(i for i in plan["injected"] if i["kind"] == "composition")
        assert "面对面" in comp["text"]   # Chinese prose, not tags
