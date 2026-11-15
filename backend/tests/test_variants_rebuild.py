# -*- coding: utf-8 -*-
"""E-4 variant 管理 / E-7 单页原位重建。

验收：
- 4 variants 后列表返回 4 条；meta 含 panel_id；换绑后 panel.image 生效；
- 重建后 page id 不变、手工加的 page-image/SFX 元素存活、旧 bubbles 清除重建。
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


def _project_with_images(tc, n=4):
    r = tc.post("/api/agent/projects", json={
        "name": "vr", "panels": [
            {"scene": f"s{i}", "characters": ["小雪"],
             "dialogue": f"小雪：台词{i}"} for i in range(n)]})
    assert r.status_code == 200, r.text
    pid = r.json()["project"]["id"]
    r = tc.post("/api/agent/generate-batch", json={
        "project_id": pid, "concurrency": 2,
        "jobs": [{"panel_id": f"panel_{i}", "prompt": f"art {i}"}
                 for i in range(1, n + 1)]})
    assert r.status_code == 202
    job_id = r.json()["job_id"]
    for _ in range(100):
        snap = tc.get(f"/api/agent/jobs/{job_id}").json()
        if snap["status"] == "done":
            break
        import time
        time.sleep(0.05)
    assert all(it["status"] == "done" for it in snap["items"]), snap
    return pid


class TestVariants:
    def test_four_variants_listed_with_panel_id_meta(self, env):
        tc = env
        pid = _project_with_images(tc, 4)
        r = tc.post("/api/agent/generate", json={
            "project_id": pid, "panel_id": "panel_1",
            "prompt": "1girl", "variants": 4, "seed": 100})
        assert r.status_code == 200, r.text
        asset_ids = [a["asset_id"] for a in r.json()["assets"]]

        # meta records the owning panel (E-4a)
        meta = tc.get(f"/api/agent/assets/{asset_ids[0]}").json()["asset"]
        assert meta["panel_id"] == "panel_1"

        # listing returns every historical generation for the panel:
        # 1 from the setup batch + 4 from the variants call
        r = tc.get(f"/api/agent/projects/{pid}/panels/panel_1/variants")
        assert r.status_code == 200, r.text
        variants = r.json()["variants"]
        assert len(variants) == 5
        assert set(asset_ids) <= {v["asset_id"] for v in variants}
        seeds = [v["seed"] for v in variants if v["asset_id"] in set(asset_ids)]
        assert len(seeds) == 4
        assert all(s is not None for s in seeds)
        assert len(set(seeds)) == 4   # distinct seeds per variant
        # (the setup batch generation ran seedless → its seed is None; fine)

    def test_rebind_via_patch(self, env):
        tc = env
        pid = _project_with_images(tc, 1)
        r = tc.post("/api/agent/generate", json={
            "project_id": pid, "panel_id": "panel_1",
            "prompt": "1girl", "variants": 2})
        variants = r.json()["assets"]
        other = variants[1]["url"]
        r = tc.patch(f"/api/agent/projects/{pid}/panels/panel_1",
                     json={"image": other})
        assert r.status_code == 200
        proj = tc.get(f"/api/agent/projects/{pid}").json()["project"]
        assert proj["panels"][0]["image"] == other

    def test_variants_unknown_panel_404(self, env):
        pid = _project_with_images(env, 1)
        r = env.get(f"/api/agent/projects/{pid}/panels/panel_9/variants")
        assert r.status_code == 404


class TestRebuildPage:
    def _page_with_hand_elements(self, tc, pid):
        r = tc.post(f"/api/agent/projects/{pid}/pages", json={
            "template": {"kind": "builtin", "id": "manga-2h"},
            "panel_ids": ["panel_1", "panel_2"], "name": "ch1-p1"})
        assert r.status_code == 200, r.text
        page = r.json()["page"]
        old_bubble_ids = {e["id"] for e in page["elements"]
                          if e.get("type") == "bubble"}
        # hand-added overlay + SFX text
        r = tc.post(f"/api/agent/projects/{pid}/pages/{page['id']}/elements",
                    json={"type": "page-image", "src": "/api/assets/file/x",
                          "x": 30, "y": 10, "width": 40, "height": 30})
        assert r.status_code == 200, r.text
        overlay_id = r.json()["element"]["id"]
        r = tc.post(f"/api/agent/projects/{pid}/pages/{page['id']}/elements",
                    json={"type": "text", "content": "ドンッ", "x": 60, "y": 70,
                          "width": 20, "height": 10, "fontSize": 28,
                          "strokeWidth": 3, "rotation": -8})
        assert r.status_code == 200, r.text
        sfx_id = r.json()["element"]["id"]
        return page, old_bubble_ids, overlay_id, sfx_id

    def test_rebuild_keeps_id_and_overlays(self, env):
        tc = env
        pid = _project_with_images(tc, 4)
        page, old_bubbles, overlay_id, sfx_id = self._page_with_hand_elements(tc, pid)

        r = tc.post(f"/api/agent/projects/{pid}/pages/{page['id']}/rebuild",
                    json={"template": {"kind": "builtin", "id": "manga-4"},
                          "panel_ids": ["panel_1", "panel_2", "panel_3",
                                        "panel_4"]})
        assert r.status_code == 200, r.text
        body = r.json()
        new_page = body["page"]
        # page id + order unchanged
        assert new_page["id"] == page["id"]
        assert new_page["order"] == page["order"]
        assert body["preserved"] == 2

        types = [e.get("type") for e in new_page["elements"]]
        # 4 slots filled from the new template
        assert types.count("image") == 4
        # hand-added overlays survived with the same ids
        kept_ids = {e["id"] for e in new_page["elements"]}
        assert overlay_id in kept_ids and sfx_id in kept_ids
        overlay = next(e for e in new_page["elements"] if e["id"] == overlay_id)
        assert overlay["type"] == "page-image"
        # overlays layered above template output
        assert overlay["zIndex"] >= 4
        # old bubbles cleared; new bubbles regenerated (4 panels have dialogue)
        new_bubbles = [e for e in new_page["elements"] if e.get("type") == "bubble"]
        assert not (old_bubbles & {e["id"] for e in new_bubbles})
        assert len(new_bubbles) >= 1
        # persisted
        proj = tc.get(f"/api/agent/projects/{pid}").json()["project"]
        saved = next(p for p in proj["composerPages"] if p["id"] == page["id"])
        assert len(saved["elements"]) == len(new_page["elements"])

    def test_rebuild_locked_element_survives(self, env):
        tc = env
        pid = _project_with_images(tc, 2)
        r = tc.post(f"/api/agent/projects/{pid}/pages", json={
            "template": {"kind": "builtin", "id": "manga-2h"},
            "panel_ids": ["panel_1", "panel_2"]})
        page = r.json()["page"]
        r = tc.post(f"/api/agent/projects/{pid}/pages/{page['id']}/elements",
                    json={"type": "image", "src": "/api/assets/file/y",
                          "x": 5, "y": 5, "width": 10, "height": 10,
                          "locked": True})
        locked_id = r.json()["element"]["id"]

        r = tc.post(f"/api/agent/projects/{pid}/pages/{page['id']}/rebuild",
                    json={"template": {"kind": "builtin", "id": "manga-2v"},
                          "panel_ids": ["panel_1", "panel_2"]})
        new_page = r.json()["page"]
        assert r.json()["preserved"] == 1
        assert locked_id in {e["id"] for e in new_page["elements"]}

    def test_rebuild_bad_template_400_page_untouched(self, env):
        tc = env
        pid = _project_with_images(tc, 1)
        r = tc.post(f"/api/agent/projects/{pid}/pages", json={
            "template": {"kind": "builtin", "id": "manga-2h"},
            "panel_ids": ["panel_1"]})
        page = r.json()["page"]
        before = tc.get(f"/api/agent/projects/{pid}/pages/{page['id']}").json()

        r = tc.post(f"/api/agent/projects/{pid}/pages/{page['id']}/rebuild",
                    json={"template": {"kind": "builtin", "id": "no-such-tpl"}})
        assert r.status_code == 400
        after = tc.get(f"/api/agent/projects/{pid}/pages/{page['id']}").json()
        assert after == before

    def test_rebuild_unknown_page_404(self, env):
        pid = _project_with_images(env, 1)
        r = env.post(f"/api/agent/projects/{pid}/pages/nope/rebuild",
                     json={"template": {"kind": "builtin", "id": "manga-2h"}})
        assert r.status_code == 404
