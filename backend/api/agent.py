"""Agent orchestration API (/api/agent/*).

The machine-facing half of the pipeline: project/panel CRUD, image
generation (single + batch jobs), page assembly, element-level editing,
server-side preview and export. Contract documented in AGENTS.md (Phase 5)
and the plan docs.
"""
import asyncio
import base64
import httpx
import io
import json
import logging
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel
from PIL import Image

from ..assembly import build_page
from .. import compositions
from ..prompting import bible_text
from ..core.config import settings, is_masked_api_key
from ..core.openai_client import client as llm_client
from ..core.swarmui_client import swarm_client
from ..jobs import create_job, job_snapshot, run_job, cancel_job, retry_failed
from ..render import render_page
from ..render.export_service import export_pages
from ..render.resolve import make_resolver
from ..storage.asset_store import asset_store
from ..storage.manager import storage, InvalidProjectIdError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/agent", tags=["agent"])
_resolver = make_resolver(asset_store)

EXPORTS_DIR = None  # resolved lazily to reuse api.export's directory


def _exports_dir():
    global EXPORTS_DIR
    if EXPORTS_DIR is None:
        from .export import EXPORTS_DIR as d
        EXPORTS_DIR = d
    return EXPORTS_DIR


# ---------------------------------------------------------------------------
# Projects & panels
# ---------------------------------------------------------------------------

class CreateProjectRequest(BaseModel):
    name: str
    panels: List[Dict[str, Any]] = []


def _ensure_panel_ids(panels: List[Dict[str, Any]],
                      reserved: Any = ()) -> List[Dict[str, Any]]:
    """Fill missing ids as panel_1..panel_n; never collide within the batch
    or with ``reserved`` ids (e.g. existing panels when appending)."""
    used = {p.get("id") for p in panels if p.get("id")} | set(reserved)
    n = 0
    for p in panels:
        if not p.get("id"):
            n += 1
            while f"panel_{n}" in used:
                n += 1
            p["id"] = f"panel_{n}"
            used.add(p["id"])
    return panels


def _validate_panels(panels: List[Dict[str, Any]]) -> None:
    seen = set()
    for p in panels:
        pid = p.get("id")
        if pid:
            if pid in seen:
                raise HTTPException(status_code=400,
                                    detail=f"duplicate panel id: {pid}")
            seen.add(pid)
        if not (p.get("scene") or "").strip():
            raise HTTPException(status_code=400,
                                detail="every panel needs a non-empty scene")
        if p.get("shot") is not None and p["shot"] not in _SHOT_TAGS:
            raise HTTPException(
                status_code=400,
                detail=f"shot must be one of {sorted(_SHOT_TAGS)}")
        if p.get("composition") is not None \
                and compositions.get_composition(p["composition"]) is None:
            raise HTTPException(
                status_code=400,
                detail=f"unknown composition: {p['composition']} "
                       f"(see GET /api/agent/compositions)")


def _project_stats(project: Dict[str, Any]) -> Dict[str, Any]:
    panels = project.get("panels", [])
    pages = project.get("composerPages", [])
    used_srcs = set()
    for page in pages:
        for el in page.get("elements", []):
            if el.get("type") in ("image", "page-image") and el.get("src"):
                used_srcs.add(el["src"])
    with_image = [p for p in panels if p.get("image")]
    return {
        "panels": len(panels),
        "panels_with_image": len(with_image),
        "pages": len(pages),
        "panels_missing_image": [p["id"] for p in panels if not p.get("image")],
        "panels_missing_page": [p["id"] for p in with_image
                                if p.get("image") not in used_srcs],
    }


def _load_or_404(project_id: str) -> Dict[str, Any]:
    try:
        project = storage.load_project(project_id)
    except InvalidProjectIdError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project


@router.post("/projects")
async def create_project(req: CreateProjectRequest):
    project = {"name": req.name or "untitled", "panels": req.panels,
               "settings": {}, "composerPages": []}
    _ensure_panel_ids(project["panels"])
    _validate_panels(project["panels"])
    saved = storage.save_project(project)
    return {"project": saved}


@router.get("/projects")
async def list_projects():
    out = []
    for p in storage.list_projects():
        out.append({"id": p.get("id"), "name": p.get("name"),
                    "updatedAt": p.get("updatedAt"),
                    "stats": _project_stats(p)})
    return {"projects": out}


@router.get("/projects/{project_id}")
async def get_project(project_id: str):
    project = _load_or_404(project_id)
    return {"project": project, "stats": _project_stats(project)}


class PutPanelsRequest(BaseModel):
    panels: List[Dict[str, Any]]


@router.put("/projects/{project_id}/panels")
async def put_panels(project_id: str, req: PutPanelsRequest):
    project = _load_or_404(project_id)
    _ensure_panel_ids(req.panels)
    _validate_panels(req.panels)
    project["panels"] = req.panels
    saved = storage.save_project(project)
    return {"success": True, "panels": saved["panels"]}


@router.patch("/projects/{project_id}/panels/{panel_id}")
async def patch_panel(project_id: str, panel_id: str, updates: Dict[str, Any]):
    project = _load_or_404(project_id)
    updates = dict(updates)
    if "id" in updates and updates["id"] != panel_id:
        raise HTTPException(status_code=400, detail="cannot change panel id")
    updates.pop("id", None)
    if updates.get("shot") is not None and updates["shot"] not in _SHOT_TAGS:
        raise HTTPException(
            status_code=400,
            detail=f"shot must be one of {sorted(_SHOT_TAGS)}")
    # same contract as the PUT path (review P2: PATCH must not bypass it);
    # None clears the field, "" is treated as clearing too
    if updates.get("composition") is not None and updates["composition"] != "" \
            and compositions.get_composition(updates["composition"]) is None:
        raise HTTPException(
            status_code=400,
            detail=f"unknown composition: {updates['composition']} "
                   f"(see GET /api/agent/compositions)")
    if "scene" in updates and not (updates["scene"] or "").strip():
        raise HTTPException(status_code=400, detail="scene cannot be empty")
    for panel in project.get("panels", []):
        if panel.get("id") == panel_id:
            panel.update(updates)
            saved = storage.save_project(project)
            target = next(p for p in saved["panels"] if p["id"] == panel_id)
            return {"success": True, "panel": target}
    raise HTTPException(status_code=404, detail="Panel not found")


@router.get("/projects/{project_id}/panels/{panel_id}/variants")
async def list_panel_variants(project_id: str, panel_id: str):
    """All historical generations bound to this panel (E-4), newest first.
    Rebinding = PATCH the panel's ``image`` to any listed url (capability
    already exists; see AGENTS.md step 3a)."""
    project = _load_or_404(project_id)
    if not any(p.get("id") == panel_id for p in (project.get("panels") or [])):
        raise HTTPException(status_code=404, detail="Panel not found")
    entries = asset_store.find(project_id=project_id, panel_id=panel_id,
                               kind="panel")
    # dropped files (orphan cleanup, manual deletion) are not listable —
    # a dead URL in the variants list would break rebind (review P3)
    entries = [e for e in entries if asset_store.path_for(e["asset_id"])]
    return {"panel_id": panel_id, "variants": [
        {"asset_id": e["asset_id"], "url": asset_store.url_for(e["asset_id"]),
         "seed": e.get("seed"), "created_at": e.get("created_at"),
         "model": e.get("model"), "width": e.get("width"),
         "height": e.get("height")}
        for e in entries]}


class StoryboardRequest(BaseModel):
    project_id: str
    text: str = ""                   # required for single/outline modes
    detail_level: int = 3
    replace: bool = True
    # E-8 two-step authoring: "outline" returns scene-level summaries for
    # confirmation; "expand" turns a confirmed outline into panels and stores
    # them (same append/replace semantics as single). Default: single step.
    mode: str = "single"
    outline: Optional[List[Dict[str, Any]]] = None   # expand-mode input
    endpoint: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None


