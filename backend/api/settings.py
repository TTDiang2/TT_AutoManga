from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
import time

from ..core import config
from ..core.config import is_masked_api_key

router = APIRouter(prefix="/api/settings", tags=["settings"])


class APIConfigUpdate(BaseModel):
    endpoint: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None
    temperature: Optional[float] = None
    max_tokens: Optional[int] = None
    thinking: Optional[bool] = None
    storyboard_system_prompt: Optional[str] = None
    prompt_system_prompt: Optional[str] = None
    tags_system_prompt: Optional[str] = None
    storyboardPresets: Optional[list] = None
    promptPresets: Optional[list] = None


class LoraConfigUpdate(BaseModel):
    name: Optional[str] = None
    weight: Optional[float] = None


class SwarmUIConfigUpdate(BaseModel):
    address: Optional[str] = None
    activePresetId: Optional[str] = None
    presets: Optional[List[Dict[str, Any]]] = None
    currentModel: Optional[str] = None
    currentLoras: Optional[List[Dict[str, Any]]] = None
    currentSteps: Optional[int] = None
    currentCfgScale: Optional[float] = None
    currentWidth: Optional[int] = None
    currentHeight: Optional[int] = None
    currentSamplerName: Optional[str] = None
    promptSuffix: Optional[str] = None


class DefaultSettingsUpdate(BaseModel):
    detailLevel: Optional[int] = None
    autoSaveInterval: Optional[int] = None
    exportQuality: Optional[str] = None


class TaggerConfigUpdate(BaseModel):
    default_provider: Optional[str] = None
    model_dirs: Optional[List[str]] = None
    providers: Optional[List[Dict[str, Any]]] = None   # reserved extension point


class FullSettingsUpdate(BaseModel):
    api: Optional[APIConfigUpdate] = None
    swarmui: Optional[SwarmUIConfigUpdate] = None
    defaults: Optional[DefaultSettingsUpdate] = None
    tagger: Optional[TaggerConfigUpdate] = None
    language: Optional[str] = None


@router.get("/")
async def get_settings(brief: bool = False):
    """Full settings (the UI echo round-trips them). `?brief=1` omits the
    bulky fields (system prompts + presets, ~15 KB) for callers that only
    need configuration facts — e.g. status panels and agents."""
    # The API key is a secret: the GET response only ever carries a masked
    # form. Clients that save settings back unchanged echo the mask, which
    # update_settings recognizes and ignores.
    api = config.settings.api.model_dump()
    api["api_key"] = config.mask_api_key(api["api_key"])
    if brief:
        api = {k: v for k, v in api.items()
               if k not in ("storyboard_system_prompt", "prompt_system_prompt",
                            "tags_system_prompt", "storyboardPresets",
                            "promptPresets")}
        swarmui = {k: v for k, v in config.settings.swarmui.model_dump().items()
                   if k != "presets"}
        return {"api": api, "swarmui": swarmui,
                "defaults": config.settings.defaults.model_dump(),
                "tagger": config.settings.tagger.model_dump(),
                "language": config.settings.language}
    return {
        "api": api,
        "swarmui": config.settings.swarmui.model_dump(),
        "defaults": config.settings.defaults.model_dump(),
        "tagger": config.settings.tagger.model_dump(),
        "language": config.settings.language
    }


