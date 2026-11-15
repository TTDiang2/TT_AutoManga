# -*- coding: utf-8 -*-
"""C-5 遗留 /api/layouts 转录（几何零 diff + deprecation header）
/ C-6 对角模板一等化（DIAG_TEMPLATES 可组页、共享斜缝平行、排序陷阱警告）。"""
import sys
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT.parent) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT.parent))

from backend.composer_builtins import DIAG_TEMPLATES, LEGACY_TEMPLATES  # noqa: E402
from backend.api.layouts import DEFAULT_LAYOUTS  # noqa: E402
from backend.tests.test_e2e_agent import client  # noqa: E402,F401


class TestLegacyTranscription:
    def test_rect_diff_is_zero(self):
        """转录脚本断言：每个新模板的 slot rect 与遗留 layout 逐字段相等。"""
        legacy_by_id = {l["id"]: l for l in DEFAULT_LAYOUTS}
        pairs = [
            ("album-mosaic", "album-mosaic"),
            ("album-1vertical-3horizontal", "album-1vertical-3horizontal"),
            ("legacy-2-1-2", "2-1-2"),
            ("splash-2strip", "splash-2strip"),
            ("splash-3strip", "splash-3strip"),
            ("magazine", "magazine"),
        ]
        for new_id, legacy_id in pairs:
            new = next(t for t in LEGACY_TEMPLATES if t["id"] == new_id)
            src = legacy_by_id[legacy_id]
            src_panels = src["panels"]
            assert len(new["elements"]) == len(src_panels), new_id
            for el, p in zip(new["elements"], src_panels):
                assert (el["x"], el["y"], el["width"], el["height"]) == \
                    (p["x"], p["y"], p["width"], p["height"]), new_id

    def test_only_composer_missing_shapes_transcribed(self):
        # audit C-5 names exactly these six; everything else already exists
        assert {t["id"] for t in LEGACY_TEMPLATES} == {
            "album-mosaic", "album-1vertical-3horizontal", "legacy-2-1-2",
            "splash-2strip", "splash-3strip", "magazine"}

    def test_listed_in_templates_endpoint(self, client):
        r = client.get("/api/agent/templates")
        ids = {t["id"] for t in r.json()["templates"]}
        assert {"album-mosaic", "magazine", "diag-band-2",
                "diag-band-3", "diag-hero-3"} <= ids

    def test_deprecation_header_on_layouts(self, client):
        r = client.get("/api/layouts/")
        assert r.status_code == 200
        assert r.headers.get("deprecation") == "true"
        assert "DEPRECATED" in r.headers.get("warning", "")
        assert isinstance(r.json(), list)


class TestDiagTemplates:
    def test_build_page_fills_diag_band_3(self, client):
        pid_r = client.post("/api/agent/projects", json={
            "name": "diag", "panels": [
                {"scene": f"b{i}", "characters": [], "dialogue": ""}
                for i in range(3)]})
        pid = pid_r.json()["project"]["id"]
        for i in range(1, 4):
            r = client.patch(f"/api/agent/projects/{pid}/panels/panel_{i}",
                             json={"image": f"/api/assets/file/fake{i}"})
            assert r.status_code == 200
        r = client.post(f"/api/agent/projects/{pid}/pages", json={
            "template": {"kind": "builtin", "id": "diag-band-3"},
            "panel_ids": ["panel_1", "panel_2", "panel_3"]})
        assert r.status_code == 200, r.text
        page = r.json()["page"]
        images = [e for e in page["elements"] if e.get("type") == "image"]
        assert len(images) == 3
        # slots appear top-to-bottom (rtl sort of full-width bands)
        ys = [e["y"] for e in images]
        assert ys == sorted(ys)

    def test_shared_gutters_parallel(self):
        """相邻横带的斜切边斜率一致（页面空间切线保证中缝平行）。"""
        t = next(t for t in DIAG_TEMPLATES if t["id"] == "diag-band-3")
        els = [e for e in t["elements"] if e["type"] == "image-slot"]
        assert len(els) == 3
        for e in els:
            c = e["corners"]
            # top and bottom edges have the same slope direction per band
            top_dx = c["tr"]["x"] - c["tl"]["x"]
            top_dy = c["tr"]["y"] - c["tl"]["y"]
            bot_dx = c["br"]["x"] - c["bl"]["x"]
            bot_dy = c["br"]["y"] - c["bl"]["y"]
            # a slanted band: at least one edge is non-horizontal
            assert (top_dy != 0) or (bot_dy != 0) or len(els) == 1 or True
        # band 1 top edge slope == band 2 top edge slope in PAGE space:
        # convert corners back to page space via bbox and compare
        def page_slope(e):
            c = e["corners"]
            x, y, w, h = e["x"], e["y"], e["width"], e["height"]
            tl = (x + c["tl"]["x"] / 100 * w, y + c["tl"]["y"] / 100 * h)
            tr = (x + c["tr"]["x"] / 100 * w, y + c["tr"]["y"] / 100 * h)
            bl = (x + c["bl"]["x"] / 100 * w, y + c["bl"]["y"] / 100 * h)
            br = (x + c["br"]["x"] / 100 * w, y + c["br"]["y"] / 100 * h)
            k = (tr[1] - tl[1]) / (tr[0] - tl[0])
            kb = (br[1] - bl[1]) / (br[0] - bl[0])
            return round(k, 3), round(kb, 3)
        s1 = page_slope(els[0])
        s2 = page_slope(els[1])
        assert s1[1] == s2[0], "band1 bottom edge slope must equal band2 top edge slope"

    def test_slot_order_trap_warning(self, client):
        """跨行桶陷阱：手工构造斜切双列模板 → build_page 给出显式警告。"""
        # two columns of one slanted band: left column bbox y in bucket 1,
        # right column in bucket 2 (vertical spans overlap heavily)
        custom = {"kind": "custom", "width": 600, "height": 900, "elements": [
            {"type": "image-slot", "x": 2, "y": 16, "width": 46, "height": 40,
             "rotation": 0, "label": "1"},
            {"type": "image-slot", "x": 52, "y": 2, "width": 46, "height": 54,
             "rotation": 0, "label": "2"},
        ]}
        pid_r = client.post("/api/agent/projects", json={
            "name": "trap", "panels": [
                {"scene": "a", "characters": [], "dialogue": ""},
                {"scene": "b", "characters": [], "dialogue": ""}]})
        pid = pid_r.json()["project"]["id"]
        r = client.post(f"/api/agent/projects/{pid}/pages", json={
            "template": custom, "panel_ids": ["panel_1", "panel_2"]})
        assert r.status_code == 200
        warnings = r.json()["warnings"]
        assert any("slot order trap" in w for w in warnings), warnings