@router.post("/storyboard")
async def agent_storyboard(req: StoryboardRequest):
    if req.mode not in ("single", "outline", "expand"):
        raise HTTPException(status_code=400,
                            detail="mode must be single|outline|expand")
    if req.mode in ("single", "outline") and not req.text.strip():
        raise HTTPException(status_code=400, detail="Text cannot be empty")
    if req.mode == "expand" and not req.outline:
        raise HTTPException(status_code=400,
                            detail="expand mode requires the outline to expand")
    if req.mode == "expand":
        # validate BEFORE burning an LLM call on garbage (review P3)
        for n, item in enumerate(req.outline or []):
            if not isinstance(item, dict) or not (item.get("scene") or "").strip():
                raise HTTPException(
                    status_code=400,
                    detail=f"outline[{n}] needs a non-empty scene")
    project = _load_or_404(req.project_id)

    llm_client.reload_from_settings()
    if req.endpoint:
        llm_client.update_config(endpoint=req.endpoint)
    # skip the masked echo clients may send back from GET /api/settings/
    if req.api_key is not None and not is_masked_api_key(req.api_key):
        llm_client.update_config(api_key=req.api_key)
    if req.model:
        llm_client.update_config(model=req.model)

    if req.mode == "outline":
        result = await llm_client.generate_outline(
            req.text, req.detail_level, bible=bible_text(project))
        if result.get("error"):
            raise HTTPException(status_code=502, detail=f"LLM: {result['error']}")
        outline = result.get("outline") or []
        if not outline:
            raise HTTPException(status_code=502, detail="LLM returned no scenes")
        return {"mode": "outline", "outline": outline}

    if req.mode == "expand":
        result = await llm_client.expand_outline(
            req.outline or [], bible=bible_text(project))
    else:
        result = await llm_client.generate_storyboard(
            req.text, req.detail_level,
            bible=bible_text(project))
    if result.get("error"):
        raise HTTPException(status_code=502,
                            detail=f"LLM: {result['error']}")
    panels = result.get("panels") or []
    if not panels:
        raise HTTPException(status_code=502, detail="LLM returned no panels")

    # the LLM is told the composition field exists but can invent ids —
    # drop unknown ones instead of failing the whole storyboard
    for p in panels:
        if p.get("composition") is not None \
                and compositions.get_composition(p["composition"]) is None:
            p.pop("composition", None)

    if not req.replace:
        # Append mode: the LLM echoes ids like panel_1..n straight from the
        # system-prompt template, which collide with the panels being kept.
        # Strip incoming ids and renumber against the existing set — these
        # are new panels, their ids carry no cross-references yet.
        for p in panels:
            p.pop("id", None)
        _ensure_panel_ids(panels, reserved={
            p.get("id") for p in project.get("panels", []) if p.get("id")})
        for p in project.get("panels", []):
            panels.append(p)
    _ensure_panel_ids(panels)
    _validate_panels(panels)
    project["panels"] = panels
    saved = storage.save_project(project)
    return {"panels": saved["panels"]}


# ---------------------------------------------------------------------------
# Image generation (single + batch)
# ---------------------------------------------------------------------------

class GenerateRequest(BaseModel):
    project_id: Optional[str] = None
    panel_id: Optional[str] = None
    prompt: str
    negative_prompt: str = ""
    width: Optional[int] = None
    height: Optional[int] = None
    steps: Optional[int] = None
    cfg_scale: Optional[float] = None
    seed: Optional[int] = None
    remove_background: bool = False
    variants: int = 1                  # 1-4
    apply_variant: int = 0             # which variant (0-based) binds to the panel
    apply_to_panel: bool = True
    kind: str = "panel"                # panel | overlay | character
    # --- per-request overrides (fall back to global settings) ---
    model: Optional[str] = None
    loras: Optional[List[Dict[str, Any]]] = None
    prompt_format: Optional[str] = None   # danbooru | prose | None (meta only)
    # --- img2img ---
    init_image: Optional[str] = None      # asset URL / data URL
    init_creativity: Optional[float] = None
    mask_image: Optional[str] = None      # inpaint mask (with init_image);
                                          # semantics follow SwarmUI
    # --- automatic prompt injection (project style + character blocks) ---
    inject_characters: bool = True
    # E-3: compute and return the exact prompt that WOULD be generated
    # (injection included) without calling SwarmUI or persisting anything.
    dry_run: bool = False


def _ref_to_dataurl(ref: str) -> Optional[str]:
    """Load an image ref as a data URL. Only data: URLs and managed assets
    are accepted — an arbitrary filesystem path here would be an
    unauthenticated local-file read primitive. A malformed data: URL (no
    comma / no base64 payload) returns None instead of blowing up the
    caller's split(',') downstream (review P2)."""
    try:
        if ref.startswith("data:"):
            header, sep, payload = ref.partition(",")
            if not sep or not payload or "," in payload:
                return None
            base64.b64decode(payload, validate=False)   # decodability check
            return ref
        if ref.startswith("/api/assets/file/"):
            path = asset_store.path_for(ref.rsplit("/", 1)[-1])
            if not path:
                return None
            import base64 as b64mod
            mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
            return f"data:{mime};base64," + b64mod.b64encode(path.read_bytes()).decode()
        return None
    except Exception:
        return None


def _embed_png_parameters(img_bytes: bytes, meta: Dict[str, Any]) -> bytes:
    """Embed the generation recipe as PNG tEXt chunks so exported images
    stay self-describing outside the asset index: the SD-ecosystem
    "parameters" text block (prompt / Negative prompt / key: value lines)
    plus a machine-readable "automanga" JSON block."""
    try:
        img = Image.open(io.BytesIO(img_bytes))
        if (img.format or "").upper() != "PNG":
            return img_bytes
        from PIL import PngImagePlugin
        prompt = meta.get("prompt") or ""
        negative = meta.get("negative_prompt") or ""
        settings_line = ", ".join(
            f"{k}: {v}" for k, v in meta.items()
            if v is not None and k not in ("prompt", "negative_prompt"))
        block = "\n".join(x for x in (prompt,
                                      f"Negative prompt: {negative}" if negative else None,
                                      settings_line) if x)
        info = PngImagePlugin.PngInfo()
        info.add_text("parameters", block)
        info.add_text("automanga", json.dumps(meta, ensure_ascii=False))
        buf = io.BytesIO()
        img.save(buf, format="PNG", pnginfo=info)
        return buf.getvalue()
    except Exception as e:
        logger.warning("png parameter embedding skipped: %s", e)
        return img_bytes


