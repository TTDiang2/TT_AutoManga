# -*- coding: utf-8 -*-
"""P0-3：POST /api/settings/test-llm 连通性探测。

验收：对错误端点返回结构化错误（HTTP 200 + connected:false）而非 500；
成功路径返回 model/reply/latency；api_key 不出现在错误消息里。
"""
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT.parent) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT.parent))


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.storage import asset_store as astore_mod
    from backend.storage import manager as mgr

    (tmp_path / "projects").mkdir()
    monkeypatch.setattr(mgr, "PROJECTS_DIR", tmp_path / "projects")
    store = astore_mod.AssetStore(tmp_path / "assets", tmp_path / "assets" / "index.json")
    monkeypatch.setattr(astore_mod, "asset_store", store)

    from backend.core import openai_client as llm_mod

    from backend.main import app
    yield TestClient(app), llm_mod


class TestLLMProbe:
    def test_connected_returns_reply_and_latency(self, client):
        tc, llm_mod = client

        async def ok(*args, **kwargs):
            return {"choices": [{"message": {"content": "pong"}}]}
        monkey = AsyncMock(side_effect=ok)
        orig = llm_mod.client.chat_completion
        llm_mod.client.chat_completion = monkey
        try:
            r = tc.post("/api/settings/test-llm", json={"api_key": "sk-test"})
        finally:
            llm_mod.client.chat_completion = orig
        assert r.status_code == 200
        body = r.json()
        assert body["connected"] is True
        assert body["reply"] == "pong"
        assert isinstance(body["latency_ms"], int)

    def test_bad_endpoint_returns_structured_error(self, client):
        tc, llm_mod = client

        async def boom(*args, **kwargs):
            raise RuntimeError("connection refused to 127.0.0.1:9")
        orig = llm_mod.client.chat_completion
        llm_mod.client.chat_completion = AsyncMock(side_effect=boom)
        try:
            r = tc.post("/api/settings/test-llm", json={"api_key": "sk-test"})
        finally:
            llm_mod.client.chat_completion = orig
        # structured error, never a 500
        assert r.status_code == 200
        body = r.json()
        assert body["connected"] is False
        assert "connection refused" in body["error"]
        assert isinstance(body["latency_ms"], int)

    def test_api_key_never_echoed_in_error(self, client, monkeypatch):
        tc, llm_mod = client
        # patch the STORED settings (the reload source) — a singleton preset
        # would be overwritten and the real machine settings leak in
        from backend.core import config as config_mod
        monkeypatch.setattr(config_mod.settings.api, "api_key",
                            "sk-super-secret-123")

        async def boom(*args, **kwargs):
            raise RuntimeError("auth failed for sk-super-secret-123")
        orig = llm_mod.client.chat_completion
        llm_mod.client.chat_completion = AsyncMock(side_effect=boom)
        try:
            r = tc.post("/api/settings/test-llm", json={})
        finally:
            llm_mod.client.chat_completion = orig
        body = r.json()
        assert body["connected"] is False
        assert "sk-super-secret-123" not in body["error"]
        assert "****" in body["error"]

    def test_endpoint_override_forwarded(self, client, monkeypatch):
        tc, llm_mod = client
        from backend.core import config as config_mod
        monkeypatch.setattr(config_mod.settings.api, "api_key", "sk-test")
        captured = {}

        async def ok(*args, **kwargs):
            captured["endpoint"] = llm_mod.client.endpoint
            return {"choices": [{"message": {"content": "pong"}}]}
        orig = llm_mod.client.chat_completion
        llm_mod.client.chat_completion = AsyncMock(side_effect=ok)
        try:
            r = tc.post("/api/settings/test-llm", json={
                "endpoint": "http://127.0.0.1:9999/v1"})
        finally:
            llm_mod.client.chat_completion = orig
        assert r.status_code == 200
        assert captured["endpoint"] == "http://127.0.0.1:9999/v1"
