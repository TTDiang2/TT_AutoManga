from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import List, Optional
from pathlib import Path
import json
import logging

from ..core.config import settings  # noqa: F401  (kept: some envs patch settings here)

router = APIRouter(prefix="/api/characters/templates", tags=["character_templates"])

TEMPLATES_FILE = Path(__file__).parent.parent.parent / "data" / "character_templates.json"

TEMPLATES_FILE.parent.mkdir(parents=True, exist_ok=True)

DEFAULT_TEMPLATES = [
    {
        "id": "protagonist",
        "name": "Protagonist",
        "description": "Main hero/heroine of the story",
        "appearance": "young adult, heroic expression, distinctive outfit",
        "isBuiltIn": True,
        "createdAt": "2026-01-01T00:00:00Z"
    },
    {
        "id": "mentor",
        "name": "Mentor Figure",
        "description": "Wise guide or teacher character",
        "appearance": "older, wise expression, formal or traditional clothing",
        "isBuiltIn": True,
        "createdAt": "2026-01-01T00:00:00Z"
    },
    {
        "id": "villain",
        "name": "Villain",
        "description": "Antagonist character",
        "appearance": "menacing expression, dark clothing, dramatic pose",
        "isBuiltIn": True,
        "createdAt": "2026-01-01T00:00:00Z"
    }
]


class CharacterTemplate(BaseModel):
    id: str
    name: str
    description: str
    appearance: Optional[str] = None
    image: Optional[str] = None
    isBuiltIn: bool = False
    createdAt: str


def load_templates() -> List[dict]:
    if TEMPLATES_FILE.exists():
        try:
            with open(TEMPLATES_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logging.warning("character templates file unreadable (%s); using built-ins", e)
    return DEFAULT_TEMPLATES.copy()


def save_templates(templates: List[dict]) -> None:
    with open(TEMPLATES_FILE, "w", encoding="utf-8") as f:
        json.dump(templates, f, indent=2)


@router.get("/")
async def get_templates():
    return load_templates()


@router.post("/")
async def create_template(template: CharacterTemplate):
    templates = load_templates()
    if any(t["id"] == template.id for t in templates):
        raise HTTPException(status_code=400, detail="Template ID already exists")
    templates.append(template.model_dump())
    save_templates(templates)
    return {"success": True, "id": template.id}


@router.delete("/{template_id}")
async def delete_template(template_id: str):
    templates = load_templates()
    for t in templates:
        if t["id"] == template_id:
            if t.get("isBuiltIn"):
                raise HTTPException(status_code=400, detail="Cannot delete built-in templates")
            templates.remove(t)
            save_templates(templates)
            return {"success": True}
    raise HTTPException(status_code=404, detail="Template not found")


class GenerateCharacterImageRequest(BaseModel):
    prompt: str
    negative_prompt: str = ""
    seed: Optional[int] = None
    character_id: str
    project_id: Optional[str] = None


@router.post("/generate-image")
async def generate_character_image(req: GenerateCharacterImageRequest):
    """Character reference sheet — proxied through the agent generation
    pipeline (P0-1) so the sheet registers as a tracked asset with
    reproducible metadata instead of an ephemeral dataURL. Response keeps
    ``{success, image}`` for the existing frontend code (``image`` is now
    a stable asset URL; the frontend stores it verbatim)."""
    from .agent import _do_generate  # lazy: agent imports assets at call time

    payload = {
        "prompt": req.prompt,
        "negative_prompt": req.negative_prompt,
        "seed": req.seed,
        "project_id": req.project_id,
        "apply_to_panel": False,
        "kind": "character",
        # a character reference sheet is model-neutral: no project style /
        # character blocks injected (explicit, so callers get deterministic
        # behavior regardless of the project they pass in)
        "inject_characters": False,
    }
    try:
        out = await _do_generate(payload)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except RuntimeError as e:
        return {"success": False, "error": str(e)}
    asset = out["assets"][0]
    return {"success": True, "image": asset["url"],
            "asset_id": asset["asset_id"],
            "path": asset["url"]}
