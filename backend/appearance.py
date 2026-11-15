# -*- coding: utf-8 -*-
"""外貌提取的草稿组装（M1-T2）：provider 输出 → appearance 草稿文本。

纯逻辑、无 IO——两个 provider（wd14 tags / vision LLM）都汇聚到这里。
草稿确认制：端点默认只返回草稿不落库（D 节红线 4——手写 appearance
永不被静默覆盖）；rating/explicit 类 tag 默认剔除（E 节红线 5）。
"""
from typing import Any, Dict, List, Optional

# WD14 rating heads: the safe ones are excluded from prompt blocks entirely
# unless explicitly enabled — general/sensitive/questionable/explicit carry
# no appearance information.
RATING_TAGS_EXCLUDED = {"general", "sensitive", "questionable", "explicit"}

# plan E-5: "rating/explicit tags default OUT of prompt blocks" — the rating
# HEADS alone don't cover explicit danbooru GENERAL tags (nude, nipples...)
# which would otherwise be injected into every panel of that character.
NSFW_GENERAL_EXCLUDED = {
    "nude", "naked", "nsfw", "topless", "bottomless", "nipples", "penis",
    "vagina", "cum", "sex", "pussy", "bondage", "fellatio", "censored",
    "mosaic censoring", "pregnant", "underboob", "areolae",
}

MAX_DRAFT_TAGS = 30

VISION_APPEARANCE_SYSTEM = (
    "You are a character designer writing a reusable prompt block for an "
    "image-generation pipeline. Describe ONLY what is visible: hair (style, "
    "length, color), eye color, clothing/outfit, body type, apparent age "
    "range, and any permanent physical traits (horns, tail, glasses...). "
    "3-6 short English sentences, comma-friendly prose. STRICTLY FORBIDDEN: "
    "character names, story/backstory words, emotions, actions, scene "
    "descriptions, camera talk, image quality words. Do not begin with "
    "'The character' — start directly with the hair."
)


def draft_from_tags(tags_result: Dict[str, Any],
                    general_threshold: Optional[float] = None,
                    max_tags: int = MAX_DRAFT_TAGS,
                    exclude_rating: bool = True,
                    exclude_nsfw: bool = True) -> Dict[str, Any]:
    """WD14 tag_image() output → {draft, reference_tags}.

    draft: danbooru tag string (score-sorted, rating stripped, top-N) —
    usable as a character prompt block on tag-format models.
    reference_tags: the (capped) general-tag list cached on the character
    record for the M1-T5 consistency QC (Jaccard against generated art)."""
    general: List[Dict[str, Any]] = list(tags_result.get("general") or [])
    if general_threshold is not None:
        general = [t for t in general if t.get("score", 0) >= general_threshold]
    character: List[Dict[str, Any]] = [
        {"tag": t["tag"], "score": t.get("score", 0)}
        for t in (tags_result.get("character") or [])]

    def _clean(tag: str) -> str:
        # keep danbooru spelling (underscores) — it goes verbatim into
        # tag-format prompts
        return tag.strip()

    if exclude_rating:
        general = [t for t in general
                   if t["tag"].lower() not in RATING_TAGS_EXCLUDED]
    if exclude_nsfw:
        general = [t for t in general
                   if t["tag"].lower() not in NSFW_GENERAL_EXCLUDED]
    ref_tags = [_clean(t["tag"]) for t in general[:MAX_DRAFT_TAGS]]
    parts = [_clean(c["tag"]) for c in character[:5]] + ref_tags
    if exclude_rating:
        rating = {k: v for k, v in (tags_result.get("rating") or {}).items()
                  if k.lower() not in RATING_TAGS_EXCLUDED}
    else:
        rating = dict(tags_result.get("rating") or {})
    parts.extend(k for k in sorted(rating) if k not in RATING_TAGS_EXCLUDED)
    seen = set()
    draft = ", ".join(p for p in parts if p and not (p in seen or seen.add(p)))
    return {"draft": draft, "reference_tags": ref_tags, "rating": rating}


def draft_from_vision(text: str) -> str:
    """Vision-LLM reply → cleaned appearance prose (strip markdown fences
    and quote marks; enforce the no-newline compact block)."""
    cleaned = (text or "").strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("markdown"):
            cleaned = cleaned[len("markdown"):]
        cleaned = cleaned.strip()
    cleaned = cleaned.strip('"').strip()
    cleaned = (cleaned.replace("“", '"').replace("”", '"')
               .replace("‘", "'").replace("’", "'"))
    # strip common LLM lead-ins ("Here is the description: ...") — the
    # system prompt forbids them but compliance is not guaranteed
    import re as _re
    cleaned = _re.sub(
        r"^(here(?:'s| is)[^:]{0,40}:\s*)", "", cleaned, flags=_re.I)
    cleaned = cleaned.strip('"').strip()
    cleaned = " ".join(cleaned.split())   # collapse whitespace/newlines
    return cleaned
