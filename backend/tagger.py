"""Optional local WD14 tagger — reference image → danbooru tags (M1-T1).

The engine replicates sd-scripts' WD14 ONNX inference exactly (the same
preprocessing koha_ss runs, verified line-by-line against
``sd-scripts/finetune/tag_images_by_wd14_tagger.py``): RGBA composited on
white, BGR channel order, white-padded square, AREA/LANCZOS resize to
448×448, float32 0-255 NHWC. Output probabilities map to CSV label order:
4 rating rows → general → character.

Models are pinned by URL(revision) + SHA-256 in ``TAGGER_MODELS``; the
sha256 values were computed from the user's locally downloaded copies (the
local files ARE the verification baseline). Resolution order:

1. ``data/models/wd14/<model_id>/`` — TT_AutoManga's own (lazy download)
2. ``settings.tagger.model_dirs`` — external directories (kohya_ss's
   ``wd14_tagger_model`` by default), scanned for ``SmilingWolf_*`` subdirs,
   READ-ONLY: kohya itself is never a runtime dependency
3. pinned HuggingFace download (httpx direct, no huggingface_hub)

onnxruntime (+numpy) is an OPTIONAL dependency — same contract as
backend/inference.py: without it every entry point raises
TaggerUnavailable and the API layer answers 503 with an install hint.

Public surface:
    available()              -> bool (onnxruntime importable)
    list_models()            -> manifest summary + per-model status
    tag_image(png_bytes, model_id, general_threshold, character_threshold)
                             -> {general, character, rating}
"""
import csv
import hashlib
import io
import logging
import threading
from pathlib import Path
from typing import Dict, List, Optional

from .core.config import DATA_DIR, settings

logger = logging.getLogger(__name__)

MODELS_DIR = DATA_DIR / "models" / "wd14"
IMAGE_SIZE = 448
# csv category codes (selected_tags.csv `category` column)
_CAT_GENERAL, _CAT_CHARACTER, _CAT_RATING = "0", "4", "9"

TAGGER_MODELS: Dict[str, Dict] = {
    "wd-convnext-v3": {
        "repo": "SmilingWolf/wd-convnext-tagger-v3",
        "revision": "d39e46de298d27340111b64965e20b8185c407e6",
        "description": "WD ConvNeXt tagger v3 — best current accuracy (default, 395 MB)",
        "input_size": IMAGE_SIZE,
        "files": [
            {"name": "model.onnx",
             "bytes": 394990732,
             "sha256": "1b8a7abf13d9b8368267df47501d523789c4aeae66b2296ad98483239dfa32eb"},
            {"name": "selected_tags.csv",
             "bytes": 308468,
             "sha256": "298633d94d0031d2081c0893f29c82eab7f0df00b08483ba8f29d1e979441217"},
        ],
    },
    "wd-convnextv2-v2": {
        "repo": "SmilingWolf/wd-v1-4-convnextv2-tagger-v2",
        "revision": "dbd4dbe553ee51feb3bc745b614fb762080e3912",
        "description": "WD ConvNeXtV2 tagger v2 — smaller/older alternative (388 MB)",
        "input_size": IMAGE_SIZE,
        "files": [
            {"name": "model.onnx",
             "bytes": 388479878,
             "sha256": "e91daa19cd9e8725125b7d70702d1560855fb687f8d8c4218eddaa821f41834a"},
            {"name": "selected_tags.csv",
             "bytes": 253906,
             "sha256": "8c8750600db36233a1b274ac88bd46289e588b338218c2e4c62bbc9f2b516368"},
        ],
    },
}

_LOCK = threading.Lock()
_SESSIONS: Dict[str, "object"] = {}   # model_id -> onnxruntime session


class TaggerUnavailable(Exception):
    """onnxruntime (or numpy) is not installed."""


class ModelError(Exception):
    """Model manifest/download/verification failure."""


def available() -> bool:
    try:
        import onnxruntime  # noqa: F401
        import numpy  # noqa: F401
        return True
    except ImportError:
        return False


def _install_hint() -> str:
    return ("onnxruntime is not installed — "
            "pip install -r backend/requirements-inference.txt")


def _manifest_url(model: Dict, name: str) -> str:
    return (f"https://huggingface.co/{model['repo']}/"
            f"resolve/{model['revision']}/{name}")


def _dir_complete(path: Path, files: List[Dict]) -> bool:
    return all((path / f["name"]).is_file() for f in files)


def _external_model_dir(model_id: str, model: Dict) -> Optional[Path]:
    """Read-only scan of user-configured external dirs (kohya's downloaded
    models live in ``SmilingWolf_<repo-with-underscores>`` subdirs)."""
    repo_dir_name = model["repo"].replace("/", "_")
    for raw_dir in (settings.tagger.model_dirs or []):
        base = Path(raw_dir).expanduser()
        candidates = [base / repo_dir_name, base]
        try:
            if base.is_dir():
                candidates += [p for p in base.iterdir()
                               if p.is_dir() and p.name.startswith("SmilingWolf_")]
        except OSError:
            continue
        for cand in candidates:
            if cand.name == repo_dir_name and _dir_complete(cand, model["files"]):
                return cand
    return None


