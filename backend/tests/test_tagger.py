# -*- coding: utf-8 -*-
"""M1-T1/T2/T3：WD14 tagger 引擎 + extract-appearance 双 provider + vision 探测。

mock 优先；真模型冒烟（本地 kohya 模型目录）在无模型环境自动 skip。
"""
import base64
import io
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT.parent) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT.parent))

from PIL import Image  # noqa: E402


def _png(color=(200, 60, 60), size=(64, 64), mode="RGB") -> bytes:
    img = Image.new(mode, size, color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _png_dataurl(**kwargs) -> str:
    return "data:image/png;base64," + base64.b64encode(_png(**kwargs)).decode()


class FakeSession:
    """Stands in for an onnxruntime InferenceSession: records the input
    blob, returns a probability vector shaped by the fake label rows."""

    def __init__(self, probs):
        self.probs = probs
        self.captured = None

    def get_inputs(self):
        class _In:
            name = "input"

        return [_In()]

    def run(self, _, feed):
        self.captured = feed["input"]
        # real onnx output: batch dim first — (1, N_labels)
        return [[list(self.probs)]]


def _fake_labels(tmp_path, monkeypatch, n_general=3, n_character=2):
    """Write a minimal selected_tags.csv into a fake external dir and patch
    the resolution to use it."""
    rows = [["tag_id", "name", "category", "count"]]
    for i, (name, cat) in enumerate([
            ("general", "9"), ("sensitive", "9"), ("questionable", "9"),
            ("explicit", "9")]):
        rows.append([str(9999999 - i), name, cat, "1"])
    for i in range(n_general):
        rows.append([str(100 + i), f"tag_g{i}", "0", "1"])
    for i in range(n_character):
        rows.append([str(200 + i), f"char_c{i}", "4", "1"])
    ext = tmp_path / "wd14_tagger_model" / "SmilingWolf_wd-convnext-tagger-v3"
    ext.mkdir(parents=True)
    (ext / "selected_tags.csv").write_text(
        "\n".join(",".join(r) for r in rows), encoding="utf-8")
    # model.onnx placeholder (only existence is checked for dir completeness)
    (ext / "model.onnx").write_bytes(b"x")

    from backend.core.config import settings
    monkeypatch.setattr(settings.tagger, "model_dirs",
                        [str(tmp_path / "wd14_tagger_model")])

    from backend.core import config as config_mod
    monkeypatch.setattr(config_mod, "DATA_DIR", tmp_path)
    import backend.tagger as tagger_mod
    monkeypatch.setattr(tagger_mod, "MODELS_DIR", tmp_path / "models" / "wd14")
    return ext


def _install_fake_session(monkeypatch, probs=None):
    import backend.tagger as tagger_mod
    if probs is None:
        # rating(4) + general + character probabilities
        probs = [0.1, 0.2, 0.3, 0.4] + [0.9, 0.5, 0.1] + [0.8, 0.6]
    sess = FakeSession(probs)
    labels = tagger_mod._read_labels(_fake_dir_ok())
    # _session returns (session, labels) since the rework
    monkeypatch.setattr(tagger_mod, "_SESSIONS",
                        {"wd-convnext-v3": (sess, labels)})
    monkeypatch.setattr(tagger_mod, "available", lambda: True)
    return sess


def _fake_dir_ok():
    # _load_labels reads the csv via _model_files; with the external dir
    # patched into settings, resolution finds it without downloads
    import backend.tagger as tagger_mod
    model = tagger_mod.TAGGER_MODELS["wd-convnext-v3"]
    ext = tagger_mod._external_model_dir("wd-convnext-v3", model)
    assert ext, "fake external dir not resolved"
    return ext


def _set_stored_api_key(monkeypatch, key):
    """Patch the STORED settings (reload_from_settings's source), not the
    singleton — the endpoints reload before every call."""
    from backend.core import config as config_mod
    monkeypatch.setattr(config_mod.settings.api, "api_key", key)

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

    # characters library isolated
    import backend.api.characters as chars_mod
    monkeypatch.setattr(chars_mod, "CHARACTERS_FILE",
                        tmp_path / "characters.json")

    from backend.main import app
    return TestClient(app)


class TestTaggerEngine:
    def test_preprocess_matches_sd_scripts_pipeline(self, tmp_path, monkeypatch):
        """RGBA→白底合成、BGR、白边方垫、448×448、float32 NHWC。"""
        _fake_labels(tmp_path, monkeypatch)
        import backend.tagger as tagger_mod
        blob = tagger_mod._preprocess(_png(), 448)
        assert blob.shape == (1, 448, 448, 3)
        assert blob.dtype.name == "float32"
        assert blob.max() > 1.0          # 0-255 range, NOT normalized

        # RGBA red-on-transparent → composited on white: red channel high,
        # blue channel low, BGR order means arr[...,0] is BLUE
        rgba = _png(mode="RGBA", color=(255, 0, 0, 255), size=(64, 48))
        blob2 = tagger_mod._preprocess(rgba, 448)
        assert blob2[0, 224, 224, 2] > 200   # R channel sits at index 2 (BGR)
        assert blob2[0, 4, 4, 0] > 250       # white-padded corner (B=255)

    def test_tag_image_output_structure(self, tmp_path, monkeypatch):
        _fake_labels(tmp_path, monkeypatch)
        _install_fake_session(monkeypatch)
        import backend.tagger as tagger_mod
        result = tagger_mod.tag_image(_png(), "wd-convnext-v3")
        assert result["model"] == "wd-convnext-v3"
        assert [t["tag"] for t in result["general"]] == ["tag_g0", "tag_g1"]  # 0.1 < 0.35
        assert [t["tag"] for t in result["character"]] == ["char_c0", "char_c1"]
        assert set(result["rating"]) == {"general", "sensitive", "questionable",
                                         "explicit"}

    def test_thresholds_filter(self, tmp_path, monkeypatch):
        _fake_labels(tmp_path, monkeypatch)
        _install_fake_session(monkeypatch)
        import backend.tagger as tagger_mod
        result = tagger_mod.tag_image(_png(), "wd-convnext-v3",
                                      general_threshold=0.6,
                                      character_threshold=0.7)
        assert [t["tag"] for t in result["general"]] == ["tag_g0"]
        assert [t["tag"] for t in result["character"]] == ["char_c0"]

    def test_unavailable_503(self, tmp_path, monkeypatch):
        _fake_labels(tmp_path, monkeypatch)
        import backend.tagger as tagger_mod
        monkeypatch.setattr(tagger_mod, "available", lambda: False)
        with pytest.raises(tagger_mod.TaggerUnavailable, match="requirements-inference"):
            tagger_mod.tag_image(_png(), "wd-convnext-v3")

    def test_external_dir_readonly_and_matched(self, tmp_path, monkeypatch):
        ext = _fake_labels(tmp_path, monkeypatch)
        import backend.tagger as tagger_mod
        model = tagger_mod.TAGGER_MODELS["wd-convnext-v3"]
        resolved = tagger_mod._external_model_dir("wd-convnext-v3", model)
        assert resolved == ext
        before = {p.name: p.stat().st_mtime for p in ext.iterdir()}
        tagger_mod._model_files("wd-convnext-v3")
        after = {p.name: p.stat().st_mtime for p in ext.iterdir()}
        assert before == after               # zero writes to user files

    def test_list_models_status(self, tmp_path, monkeypatch):
        _fake_labels(tmp_path, monkeypatch)
        _install_fake_session(monkeypatch)
        import backend.tagger as tagger_mod
        out = tagger_mod.list_models()
        assert out["available"] is True
        conv = next(m for m in out["models"] if m["id"] == "wd-convnext-v3")
        assert conv["status"] == "ready" and conv["source"] == "external"
        other = next(m for m in out["models"] if m["id"] == "wd-convnextv2-v2")
        assert other["status"] == "downloadable" and other["source"] == "none"

    def _real_model_ready() -> bool:
        try:
            from backend.tagger import available
            if not available():
                return False
        except Exception:
            return False
        return Path("D:/AI/kohya_ss-26.0.0/kohya_ss-26.0.0/wd14_tagger_model/"
                    "SmilingWolf_wd-convnext-tagger-v3/model.onnx").exists()

    @pytest.mark.skipif(not _real_model_ready(),
                        reason="local kohya WD14 model or onnxruntime not present")
    def test_real_model_smoke(self):
        """真模型冒烟：本地 kohya 文件只读引用，单图 CPU 推理出 tag。"""
        from backend.tagger import tag_image, list_models
        status = list_models()
        conv = next(m for m in status["models"] if m["id"] == "wd-convnext-v3")
        assert conv["status"] == "ready" and conv["source"] == "external"
        import time
        t0 = time.time()
        result = tag_image(_png((120, 90, 200), size=(512, 768)),
                           "wd-convnext-v3")
        elapsed = time.time() - t0
        assert "general" in result and "rating" in result
        assert result["rating"], "rating heads always produce scores"
        assert elapsed < 60   # first load includes session init (395 MB)


class TestExtractAppearance:
    def _mk_char(self, tc):
        r = tc.post("/api/characters/", json=[{
            "id": "char_1", "name": "Xue", "description": "heroine"}])
        assert r.status_code == 200
        return "char_1"

    def test_wd14_draft_confirm_semantics(self, client, tmp_path, monkeypatch):
        tc = client
        cid = self._mk_char(tc)
        _fake_labels(tmp_path, monkeypatch)
        _install_fake_session(monkeypatch)

        # default: draft only — nothing written
        r = tc.post("/api/characters/char_1/extract-appearance", json={
            "image": _png_dataurl(), "provider": "wd14"})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["provider_used"] == "wd14"
        assert body["applied"] is False
        assert "tag_g0" in body["appearance_draft"]
        assert "char_c0" in body["appearance_draft"]
        assert "general" not in body["appearance_draft"]   # rating stripped
        assert body["reference_tags"][:2] == ["tag_g0", "tag_g1"]
        chars = json.loads((tmp_path / "characters.json").read_text("utf-8")) \
            if (tmp_path / "characters.json").exists() else []
        stored = next((c for c in chars if c["id"] == "cid"), None)
        stored = next((c for c in chars if c["id"] == "char_1"), None)
        assert stored is None or not stored.get("appearance")  # NOT saved

        # apply=true writes appearance + reference_tags
        r = tc.post("/api/characters/char_1/extract-appearance", json={
            "image": _png_dataurl(), "provider": "wd14", "apply": True})
        assert r.json()["applied"] is True
        chars = json.loads((tmp_path / "characters.json").read_text("utf-8"))
        stored = next(c for c in chars if c["id"] == "char_1")
        assert "tag_g0" in stored["appearance"]
        assert stored["reference_tags"][:1] == ["tag_g0"]

    def test_wd14_missing_runtime_503(self, client, tmp_path, monkeypatch):
        tc = client
        self._mk_char(tc)
        _fake_labels(tmp_path, monkeypatch)
        import backend.tagger as tagger_mod
        monkeypatch.setattr(tagger_mod, "available", lambda: False)
        r = tc.post("/api/characters/char_1/extract-appearance", json={
            "image": _png_dataurl(), "provider": "wd14"})
        assert r.status_code == 503
        assert "requirements-inference" in r.json()["detail"]

    def test_llm_path_via_mock_vision(self, client, tmp_path, monkeypatch):
        tc = client
        self._mk_char(tc)
        _fake_labels(tmp_path, monkeypatch)

        from backend.core import openai_client as llm_mod
        captured = {}

        async def fake_chat(messages, **kwargs):
            captured["messages"] = messages
            return {"choices": [{"message": {"content": (
                "silver hair in a high ponytail, violet eyes, white kimono "
                "with blue trim, slender build, late teens")}}]}

        monkeypatch.setattr(llm_mod.client, "chat_completion",
                            AsyncMock(side_effect=fake_chat))
        _set_stored_api_key(monkeypatch, "sk-test")

        r = tc.post("/api/characters/char_1/extract-appearance", json={
            "image": _png_dataurl(), "provider": "llm", "apply": True})
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["provider_used"] == "llm"
        assert body["applied"] is True
        assert "silver hair" in body["appearance_draft"]
        # image content part actually sent
        content = captured["messages"][0]["content"]
        assert any(p.get("type") == "image_url" for p in content)
        assert body["reference_tags"] is None

    def test_llm_no_key_structured_error(self, client, tmp_path, monkeypatch):
        tc = client
        self._mk_char(tc)
        _fake_labels(tmp_path, monkeypatch)
        from backend.core import openai_client as llm_mod
        _set_stored_api_key(monkeypatch, "")
        r = tc.post("/api/characters/char_1/extract-appearance", json={
            "image": _png_dataurl(), "provider": "llm"})
        assert r.status_code == 400
        assert "wd14" in r.json()["detail"]   # points at the fallback path

    def test_llm_text_only_endpoint_structured_502(self, client, tmp_path,
                                                   monkeypatch):
        tc = client
        self._mk_char(tc)
        _fake_labels(tmp_path, monkeypatch)
        from backend.core import openai_client as llm_mod

        async def reject_images(messages, **kwargs):
            raise RuntimeError("API Error 400: image content not supported")

        monkeypatch.setattr(llm_mod.client, "chat_completion",
                            AsyncMock(side_effect=reject_images))
        _set_stored_api_key(monkeypatch, "sk-test")
        r = tc.post("/api/characters/char_1/extract-appearance", json={
            "image": _png_dataurl(), "provider": "llm"})
        assert r.status_code == 502
        assert "wd14" in r.json()["detail"]

    def test_unknown_provider_400(self, client, tmp_path, monkeypatch):
        tc = client
        self._mk_char(tc)
        r = tc.post("/api/characters/char_1/extract-appearance", json={
            "image": _png_dataurl(), "provider": "wat"})
        assert r.status_code == 400

    def test_unknown_character_404(self, client, tmp_path, monkeypatch):
        r = client.post("/api/characters/nope/extract-appearance", json={
            "image": _png_dataurl(), "provider": "wd14"})
        assert r.status_code == 404


class TestVisionProbe:
    def test_vision_probe_sends_image_part(self, client, monkeypatch):
        from backend.core import openai_client as llm_mod
        captured = {}

        async def fake_chat(messages, **kwargs):
            captured["messages"] = messages
            return {"choices": [{"message": {"content": "pong"}}]}

        monkeypatch.setattr(llm_mod.client, "chat_completion",
                            AsyncMock(side_effect=fake_chat))

        r = client.post("/api/settings/test-llm",
                        json={"mode": "vision", "api_key": "sk-test"})
        assert r.status_code == 200
        body = r.json()
        assert body["connected"] is True
        assert body["vision_available"] is True
        content = captured["messages"][0]["content"]
        assert any(p.get("type") == "image_url" for p in content)

    def test_vision_probe_text_only_endpoint(self, client, monkeypatch):
        from backend.core import openai_client as llm_mod

        async def reject(messages, **kwargs):
            raise RuntimeError("API Error 400: image content is not supported "
                               "by this model")
        monkeypatch.setattr(llm_mod.client, "chat_completion",
                            AsyncMock(side_effect=reject))

        r = client.post("/api/settings/test-llm",
                        json={"mode": "vision", "api_key": "sk-test"})
        assert r.status_code == 200          # failed probe is a normal result
        body = r.json()
        assert body["vision_available"] is False

    def test_vision_probe_no_key(self, client, monkeypatch):
        _set_stored_api_key(monkeypatch, "")
        r = client.post("/api/settings/test-llm", json={"mode": "vision"})
        assert r.status_code == 200
        assert "api_key" in r.json()["error"]

    def test_text_mode_backward_compatible(self, client, monkeypatch):
        from backend.core import openai_client as llm_mod

        async def ok(messages, **kwargs):
            assert isinstance(messages[0]["content"], str)   # plain text
            return {"choices": [{"message": {"content": "pong"}}]}

        monkeypatch.setattr(llm_mod.client, "chat_completion",
                            AsyncMock(side_effect=ok))
        r = client.post("/api/settings/test-llm",
                        json={"api_key": "sk-test"})
        assert r.json()["connected"] is True
        assert r.json()["vision_available"] is None


def monkeypatch_wrap():
    return None  # placeholder (unused; kept for minimal diff)


def _register_panel_asset(tc, url_path: str) -> str:
    """QC/注入测试的 panel 图必须是真实 asset（_ref_to_dataurl 只接受
    已注册 asset 或 data URL）。返回 asset URL。"""
    store = __import__("backend.storage.asset_store", fromlist=["x"]).asset_store
    entry = store.save_bytes(_png((120, 90, 200)), ext="png", kind="panel")
    return store.url_for(entry["asset_id"])



class TestConsistencyQC:
    def test_qc_report_scores_and_missing(self, client, tmp_path, monkeypatch):
        """panel 图 tags 与 reference_tags 的 Jaccard + 缺失列表（发色/瞳色优先）。"""
        tc = client
        _fake_labels(tmp_path, monkeypatch)
        _install_fake_session(monkeypatch)
        # override probs: make the panel tags a DIFFERENT set than reference
        # (session returns fixed probs → tags g0,g1 + c0,c1)
        import backend.api.characters as chars_mod
        chars = chars_mod._load_characters()
        chars.append({"id": "char_xue", "name": "Xue", "description": "",
                      "reference_tags": ["white_hair", "blue_eyes"]})
        chars_mod._save_characters(chars)

        img = _register_panel_asset(tc, "p1")
        chars_now = __import__("backend.api.characters", fromlist=["x"])._load_characters()
        assert any(c.get("name") == "Xue" and c.get("reference_tags")
                   for c in chars_now), f"ref char missing: {chars_now}"
        pid_r = tc.post("/api/agent/projects", json={
            "name": "qc", "panels": [
                {"scene": "s", "characters": ["Xue"], "image": img},
                {"scene": "s2", "characters": ["无名"], "image": img},
                {"scene": "s3", "characters": [], "image": img}]})
        pid = pid_r.json()["project"]["id"]

        r = tc.post(f"/api/agent/projects/{pid}/qc/consistency")
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["panels_checked"] == 1        # only the panel with a ref-holding character
        reports = body["reports"]
        assert len(reports) == 1
        rep = reports[0]
        assert rep["panel_id"] == "panel_1"
        assert rep["character"] == "Xue"
        assert 0.0 <= rep["score"] <= 1.0
        # reference tags absent from panel tags → missing; hair/eye first
        assert "white_hair" in rep["missing"] and "blue_eyes" in rep["missing"]
        assert rep["missing"][0] in ("white_hair", "blue_eyes")

    def test_qc_pure_read(self, client, tmp_path, monkeypatch):
        """红线 5：QC 绝不改 project JSON 与资产。"""
        tc = client
        _fake_labels(tmp_path, monkeypatch)
        _install_fake_session(monkeypatch)
        img = _register_panel_asset(tc, "p1")
        pid_r = tc.post("/api/agent/projects", json={
            "name": "qc2", "panels": [{"scene": "s", "characters": ["Xue"],
                                       "image": img}]})
        pid = pid_r.json()["project"]["id"]
        before = tc.get(f"/api/agent/projects/{pid}").json()
        tc.post(f"/api/agent/projects/{pid}/qc/consistency")
        after = tc.get(f"/api/agent/projects/{pid}").json()
        assert before == after

    def test_qc_unavailable_503(self, client, tmp_path, monkeypatch):
        tc = client
        _fake_labels(tmp_path, monkeypatch)
        import backend.tagger as tagger_mod
        monkeypatch.setattr(tagger_mod, "available", lambda: False)
        pid_r = tc.post("/api/agent/projects", json={"name": "qc3"})
        r = tc.post(f"/api/agent/projects/{pid_r.json()['project']['id']}/qc/consistency")
        assert r.status_code == 503


class TestCharacterTabQCFlow:
    """M1-T4 后端半：appearance 保存后立即在注入链生效。"""

    def test_extracted_appearance_injects_immediately(self, client, tmp_path,
                                                      monkeypatch):
        tc = client
        _fake_labels(tmp_path, monkeypatch)
        _install_fake_session(monkeypatch)
        # prompting's global-library path is bound at import time to the real
        # data/ dir — repoint it at the isolated file or injection reads the
        # user's actual character library (test isolation bug)
        import backend.prompting as prompting_mod
        monkeypatch.setattr(prompting_mod, "_CHARACTERS_FILE",
                            tmp_path / "characters.json")
        # extract + apply (create the character first: 404 otherwise)
        tc.post("/api/characters/", json=[{"id": "char_x", "name": "Xue",
                                           "description": ""}])
        img = _register_panel_asset(tc, "ref")
        r = tc.post("/api/characters/char_x/extract-appearance", json={
            "image": img, "provider": "wd14", "apply": True})
        assert r.status_code == 200, r.text
        # the GLOBAL library's appearance is injected for panels naming the char
        import backend.api.characters as chars_mod
        chars = chars_mod._load_characters()
        chars[0]["name"] = "Xue"
        chars_mod._save_characters(chars)
        pid_r = tc.post("/api/agent/projects", json={
            "name": "inj", "panels": [{"scene": "s", "characters": ["Xue"],
                                       "dialogue": ""}]})
        pid = pid_r.json()["project"]["id"]
        r = tc.post("/api/agent/generate", json={
            "project_id": pid, "panel_id": "panel_1",
            "prompt": "street", "dry_run": True})
        plan = r.json()
        assert any("tag_g0" in i["text"] for i in plan["injected"]
                   if i["kind"] == "character")
