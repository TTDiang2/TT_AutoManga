"""Page assembly for the agent pipeline: template → page, slot filling,
auto dialogue bubbles. Deterministic, no LLM calls (the agent writes the
story; this module only lays it out)."""
import re
import uuid
from typing import Any, Dict, List, Tuple

ROW_BUCKET = 5.0    # % of page height; slots whose y falls in the same
                    # bucket are treated as one row for reading order

# "Name：台词" names the speaker when Name matches a panel character
# (prevents ordinary colons like "时间：下午" from being misread).
SPEAKER_RE = re.compile("^\s*([^:：\n]{1,24}?)\s*[:：]\s*(.+)$")


def split_speaker(line, characters):
    """Split a dialogue line into (speaker-or-None, clean text)."""
    m = SPEAKER_RE.match(line)
    if m and characters:
        name = m.group(1).strip()
        for c in characters:
            if c and c.casefold() == name.casefold():
                return c, m.group(2).strip()
    return None, line


def split_dialogue(text: str, max_bubbles: int = 3) -> List[str]:
    """Split a panel's dialogue into bubble lines by newline and sentence
    punctuation, capped at max_bubbles (overflow merges into the last).
    Ellipsis runs (……/...) only break at the END of the run."""
    if not text or not text.strip():
        return []
    raw = [s.strip() for s in re.split(r"[\n]+", text) if s.strip()]
    out: List[str] = []
    for seg in raw:
        parts = [p for p in re.split(r"(?<=[。！？!?])(?!…)|(?<=…)(?!…)", seg)
                 if p.strip()]
        out.extend(parts)
    if len(out) > max_bubbles:
        out = out[: max_bubbles - 1] + ["".join(out[max_bubbles - 1:])]
    return out


def classify_bubble(text: str) -> str:
    """Auto-assembled dialogue is ALWAYS a plain speech balloon. Shout stars,
    whisper dashes and narration boxes are deliberate stylistic accents —
    sprinkling them on every exclamation line devalues them; add them via an
    element PATCH on the few lines that truly carry the beat."""
    return "speech"


def build_page(spec: dict, project: dict) -> Tuple[dict, List[str]]:
    """spec: {template, name, panel_ids, reading, bubbles, dynamic}.
    Returns (page, warnings); does not persist."""
    warnings: List[str] = []
    template_ref = spec.get("template") or {}
    elements, width, height = _resolve_template(template_ref, warnings)
    # templates may declare their intended fill order (see fill slots below);
    # the request spec can override with its own fill_by_array flag
    fill_by_array = bool(template_ref.get("fill_by_array")) \
        or bool(spec.get("fill_by_array"))
    if template_ref.get("kind") == "builtin" and not fill_by_array:
        from .composer_builtins import get_template
        _t = get_template(template_ref.get("id", ""))
        if _t and _t.get("fill_by_array"):
            fill_by_array = True
    page = {"id": uuid.uuid4().hex, "name": spec.get("name") or "page",
            "templateId": (spec.get("template") or {}).get("id", ""),
            "width": width, "height": height, "order": 0, "elements": elements}
    for i, el in enumerate(page["elements"]):
        el.setdefault("id", uuid.uuid4().hex)
        el["zIndex"] = i
        el.setdefault("locked", False)
        el.setdefault("visible", True)

    panels = {p.get("id"): p for p in project.get("panels", [])}
    reading = spec.get("reading", "rtl")
    panel_ids = spec.get("panel_ids") or []

    # --- fill slots in reading order ---
    slots = [e for e in page["elements"] if e.get("type") == "image-slot"]
    if fill_by_array:
        # templates that declare their intended fill order as the element
        # array order (legacy transcriptions: the /api/layouts frontend
        # filled p1..pn exactly in array order, so migrated panel_ids map
        # to the same picture; dyn-hero-3's labels encode hero-first)
        pass
    else:
        slots.sort(key=lambda e: (round(e["y"] / ROW_BUCKET),
                                  e["x"] if reading == "ltr" else -e["x"]))
        _warn_slot_order_trap(slots, warnings)

    if spec.get("dynamic"):
        _apply_dynamic_corners([e for e in page["elements"]
                                if e.get("type") == "image-slot"])

    if len(panel_ids) > len(slots):
        warnings.append(f"{len(panel_ids) - len(slots)} panel(s) not placed: "
                        f"template has only {len(slots)} slots")
    for slot, pid in zip(slots, panel_ids):
        panel = panels.get(pid)
        if not panel:
            warnings.append(f"panel {pid} not found")
            continue
        if not panel.get("image"):
            warnings.append(f"panel {pid} has no image; slot kept empty")
            continue
        slot["type"] = "image"
        slot["src"] = panel["image"]

    # --- auto bubbles ---
    if (spec.get("bubbles") or {}).get("mode", "auto") != "none":
        z = max((e.get("zIndex", 0) for e in page["elements"]), default=0) + 1
        for slot, pid in zip(slots, panel_ids):
            panel = panels.get(pid)
            if not panel:
                continue
            lines = split_dialogue(panel.get("dialogue") or "")
            parsed = [split_speaker(l, panel.get("characters") or [])
                      for l in lines]
            speakers = list(dict.fromkeys(sp for sp, _ in parsed if sp))
            for j, (speaker, clean) in enumerate(parsed):
                el = _make_bubble(clean, slot, page, j,
                                  (spec.get("bubbles") or {}),
                                  shot=panel.get("shot"))
                if el:
                    if speaker:
                        el["speaker"] = speaker
                        # two speakers in one panel: point each one's tail a
                        # different way so the reader can tell them apart
                        # (heuristic — PATCH tailPosition after preview if the
                        # characters stand the other way around)
                        if len(speakers) >= 2:
                            first = speakers[0]
                            el["tailPosition"] = "left" if speaker == first else "right"
                    el["zIndex"] = z
                    z += 1
                    page["elements"].append(el)
    return page, warnings


