from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from pathlib import Path
import asyncio
import base64
import json
import time

router = APIRouter(prefix="/api/characters", tags=["characters"])

CHARACTERS_FILE = Path(__file__).parent.parent.parent / "data" / "characters.json"


class CharacterInput(BaseModel):
    id: str
    name: str
    description: str = ""
    appearance: Optional[str] = None
    image: Optional[str] = None
    sourcePanelIds: List[str] = []
    createdAt: Optional[str] = None
    updatedAt: Optional[str] = None


def _load_characters() -> List[Dict[str, Any]]:
    if CHARACTERS_FILE.exists():
        with open(CHARACTERS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def _save_characters(characters: List[Dict[str, Any]]) -> None:
    CHARACTERS_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(CHARACTERS_FILE, "w", encoding="utf-8") as f:
        json.dump(characters, f, indent=2, ensure_ascii=False)


@router.get("/")
async def list_characters():
    return _load_characters()


@router.post("/")
async def save_characters(characters: List[CharacterInput]):
    _save_characters([c.model_dump() for c in characters])
    return {"success": True}


@router.post("/add")
async def add_character(character: CharacterInput):
    characters = _load_characters()
    characters.append(character.model_dump())
    _save_characters(characters)
    return {"success": True}


@router.patch("/{character_id}")
async def update_character(character_id: str, updates: Dict[str, Any]):
    characters = _load_characters()
    for c in characters:
        if c["id"] == character_id:
            c.update(updates)
            _save_characters(characters)
            return {"success": True}
    raise HTTPException(status_code=404, detail="Character not found")


@router.delete("/{character_id}")
async def delete_character(character_id: str):
    characters = _load_characters()
    characters = [c for c in characters if c["id"] != character_id]
    _save_characters(characters)
    return {"success": True}


class ExtractAppearanceRequest(BaseModel):
    image: str                          # /api/assets/file/... or data: URL
    provider: str = "auto"              # wd14 | llm | auto (auto → settings)
    general_threshold: float = 0.35
    # draft-confirm: the default NEVER touches the stored appearance —
    # a human (or agent) reviews/edits the draft and re-posts with apply
    apply: bool = False


@router.post("/{character_id}/extract-appearance")
async def extract_appearance(character_id: str, req: ExtractAppearanceRequest):
    """Reference image → appearance draft (M1-T2, dual provider).

    wd14: local ONNX tagger → danbooru tag string (rating excluded); also
    caches ``reference_tags`` for the consistency QC (M1-T5).
    llm:  vision chat → English appearance prose (requires a vision-capable
    endpoint; a text-only endpoint errors with a pointer to wd14).
    Draft-confirm: with apply=false (default) nothing is written; the
    response carries the draft + raw evidence for review."""
    from ..core.config import settings
    from ..core.openai_client import client as llm
    from ..tagger import (ModelError, TaggerUnavailable, available,
                          _install_hint)

    provider = req.provider
    if provider not in ("wd14", "llm", "auto"):
        raise HTTPException(status_code=400,
                            detail="provider must be wd14|llm|auto")
    if provider == "auto":
        provider = settings.tagger.default_provider or "wd14"

    characters = _load_characters()
    character = next((c for c in characters if c["id"] == character_id), None)
    if character is None:
        raise HTTPException(status_code=404, detail="Character not found")

    from ..api.agent import _ref_to_dataurl
    dataurl = _ref_to_dataurl(req.image)
    if not dataurl:
        raise HTTPException(status_code=400,
                            detail="image must be an asset URL or data: URL")

    if provider == "wd14":
        import httpx as _httpx
        if not available():
            raise HTTPException(status_code=503, detail=_install_hint())
        from ..tagger import tag_image
        try:
            raw = base64.b64decode(dataurl.split(",", 1)[1])
            tags_result = await asyncio.get_running_loop().run_in_executor(
                None, lambda: tag_image(raw, general_threshold=req.general_threshold))
        except TaggerUnavailable as e:
            raise HTTPException(status_code=503, detail=str(e))
        except ModelError as e:
            raise HTTPException(status_code=400, detail=str(e))
        except _httpx.HTTPError as e:
            raise HTTPException(status_code=502,
                                detail=f"model download failed: {e}")
        except (ValueError, OSError) as e:
            raise HTTPException(status_code=400, detail=f"invalid image: {e}")
        from ..appearance import draft_from_tags
        draft = draft_from_tags(tags_result)
        result: Dict[str, Any] = {
            "provider_used": "wd14",
            "appearance_draft": draft["draft"],
            "reference_tags": draft["reference_tags"],
            "raw_tags": tags_result,
            "applied": False,
        }
    else:   # llm
        import httpx as _httpx
        llm.reload_from_settings()
        if not llm.api_key:
            raise HTTPException(
                status_code=400,
                detail="no api_key configured — set it in Settings, or use "
                       "the wd14 provider (no external service needed)")
        result = await llm.vision_appearance(dataurl)
        if result.get("error"):
            msg = str(result["error"])
            if llm.api_key and llm.api_key in msg:
                msg = msg.replace(llm.api_key, "****")
            # 401/quota are NOT "no vision" — only format rejections are
            lowered = msg.lower()
            if "401" in lowered or "quota" in lowered or "auth" in lowered:
                hint = "check the api_key/quota in Settings"
            else:
                hint = ("if this endpoint does not support vision, use the "
                        "wd14 provider")
            raise HTTPException(status_code=502,
                                detail=f"vision call failed: {msg} — {hint}")
        from ..appearance import draft_from_vision
        result = {
            "provider_used": "llm",
            "appearance_draft": draft_from_vision(result.get("appearance") or ""),
            "reference_tags": None,   # no tag evidence from prose — QC needs wd14
            "raw_tags": None,
            "applied": False,
        }

    if req.apply:
        # red line 4: an empty draft must NEVER overwrite a handwritten
        # appearance (high threshold → 0 tags, or a hallucination-guard LLM
        # reply) — reject instead (review P1)
        if not (result.get("appearance_draft") or "").strip():
            raise HTTPException(
                status_code=400,
                detail="extracted draft is empty — refusing to overwrite the "
                       "stored appearance; adjust the threshold/provider and "
                       "re-extract, or edit the appearance manually")
        character["appearance"] = result["appearance_draft"]
        if result.get("reference_tags"):
            character["reference_tags"] = result["reference_tags"]
        else:
            # switching providers (e.g. wd14 → llm) invalidates the cached
            # tag evidence — QC would compare against stale tags
            character.pop("reference_tags", None)
        character["updatedAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        _save_characters(characters)
        result["applied"] = True
    return result
