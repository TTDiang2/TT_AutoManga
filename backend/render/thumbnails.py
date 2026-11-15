# -*- coding: utf-8 -*-
"""C-1 模板缩略图：按模板几何直接画 slot 矩形/斜切形状 + 槽位编号。

纯几何渲染，不依赖 SwarmUI/资产——27 个 builtin、user 模板、rows 示例
全部可出图；dyn-* 的斜切形状肉眼可辨（corners 四点直接连线）。
"""
import hashlib
import json
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from PIL import Image, ImageDraw

_BG = (246, 245, 242)
_SLOT_FILL = (222, 221, 216)
_SLOT_OUTLINE = (45, 45, 45)
_TEXT = (60, 60, 60)


def _slot_quad(el: dict, W: float, H: float) -> List[Tuple[float, float]]:
    """Element bbox (page %) + corners (% of the element's own box) → page
    pixel polygon. Mirrors the renderer's corners semantics."""
    x = el.get("x", 0) / 100.0 * W
    y = el.get("y", 0) / 100.0 * H
    ew = max(0.0, el.get("width", 0) / 100.0 * W)
    eh = max(0.0, el.get("height", 0) / 100.0 * H)
    c = el.get("corners") or {
        "tl": {"x": 0, "y": 0}, "tr": {"x": 100, "y": 0},
        "br": {"x": 100, "y": 100}, "bl": {"x": 0, "y": 100}}

    def pt(k):
        return (x + c[k]["x"] / 100.0 * ew, y + c[k]["y"] / 100.0 * eh)

    return [pt("tl"), pt("tr"), pt("br"), pt("bl")]


def render_template_thumbnail(template: dict, scale: float = 0.2) -> Image.Image:
    W = max(8, int(round(template.get("width", 600) * scale)))
    H = max(8, int(round(template.get("height", 900) * scale)))
    img = Image.new("RGB", (W, H), _BG)
    d = ImageDraw.Draw(img)
    edge = max(1, round(2.0 * scale))

    n = 0
    for el in template.get("elements", []):
        if el.get("type") != "image-slot":
            continue
        n += 1
        quad = _slot_quad(el, W, H)
        d.polygon(quad, fill=_SLOT_FILL, outline=_SLOT_OUTLINE, width=edge)
        # slot number at the polygon centroid
        cx = sum(p[0] for p in quad) / 4.0
        cy = sum(p[1] for p in quad) / 4.0
        from .fonts import get_font
        font = get_font(max(9, int(round(22 * scale))))
        label = str(n)
        lw = d.textlength(label, font=font)
        asc, desc = font.getmetrics()
        d.text((cx - lw / 2, cy - (asc + desc) / 2), label,
               font=font, fill=_TEXT)
    if n == 0:   # blank template: still show the frame
        d.rectangle([edge, edge, W - edge, H - edge],
                    outline=_SLOT_OUTLINE, width=edge)
    return img


def thumbnail_cache_key(template: dict, scale: float) -> str:
    payload = json.dumps({"t": template.get("elements"), "w": template.get("width"),
                          "h": template.get("height"), "s": round(scale, 3)},
                         sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:24]


def render_to_cache(template: dict, scale: float, cache_dir: Path) -> Path:
    """Render (or reuse) a cached PNG for one template; returns the path.
    Writes via tmp+rename so a concurrent first request can never read a
    half-written PNG."""
    import os
    cache_dir.mkdir(parents=True, exist_ok=True)
    key = thumbnail_cache_key(template, scale)
    path = cache_dir / f"{key}.png"
    if not path.exists():
        img = render_template_thumbnail(template, scale)
        tmp = cache_dir / f".{key}.tmp"
        img.save(tmp, format="PNG")
        os.replace(tmp, path)
    return path