def _warn_slot_order_trap(slots: List[dict], warnings: List[str]) -> None:
    """SKILL §13 slot-order trap: the fill sort buckets by round(y/5) — two
    columns of one slanted band have different bbox y and can fall into
    different buckets, swapping their panels. Detect suspect pairs (heavily
    overlapping vertical spans, different buckets) and WARN instead of
    reordering on our own: the author permutes panel_ids to compensate."""
    for i, a in enumerate(slots):
        ay0, ay1 = a["y"], a["y"] + a["height"]
        for b in slots[i + 1:]:
            by0, by1 = b["y"], b["y"] + b["height"]
            overlap = min(ay1, by1) - max(ay0, by0)
            if overlap <= 0:
                continue
            shorter = min(a["height"], b["height"])
            if shorter > 0 and overlap / shorter >= 0.6 \
                    and round(a["y"] / ROW_BUCKET) != round(b["y"] / ROW_BUCKET):
                warnings.append(
                    f"slot order trap suspected: slots {a.get('label')}/{b.get('label')} "
                    f"share a slanted band but sort into different row buckets — "
                    f"verify panel order (permute panel_ids if swapped)")
                return


def _apply_dynamic_corners(slots: List[dict]) -> None:
    """Cinematic lean as ONE deliberate gesture, not per-slot randomness:
    every non-hero slot gets the same mild keystone (top corners inset by the
    same amount), so the page reads as a single camera tilt. Note a data-model
    limit: corner values are 0-100 % of each element's own box, so slanted
    edges shared between two frames can never stay perfectly parallel — for
    truly parallel dividers use rectangular templates (the novelai-style
    'dividers are uniform lines' look) or set corners by hand on frames whose
    ART has a matching perspective. Slant serves the content, never the
    reverse. The hero (largest area) stays rectangular."""
    if not slots:
        return
    d = 2.5
    pattern = {"tl": (d, 0), "tr": (100 - d, 0),
               "br": (100, 100), "bl": (0, 100)}
    hero = max(slots, key=lambda e: e["width"] * e["height"])
    for slot in slots:
        if slot is hero or slot.get("corners"):
            continue
        slot["corners"] = {k: {"x": v[0], "y": v[1]} for k, v in pattern.items()}


