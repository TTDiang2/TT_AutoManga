import httpx
import logging
from typing import Optional, Dict, Any
from ..core.config import settings

logger = logging.getLogger(__name__)


class OpenAIClient:
    def __init__(self):
        self.reload_from_settings()

    def reload_from_settings(self):
        self.endpoint = settings.api.endpoint
        self.api_key = settings.api.api_key
        self.model = settings.api.model
        self.temperature = settings.api.temperature
        self.max_tokens = settings.api.max_tokens
        self.thinking = settings.api.thinking
        self.storyboard_system_prompt = settings.api.storyboard_system_prompt
        self.prompt_system_prompt = settings.api.prompt_system_prompt
        self.tags_system_prompt = settings.api.tags_system_prompt

    def update_config(self, endpoint: str = None, api_key: str = None, 
                     model: str = None, temperature: float = None, 
                     max_tokens: int = None, thinking: bool = None):
        if endpoint:
            self.endpoint = endpoint
        if api_key is not None:
            self.api_key = api_key
        if model:
            self.model = model
        if temperature is not None:
            self.temperature = temperature
        if max_tokens:
            self.max_tokens = max_tokens
        if thinking is not None:
            self.thinking = thinking

    async def chat_completion(self, messages: list, temperature: float = None, system_prompt: str = None) -> Dict[str, Any]:
        temp = temperature if temperature is not None else self.temperature
        
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        
        all_messages = []
        if system_prompt:
            all_messages.append({"role": "system", "content": system_prompt})
        all_messages.extend(messages)
        
        payload: Dict[str, Any] = {
            "messages": all_messages,
        }
        
        if temp and temp > 0:
            payload["temperature"] = temp
        
        if self.max_tokens and self.max_tokens > 0:
            payload["max_tokens"] = min(self.max_tokens, 8192)
        
        if self.model:
            payload["model"] = self.model
        
        url = f"{self.endpoint}/chat/completions"
        logger.info(
            "openai.chat_completion url=%s model=%s msgs=%d max_tokens=%d",
            url,
            self.model or "<none>",
            len(all_messages),
            payload.get("max_tokens", 0),
        )
        
        try:
            async with httpx.AsyncClient(timeout=300.0, trust_env=False, http2=False) as http_client:
                response = await http_client.post(
                    url,
                    headers=headers,
                    json=payload
                )
        except httpx.HTTPError as e:
            logger.exception("openai.chat_completion transport error url=%s: %s", url, e)
            raise
        
        logger.info(
            "openai.chat_completion response status=%d url=%s",
            response.status_code,
            url,
        )
        
        if response.status_code != 200:
            error_text = response.text[:500] if response.text else ""
            logger.error(
                "openai.chat_completion non-200 status=%d body=%s",
                response.status_code,
                error_text,
            )
            raise Exception(f"API Error {response.status_code}: {error_text}")
        
        return response.json()

    async def generate_storyboard(self, text: str, detail_level: int,
                                  bible: Optional[str] = None) -> Dict[str, Any]:
        detail_prompts = {
            1: "Provide a very abstract summary with only 1-2 key scenes.",
            2: "Provide a brief summary with 3-4 main scenes.",
            3: "Provide a balanced breakdown with 5-6 key scenes.",
            4: "Provide a detailed breakdown with 7-8 scenes including character interactions.",
            5: "Provide a highly detailed breakdown with 10+ scenes, including specific actions, emotions, and dialogues."
        }

        prompt = f"""{detail_prompts.get(detail_level, detail_prompts[3])}

Return ONLY a JSON array with this exact structure (no other text):
[
  {{"id": "panel_1", "scene": "scene description", "characters": ["char1", "char2"], "dialogue": "optional dialogue", "shot": "wide|medium|close-up|extreme-close-up|splash", "composition": "optional preset id (e.g. duo-face-to-face, solo-wide; only if it fits the scene)"}},
  ...
]

Rules: one panel = one illustrated moment (never a montage). Multi-character
panels should name a fitting composition preset id (face-to-face
conversations, chases, embraces). Novel text:
{text}
"""

        messages = [{"role": "user", "content": prompt}]

        from ..prompting import bible_system_suffix
        system = self.storyboard_system_prompt + bible_system_suffix(bible)
        try:
            result = await self.chat_completion(messages, system_prompt=system)
            
            content = result["choices"][0]["message"]["content"]
            import json
            import re
            
            json_match = re.search(r'\[[\s\S]*\]', content)
            if json_match:
                panels = json.loads(json_match.group())
            else:
                panels = []
            
            return {"panels": panels}
        except Exception as e:
            return {"panels": [], "error": str(e)}

    async def generate_outline(self, text: str, detail_level: int,
                               bible: Optional[str] = None) -> Dict[str, Any]:
        """E-8 outline step: scene-level summary (one sentence + characters
        per scene) for human/agent confirmation BEFORE panel expansion."""
        detail_prompts = {
            1: "Extract 1-2 key scenes.",
            2: "Extract 3-4 main scenes.",
            3: "Extract 5-6 key scenes.",
            4: "Extract 7-8 scenes including character interactions.",
            5: "Extract 10+ scenes, including specific actions and emotions.",
        }
        prompt = f"""{detail_prompts.get(detail_level, detail_prompts[3])}

Return ONLY a JSON array of scene outlines (no other text):
[
  {{"scene": "one-sentence scene summary", "characters": ["char1", "char2"]}},
  ...
]

Novel text:
{text}
"""
        messages = [{"role": "user", "content": prompt}]
        from ..prompting import bible_system_suffix
        system = self.storyboard_system_prompt + bible_system_suffix(bible)
        try:
            result = await self.chat_completion(messages, system_prompt=system)
            import json as _json
            import re as _re
            content = result["choices"][0]["message"]["content"]
            m = _re.search(r'\[[\s\S]*\]', content)
            return {"outline": _json.loads(m.group()) if m else []}
        except Exception as e:
            return {"outline": [], "error": str(e)}

    async def expand_outline(self, outline: list,
                             bible: Optional[str] = None) -> Dict[str, Any]:
        """E-8 expand step: confirmed scene outlines -> full storyboard
        panels (same schema as generate_storyboard)."""
        import json as _json
        import re as _re
        prompt = f"""Expand each scene outline into exactly one storyboard
panel (ONE illustrated moment per panel — never a montage or comic page).

Return ONLY a JSON array with this exact structure (no other text):
[
  {{"id": "panel_1", "scene": "scene description", "characters": ["char1", "char2"], "dialogue": "optional dialogue", "shot": "wide|medium|close-up|extreme-close-up|splash", "composition": "optional preset id (e.g. duo-face-to-face, solo-wide)"}},
  ...
]

Scene outlines to expand (keep order, one panel per scene):
{_json.dumps(outline, ensure_ascii=False)}
"""
        messages = [{"role": "user", "content": prompt}]
        from ..prompting import bible_system_suffix
        system = self.storyboard_system_prompt + bible_system_suffix(bible)
        try:
            result = await self.chat_completion(messages, system_prompt=system)
            content = result["choices"][0]["message"]["content"]
            m = _re.search(r'\[[\s\S]*\]', content)
            return {"panels": _json.loads(m.group()) if m else []}
        except Exception as e:
            return {"panels": [], "error": str(e)}

    async def vision_appearance(self, image_dataurl: str,
                                hint: str = "") -> Dict[str, Any]:
        """M1-T2 llm path: one reference image → English appearance block.
        Sends OpenAI-style image content parts; text-only endpoints reject
        these with a 4xx, which the caller surfaces as "endpoint does not
        support vision — use the wd14 provider"."""
        from ..appearance import VISION_APPEARANCE_SYSTEM
        prompt = ("Describe this character's appearance for a reusable "
                  "prompt block.")
        if hint:
            prompt += f" Additional context: {hint}"
        content = [
            {"type": "text", "text": prompt},
            {"type": "image_url", "image_url": {"url": image_dataurl}},
        ]
        messages = [{"role": "user", "content": content}]
        try:
            result = await self.chat_completion(messages, temperature=0.3,
                                                system_prompt=VISION_APPEARANCE_SYSTEM)
            return {"appearance": result["choices"][0]["message"]["content"]}
        except Exception as e:
            return {"error": str(e)}

    async def enhance_prompt(self, scene_description: str, mode: str,
                             bible: Optional[str] = None) -> Dict[str, Any]:
        if mode == "turbo":
            system = self.prompt_system_prompt
            prompt_text = f"""Enhance this scene description for AI image generation. Make it more vivid and detailed while maintaining the core elements.

Scene: {scene_description}

Return ONLY the enhanced prompt (no other text):"""
        else:
            system = self.tags_system_prompt
            prompt_text = f"""Convert this scene description into comma-separated SDXL tags with quality and style modifiers. Include (1.0) weight for important elements.

Scene: {scene_description}

Return ONLY the tags (no other text):"""

        messages = [{"role": "user", "content": prompt_text}]

        from ..prompting import bible_system_suffix
        system = system + bible_system_suffix(bible)
        try:
            result = await self.chat_completion(messages, temperature=0.8, system_prompt=system)
            
            enhanced = result["choices"][0]["message"]["content"].strip()
            
            return {"enhanced_prompt": enhanced, "mode": mode}
        except Exception as e:
            return {"enhanced_prompt": "", "error": str(e), "mode": mode}


client = OpenAIClient()
