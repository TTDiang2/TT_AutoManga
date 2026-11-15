# -*- coding: utf-8 -*-
"""P0-2：bible 注入 LLM 环节（storyboard / prompt-enhance）+ D-5 bible 追加语义。

验收（审核报告 P0-2/D-5）：
- 带 bible 的项目发 storyboard 请求，发出的 system prompt 含 bible 内容；
- replace=false 追加 panels 时 bible 保持；
- bible_append=true 追加而非覆盖，GET 回读不变；
- enhance 带 project_id 时 system prompt 含 bible。
"""
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT.parent) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT.parent))

BIBLE = "ch1: 小雪在雨桥丢失玉坠；长安城西市是主要场景；反派是黑袍术士。"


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

    from backend.core import openai_client as llm_mod

    captured = {}

    async def fake_chat_completion(messages, **kwargs):
        captured["system_prompt"] = kwargs.get("system_prompt") or ""
        captured["messages"] = messages
        return {"choices": [{"message": {"content": json.dumps([
            {"id": "panel_1", "scene": "new scene", "characters": ["小雪"],
             "dialogue": "小雪：嗯。"}])}}]}

    monkeypatch.setattr(llm_mod.client, "chat_completion",
                        AsyncMock(side_effect=fake_chat_completion))

    from backend.main import app
    yield TestClient(app), captured


def _mk_project(client, bible=BIBLE):
    r = client.post("/api/agent/projects", json={
        "name": "bible-test", "panels": [
            {"scene": "既有场景", "characters": [], "dialogue": ""}]})
    assert r.status_code == 200, r.text
    pid = r.json()["project"]["id"]
    r2 = client.put(f"/api/agent/projects/{pid}/settings",
                    json={"bible": bible})
    assert r2.status_code == 200, r2.text
    return pid


class TestStoryboardBible:
    def test_system_prompt_contains_bible(self, client):
        tc, captured = client
        pid = _mk_project(tc)
        r = tc.post("/api/agent/storyboard", json={
            "project_id": pid, "text": "新章节正文……", "detail_level": 2})
        assert r.status_code == 200, r.text
        assert BIBLE in captured["system_prompt"]
        assert "STORY BIBLE" in captured["system_prompt"]

    def test_no_bible_no_suffix(self, client):
        tc, captured = client
        r = tc.post("/api/agent/projects", json={
            "name": "nobible", "panels": [{"scene": "s", "characters": [],
                                           "dialogue": ""}]})
        pid = r.json()["project"]["id"]
        r = tc.post("/api/agent/storyboard", json={
            "project_id": pid, "text": "正文"})
        assert r.status_code == 200
        assert "STORY BIBLE" not in captured["system_prompt"]

    def test_replace_false_keeps_panels_and_bible(self, client):
        tc, captured = client
        pid = _mk_project(tc)
        r = tc.post("/api/agent/storyboard", json={
            "project_id": pid, "text": "续章", "replace": False})
        assert r.status_code == 200
        proj = tc.get(f"/api/agent/projects/{pid}").json()["project"]
        # old panel kept + new panel appended
        scenes = [p["scene"] for p in proj["panels"]]
        assert "既有场景" in scenes and "new scene" in scenes
        # bible untouched
        assert proj["settings"]["bible"] == BIBLE


class TestEnhanceBible:
    def test_enhance_with_project_id_injects_bible(self, client):
        tc, captured = client
        pid = _mk_project(tc)
        r = tc.post("/api/prompt/enhance", json={
            "scene_description": "雨夜桥上", "mode": "tags",
            "project_id": pid})
        assert r.status_code == 200, r.text
        assert BIBLE in captured["system_prompt"]
        assert "STORY BIBLE" in captured["system_prompt"]

    def test_enhance_without_project_no_bible(self, client):
        tc, captured = client
        r = tc.post("/api/prompt/enhance", json={
            "scene_description": "雨夜桥上", "mode": "tags"})
        assert r.status_code == 200
        assert "STORY BIBLE" not in captured["system_prompt"]

    def test_enhance_unknown_project_tolerated(self, client):
        tc, captured = client
        r = tc.post("/api/prompt/enhance", json={
            "scene_description": "x", "mode": "tags",
            "project_id": "no_such_project"})
        assert r.status_code == 200
        assert "STORY BIBLE" not in captured["system_prompt"]


class TestStoryboardTwoStep:
    """E-8: outline → 确认 → expand；默认单步行为不变。"""

    def test_outline_mode_returns_scenes(self, client):
        tc, captured = client
        pid = _mk_project(tc)
        r = tc.post("/api/agent/storyboard", json={
            "project_id": pid, "text": "正文", "mode": "outline"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["mode"] == "outline"
        assert isinstance(body["outline"], list) and body["outline"]
        assert "scene" in body["outline"][0]
        # nothing stored
        proj = tc.get(f"/api/agent/projects/{pid}").json()["project"]
        assert len(proj["panels"]) == 1
        # bible still injected into the outline system prompt
        assert BIBLE in captured["system_prompt"]

    def test_expand_mode_stores_panels(self, client):
        tc, _ = client
        pid = _mk_project(tc)
        outline = [{"scene": "场景一", "characters": ["小雪"]},
                   {"scene": "场景二", "characters": []}]
        r = tc.post("/api/agent/storyboard", json={
            "project_id": pid, "mode": "expand", "outline": outline})
        assert r.status_code == 200, r.text
        panels = r.json()["panels"]
        # default replace=True → only the expanded panels remain (mock LLM
        # emits one canned panel)
        assert len(panels) == 1
        assert panels[0]["scene"] == "new scene"
        # and the stored project carries them
        proj = tc.get(f"/api/agent/projects/{pid}").json()["project"]
        assert proj["panels"][0]["scene"] == "new scene"

    def test_expand_requires_outline(self, client):
        tc, _ = client
        pid = _mk_project(tc)
        r = tc.post("/api/agent/storyboard", json={
            "project_id": pid, "mode": "expand"})
        assert r.status_code == 400

    def test_invalid_mode_400(self, client):
        tc, _ = client
        pid = _mk_project(tc)
        r = tc.post("/api/agent/storyboard", json={
            "project_id": pid, "text": "x", "mode": "wat"})
        assert r.status_code == 400


class TestBibleAppend:
    def test_append_concatenates(self, client):
        tc, _ = client
        pid = _mk_project(tc, bible="第一章：雨桥失坠。")
        r = tc.put(f"/api/agent/projects/{pid}/settings", json={
            "bible": "第二章：玉坠重现。", "bible_append": True})
        assert r.status_code == 200
        bible = tc.get(f"/api/agent/projects/{pid}").json()["project"][
            "settings"]["bible"]
        assert "第一章：雨桥失坠。" in bible
        assert "第二章：玉坠重现。" in bible
        assert bible.index("第一章") < bible.index("第二章")

    def test_default_overwrites(self, client):
        tc, _ = client
        pid = _mk_project(tc, bible="旧内容。")
        r = tc.put(f"/api/agent/projects/{pid}/settings", json={
            "bible": "新内容。"})
        assert r.status_code == 200
        bible = tc.get(f"/api/agent/projects/{pid}").json()["project"][
            "settings"]["bible"]
        assert bible == "新内容。"

    def test_append_on_empty_bible_is_plain_set(self, client):
        tc, _ = client
        pid = _mk_project(tc, bible="")
        r = tc.put(f"/api/agent/projects/{pid}/settings", json={
            "bible": "首章。", "bible_append": True})
        assert r.status_code == 200
        bible = tc.get(f"/api/agent/projects/{pid}").json()["project"][
            "settings"]["bible"]
        assert bible == "首章。"