def _verify(path: Path, expected_sha: str) -> None:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    if h.hexdigest() != expected_sha:
        path.unlink(missing_ok=True)
        raise ModelError(f"downloaded model failed SHA-256 verification: {path.name}")


_VERIFIED: set = set()   # (model_id, filename) pairs sha-verified this process


def _verify_once(model_id: str, model_dir: Path, model: Dict) -> None:
    """SHA-verify each manifest file the first time a model loads in this
    process — catches corrupted same-size files in BOTH own and external
    dirs (external files are only read, never deleted)."""
    for spec in model["files"]:
        key = (model_id, spec["name"])
        if key in _VERIFIED:
            continue
        path = model_dir / spec["name"]
        try:
            _verify(path, spec["sha256"])
        except ModelError:
            if model_dir == MODELS_DIR / model_id:
                raise   # our own copy is broken: it was deleted, re-download
            raise ModelError(
                f"external model file failed SHA-256 verification: {path} — "
                f"the local copy is corrupted or belongs to a different build")
        _VERIFIED.add(key)


def _model_files(model_id: str) -> Path:
    """Resolve model_id → directory holding model.onnx + selected_tags.csv.
    Order: own data dir (lazy download) → external dirs → error."""
    import httpx

    model = TAGGER_MODELS.get(model_id)
    if not model:
        raise ModelError(f"unknown tagger model: {model_id}")

    own_dir = MODELS_DIR / model_id
    if _dir_complete(own_dir, model["files"]):
        return own_dir

    external = _external_model_dir(model_id, model)
    if external:
        logger.info("tagger model %s resolved from external dir %s (read-only)",
                    model_id, external)
        return external

    # lazy download into our own data dir
    for spec in model["files"]:
        path = own_dir / spec["name"]
        if path.exists() and path.stat().st_size == spec["bytes"]:
            continue
        own_dir.mkdir(parents=True, exist_ok=True)
        logger.info("downloading tagger model %s/%s (%d bytes)",
                    model_id, spec["name"], spec["bytes"])
        with httpx.Client(follow_redirects=True, timeout=600.0) as client:
            with client.stream("GET", _manifest_url(model, spec["name"])) as resp:
                resp.raise_for_status()
                tmp = path.with_suffix(path.suffix + ".part")
                with open(tmp, "wb") as f:
                    for chunk in resp.iter_bytes(1 << 20):
                        f.write(chunk)
        _verify(tmp, spec["sha256"])
        tmp.replace(path)
    return own_dir


def _session(model_id: str):
    if not available():
        raise TaggerUnavailable(_install_hint())
    with _LOCK:
        entry = _SESSIONS.get(model_id)
        if entry is None:
            import onnxruntime as ort
            model = TAGGER_MODELS[model_id]
            model_dir = _model_files(model_id)
            _verify_once(model_id, model_dir, model)   # cold-start integrity
            available_providers = ort.get_available_providers()
            preferred = [p for p in ("CUDAExecutionProvider", "DmlExecutionProvider",
                                     "CPUExecutionProvider")
                         if p in available_providers]
            try:
                sess = ort.InferenceSession(
                    str(model_dir / "model.onnx"),
                    providers=preferred or ["CPUExecutionProvider"])
            except Exception as e:
                # InvalidProtobuf/InvalidGraph from a corrupted or wrong
                # model.onnx — a usable 4xx, not a 500 (review P2)
                raise ModelError(
                    f"failed to load tagger model {model_id} from {model_dir}: "
                    f"{type(e).__name__} — the file is corrupted or not a "
                    f"WD14 onnx model")
            labels = _read_labels(model_dir)   # cached INSIDE the session lock
            _SESSIONS[model_id] = (sess, labels)
            logger.info("loaded tagger model %s (providers=%s, labels=%d)",
                        model_id, sess.get_providers(), len(labels))
            entry = _SESSIONS[model_id]
        return entry