def _prepare_generation(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Front half of a generation request: validation, model/lora resolution,
    img2img refs, and automatic prompt injection. Pure computation — never
    touches SwarmUI — so the dry-run plan and the real generation share one
    code path (E-3 equivalence guarantee)."""
    prompt = (payload.get("prompt") or "").strip()
    if not prompt:
        raise ValueError("prompt is required")
    variants = max(1, min(4, int(payload.get("variants") or 1)))
    apply_variant = int(payload.get("apply_variant") or 0)
    if not (0 <= apply_variant < variants):
        raise ValueError(f"apply_variant must be 0-{variants - 1}")
    swarm_settings = settings.swarmui

    # per-request overrides fall back to global settings
    model = payload.get("model") or swarm_settings.currentModel or None
    lora_payload = payload.get("loras")
    if lora_payload:
        from ..core.config import LoraConfig
        loras = [LoraConfig(name=l.get("name", ""), weight=l.get("weight", 1.0))
                 for l in lora_payload if l.get("name")]
    elif swarm_settings.currentLoras:
        # settings loras are LoraConfig models already (put_agent_settings
        # normalizes) — copy as-is, never dict-style .get() on them
        loras = [l for l in swarm_settings.currentLoras if l.name]
    else:
        loras = None

    init_dataurl = None
    if payload.get("init_image"):
        init_dataurl = _ref_to_dataurl(payload["init_image"])
        if init_dataurl is None:
            raise ValueError(f"init_image not found: {payload['init_image']}")
    mask_dataurl = None
    if payload.get("mask_image"):
        if not init_dataurl:
            raise ValueError("mask_image requires init_image")
        mask_dataurl = _ref_to_dataurl(payload["mask_image"])
        if mask_dataurl is None:
            raise ValueError(f"mask_image not found: {payload['mask_image']}")

    # automatic injection: project style suffix + character blocks
    injected = []
    project = None
    if payload.get("project_id"):
        project = storage.load_project(payload["project_id"])
    if payload.get("inject_characters", True) and project:
        from ..prompting import (blocks_for_panel, location_block_for_panel,
                                 style_suffix)
        style = style_suffix(project)
        if style:
            prompt = f"{prompt}, {style}" if prompt_format_is_tags(payload) else f"{prompt}。{style}"
            injected.append({"kind": "style", "text": style})
        panel = None
        if payload.get("panel_id"):
            panel = next((p for p in (project.get("panels") or [])
                          if p.get("id") == payload["panel_id"]), None)
        if panel:
            location = location_block_for_panel(project, panel)
            if location:
                prompt = f"{prompt}, {location}" if prompt_format_is_tags(payload) else f"{prompt}。{location}"
                injected.append({"kind": "location", "text": location})
            shot = panel.get("shot")
            if shot:
                extra = _SHOT_TAGS[shot][0 if prompt_format_is_tags(payload) else 1]
                prompt = f"{prompt}, {extra}" if prompt_format_is_tags(payload) else f"{prompt}。{extra}"
                injected.append({"kind": "shot", "text": extra})
            # composition preset (D-3): relationship/camera framing — tags or
            # prose matching the prompt format
            comp_id = panel.get("composition")
            if comp_id:
                comp = compositions.get_composition(comp_id)
                if comp:
                    extra = compositions.composition_block(
                        comp, prompt_format_is_tags(payload))
                    if extra:
                        prompt = f"{prompt}, {extra}" if prompt_format_is_tags(payload) else f"{prompt}。{extra}"
                        injected.append({"kind": "composition", "text": extra})
            for block in blocks_for_panel(project, panel):
                prompt = f"{prompt}, {block}" if prompt_format_is_tags(payload) else f"{prompt}。{block}"
                injected.append({"kind": "character", "text": block})

    return {"prompt": prompt, "variants": variants, "model": model,
            "loras": loras, "init_dataurl": init_dataurl,
            "mask_dataurl": mask_dataurl, "injected": injected,
            "project": project, "seed": payload.get("seed")}


def _generation_plan(payload: Dict[str, Any]) -> Dict[str, Any]:
    """E-3 prompt dry-run: the exact generation that WOULD run, computed
    without calling SwarmUI or persisting anything."""
    prep = _prepare_generation(payload)
    swarm_settings = settings.swarmui
    variants = prep["variants"]
    seed = prep["seed"]
    fmt = payload.get("prompt_format") or ("prose" if not prompt_format_is_tags(payload) else "danbooru")
    return {
        "dry_run": True,
        "final_prompt": prep["prompt"],
        "injected": prep["injected"],
        "negative_prompt": payload.get("negative_prompt") or "",
        "model": prep["model"],
        "steps": payload.get("steps") or swarm_settings.currentSteps,
        "cfg_scale": payload.get("cfg_scale") or swarm_settings.currentCfgScale,
        "width": payload.get("width") or swarm_settings.currentWidth,
        "height": payload.get("height") or swarm_settings.currentHeight,
        "sampler": swarm_settings.currentSamplerName,
        "loras": [{"name": l.name, "weight": l.weight}
                  for l in (prep["loras"] or [])],
        "prompt_format": fmt,
        "variants": variants,
        "seed_policy": ({"requested": seed,
                         "plan": [seed + v for v in range(variants)]}
                        if seed is not None else {"requested": None,
                                                  "plan": "random"}),
        "remove_background": bool(payload.get("remove_background")),
    }


async def _do_generate(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Core single-request generation shared by /generate and /generate-batch."""
    prep = _prepare_generation(payload)
    prompt = prep["prompt"]
    variants = prep["variants"]
    model = prep["model"]
    loras = prep["loras"]
    init_dataurl = prep["init_dataurl"]
    mask_dataurl = prep["mask_dataurl"]
    injected = prep["injected"]
    project = prep["project"]
    seed = prep["seed"]
    swarm_settings = settings.swarmui
    apply_variant = int(payload.get("apply_variant") or 0)

    assets_out = []
    for v in range(variants):
        result = await swarm_client.generate_image(
            prompt=prompt,
            negative_prompt=payload.get("negative_prompt") or "",
            model=model,
            steps=payload.get("steps") or swarm_settings.currentSteps,
            cfg_scale=payload.get("cfg_scale") or swarm_settings.currentCfgScale,
            width=payload.get("width") or swarm_settings.currentWidth,
            height=payload.get("height") or swarm_settings.currentHeight,
            sampler_name=swarm_settings.currentSamplerName,
            loras=loras,
            seed=(seed + v) if seed is not None else None,
            remove_background=bool(payload.get("remove_background")),
            init_image=init_dataurl,
            init_creativity=payload.get("init_creativity"),
            mask_image=mask_dataurl,
        )
        if not result.get("success"):
            raise RuntimeError(f"SwarmUI: {result.get('error', 'unknown error')}")
        img_bytes = base64.b64decode(result["image"].split(",", 1)[1])

        # effective values: swarmui_client may have corrected steps/cfg for
        # the selected model (MOSS SFT) — record what ACTUALLY ran, or the
        # PNG recipe would not reproduce the image (review P2)
        eff_steps = result.get("effective_steps",
                               payload.get("steps") or swarm_settings.currentSteps)
        eff_cfg = result.get("effective_cfg_scale",
                             payload.get("cfg_scale") or swarm_settings.currentCfgScale)
        eff_model = result.get("effective_model") or model

        # transparent-background fallback when SwarmUI's remover is broken
        alpha_method = "swarmui"
        if payload.get("remove_background"):
            from ..render.alpha_fallback import ensure_alpha
            img_bytes, alpha_method = ensure_alpha(img_bytes)

        img_bytes = _embed_png_parameters(img_bytes, {
            "prompt": prompt,
            "negative_prompt": payload.get("negative_prompt") or "",
            "seed": (seed + v) if seed is not None else None,
            "model": eff_model,
            "steps": eff_steps,
            "cfg_scale": eff_cfg,
            "sampler": swarm_settings.currentSamplerName,
            "width": payload.get("width") or swarm_settings.currentWidth,
            "height": payload.get("height") or swarm_settings.currentHeight,
            "prompt_format": payload.get("prompt_format")
                             or ("prose" if not prompt_format_is_tags(payload)
                                 else "danbooru"),
            "kind": payload.get("kind") or "panel",
            "alpha_method": alpha_method if payload.get("remove_background") else None,
        })
        img = Image.open(io.BytesIO(img_bytes))
        has_alpha = (img.mode == "RGBA"
                     and img.getchannel("A").getextrema()[0] < 255)
        dataurl = "data:image/png;base64," + base64.b64encode(img_bytes).decode()
        entry = asset_store.save_dataurl(
            dataurl,
            project_id=payload.get("project_id") or None,
            kind=payload.get("kind") or "panel",
            meta={"prompt": prompt, "seed": (seed + v) if seed is not None else None,
                  "remove_background": bool(payload.get("remove_background")),
                  "alpha_method": alpha_method if payload.get("remove_background") else None,
                  "width": img.size[0], "height": img.size[1],
                  "has_alpha": has_alpha, "model": eff_model,
                  "steps": eff_steps, "cfg_scale": eff_cfg,
                  "panel_id": payload.get("panel_id"),
                  "prompt_format": payload.get("prompt_format")
                                   or ("prose" if not prompt_format_is_tags(payload)
                                       else "danbooru"),
                  "injected": injected},
        )
        assets_out.append({
            "asset_id": entry["asset_id"],
            "url": asset_store.url_for(entry["asset_id"]),
            "width": img.size[0], "height": img.size[1],
            "has_alpha": has_alpha,
            "alpha_method": alpha_method if payload.get("remove_background") else None,
        })

    applied = False
    if payload.get("apply_to_panel", True) and payload.get("panel_id") \
            and payload.get("project_id"):
        panel = next((p for p in (project or {}).get("panels", [])
                      if p.get("id") == payload["panel_id"]), None) \
            if project else None
        if panel is None:
            raise ValueError(f"panel {payload['panel_id']} not found in "
                             f"project {payload['project_id']}")
        from .assets import _save_panel_image
        _save_panel_image(payload["project_id"], payload["panel_id"],
                          assets_out[apply_variant]["url"])
        applied = True
    return {"assets": assets_out, "applied": applied,
            "model": model, "injected": injected}


# camera-shot descriptors injected into prompts when a panel declares a shot
_SHOT_TAGS = {
    "wide": ("wide shot, scenic view, full scenery", "全景远景，展现完整环境"),
    "medium": ("medium shot, waist up", "中景，半身构图"),
    "close-up": ("close-up, face focus", "近景特写，聚焦面部"),
    "extreme-close-up": ("extreme close-up, macro detail", "极致特写，放大细节"),
    "splash": ("splash illustration, dramatic composition, dynamic angle",
               "整页大画面，戏剧性构图，充满张力"),
}


def prompt_format_is_tags(payload: Dict[str, Any]) -> bool:
    """Injection separator: danbooru-style prompts join with ', ', prose joins
    with '。'. Unspecified formats default to the tag style."""
    return (payload.get("prompt_format") or "danbooru") != "prose"


@router.post("/generate")
async def agent_generate(req: GenerateRequest):
    logger.info("agent/generate prompt_len=%d variants=%d rm_bg=%s panel=%s dry_run=%s",
                len(req.prompt), req.variants, req.remove_background,
                req.panel_id, req.dry_run)
    try:
        if req.dry_run:
            return _generation_plan(req.model_dump())
        return await _do_generate(req.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        raise HTTPException(status_code=502, detail=str(e))


class GenerateBatchRequest(BaseModel):
    project_id: Optional[str] = None
    concurrency: int = 1
    jobs: List[GenerateRequest]


# Strong references to running batch jobs (asyncio GC protection)
_background_tasks = set()


@router.post("/generate-batch")
async def agent_generate_batch(req: GenerateBatchRequest):
    if not req.jobs:
        raise HTTPException(status_code=400, detail="No jobs provided")
    if any(j.dry_run for j in req.jobs):
        raise HTTPException(status_code=400,
                            detail="dry_run is only supported on POST /api/agent/generate")
    payloads = []
    for j in req.jobs:
        p = j.model_dump()
        if req.project_id and not p.get("project_id"):
            p["project_id"] = req.project_id
        payloads.append(p)
    job = create_job(payloads, req.concurrency)
    task = asyncio.create_task(run_job(job.id, _do_generate))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    from fastapi.responses import JSONResponse
    return JSONResponse(status_code=202,
                        content={"job_id": job.id, "total": job.total})


@router.get("/jobs/{job_id}")
async def get_job(job_id: str):
    snap = job_snapshot(job_id)
    if not snap:
        raise HTTPException(status_code=404, detail="Job not found")
    return snap


@router.post("/jobs/{job_id}/cancel")
async def cancel_job_endpoint(job_id: str):
    """Cooperative cancel (E-1): pending items never start (marked
    'cancelled' in snapshots); already-running SwarmUI requests finish
    naturally. Done items are kept. Idempotent."""
    job = cancel_job(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return {"job_id": job_id, "cancelled": True}


class JobRetryRequest(BaseModel):
    indices: Optional[List[int]] = None   # subset of failed item indices;
                                          # omit = retry every error item


@router.post("/jobs/{job_id}/retry")
async def retry_job_endpoint(job_id: str, req: JobRetryRequest):
    """Re-run failed items (E-2) with their original payloads (kept in the
    in-memory job table). Does not touch already-done items. Jobs are memory
    only — after a server restart they are gone (404), re-submit instead."""
    try:
        outcome = await retry_failed(job_id, req.indices)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if outcome is None:
        raise HTTPException(status_code=404, detail="Job not found")
    snap = job_snapshot(job_id)
    return {"job_id": job_id, "retried": outcome["retried"],
            "status": snap["status"] if snap else None}


@router.get("/models")
async def list_models():
    """Installed SwarmUI models with architecture metadata, for per-request
    model selection. See the prompt-format guide in AGENTS.md."""
    models = await swarm_client.list_models()
    if not models:
        return {"models": [], "error": "SwarmUI unreachable or no models found"}
    return {"models": models}


@router.get("/compositions")
async def list_compositions():
    """Composition preset library (D-3): {id, name, nameZh, person_count,
    tags, prose}. A panel opts in via its `composition` field; the preset
    block is injected between shot and character blocks. Unknown ids 400."""
    return {"compositions": compositions.load_compositions()}


@router.get("/templates")
async def list_templates():
    """All build-page templates (builtin + diagonal + legacy-transcribed +
    dynamic presets), so agents can discover slot counts instead of relying
    on the AGENTS.md list."""
    from ..composer_builtins import (TEMPLATES, DYNAMIC_TEMPLATES,
                                     WEBTOON_TEMPLATES, DIAG_TEMPLATES,
                                     LEGACY_TEMPLATES)

    def brief(t: dict, dynamic: bool) -> dict:
        return {"id": t["id"], "name": t["name"],
                "nameZh": t.get("nameZh", ""),
                "width": t.get("width", 600), "height": t.get("height", 900),
                "slots": sum(1 for e in t["elements"]
                             if e.get("type") == "image-slot"),
                "dynamic": dynamic}

    return {
        "templates": [brief(t, False) for t in TEMPLATES]
                      + [brief(t, False) for t in WEBTOON_TEMPLATES]
                      + [brief(t, False) for t in DIAG_TEMPLATES]
                      + [brief(t, False) for t in LEGACY_TEMPLATES]
                      + [brief(t, True) for t in DYNAMIC_TEMPLATES],
        "other_kinds": {
            "rows": '{"kind":"rows","rows":[2,3]} — n columns per row',
            "custom": '{"kind":"custom","elements":[...],"width":600,"height":900}',
            "user": '{"kind":"user","id":...} — list via GET /api/composer-templates',
        },
    }


# ---------------------------------------------------------------------------
# Template thumbnails (C-1): pure geometry, no SwarmUI needed
# ---------------------------------------------------------------------------

_THUMB_SCALES = (0.05, 1.0)


def _collect_thumbnail_templates() -> List[Dict[str, Any]]:
    """Every thumbnailable template: 27 builtins (regular/webtoon/dynamic),
    saved user templates, and one rows example (kind:rows geometry)."""
    from ..composer_builtins import (TEMPLATES, DYNAMIC_TEMPLATES,
                                     WEBTOON_TEMPLATES, DIAG_TEMPLATES,
                                     LEGACY_TEMPLATES)
    from .composer_templates import _load as load_user_templates

    out = []
    for t in TEMPLATES:
        out.append(dict(t, _kind="builtin"))
    for t in WEBTOON_TEMPLATES:
        out.append(dict(t, _kind="webtoon"))
    for t in DYNAMIC_TEMPLATES:
        out.append(dict(t, _kind="dynamic"))
    for t in DIAG_TEMPLATES:
        out.append(dict(t, _kind="diagonal"))
    for t in LEGACY_TEMPLATES:
        out.append(dict(t, _kind="legacy"))
    try:
        for t in load_user_templates():
            out.append(dict(t, _kind="user"))
    except Exception as e:
        logger.warning("user template listing failed: %s", e)
    from ..composer_builtins import gen_rows
    out.append({"id": "rows-example", "name": "rows [2,3] (example)",
                "nameZh": "rows 示例（2+3）", "width": 600, "height": 900,
                "_kind": "rows",
                "elements": gen_rows([2, 3], 2, 2)})
    return out


@router.get("/templates/thumbnails")
async def list_template_thumbnails(scale: float = 0.2):
    """C-1 thumbnail catalog: one entry per template with
    {template_id, kind, slots, width, height, thumbnail_url}. The PNG itself
    is geometry-rendered (slots + corners shapes + slot numbers), cached by
    content hash, and needs no SwarmUI."""
    scale = max(_THUMB_SCALES[0], min(_THUMB_SCALES[1], scale))
    from ..render.thumbnails import thumbnail_cache_key
    out = []
    for t in _collect_thumbnail_templates():
        slots = sum(1 for e in t.get("elements", [])
                    if e.get("type") == "image-slot")
        # content fingerprint in the URL: a re-saved user template produces a
        # new URL, so the browser's 24h cache never serves a stale render
        v = thumbnail_cache_key(t, scale)
        out.append({"template_id": t["id"], "name": t.get("name", ""),
                    "nameZh": t.get("nameZh", ""), "kind": t["_kind"],
                    "slots": slots,
                    "width": t.get("width", 600),
                    "height": t.get("height", 900),
                    "thumbnail_url":
                        f"/api/agent/templates/thumbnails/{t['id']}"
                        f"?scale={scale}&v={v}"})
    return {"thumbnails": out, "scale": scale}


@router.get("/templates/thumbnails/{template_id}")
async def template_thumbnail_png(template_id: str, scale: float = 0.2):
    """One template's thumbnail PNG (geometry-rendered, disk-cached)."""
    scale = max(_THUMB_SCALES[0], min(_THUMB_SCALES[1], scale))
    target = next((t for t in _collect_thumbnail_templates()
                   if t["id"] == template_id), None)
    if target is None:
        raise HTTPException(status_code=404, detail="Template not found")
    from ..core.config import DATA_DIR
    from ..render.thumbnails import render_to_cache
    path = render_to_cache(target, scale, DATA_DIR / "cache" / "thumbnails")
    return Response(content=path.read_bytes(), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=86400"})


@router.get("/templates/{template_id}")
async def get_template_geometry(template_id: str):
    """Full geometry of one builtin/diagonal/legacy/dynamic template (or the
    rows-example) — the frontend template browser fetches this on selection
    (the catalog lists only briefs)."""
    if template_id == "rows-example":
        from ..composer_builtins import gen_rows
        return {"template": {"id": "rows-example", "name": "rows [2,3]",
                             "width": 600, "height": 900,
                             "elements": gen_rows([2, 3], 2, 2)}}
    from ..composer_builtins import get_template
    t = get_template(template_id)
    if not t:
        raise HTTPException(status_code=404, detail="Template not found")
    t = dict(t)
    t.pop("_kind", None)
    return {"template": t}


@router.get("/assets/{asset_id}")
async def get_asset(asset_id: str):
    """Generation-time metadata for one asset (prompt, seed, model, alpha
    method...) — the agent's memory when it needs to reproduce or tweak."""
    entry = asset_store.get(asset_id)
    if not entry:
        raise HTTPException(status_code=404, detail="Asset not found")
    return {"asset": entry,
            "url": asset_store.url_for(asset_id),
            "file_exists": Path(entry.get("path", "")).is_file()}


def _swarm_view() -> Dict[str, Any]:
    sw = settings.swarmui
    return {"address": sw.address,
            "currentModel": sw.currentModel,
            "currentSteps": sw.currentSteps,
            "currentCfgScale": sw.currentCfgScale,
            "currentWidth": sw.currentWidth,
            "currentHeight": sw.currentHeight,
            "currentSamplerName": sw.currentSamplerName,
            "promptSuffix": sw.promptSuffix,
            "currentLoras": [l.model_dump() for l in sw.currentLoras]}


@router.get("/settings")
async def get_agent_settings():
    """Effective generation defaults /generate falls back to."""
    return {"swarmui": _swarm_view()}


class AgentSettingsUpdate(BaseModel):
    currentModel: Optional[str] = None
    currentSteps: Optional[int] = None
    currentCfgScale: Optional[float] = None
    currentWidth: Optional[int] = None
    currentHeight: Optional[int] = None
    currentSamplerName: Optional[str] = None
    promptSuffix: Optional[str] = None
    currentLoras: Optional[List[Dict[str, Any]]] = None


_INT_RANGES = {"currentSteps": (1, 150),
               "currentWidth": (64, 4096),
               "currentHeight": (64, 4096)}


@router.put("/settings")
async def put_agent_settings(req: AgentSettingsUpdate):
    """Update generation defaults (same fields the UI Settings tab edits).
    Takes effect on the next /generate call and persists to settings.json."""
    data = req.model_dump(exclude_none=True)
    for field, (lo, hi) in _INT_RANGES.items():
        if field in data and not (lo <= data[field] <= hi):
            raise HTTPException(status_code=400,
                                detail=f"{field} must be {lo}-{hi}")
    if "currentWidth" in data and data["currentWidth"] % 8:
        raise HTTPException(status_code=400,
                            detail="currentWidth must be a multiple of 8")
    if "currentHeight" in data and data["currentHeight"] % 8:
        raise HTTPException(status_code=400,
                            detail="currentHeight must be a multiple of 8")
    if "currentCfgScale" in data and not (0 <= data["currentCfgScale"] <= 30):
        raise HTTPException(status_code=400,
                            detail="currentCfgScale must be 0-30")
    if "currentLoras" in data:
        for l in data["currentLoras"]:
            if not isinstance(l.get("name"), str) or not l["name"].strip():
                raise HTTPException(status_code=400,
                                    detail="each lora needs a non-empty name")
            w = l.get("weight", 1.0)
            if not isinstance(w, (int, float)) or not (0 <= w <= 2):
                raise HTTPException(status_code=400,
                                    detail="lora weight must be 0-2")

    sw = settings.swarmui
    for k, v in data.items():
        if k == "currentLoras":
            from ..core.config import LoraConfig
            setattr(sw, k, [LoraConfig(name=l["name"],
                                       weight=float(l.get("weight", 1.0)))
                            for l in v])
        else:
            setattr(sw, k, v)

    from ..core.config import save_settings
    save_settings(settings)
    return {"success": True, "swarmui": _swarm_view()}


class ProjectSettingsUpdate(BaseModel):
    style: Optional[str] = None
    characters: Optional[List[Dict[str, Any]]] = None   # [{name, prompt_block}]
    locations: Optional[List[Dict[str, Any]]] = None    # [{name, prompt_block}]
    bible: Optional[str] = None   # free-text story bible: worldview, recap,
                                  # established locations/props — for the
                                  # agent's own continuity across chapters
    bible_append: bool = False    # append bible to the existing text instead
                                  # of overwriting (cross-chapter continuation;
                                  # dedup of repeated content is the caller's job)
    qc_auto_run: Optional[bool] = None   # M1-T5: run the consistency QC
                                         # automatically after a generation
                                         # batch (UI toggle, default off)


@router.put("/projects/{project_id}/settings")
async def put_project_settings(project_id: str, req: ProjectSettingsUpdate):
    """Project-level style profile (appended to every panel prompt), character
    prompt blocks (injected for panels listing that character), and a location
    library (injected for panels naming that location)."""
    project = _load_or_404(project_id)
    cfg = project.setdefault("settings", {})
    if req.style is not None:
        cfg["style"] = req.style.strip()
    if req.bible is not None:
        if req.bible_append:
            new = req.bible.strip()
            if new:   # empty append = no-op, never clears or leaves a stray separator
                cfg["bible"] = (cfg["bible"].strip() + "\n\n" + new
                                if cfg.get("bible") else new)
        else:
            cfg["bible"] = req.bible.strip()
    if req.characters is not None:
        for c in req.characters:
            if not isinstance(c.get("name"), str) or not c["name"].strip()                     or not isinstance(c.get("prompt_block"), str) or not c["prompt_block"].strip():
                raise HTTPException(status_code=400,
                                    detail="each character needs name and prompt_block")
        cfg["characters"] = req.characters
    if req.locations is not None:
        for loc in req.locations:
            if not isinstance(loc.get("name"), str) or not loc["name"].strip()                     or not isinstance(loc.get("prompt_block"), str) or not loc["prompt_block"].strip():
                raise HTTPException(status_code=400,
                                    detail="each location needs name and prompt_block")
        cfg["locations"] = req.locations
    if req.qc_auto_run is not None:
        cfg["qc_auto_run"] = req.qc_auto_run
    saved = storage.save_project(project)
    return {"success": True, "settings": saved.get("settings", {})}


@router.get("/projects/{project_id}/characters")
async def get_project_characters(project_id: str):
    """Effective character prompt blocks (project entries override the global
    character library) — what /generate would inject for each name."""
    project = _load_or_404(project_id)
    from ..prompting import resolve_blocks
    return {"blocks": resolve_blocks(project)}


# ---------------------------------------------------------------------------
# Page assembly
# ---------------------------------------------------------------------------

class BuildPageRequest(BaseModel):
    template: dict
    name: Optional[str] = None
    panel_ids: List[str] = []
    reading: str = "rtl"            # rtl | ltr
    bubbles: dict = {}              # {mode: auto|none, fontSize, vertical}
    dynamic: bool = False           # slant/deform frames for a cinematic feel
    dry_run: bool = False


@router.post("/projects/{project_id}/pages")
async def build_page_endpoint(project_id: str, req: BuildPageRequest):
    project = _load_or_404(project_id)
    try:
        page, warnings = build_page(req.model_dump(exclude={"dry_run"}),
                                    project)
    except (ValueError, KeyError, TypeError) as e:
        # malformed custom geometry answers 400, not 500 (review P3)
        raise HTTPException(status_code=400, detail=str(e))
    saved = False
    if not req.dry_run:
        pages = project.setdefault("composerPages", [])
        page["order"] = len(pages)
        pages.append(page)
        storage.save_project(project)
        saved = True
    return {"page": page, "warnings": warnings, "saved": saved}


@router.get("/projects/{project_id}/pages/{page_id}")
async def get_page(project_id: str, page_id: str):
    project = _load_or_404(project_id)
    return {"page": _find_page(project, page_id)}


@router.delete("/projects/{project_id}/pages/{page_id}")
async def delete_page(project_id: str, page_id: str):
    project = _load_or_404(project_id)
    pages = project.get("composerPages", [])
    for i, page in enumerate(pages):
        if page.get("id") == page_id:
            pages.pop(i)
            for j, q in enumerate(pages):   # keep order contiguous
                q["order"] = j
            storage.save_project(project)
            return {"success": True, "pages_remaining": len(pages)}
    raise HTTPException(status_code=404, detail="Page not found")


class RebuildPageRequest(BaseModel):
    template: dict
    panel_ids: List[str] = []
    reading: str = "rtl"            # rtl | ltr
    bubbles: dict = {}              # {mode: auto|none, fontSize, vertical}
    dynamic: bool = False


# element types the assembler never produces: floating overlays (page-image)
# and hand-set SFX/narration text. Everything else — template slots, filled
# panel images, auto bubbles — is regenerated by a rebuild (E-7).
_PRESERVE_TYPES = {"page-image", "text"}


@router.post("/projects/{project_id}/pages/{page_id}/rebuild")
async def rebuild_page(project_id: str, page_id: str, req: RebuildPageRequest):
    """Rebuild a page in place (E-7): same page id and order, hand-added
    overlays (page-image / text SFX) and locked elements survive layered on
    top; template slots, panel fills and auto bubbles are regenerated from
    the new template. A bad template 400s BEFORE the old page is touched."""
    project = _load_or_404(project_id)
    page = _find_page(project, page_id)
    try:
        new_page, warnings = build_page(
            {"template": req.template, "name": page.get("name"),
             "panel_ids": req.panel_ids, "reading": req.reading,
             "bubbles": req.bubbles, "dynamic": req.dynamic},
            project)
    except (ValueError, KeyError, TypeError) as e:
        # malformed custom geometry (missing y/width...) answers 400, and the
        # old page is untouched either way (review P3)
        raise HTTPException(status_code=400,
                            detail=f"bad template geometry: {e}")

    kept = [el for el in page.get("elements", [])
            if el.get("type") in _PRESERVE_TYPES or el.get("locked")]
    zbase = max((e.get("zIndex", 0) for e in new_page["elements"]),
                default=0) + 1
    for el in kept:
        el["zIndex"] = zbase
        zbase += 1
    new_page["elements"].extend(kept)
    new_page["id"] = page["id"]
    new_page["order"] = page["order"]

    pages = project.get("composerPages", [])
    idx = next(i for i, p in enumerate(pages) if p.get("id") == page_id)
    pages[idx] = new_page
    storage.save_project(project)
    return {"page": new_page, "warnings": warnings, "preserved": len(kept)}


# exact slot-count match preferred, next larger accepted (extra slots stay
# empty placeholders and render nothing)
_PLAN_TEMPLATES = {1: "hero-splash", 2: "manga-2h", 3: "manga-3", 4: "manga-4",
                   5: "dyn-5-mix", 6: "manga-6", 8: "manga-8"}


def _plan_template(count: int) -> str:
    if count in _PLAN_TEMPLATES:
        return _PLAN_TEMPLATES[count]
    larger = [n for n in _PLAN_TEMPLATES if n > count]
    return _PLAN_TEMPLATES[min(larger)] if larger else "manga-8"


class PlanPagesRequest(BaseModel):
    panels_per_page: int = 4         # 1-8
    splash_panel_ids: List[str] = [] # forced solo splash pages
    only_with_image: bool = True     # skip panels that have no art yet
    reading: str = "rtl"
    bubbles: dict = {}
    dynamic: bool = False
    apply: bool = False              # execute the plan with build_page


@router.post("/projects/{project_id}/plan-pages")
async def plan_pages(project_id: str, req: PlanPagesRequest):
    """Heuristic pagination: chunk panels into pages (page = the narrative
    unit of manga), splash panels get a solo page, template picked by slot
    count. Pure planning unless apply=true."""
    project = _load_or_404(project_id)
    ppp = max(1, min(8, req.panels_per_page))
    splash = set(req.splash_panel_ids)

    chosen = [p for p in project.get("panels", [])
              if not req.only_with_image or p.get("image")]
    groups: List[List[str]] = []
    group: List[str] = []
    for p in chosen:
        pid = p.get("id")
        if p.get("shot") == "splash" or pid in splash:
            if group:
                groups.append(group)
                group = []
            groups.append([pid])
        else:
            group.append(pid)
            if len(group) >= ppp:
                groups.append(group)
                group = []
    if group:
        groups.append(group)

    plan = [{"index": i + 1, "name": f"p{i + 1}",
             "panel_ids": g,
             "template": {"kind": "builtin", "id": _plan_template(len(g))}}
            for i, g in enumerate(groups)]

    pages_added = 0
    if req.apply and plan:
        for entry in plan:
            page, warnings = build_page(
                {"template": entry["template"], "name": entry["name"],
                 "panel_ids": entry["panel_ids"], "reading": req.reading,
                 "bubbles": req.bubbles, "dynamic": req.dynamic},
                project)
            pages = project.setdefault("composerPages", [])
            page["order"] = len(pages)
            pages.append(page)
            entry["page_id"] = page["id"]
            entry["warnings"] = warnings   # C-4: surfaced by the UI
            pages_added += 1
        storage.save_project(project)
    return {"plan": plan, "applied": req.apply, "pages_added": pages_added}


class CoverRequest(BaseModel):
    title: str
    subtitle: Optional[str] = None
    asset_url: Optional[str] = None    # /api/assets/file/... or data: URL
    panel_id: Optional[str] = None     # reuse an existing panel's image
    title_color: str = "#ffffff"
    font_size: int = 64


@router.post("/projects/{project_id}/cover")
async def build_cover(project_id: str, req: CoverRequest):
    """Assemble a cover page (full-bleed art + outlined title) and insert it
    as page 1. Generate the art first via /generate kind=\"cover\"."""
    if not req.title.strip():
        raise HTTPException(status_code=400, detail="title is required")
    project = _load_or_404(project_id)
    src = None
    if req.asset_url:
        if not (req.asset_url.startswith("/api/assets/file/")
                or req.asset_url.startswith("data:")):
            raise HTTPException(status_code=400,
                                detail="asset_url must be an asset URL or data: URL")
        src = req.asset_url
    elif req.panel_id:
        panel = next((p for p in project.get("panels", [])
                      if p.get("id") == req.panel_id), None)
        if panel is None:
            raise HTTPException(status_code=404, detail="Panel not found")
        src = panel.get("image")
        if not src:
            raise HTTPException(status_code=400,
                                detail="panel has no image to use as cover art")
    else:
        raise HTTPException(status_code=400,
                            detail="asset_url or panel_id is required")

    els: List[Dict[str, Any]] = [{
        "id": uuid.uuid4().hex, "type": "image", "src": src,
        "x": 0, "y": 0, "width": 100, "height": 100, "rotation": 0,
        "zIndex": 0, "locked": False, "visible": True, "frameBorderWidth": 0,
    }, {
        "id": uuid.uuid4().hex, "type": "text", "content": req.title.strip(),
        "x": 8, "y": 6, "width": 84, "height": 16, "rotation": 0,
        "zIndex": 1, "locked": False, "visible": True,
        "fontSize": req.font_size, "fontFamily": "", "color": req.title_color,
        "direction": "horizontal", "fontWeight": "bold", "textAlign": "center",
        "strokeWidth": 6, "strokeColor": "#000000",
    }]
    if req.subtitle and req.subtitle.strip():
        els.append({
            "id": uuid.uuid4().hex, "type": "text",
            "content": req.subtitle.strip(),
            "x": 12, "y": 23, "width": 76, "height": 8, "rotation": 0,
            "zIndex": 2, "locked": False, "visible": True,
            "fontSize": max(12, int(req.font_size * 0.4)), "fontFamily": "",
            "color": req.title_color, "direction": "horizontal",
            "fontWeight": "normal", "textAlign": "center",
            "strokeWidth": 3, "strokeColor": "#000000",
        })
    page = {"id": uuid.uuid4().hex, "name": "cover", "templateId": "cover",
            "width": 600, "height": 900, "order": 0, "elements": els}
    pages = project.setdefault("composerPages", [])
    for p in pages:
        p["order"] = p.get("order", 0) + 1
    pages.insert(0, page)
    storage.save_project(project)
    return {"page": page}


# curated onomatopoeia for the SFX text tool (zh / ja / en)
_SFX_PRESETS = [
    {"word": "轰", "meaning": "爆炸、引擎"}, {"word": "砰", "meaning": "撞击"},
    {"word": "咔嚓", "meaning": "断裂、快门"}, {"word": "咚", "meaning": "重击、心跳"},
    {"word": "唰", "meaning": "快速掠过"}, {"word": "啪", "meaning": "拍击"},
    {"word": "哗啦", "meaning": "水流、散落"}, {"word": "扑通", "meaning": "落水"},
    {"word": "滴答", "meaning": "钟表"}, {"word": "嘶", "meaning": "撕裂、嘶鸣"},
    {"word": "ざっ", "meaning": "斩击"}, {"word": "どん", "meaning": "轰响"},
    {"word": "ごごご", "meaning": "轰鸣渐进"}, {"word": "ドキッ", "meaning": "心跳"},
    {"word": "BOOM", "meaning": "explosion"}, {"word": "WHOOSH", "meaning": "fast movement"},
    {"word": "CRACK", "meaning": "impact"}, {"word": "THUD", "meaning": "heavy hit"},
]


@router.get("/sfx-presets")
async def sfx_presets():
    return {"presets": _SFX_PRESETS,
            "default_style": {"fontSize": 48, "rotation": -8,
                              "strokeWidth": 4, "strokeColor": "#000000",
                              "color": "#ffffff", "fontWeight": "bold",
                              "textAlign": "center"}}


class ReorderPagesRequest(BaseModel):
    page_ids: List[str]    # full desired order; must be a permutation


@router.put("/projects/{project_id}/pages/order")
async def reorder_pages(project_id: str, req: ReorderPagesRequest):
    project = _load_or_404(project_id)
    pages = project.setdefault("composerPages", [])
    existing = [p.get("id") for p in pages]
    if sorted(req.page_ids) != sorted(existing):
        raise HTTPException(
            status_code=400,
            detail="page_ids must be a permutation of the existing page ids")
    by_id = {p["id"]: p for p in pages}
    ordered = [by_id[pid] for pid in req.page_ids]
    for i, p in enumerate(ordered):
        p["order"] = i
    project["composerPages"] = ordered
    storage.save_project(project)
    return {"success": True,
            "pages": [{"id": p["id"], "order": p["order"]} for p in ordered]}


# ---------------------------------------------------------------------------
# Element-level CRUD
# ---------------------------------------------------------------------------

_ALLOWED_TYPES = {"image-slot", "image", "page-image", "text", "bubble"}


def _validate_element_payload(el: Dict[str, Any], partial: bool = False) -> None:
    if not partial or "type" in el:
        if el.get("type") not in _ALLOWED_TYPES:
            raise HTTPException(status_code=400,
                                detail=f"type must be one of {sorted(_ALLOWED_TYPES)}")
    for key in ("x", "y", "width", "height"):
        if key in el:
            v = el[key]
            if not isinstance(v, (int, float)) or not (0 <= v <= 100):
                raise HTTPException(status_code=400,
                                    detail=f"{key} must be a number in 0-100")
    if "width" in el and el["width"] <= 0:
        raise HTTPException(status_code=400, detail="width must be > 0")
    if "height" in el and el["height"] <= 0:
        raise HTTPException(status_code=400, detail="height must be > 0")
    if "strokeWidth" in el and el["strokeWidth"] is not None:
        v = el["strokeWidth"]
        if not isinstance(v, (int, float)) or not (0 <= v <= 20):
            raise HTTPException(status_code=400,
                                detail="strokeWidth must be a number in 0-20")
    if "strokeColor" in el and el["strokeColor"] is not None:
        if not isinstance(el["strokeColor"], str):
            raise HTTPException(status_code=400,
                                detail="strokeColor must be a string")
    if "corners" in el and el["corners"] is not None:
        c = el["corners"]
        if not isinstance(c, dict) or set(c.keys()) != {"tl", "tr", "br", "bl"}:
            raise HTTPException(status_code=400,
                                detail="corners needs tl/tr/br/bl")
        for k, pt in c.items():
            if not isinstance(pt, dict) \
                    or not isinstance(pt.get("x"), (int, float)) \
                    or not isinstance(pt.get("y"), (int, float)):
                raise HTTPException(status_code=400,
                                    detail=f"corners.{k} needs numeric x/y")


def _find_page(project: Dict[str, Any], page_id: str) -> Dict[str, Any]:
    for page in project.get("composerPages", []):
        if page.get("id") == page_id:
            return page
    raise HTTPException(status_code=404, detail="Page not found")


@router.post("/projects/{project_id}/pages/{page_id}/elements")
async def add_element(project_id: str, page_id: str, el: Dict[str, Any]):
    project = _load_or_404(project_id)
    page = _find_page(project, page_id)
    el = dict(el)
    _validate_element_payload(el)
    el.setdefault("id", uuid.uuid4().hex)
    if any(e.get("id") == el["id"] for e in page["elements"]):
        raise HTTPException(status_code=400, detail="element id already exists")
    el.setdefault("rotation", 0)
    el.setdefault("locked", False)
    el.setdefault("visible", True)
    if "zIndex" not in el:
        el["zIndex"] = max((e.get("zIndex", 0) for e in page["elements"]),
                           default=0) + 1
    if el["type"] == "page-image":
        el.setdefault("frameBorderWidth", 0)   # breakout overlays have no border
    page["elements"].append(el)
    storage.save_project(project)
    return {"success": True, "element": el}


@router.patch("/projects/{project_id}/pages/{page_id}/elements/{element_id}")
async def patch_element(project_id: str, page_id: str, element_id: str,
                        updates: Dict[str, Any]):
    project = _load_or_404(project_id)
    page = _find_page(project, page_id)
    updates = dict(updates)
    if "id" in updates and updates["id"] != element_id:
        raise HTTPException(status_code=400, detail="cannot change element id")
    if "type" in updates:
        raise HTTPException(status_code=400,
                            detail="cannot change element type; delete and re-add")
    updates.pop("id", None)
    _validate_element_payload(updates, partial=True)
    for el in page["elements"]:
        if el.get("id") == element_id:
            el.update(updates)
            storage.save_project(project)
            return {"success": True, "element": el}
    raise HTTPException(status_code=404, detail="Element not found")


@router.delete("/projects/{project_id}/pages/{page_id}/elements/{element_id}")
async def delete_element(project_id: str, page_id: str, element_id: str):
    project = _load_or_404(project_id)
    page = _find_page(project, page_id)
    for el in page["elements"]:
        if el.get("id") == element_id:
            page["elements"].remove(el)
            storage.save_project(project)
            return {"success": True}
    raise HTTPException(status_code=404, detail="Element not found")


# ---------------------------------------------------------------------------
# Preview & export
# ---------------------------------------------------------------------------

@router.get("/projects/{project_id}/pages/{page_id}/preview.png")
async def page_preview(project_id: str, page_id: str, scale: float = 2.0):
    project = _load_or_404(project_id)
    page = _find_page(project, page_id)
    scale = min(8.0, max(0.5, scale))
    img = render_page(page, scale, _resolver)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png")


# ---------------------------------------------------------------------------
# Local upscale (optional onnxruntime; no SwarmUI needed)
# ---------------------------------------------------------------------------

class UpscaleRequest(BaseModel):
    asset_url: str                     # /api/assets/file/... or data: URL
    model: str = "realesrgan-anime-6b"
    tile: int = 512                    # tile edge in px; memory/speed knob


@router.get("/inference-models")
async def list_inference_models():
    """Local ONNX upscale models + whether onnxruntime is installed."""
    from ..inference import INFERENCE_MODELS, available
    return {"available": available(),
            "models": [{"id": mid, "scale": m["scale"],
                        "description": m["description"]}
                       for mid, m in INFERENCE_MODELS.items()]}


@router.post("/upscale")
async def upscale_asset(req: UpscaleRequest):
    """Upscale an existing asset with a local ONNX model (x4) and register
    the result as a new asset (kind="upscale")."""
    from ..inference import InferenceUnavailable, ModelError, upscale_bytes
    src = _ref_to_dataurl(req.asset_url)
    if not src:
        raise HTTPException(status_code=400,
                            detail="asset_url must be an asset URL or data: URL")
    try:
        raw = base64.b64decode(src.split(",", 1)[1])
        out = await asyncio.get_running_loop().run_in_executor(
            None, lambda: upscale_bytes(raw, req.model, req.tile))
    except InferenceUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    except ModelError as e:
        raise HTTPException(status_code=502, detail=str(e))
    except httpx.HTTPError as e:   # model download transport failure
        raise HTTPException(status_code=502, detail=f"model download failed: {e}")
    except (ValueError, OSError) as e:   # UnidentifiedImageError is an OSError
        raise HTTPException(status_code=400, detail=f"invalid image: {e}")

    img = Image.open(io.BytesIO(out))
    from ..inference import INFERENCE_MODELS
    factor = INFERENCE_MODELS[req.model]["scale"]
    dataurl = "data:image/png;base64," + base64.b64encode(out).decode()
    entry = asset_store.save_dataurl(
        dataurl, kind="upscale",
        meta={"source_asset": req.asset_url, "model": req.model,
              "scale": factor, "width": img.size[0], "height": img.size[1]})
    logger.info("agent/upscale model=%s %dx%d -> %dx%d", req.model,
                img.size[0] // factor, img.size[1] // factor,
                img.size[0], img.size[1])
    return {"asset_id": entry["asset_id"],
            "url": asset_store.url_for(entry["asset_id"]),
            "width": img.size[0], "height": img.size[1],
            "model": req.model}


# Local WD14 tagger (optional onnxruntime; no SwarmUI needed) — M1-T1

@router.get("/doctor")
async def agent_doctor():
    """Install/upgrade checkup (M2-T4): python, dependencies, fonts, data
    dirs, SwarmUI/LLM/tagger status — structured report + per-item fix
    commands. Read-only; the M2-T1 first-run panel consumes this."""
    from ..doctor import run_doctor
    return await asyncio.get_running_loop().run_in_executor(
        None, lambda: run_doctor(probe_network=True, timeout=3.0))


@router.get("/tagger/models")
async def list_tagger_models():
    """WD14 tagger model catalog + per-model resolution status (own data dir
    / external dir like kohya's downloads / downloadable) + onnxruntime
    availability. Pure metadata — never triggers a download."""
    from ..tagger import list_models
    return list_models()


class TaggerRequest(BaseModel):
    image: str                         # /api/assets/file/... or data: URL
    model: str = "wd-convnext-v3"
    general_threshold: float = 0.35
    character_threshold: float = 0.35


@router.post("/tagger/tag")
async def tagger_tag_image(req: TaggerRequest):
    """Raw WD14 tags for one image (M1-T2's engine path and the QC loop's
    primitive). Read-only analysis — never writes assets or project JSON."""
    from ..tagger import (ModelError, TaggerUnavailable, available,
                          _install_hint, tag_image)
    if not available():
        raise HTTPException(status_code=503, detail=_install_hint())
    src = _ref_to_dataurl(req.image)
    if not src:
        raise HTTPException(status_code=400,
                            detail="image must be an asset URL or data: URL")
    try:
        raw = base64.b64decode(src.split(",", 1)[1])
        result = await asyncio.get_running_loop().run_in_executor(
            None, lambda: tag_image(raw, req.model, req.general_threshold,
                                    req.character_threshold))
    except TaggerUnavailable as e:
        raise HTTPException(status_code=503, detail=str(e))
    except ModelError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except httpx.HTTPError as e:   # model download transport failure
        raise HTTPException(status_code=502, detail=f"model download failed: {e}")
    except (ValueError, OSError) as e:   # UnidentifiedImageError is an OSError
        raise HTTPException(status_code=400, detail=f"invalid image: {e}")
    return result


# Consistency drift QC (M1-T5) — pure read analysis over imaged panels

_COLOR_HINTS = ("hair", "eye", "eyes")   # missing hair/eye tags rank first


def _jaccard(a: set, b: set) -> float:
    union = a | b
    return (len(a & b) / len(union)) if union else 1.0


@router.post("/projects/{project_id}/qc/consistency")
async def qc_consistency(project_id: str):
    """Consistency drift QC (M1-T5): tag every imaged panel that names a
    character holding cached ``reference_tags`` (from extract-appearance's
    wd14 path), score Jaccard(reference, panel tags) and list missing
    reference tags (hair/eye first). PURE READ — never modifies the project
    or assets; run it after a generation batch and regenerate flagged
    panels. Panels/characters without reference tags are skipped, not
    guessed."""
    from ..tagger import (ModelError, TaggerUnavailable, available,
                          _install_hint, tag_image)
    if not available():
        raise HTTPException(status_code=503, detail=_install_hint())
    project = _load_or_404(project_id)

    from .characters import _load_characters
    ref_by_name = {}
    for c in _load_characters():
        name = (c.get("name") or "").strip().lower()
        if name and c.get("reference_tags"):
            ref_by_name[name] = list(c["reference_tags"])

    reports: List[Dict[str, Any]] = []
    skipped: List[Dict[str, str]] = []
    checked = 0
    for panel in project.get("panels", []):
        if not panel.get("image") or not panel.get("characters"):
            continue
        names = [n for n in panel["characters"]
                 if (n or "").strip().lower() in ref_by_name]
        if not names:
            continue
        src = _ref_to_dataurl(panel["image"])
        if not src:
            # distinguishable from "checked and clean" (review P2)
            skipped.append({"panel_id": panel["id"],
                            "reason": "image unresolvable (asset missing?"})
            continue
        try:
            raw = base64.b64decode(src.split(",", 1)[1])
            tags_result = await asyncio.get_running_loop().run_in_executor(
                None, lambda: tag_image(raw))
        except TaggerUnavailable as e:
            raise HTTPException(status_code=503, detail=str(e))
        except (ModelError, ValueError, OSError) as e:
            skipped.append({"panel_id": panel["id"],
                            "reason": f"untaggable: {type(e).__name__}"})
            continue   # unreadable art: skip the panel, keep the report going
        checked += 1
        panel_tags = {t["tag"] for t in tags_result.get("general") or []}
        for name in names:
            ref = set(ref_by_name[name.strip().lower()])
            missing = sorted(ref - panel_tags,
                             key=lambda t: (0 if any(h in t for h in
                                                     _COLOR_HINTS) else 1, t))
            reports.append({
                "panel_id": panel["id"],
                "character": name,
                "score": round(_jaccard(ref, panel_tags), 3),
                "missing": missing,
                "panel_image": panel["image"],
            })
    return {"reports": reports, "panels_checked": checked, "skipped": skipped,
            "model": "wd-convnext-v3"}


class AgentExportRequest(BaseModel):
    project_id: str
    format: str = "both"       # pdf | zip | both
    scale: float = 2.0
    page_numbers: bool = False # stamp page numbers (cover stays unnumbered)


@router.post("/export")
async def agent_export(req: AgentExportRequest):
    project = _load_or_404(req.project_id)
    pages = project.get("composerPages") or []
    if not pages:
        raise HTTPException(status_code=400,
                            detail="project has no composer pages; build pages first")
    if req.format not in ("pdf", "zip", "both"):
        raise HTTPException(status_code=400, detail="format must be pdf|zip|both")
    fmt = req.format
    base_name = f"manga_{req.project_id[:8]}_{time.strftime('%Y%m%d_%H%M%S')}"
    result = export_pages(pages, fmt, min(8.0, max(0.5, req.scale)),
                          _resolver, _exports_dir(), base_name,
                          page_numbers=req.page_numbers)
    logger.info("agent/export project=%s fmt=%s base=%s", req.project_id, fmt,
                base_name)
    return result