@router.post("/")
async def update_settings(update: FullSettingsUpdate):
    try:
        if update.api:
            if update.api.endpoint is not None:
                config.settings.api.endpoint = update.api.endpoint
            if update.api.api_key is not None:
                # skip the mask echoed back by clients that didn't retype
                # the key; an empty string still clears it on purpose
                if not is_masked_api_key(update.api.api_key):
                    config.settings.api.api_key = update.api.api_key
            if update.api.model is not None:
                config.settings.api.model = update.api.model
            if update.api.temperature is not None:
                config.settings.api.temperature = update.api.temperature
            if update.api.max_tokens is not None:
                config.settings.api.max_tokens = update.api.max_tokens
            if update.api.thinking is not None:
                config.settings.api.thinking = update.api.thinking
            if update.api.storyboard_system_prompt is not None:
                config.settings.api.storyboard_system_prompt = update.api.storyboard_system_prompt
            if update.api.prompt_system_prompt is not None:
                config.settings.api.prompt_system_prompt = update.api.prompt_system_prompt
            if update.api.tags_system_prompt is not None:
                config.settings.api.tags_system_prompt = update.api.tags_system_prompt
            if update.api.storyboardPresets is not None:
                config.settings.api.storyboardPresets = update.api.storyboardPresets
            if update.api.promptPresets is not None:
                config.settings.api.promptPresets = update.api.promptPresets
        
        if update.swarmui:
            if update.swarmui.address is not None:
                config.settings.swarmui.address = update.swarmui.address
                # the singleton read its address once at import time; keep it
                # in sync so address changes take effect without a restart
                # (P0-1 review: the old UI generate endpoint used to be the
                # only runtime sync point)
                from ..core.swarmui_client import swarm_client
                swarm_client.update_address(update.swarmui.address)
            if update.swarmui.activePresetId is not None:
                config.settings.swarmui.activePresetId = update.swarmui.activePresetId
            if update.swarmui.presets is not None:
                config.settings.swarmui.presets = update.swarmui.presets
            if update.swarmui.currentModel is not None:
                config.settings.swarmui.currentModel = update.swarmui.currentModel
            if update.swarmui.currentLoras is not None:
                config.settings.swarmui.currentLoras = update.swarmui.currentLoras
            if update.swarmui.currentSteps is not None:
                config.settings.swarmui.currentSteps = update.swarmui.currentSteps
            if update.swarmui.currentCfgScale is not None:
                config.settings.swarmui.currentCfgScale = update.swarmui.currentCfgScale
            if update.swarmui.currentWidth is not None:
                config.settings.swarmui.currentWidth = update.swarmui.currentWidth
            if update.swarmui.currentHeight is not None:
                config.settings.swarmui.currentHeight = update.swarmui.currentHeight
            if update.swarmui.currentSamplerName is not None:
                config.settings.swarmui.currentSamplerName = update.swarmui.currentSamplerName
            if update.swarmui.promptSuffix is not None:
                config.settings.swarmui.promptSuffix = update.swarmui.promptSuffix
        
        if update.defaults:
            if update.defaults.detailLevel is not None:
                config.settings.defaults.detailLevel = update.defaults.detailLevel
            if update.defaults.autoSaveInterval is not None:
                config.settings.defaults.autoSaveInterval = update.defaults.autoSaveInterval
            if update.defaults.exportQuality is not None:
                config.settings.defaults.exportQuality = update.defaults.exportQuality

        if update.tagger:
            if update.tagger.default_provider is not None:
                # a typo here would silently push "auto" onto the llm path;
                # an invalid value is a caller bug — 400 beats silent
                # fallback (review P3)
                if update.tagger.default_provider not in ("wd14", "llm"):
                    raise HTTPException(
                        status_code=400,
                        detail="tagger.default_provider must be wd14|llm")
                config.settings.tagger.default_provider = update.tagger.default_provider
            if update.tagger.model_dirs is not None:
                config.settings.tagger.model_dirs = update.tagger.model_dirs
            if update.tagger.providers is not None:
                config.settings.tagger.providers = update.tagger.providers
        
        if update.language is not None:
            config.settings.language = update.language
        
        config.save_settings(config.settings)
        
        return {"success": True}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/reset")
async def reset_settings():
    try:
        config.settings = config.AppSettings()
        config.save_settings(config.settings)
        return {"success": True}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class TestLLMRequest(BaseModel):
    endpoint: Optional[str] = None
    api_key: Optional[str] = None
    model: Optional[str] = None
    # "text" (default) = plain connectivity; "vision" = send a tiny image as
    # an OpenAI-style content part and report whether the endpoint accepts it
    mode: str = "text"


