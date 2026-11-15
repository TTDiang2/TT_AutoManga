# -*- coding: utf-8 -*-
"""P1-8 导出流式化：单遍管线产物与逐页渲染逐像素等价。

验收：产物与流式前视觉等价（3 页像素抽查）；PNG 目录/PDF/ZIP 全部产出；
页码语义不变（首页不编号）。
"""
import io
import sys
import zipfile
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT.parent) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT.parent))

from PIL import Image  # noqa: E402


def _page(w=300, h=200, color=(200, 60, 60)):
    return {"width": w, "height": h, "elements": [
        {"id": "e1", "type": "image-slot", "x": 5, "y": 5, "width": 90,
         "height": 90, "rotation": 0, "zIndex": 0, "locked": False,
         "visible": True},
        {"id": "e2", "type": "text", "x": 10, "y": 10, "width": 40,
         "height": 8, "rotation": 0, "zIndex": 1, "locked": False,
         "visible": True, "content": "流式导出", "fontSize": 14,
         "direction": "horizontal"},
    ]}


def _mock_resolve(store):
    from backend.render.resolve import make_resolver
    return make_resolver(store)


@pytest.fixture
def pages(tmp_path, monkeypatch):
    """3 pages with one image asset each (same asset reused)."""
    from backend.storage import asset_store as astore_mod

    store = astore_mod.AssetStore(tmp_path / "assets", tmp_path / "assets" / "index.json")
    monkeypatch.setattr(astore_mod, "asset_store", store)
    import base64
    img = Image.new("RGB", (120, 160), (60, 90, 200))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    entry = store.save_bytes(buf.getvalue(), ext="png", kind="panel")
    url = store.url_for(entry["asset_id"])

    out = []
    for i in range(3):
        p = _page()
        p["elements"][0]["src"] = url
        p["elements"][0]["type"] = "image"
        out.append(p)
    return out, store


class TestStreamingExport:
    def test_zip_pages_pixel_identical_to_direct_render(self, pages, tmp_path):
        """ZIP 里的每页 PNG 与独立 render_page 的结果逐字节一致。"""
        from backend.render.export_service import export_pages_to_bytes
        from backend.render import render_page
        pgs, store = pages
        resolve = _mock_resolve(store)

        out = export_pages_to_bytes(pgs, "zip", scale=1.0, resolve=resolve)
        zf = zipfile.ZipFile(io.BytesIO(out["zip"]))
        names = zf.namelist()
        assert names == ["page_001.png", "page_002.png", "page_003.png"]
        for i, name in enumerate(names):
            direct = render_page(pgs[i], 1.0, resolve)
            from_zip = Image.open(io.BytesIO(zf.read(name)))
            assert list(direct.getdata()) == list(from_zip.convert(direct.mode).getdata())

    def test_pdf_and_zip_both_written_single_pass(self, pages, tmp_path):
        from backend.render.export_service import export_pages_to_bytes
        pgs, store = pages
        out = export_pages_to_bytes(pgs, "both", scale=1.0,
                                    resolve=_mock_resolve(store))
        assert out["pdf"][:4] == b"%PDF"
        zf = zipfile.ZipFile(io.BytesIO(out["zip"]))
        assert len(zf.namelist()) == 3

    def test_export_pages_writes_all_artifacts(self, pages, tmp_path):
        from backend.render.export_service import export_pages
        pgs, store = pages
        result = export_pages(pgs, "both", scale=1.0, resolve=_mock_resolve(store),
                              out_dir=tmp_path / "exports",
                              base_name="book", page_numbers=True)
        pngs = sorted((tmp_path / "exports" / "book_pages").glob("page_*.png"))
        assert len(pngs) == 3
        assert Path(result["pdf"]["path"]).read_bytes()[:4] == b"%PDF"
        assert Path(result["zip"]["path"]).is_file()

    def test_page_numbers_match_legacy_semantics(self, pages, tmp_path):
        """流式管线页码语义：首页（封面）逐像素不变，第 2 页有号码。"""
        from backend.render.export_service import export_pages_to_bytes
        pgs, store = pages
        resolve = _mock_resolve(store)
        with_nums = export_pages_to_bytes(pgs, "zip", scale=1.0,
                                          resolve=resolve, page_numbers=True)
        without = export_pages_to_bytes(pgs, "zip", scale=1.0,
                                        resolve=resolve, page_numbers=False)
        z1 = zipfile.ZipFile(io.BytesIO(with_nums["zip"]))
        z2 = zipfile.ZipFile(io.BytesIO(without["zip"]))
        cover1 = Image.open(io.BytesIO(z1.read("page_001.png")))
        cover2 = Image.open(io.BytesIO(z2.read("page_001.png")))
        assert list(cover1.getdata()) == list(cover2.getdata())
        p2a = Image.open(io.BytesIO(z1.read("page_002.png")))
        p2b = Image.open(io.BytesIO(z2.read("page_002.png")))
        assert list(p2a.getdata()) != list(p2b.getdata())