def _make_bubble(text: str, slot: dict, page: dict, seq: int,
                 opts: dict, shot: str = None) -> dict:
    fs = opts.get("fontSize", 14)
    pad = 10
    fw, fh = slot["width"], slot["height"]
    vertical = bool(opts.get("vertical", True))
    bt = classify_bubble(text)
    close = shot in ("close-up", "extreme-close-up")
    if vertical:
        # Vertical layout: tight columns run top-to-bottom, right-to-left.
        # Metrics mirror render/vtext.py (CHAR_ADV 1.06 / COL_ADV 1.14) so the
        # box the assembler picks matches what the renderer actually draws.
        # Lettering floor: every column must carry >=5 glyphs, so the column
        # count is floor(n/5) (capped at 4) and the box is sized to hold the
        # resulting per-column length whole. Close-ups get a shorter balloon
        # (half slot height) so it doesn't cover the face filling the frame.
        from .render.vtext import CHAR_ADV, COL_ADV
        n = len(text)
        # close-ups stay slimmer (max 2 columns) so the balloon doesn't cover
        # the face that fills the frame; normal panels cap at 4 columns
        n_cols = max(1, min(n // 5, 2 if close else 4))
        chars_per_col = max(2, -(-n // n_cols))
        bh_px = min(chars_per_col * fs * CHAR_ADV + 2 * pad,
                    fh * page["height"] * (0.5 if close else 0.9))
        col_cap = max(1, int((bh_px - 2 * pad) // (fs * CHAR_ADV)))
        n_cols = max(1, -(-n // col_cap))
        bw_px = n_cols * fs * COL_ADV + 2 * pad
    else:
        # Horizontal: rows of chars sized by bubble width.
        bw_px = min(fw * page["width"] * 0.8, 0.30 * page["width"])
        cpl = max(4, int((bw_px - 2 * pad) / max(1.0, fs)))
        n_lines = -(-len(text) // cpl)                 # ceil
        bh_px = n_lines * fs * 1.4 + 2 * pad
    # Assembled bubbles are sized tight to the text block; ellipse/star shapes
    # need headroom or the renderer's shape-fit check would shrink the font.
    # shout/narration keys stay for bubbles those types via PATCH later —
    # assembly itself now only ever emits speech.
    headroom = {"shout": 1.45, "narration": 1.05}.get(bt, 1.3)
    bh_px *= headroom
    if vertical:
        bw_px *= headroom
    # close-ups have no room for wide balloons
    width_cap = fw * (0.6 if shot in ("close-up", "extreme-close-up") else 0.95)
    bw = min(bw_px / page["width"] * 100, width_cap)
    bh = min(bh_px / page["height"] * 100, 40.0)
    x = slot["x"] + fw * 0.05 + (seq % 2) * (bw + 1.0)
    y = slot["y"] + fh * 0.04 + seq * (bh + 2.0)
    x = max(1.0, min(x, 99.0 - bw))
    y = max(1.0, min(y, 99.0 - bh))
    # tailPosition quirk (frontend parity): 'top' renders a triangle BELOW the
    # bubble's bottom edge pointing down — toward the character in the panel.
    return {"id": uuid.uuid4().hex, "type": "bubble",
            "bubbleType": bt, "text": text,
            "direction": "vertical" if vertical else "horizontal",
            "fontSize": fs, "backgroundColor": "#ffffff", "borderColor": "#000000",
            "tailPosition": "top",
            "x": round(x, 2), "y": round(y, 2),
            "width": round(bw, 2), "height": round(bh, 2),
            "rotation": 0, "locked": False, "visible": True}


def _resolve_template(ref: dict, warnings: List[str]) -> Tuple[List[dict], int, int]:
    kind = ref.get("kind", "builtin")
    if kind == "builtin":
        from .composer_builtins import get_template
        t = get_template(ref.get("id", ""))
        if not t:
            raise ValueError(f"builtin template not found: {ref.get('id')}")
        return [dict(e) for e in t["elements"]], t["width"], t["height"]
    if kind == "user":
        from .api.composer_templates import _load
        t = next((x for x in _load() if x.get("id") == ref.get("id")), None)
        if not t:
            raise ValueError(f"user template not found: {ref.get('id')}")
        return [dict(e) for e in t["elements"]], t.get("width", 600), t.get("height", 900)
    if kind == "rows":
        from .composer_builtins import gen_rows
        els = gen_rows(ref.get("rows", [1]), ref.get("margin", 2), ref.get("gap", 2))
        return els, 600, 900
    if kind == "custom":
        return [dict(e) for e in ref.get("elements", [])], \
            ref.get("width", 600), ref.get("height", 900)
    raise ValueError(f"unknown template kind: {kind}")