def _probe_image_dataurl() -> str:
    """64x64 solid-color PNG as a data URL (M1-T3 vision probe)."""
    import base64 as _b64
    import io as _io
    from PIL import Image as _Image
    img = _Image.new("RGB", (64, 64), (200, 60, 60))
    buf = _io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + _b64.b64encode(buf.getvalue()).decode()


@router.post("/test-llm")
async def test_llm(req: TestLLMRequest):
    """Probe the configured OpenAI-compatible LLM endpoint with a tiny chat
    completion. Always answers HTTP 200 with a structured result
    ({connected, model, latency_ms, reply|error, vision_available?}) — a
    wrong endpoint/key must surface as a usable error message, never a 500
    (P0-3 degraded-mode UX). mode="vision" additionally sends a 64x64 image
    as a content part: a text-only endpoint typically rejects it, which the
    UI surfaces as the third status light's "off" state — a failed probe is
    a normal result, not a bug. Errors are sanitized: the stored API key
    never appears in the message."""
    from ..core.openai_client import client as llm

    if req.mode not in ("text", "vision"):
        raise HTTPException(status_code=400, detail="mode must be text|vision")

    llm.reload_from_settings()
    # the probe overrides the singleton for its own request; restore
    # afterwards so the shared client is never left with test values
    # (every consumer reloads today, but relying on that is fragile)
    saved = (llm.endpoint, llm.api_key, llm.model)
    try:
        if req.endpoint:
            llm.update_config(endpoint=req.endpoint)
        # the frontend echoes the masked key from GET /api/settings/; only a
        # freshly typed key overrides the stored one
        if req.api_key is not None and not is_masked_api_key(req.api_key):
            llm.update_config(api_key=req.api_key)
        if req.model:
            llm.update_config(model=req.model)

        if not llm.api_key:
            return {"connected": False, "model": llm.model or "",
                    "error": "no api_key configured — set it in Settings first",
                    "vision_available": None, "latency_ms": 0}

        started = time.monotonic()
        if req.mode == "vision":
            messages = [{"role": "user", "content": [
                {"type": "text", "text": "Reply with the single word: pong"},
                {"type": "image_url",
                 "image_url": {"url": _probe_image_dataurl()}},
            ]}]
        else:
            messages = [{"role": "user",
                         "content": "Reply with the single word: pong"}]
        try:
            result = await llm.chat_completion(messages, temperature=0)
            content = ""
            try:
                content = (result.get("choices") or [{}])[0].get(
                    "message", {}).get("content") or ""
            except Exception:
                pass
            if req.mode == "vision":
                config.settings.last_vision_probe = True
                config.save_settings(config.settings)
            return {"connected": True, "model": llm.model or "",
                    "reply": content.strip()[:80],
                    "vision_available": True if req.mode == "vision" else None,
                    "latency_ms": int((time.monotonic() - started) * 1000)}
        except Exception as e:
            msg = str(e)
            if llm.api_key and llm.api_key in msg:
                msg = msg.replace(llm.api_key, "****")
            vision_available = None
            if req.mode == "vision":
                # a rejection OF THE IMAGE FORMAT is a meaningful "no vision"
                # answer; a transport failure leaves the question open (None)
                lower = msg.lower()
                is_rejection = any(
                    k in lower for k in ("image", "content part", "multimodal",
                                         "vision", "invalid content", "400"))
                vision_available = False if is_rejection else None
                if vision_available is False:
                    config.settings.last_vision_probe = False
                    config.save_settings(config.settings)
            return {"connected": False,
                    "model": llm.model or "",
                    "error": msg[:300],
                    "vision_available": vision_available,
                    "latency_ms": int((time.monotonic() - started) * 1000)}
    finally:
        llm.endpoint, llm.api_key, llm.model = saved
