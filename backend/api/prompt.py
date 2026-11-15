from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import List, Optional
import logging
from ..core.openai_client import client
from ..core.config import is_masked_api_key
from ..prompting import bible_text
from ..storage.manager import storage, InvalidProjectIdError

router = APIRouter(prefix="/api/prompt", tags=["prompt"])

logger = logging.getLogger(__name__)


class EnhanceRequest(BaseModel):
    scene_description: str
    mode: str = "turbo"
    endpoint: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None
    project_id: Optional[str] = None   # include the project bible for continuity


class BatchEnhanceRequest(BaseModel):
    scenes: List[str]
    mode: str = "turbo"
    endpoint: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None
    project_id: Optional[str] = None


def _project_bible(project_id: Optional[str]) -> Optional[str]:
    """Bible text for LLM-stage injection (None when no project/no bible)."""
    if not project_id:
        return None
    try:
        project = storage.load_project(project_id)
    except InvalidProjectIdError:
        return None
    bible = bible_text(project or {})
    return bible or None


@router.post("/enhance")
async def enhance_prompt(req: EnhanceRequest):
    if not req.scene_description.strip():
        raise HTTPException(status_code=400, detail="Scene description cannot be empty")
    
    client.reload_from_settings()
    
    if req.endpoint:
        client.update_config(endpoint=req.endpoint)
    # the frontend echoes the masked key from GET /api/settings/; only a
    # freshly typed key overrides the stored one
    if req.api_key is not None and not is_masked_api_key(req.api_key):
        client.update_config(api_key=req.api_key)
    if req.model:
        client.update_config(model=req.model)
    
    logger.info(
        "prompt/enhance mode=%s model=%s endpoint=%s scene_len=%d",
        req.mode,
        req.model or client.model,
        req.endpoint or client.endpoint,
        len(req.scene_description),
    )
    
    try:
        result = await client.enhance_prompt(
            req.scene_description, req.mode,
            bible=_project_bible(req.project_id))
        logger.info(
            "prompt/enhance OK mode=%s out_len=%d",
            req.mode,
            len(result.get("enhanced_prompt") or ""),
        )
        return result
    except Exception as e:
        logger.exception("prompt/enhance failed mode=%s: %s", req.mode, e)
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/batch-enhance")
async def batch_enhance_prompts(req: BatchEnhanceRequest):
    if not req.scenes:
        raise HTTPException(status_code=400, detail="No scenes provided")
    
    client.reload_from_settings()
    
    if req.endpoint:
        client.update_config(endpoint=req.endpoint)
    # the frontend echoes the masked key from GET /api/settings/; only a
    # freshly typed key overrides the stored one
    if req.api_key is not None and not is_masked_api_key(req.api_key):
        client.update_config(api_key=req.api_key)
    if req.model:
        client.update_config(model=req.model)
    
    logger.info(
        "prompt/batch-enhance mode=%s model=%s endpoint=%s count=%d",
        req.mode,
        req.model or client.model,
        req.endpoint or client.endpoint,
        len(req.scenes),
    )
    
    results = []
    bible = _project_bible(req.project_id)
    for scene in req.scenes:
        try:
            result = await client.enhance_prompt(scene, req.mode, bible=bible)
            results.append(result)
        except Exception as e:
            logger.exception("prompt/batch-enhance item failed: %s", e)
            results.append({"error": str(e)})
    
    logger.info("prompt/batch-enhance OK returned=%d", len(results))
    return {"results": results}
