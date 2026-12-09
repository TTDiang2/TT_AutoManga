import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from pathlib import Path
import uvicorn
import json

from .api import storyboard, prompt, assets, project, export, settings, layouts, archive, character_templates, characters, composer_templates, render, agent
from .core.config import BASE_DIR, PROJECTS_DIR, ASSETS_DIR
from .examples import seed_examples

logger = logging.getLogger(__name__)


def _cleanup_orphan_assets() -> None:
    """Remove asset files not referenced by any project (asset index aware).

    Safety rule: if any project.json fails to parse, abort the whole cleanup —
    deleting "orphans" we can't prove orphaned would destroy that project's
    assets.
    """
    if not ASSETS_DIR.exists():
        return

    referenced: set[str] = set()        # asset ids referenced via /api/assets/file/
    referenced_paths: set[str] = set()  # legacy absolute file paths

    for proj_dir in PROJECTS_DIR.iterdir():
        if not proj_dir.is_dir():
            continue
        meta_file = proj_dir / "project.json"
        if not meta_file.exists():
            # could be a save interrupted between mkdir and the first write —
            # its assets are unprovable orphans, so keep everything
            logger.warning(
                "orphan cleanup aborted: %s has no project.json; keeping all "
                "assets", proj_dir)
            return
        try:
            with open(meta_file, "r", encoding="utf-8") as f:
                proj = json.load(f)
        except Exception as e:
            logger.warning(
                "orphan cleanup aborted: %s is unreadable (%s); keeping all "
                "assets so the project can be repaired", meta_file, e)
            return
        try:
            for panel in proj.get("panels", []):
                img = panel.get("image")
                if img and not img.startswith("data:"):
                    if img.startswith("/api/assets/file/"):
                        referenced.add(img.rsplit("/", 1)[-1])
                    elif not img.startswith("/api/") and Path(img).exists():
                        referenced_paths.add(str(Path(img).resolve()))
            for page in proj.get("composerPages", []):
                for el in page.get("elements", []):
                    for key in ("src", "originalSrc"):
                        v = el.get(key)
                        if not v or v.startswith("data:"):
                            continue
                        if v.startswith("/api/assets/file/"):
                            referenced.add(v.rsplit("/", 1)[-1])
                        elif not v.startswith("/api/") and Path(v).exists():
                            referenced_paths.add(str(Path(v).resolve()))
        except Exception as e:
            logger.warning(
                "orphan cleanup aborted: %s has unexpected content (%s); "
                "keeping all assets", meta_file, e)
            return

    from .storage.asset_store import asset_store
    project_ids = {d.name for d in PROJECTS_DIR.iterdir() if d.is_dir()}
    removed = 0
    for asset_id in list(asset_store.ids()):
        if asset_id in referenced:
            continue
        entry = asset_store.get(asset_id) or {}
        # Reachable without being bound to a panel: an unapplied variant
        # (the variants API lists them), art generated for a project that
        # still exists, or an asset deliberately registered as reusable.
        # Only leftovers of deleted projects are true orphans.
        if entry.get("panel_id") or entry.get("kind") == "upload" \
                or entry.get("project_id") in project_ids:
            continue
        # 清理失败（文件被占用、回收站不可用等）不应该阻断服务启动，
        # 否则一张删不掉的孤儿图就能让整个后端起不来。
        try:
            if asset_store.remove(asset_id):
                removed += 1
        except Exception as e:
            logger.warning("[Cleanup] skip %s: %s", asset_id, e)

    # Legacy per-project dirs (pre-refactor uploads): same rule as before.
    for item in ASSETS_DIR.iterdir():
        if not item.is_dir():
            continue
        for pf in item.rglob("*"):
            if pf.is_file() and str(pf.resolve()) not in referenced_paths \
                    and pf.name != "index.json":
                try:
                    pf.unlink()
                    removed += 1
                except Exception as e:
                    logger.warning("[Cleanup] skip %s: %s", pf, e)

    if removed > 0:
        logger.info("[Cleanup] Removed %d orphan asset file(s)", removed)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Disk-touching maintenance runs at server startup, not at import time,
    # so importing the app (tests, CLI helpers) never deletes files.
    _cleanup_orphan_assets()
    seed_examples()
    yield


app = FastAPI(title="AutoManga API", version="1.0.0", lifespan=lifespan)

# No CORS middleware: the backend serves the UI itself (same origin) and the
# vite dev server proxies /api. Anything else — including a malicious page in
# the user's browser — gets no cross-origin access to the API.

app.include_router(storyboard.router)
app.include_router(prompt.router)
app.include_router(assets.router)
app.include_router(project.router)
app.include_router(export.router)
app.include_router(settings.router)
app.include_router(layouts.router)
app.include_router(archive.router)
app.include_router(character_templates.router)
app.include_router(characters.router)
app.include_router(composer_templates.router)
app.include_router(render.router)
app.include_router(agent.router)


@app.get("/api/health")
async def health_check():
    return {"status": "ok"}


frontend_dir = BASE_DIR / "frontend" / "dist"
frontend_root = frontend_dir.resolve()  # containment anchor for the catch-all


if frontend_dir.exists():
    app.mount("/assets", StaticFiles(directory=str(frontend_dir / "assets")), name="assets")


@app.get("/")
async def serve_frontend():
    if frontend_dir.exists():
        return FileResponse(str(frontend_dir / "index.html"))
    return {"error": "Frontend not found"}


@app.get("/{path:path}")
async def serve_frontend_paths(path: str):
    if frontend_dir.exists():
        # path may contain ../ or URL-encoded %2e%2e segments; serve only
        # files that resolve inside frontend/dist.
        file_path = (frontend_dir / path).resolve()
        if file_path.is_relative_to(frontend_root) \
                and file_path.exists() and file_path.is_file():
            return FileResponse(str(file_path))
        return FileResponse(str(frontend_dir / "index.html"))
    return {"error": "Frontend not found"}


if __name__ == "__main__":
    import os
    import sys
    import logging
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 5180
    # Loopback by default; a container has to bind 0.0.0.0 to be reachable.
    host = os.environ.get("AUTOMANGA_HOST", "127.0.0.1")

    # Enable our app loggers. Uvicorn's default log_config disables
    # pre-existing loggers (`disable_existing_loggers=True`), which silently
    # silences anything outside uvicorn.* namespaces. Attach an explicit
    # StreamHandler to the root logger and re-enable ours.
    app_handler = logging.StreamHandler()
    app_handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)-7s %(name)s | %(message)s")
    )
    logging.getLogger().addHandler(app_handler)
    logging.getLogger().setLevel(logging.INFO)
    for name in ("backend.api.prompt", "backend.api.storyboard", "backend.api.assets",
                 "backend.api.export", "backend.api.characters", "backend.api.agent",
                 "backend.core.openai_client", "backend.core.swarmui_client"):
        logging.getLogger(name).setLevel(logging.INFO)
        logging.getLogger(name).propagate = True

    uvicorn.run(app, host=host, port=port, log_level="info")