def _read_labels(model_dir: Path) -> List[Dict]:
    """CSV label rows in output order: [{name, category}, ...]. Called once
    per process inside the session lock (review P2: the docstring used to
    claim caching that didn't exist)."""
    with open(model_dir / "selected_tags.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    if not rows or rows[0][:3] != ["tag_id", "name", "category"]:
        raise ModelError(
            f"unexpected tag csv header in {model_dir}: {rows[:1]}")
    return [{"name": r[1], "category": r[2]} for r in rows[1:]]


def _resize_area_axis(arr: "np.ndarray", in_n: int, out_n: int) -> "np.ndarray":
    """1-D exact area resample along axis 0 — the separable equivalent of
    cv2 INTER_AREA for shrinking: every output row is the coverage-weighted
    mean of the input rows it overlaps, with fractional edge weights."""
    import numpy as np
    scale = in_n / out_n
    starts = np.arange(out_n) * scale
    out = np.zeros((out_n,) + arr.shape[1:], dtype=np.float32)
    for i in range(out_n):
        lo, hi = starts[i], starts[i] + scale
        first, last = int(np.floor(lo)), min(int(np.ceil(hi)), in_n)
        acc = np.zeros(arr.shape[1:], dtype=np.float32)
        wsum = 0.0
        for j in range(first, last):
            overlap = min(hi, j + 1.0) - max(lo, float(j))
            if overlap > 0:
                acc += arr[j].astype(np.float32) * overlap
                wsum += overlap
        out[i] = acc / max(wsum, 1e-9)
    return out


def _preprocess(png_bytes: bytes, input_size: int):
    """sd-scripts WD14 preprocessing, replicated exactly."""
    import numpy as np
    from PIL import Image

    image = Image.open(io.BytesIO(png_bytes))
    if image.mode in ("RGBA", "LA") or "transparency" in image.info:
        image = image.convert("RGBA")
    elif image.mode != "RGB":
        image = image.convert("RGB")
    if image.mode == "RGBA":
        background = Image.new("RGB", image.size, (255, 255, 255))
        background.paste(image, mask=image.split()[3])   # alpha as mask
        image = background

    arr = np.asarray(image)[:, :, ::-1]                  # RGB->BGR

    # pad to square with white
    size = max(arr.shape[0], arr.shape[1])
    pad_x = size - arr.shape[1]
    pad_y = size - arr.shape[0]
    pad_l = pad_x // 2
    pad_t = pad_y // 2
    arr = np.pad(arr, ((pad_t, pad_y - pad_t), (pad_l, pad_x - pad_l), (0, 0)),
                 mode="constant", constant_values=255)

    # shrink → exact area resample (cv2 INTER_AREA semantics, which
    # sd-scripts uses; PIL BOX drops fractional edge weights at non-integer
    # ratios — measured pixel delta 86/255 and prob delta 0.13); grow →
    # LANCZOS (both PIL paths in sd-scripts)
    h, w = arr.shape[:2]
    if w >= input_size and h >= input_size:
        out = _resize_area_axis(arr, h, input_size)
        out = _resize_area_axis(out.transpose(1, 0, 2), w, input_size).transpose(1, 0, 2)
        out = out.astype("float32")
    else:
        pil = Image.fromarray(arr).resize((input_size, input_size),
                                          Image.Resampling.LANCZOS)
        out = np.asarray(pil).astype("float32")
    return out[None, ...]                                # 1xHxWxC (NHWC)


def tag_image(png_bytes: bytes, model_id: str = "wd-convnext-v3",
              general_threshold: float = 0.35,
              character_threshold: float = 0.35) -> Dict:
    """One image → {general: [{tag, score}], character: [{tag, score}],
    rating: {tag: score}} (rating = argmax of the 4 rating heads)."""
    import numpy as np

    model = TAGGER_MODELS.get(model_id)
    if not model:
        raise ModelError(f"unknown tagger model: {model_id}")
    sess, labels = _session(model_id)

    blob = _preprocess(png_bytes, model["input_size"])
    try:
        probs = sess.run(None, {sess.get_inputs()[0].name: blob})[0][0]
    except Exception as e:
        raise ModelError(f"inference failed for {model_id}: {type(e).__name__}")
    if len(labels) != len(probs):
        # mismatched csv/model pairing would silently truncate or shift tags
        raise ModelError(
            f"label/probability count mismatch for {model_id}: "
            f"{len(labels)} labels vs {len(probs)} outputs — the csv and "
            f"model.onnx do not belong to the same build")

    general: List[Dict] = []
    character: List[Dict] = []
    rating: Dict[str, float] = {}
    for label, score in zip(labels, probs):
        name, cat = label["name"], label["category"]
        if cat == _CAT_RATING:
            rating[name] = float(score)
            continue
        if cat == _CAT_GENERAL and float(score) >= general_threshold:
            general.append({"tag": name, "score": round(float(score), 4)})
        elif cat == _CAT_CHARACTER and float(score) >= character_threshold:
            character.append({"tag": name, "score": round(float(score), 4)})
    general.sort(key=lambda t: -t["score"])
    character.sort(key=lambda t: -t["score"])
    return {"general": general, "character": character, "rating": rating,
            "model": model_id}


def list_models() -> Dict:
    """Manifest summary + per-model resolution status (no inference)."""
    out = []
    for mid, model in TAGGER_MODELS.items():
        own = MODELS_DIR / mid
        external = _external_model_dir(mid, model)
        if _dir_complete(own, model["files"]):
            status, source = "ready", "builtin"
        elif external:
            status, source = "ready", "external"
        else:
            status, source = "downloadable", "none"
        out.append({"id": mid, "description": model["description"],
                    "repo": model["repo"], "status": status, "source": source,
                    "bytes": sum(f["bytes"] for f in model["files"])})
    return {"available": available(),
            "install_hint": None if available() else _install_hint(),
            "models": out}
