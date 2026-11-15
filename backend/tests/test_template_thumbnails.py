# -*- coding: utf-8 -*-
"""C-1 模板缩略图端点：27 builtin + user + rows 示例全部出图；
dyn-* 斜切形状可辨；纯几何（无 SwarmUI）；按内容 hash 缓存。"""
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT.parent) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT.parent))

from PIL import Image  # noqa: E402


@pytest.fixture
def client(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from backend.storage import asset_store as astore_mod
    from backend.storage import manager as mgr

    (tmp_path / "projects").mkdir()
    monkeypatch.setattr(mgr, "PROJECTS_DIR", tmp_path / "projects")
    store = astore_mod.AssetStore(tmp_path / "assets", tmp_path / "assets" / "index.json")
    monkeypatch.setattr(astore_mod, "asset_store", store)

    # thumbnails cache dir isolated per test
    from backend.core import config as config_mod
    monkeypatch.setattr(config_mod, "DATA_DIR", tmp_path)

    import backend.api.agent as agent_mod
    monkeypatch.setattr(agent_mod, "asset_store", store)

    # one saved user template
    r_user = {"id": "my-tpl", "name": "My layout", "width": 600,
              "height": 900, "elements": [
                  {"id": "s1", "type": "image-slot", "x": 2, "y": 2,
                   "width": 96, "height": 96}]}
    monkeypatch.setattr(
        "backend.api.composer_templates.TEMPLATES_FILE",
        tmp_path / "composer_templates.json")
    from backend.api import composer_templates as ct_mod
    ct_mod._save([r_user])

    from backend.main import app
    return TestClient(app)


class TestThumbnails:
    def test_catalog_covers_all_kinds(self, client):
        r = client.get("/api/agent/templates/thumbnails?scale=0.2")
        assert r.status_code == 200, r.text
        entries = r.json()["thumbnails"]
        ids = {e["template_id"] for e in entries}
        # 27 builtins (20 regular + 3 webtoon + 4 dynamic) + rows + user
        from backend.composer_builtins import TEMPLATES, DYNAMIC_TEMPLATES, WEBTOON_TEMPLATES
        assert {t["id"] for t in TEMPLATES} <= ids
        assert {t["id"] for t in WEBTOON_TEMPLATES} <= ids
        assert {t["id"] for t in DYNAMIC_TEMPLATES} <= ids
        assert "rows-example" in ids and "my-tpl" in ids
        kinds = {e["kind"] for e in entries}
        assert {"builtin", "webtoon", "dynamic", "user", "rows"} <= kinds
        # every entry carries the audit-required labels + a working url
        for e in entries:
            assert {"template_id", "thumbnail_url", "slots", "kind"} <= set(e)
        # slots counts sane
        manga4 = next(e for e in entries if e["template_id"] == "manga-4")
        assert manga4["slots"] == 4

    def test_png_renders_for_every_template(self, client):
        entries = client.get("/api/agent/templates/thumbnails").json()["thumbnails"]
        assert len(entries) >= 29
        for e in entries:
            r = client.get(e["thumbnail_url"])
            assert r.status_code == 200, (e["template_id"], r.text)
            assert r.headers["content-type"] == "image/png"
            img = Image.open(__import__("io").BytesIO(r.content))
            assert img.size[0] >= 8 and img.size[1] >= 8

    def test_dynamic_slant_is_visible(self, client):
        """dyn-* 的斜切 slots 在像素上与直角矩形不同（corners 连线可辨）。"""
        def _bg_signature(tid):
            r = client.get(f"/api/agent/templates/thumbnails/{tid}?scale=0.2")
            img = Image.open(__import__("io").BytesIO(r.content)).convert("L")
            w, h = img.size
            # sample a horizontal scanline through the first row: a slanted
            # edge produces background pixels adjacent to slot pixels in a
            # pattern that differs from a straight vertical edge
            import io
            row = [img.getpixel((x, int(h * 0.12))) for x in range(w)]
            return row
        straight = _bg_signature("manga-2h")
        slanted = _bg_signature("dyn-2-slant")
        assert straight != slanted

    def test_cache_hit_same_key(self, client):
        """同一模板+scale 二次请求命中磁盘缓存（mtime 不变）。"""
        import time as _t
        url = "/api/agent/templates/thumbnails/manga-4?scale=0.2"
        r1 = client.get(url)
        from backend.core.config import DATA_DIR
        first = sorted(p.stat().st_mtime for p in (DATA_DIR / "cache" / "thumbnails").glob("*.png"))
        _t.sleep(0.02)
        r2 = client.get(url)
        second = sorted(p.stat().st_mtime for p in (DATA_DIR / "cache" / "thumbnails").glob("*.png"))
        assert r1.content == r2.content
        assert first == second

    def test_unknown_template_404(self, client):
        r = client.get("/api/agent/templates/thumbnails/no-such-tpl")
        assert r.status_code == 404

    def test_scale_clamped(self, client):
        r = client.get("/api/agent/templates/thumbnails/manga-4?scale=99")
        assert r.status_code == 200
        img = Image.open(__import__("io").BytesIO(r.content))
        assert img.size[0] <= 620   # clamped to <=1.0 scale
