from fastapi import APIRouter, HTTPException, UploadFile, File, Form
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from typing import Optional, Dict, Any, List
from ..core.swarmui_client import swarm_client
from ..core.config import settings, LoraConfig
from ..storage.manager import storage, InvalidProjectIdError
from ..storage.asset_store import asset_store

router = APIRouter(prefix="/api/assets", tags=["assets"])


class GenerateImageRequest(BaseModel):
    prompt: str
    negative_prompt: str = ""
    seed: Optional[int] = None
    panel_id: str
    project_id: Optional[str] = None
    swarmui_address: Optional[str] = None
    remove_background: bool = False


class SwarmUISettingsRequest(BaseModel):
    model: Optional[str] = None
    preset: Optional[str] = None
    loras: Optional[List[Dict[str, Any]]] = None
    steps: Optional[int] = None
    cfg_scale: Optional[float] = None
    width: Optional[int] = None
    height: Optional[int] = None
    sampler_name: Optional[str] = None


class UploadRequest(BaseModel):
    project_id: str
    panel_id: str


def _save_panel_image(project_id: str, panel_id: str, image_data: str) -> str:
    """Store panel image reference; returns the final ref (asset URL or original)."""
    try:
        project = storage.load_project(project_id)
    except InvalidProjectIdError:
        return image_data
    if not project:
        return image_data
    if image_data.startswith("data:"):
        # Persist embedded payloads as asset files; keep project.json lean.
        entry = asset_store.save_dataurl(
            image_data,
            project_id=project_id or None,
            kind="panel",
        )
        image_data = asset_store.url_for(entry["asset_id"])
    for panel in project.get("panels", []):
        if panel.get("id") == panel_id:
            panel["image"] = image_data
            break
    storage.save_project(project)
    return image_data


@router.get("/file/{asset_id}")
async def get_asset_file(asset_id: str):
    path = asset_store.path_for(asset_id)
    if path is None:
        raise HTTPException(status_code=404, detail="Asset not found")
    suffix = path.suffix.lstrip(".").lower()
    media = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg",
             "webp": "image/webp"}.get(suffix, "application/octet-stream")
    return FileResponse(
        str(path),
        media_type=media,
        headers={"Cache-Control": "public, max-age=31536000, immutable"},
    )


@router.post("/file")
async def register_asset(
    file: UploadFile = File(...),
    kind: str = Form("upload"),
    project_id: Optional[str] = Form(None),
):
    """Register arbitrary image bytes as a reusable asset (e.g. agent-side
    post-processing output) without binding it to a panel."""
    try:
        contents = await file.read()
        ext = (file.content_type or "image/png").split("/")[-1]
        entry = asset_store.save_bytes(contents, ext=ext,
                                       project_id=project_id or None, kind=kind)
        return JSONResponse({
            "success": True,
            "asset_id": entry["asset_id"],
            "url": asset_store.url_for(entry["asset_id"]),
        })
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/upload/{project_id}/{panel_id}")
async def upload_image(project_id: str, panel_id: str, file: UploadFile = File(...)):
    try:
        contents = await file.read()
        ext = (file.content_type or "image/png").split("/")[-1]
        entry = asset_store.save_bytes(contents, ext=ext, project_id=project_id, kind="upload")
        url = asset_store.url_for(entry["asset_id"])
        _save_panel_image(project_id, panel_id, url)
        return JSONResponse({
            "success": True,
            "image": url,
            "asset_id": entry["asset_id"],
        })
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/swarmui/generate")
async def generate_with_swarmui(req: GenerateImageRequest):
    """Legacy UI entry point — now a thin proxy over the agent generation
    pipeline (P0-1 dual-track unification): UI generations go through the
    same style/character/location/shot injection, PNG-recipe embedding and
    asset metadata as agent calls, so both tracks produce comparable assets.

    The response contract is preserved for existing frontend code:
    ``{success, image, asset_id, path}`` on success, ``{success: False,
    error}`` with HTTP 200 on SwarmUI failure (swarm_client returns rather
    than raises; frontends branch on ``data.success``).
    """
    if req.swarmui_address:
        swarm_client.update_address(req.swarmui_address)

    from .agent import _do_generate  # lazy: agent imports assets at call time

    # Pre-proxy behavior tolerated missing projects/panels (image returned,
    # nothing bound). Only bind to the panel when both actually exist;
    # otherwise skip binding but still produce the tracked asset. A
    # malformed project id degrades to an unbound asset exactly like the
    # pre-proxy endpoint did (review P2: _do_generate would otherwise 400).
    apply_to_panel = False
    project = None
    project_id = req.project_id
    if project_id:
        try:
            project = storage.load_project(project_id)
        except InvalidProjectIdError:
            project = None
            project_id = None
    if project and any(p.get("id") == req.panel_id
                       for p in (project.get("panels") or [])):
        apply_to_panel = True

    payload = {
        "project_id": project_id,
        "panel_id": req.panel_id,
        "prompt": req.prompt,
        "negative_prompt": req.negative_prompt,
        "seed": req.seed,
        "remove_background": req.remove_background,
        "apply_to_panel": apply_to_panel,
        "kind": "panel",
    }
    try:
        out = await _do_generate(payload)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        return {"success": False, "error": str(e)}
    asset = out["assets"][0]
    return {"success": True, "image": asset["url"],
            "asset_id": asset["asset_id"], "path": asset["url"]}


@router.get("/swarmui/models")
async def get_swarmui_models():
    try:
        models = await swarm_client.get_models()
        return {"models": models}
    except Exception as e:
        return {"models": [], "error": str(e)}


@router.get("/swarmui/test")
async def test_swarmui_connection():
    try:
        result = await swarm_client.check_connection()
        return result
    except Exception as e:
        return {"connected": False, "status": str(e)}
