# -*- coding: utf-8 -*-
"""安装/升级体检工具（M2-T4）：python、依赖、字体、外部服务可达性。

产出结构化体检报告 + 每一项的精确修复命令。M2-T1 的首启引导面板复用
同一份数据（REST: GET /api/agent/doctor；CLI: python -m backend.doctor）。
Doctor 只读——绝不改配置、绝不下载任何东西。
"""
import sys
import time
from pathlib import Path
from typing import Any, Dict, List

from .core.config import DATA_DIR, settings

_INSTALL_HINT = "pip install -r backend/requirements-inference.txt"


def _check(name: str, ok: bool, detail: str, fix: str = "",
           check_id: str = "") -> Dict[str, Any]:
    return {"id": check_id or name, "name": name, "ok": ok,
            "detail": detail, "fix": fix}


def _check_python() -> Dict[str, Any]:
    v = sys.version_info
    if v >= (3, 10):
        return _check("Python version", True,
                      f"{sys.version.split()[0]} (3.10+ required)", "",
                      "python")
    return _check("Python version", False, f"{sys.version.split()[0]} — 3.10+ required",
                  "install Python 3.10 or newer", "python")


def _check_core_deps() -> List[Dict[str, Any]]:
    out = []
    for module, purpose in (("fastapi", "backend server"),
                            ("uvicorn", "backend server"),
                            ("PIL", "image rendering"),
                            ("reportlab", "PDF export"),
                            ("httpx", "HTTP clients")):
        try:
            __import__(module)
            out.append(_check(f"dependency:{module}", True, f"installed ({purpose})",
                              "", f"dep-{module}"))
        except ImportError:
            out.append(_check(
                f"dependency:{module}", False, f"missing — required for {purpose}",
                "pip install -r backend/requirements.txt", f"dep-{module}"))
    return out


def _check_optional_deps() -> List[Dict[str, Any]]:
    out = []
    # consult the modules' own availability (same onnxruntime dependency),
    # so callers that patch it (tests, future lazy-loading) stay accurate
    from .inference import available as inference_available
    if inference_available():
        out.append(_check("optional:onnxruntime", True,
                          "installed — local upscale + WD14 tagger available",
                          "", "dep-onnxruntime"))
    else:
        out.append(_check(
            "optional:onnxruntime", False,
            "not installed — local upscale and WD14 tagger disabled (everything "
            "else works)",
            _INSTALL_HINT, "dep-onnxruntime"))
    return out


def _check_fonts() -> Dict[str, Any]:
    """A CJK-capable font is a hard requirement for CJK lettering."""
    try:
        from .render.fonts import get_font
        f = get_font(14)
        return _check("fonts", True,
                      f"usable font resolved: {getattr(f, 'path', 'builtin')}",
                      "", "fonts")
    except Exception as e:   # pragma: no cover - defensive
        return _check("fonts", False, f"no usable font: {e}",
                      "put a CJK .ttf/.otf into data/fonts/ (user font dir)",
                      "fonts")


def _check_data_dirs() -> List[Dict[str, Any]]:
    out = []
    for d in (DATA_DIR, DATA_DIR / "assets", DATA_DIR / "projects"):
        ok = d.is_dir()
        out.append(_check(f"data:{d.name}", ok,
                          str(d) if ok else f"missing directory: {d}",
                          f"create {d}" if not ok else "", f"dir-{d.name}"))
    return out


def _check_swarmui(timeout: float) -> Dict[str, Any]:
    """Probe SwarmUI the same way the real client does: POST /API/GetNewSession.
    SwarmUI has NO /api/health route (review P1: probing it 404'd on healthy
    installs and flagged them broken)."""
    addr = settings.swarmui.address.rstrip('/')
    try:
        import httpx
        start = time.monotonic()
        with httpx.Client(follow_redirects=True, timeout=timeout) as client:
            resp = client.post(f"{addr}/API/GetNewSession", json={})
        ms = int((time.monotonic() - start) * 1000)
        if resp.status_code == 200:
            return _check("swarmui", True, f"{addr} reachable ({ms} ms)", "",
                          "swarmui")
        return _check("swarmui", False,
                      f"{addr} answered HTTP {resp.status_code} on "
                      f"/API/GetNewSession",
                      "start SwarmUI (start-swarmui.bat) or fix the address in "
                      "Settings", "swarmui")
    except Exception as e:
        return _check("swarmui", False,
                      f"{addr} unreachable: {type(e).__name__}",
                      "start SwarmUI (start-swarmui.bat) — storyboard, layout "
                      "and export work WITHOUT it; only image generation needs it",
                      "swarmui")


def _check_llm() -> Dict[str, Any]:
    api = settings.api
    if not api.endpoint:
        return _check("llm", False, "no endpoint configured",
                      "set the OpenAI-compatible endpoint in Settings", "llm")
    if not api.api_key:
        return _check("llm", False,
                      f"endpoint configured ({api.endpoint}) but api_key is empty",
                      "set the api_key in Settings — or skip: storyboard/prompt "
                      "enhancement are optional (write panels by hand)", "llm")
    return _check("llm", True,
                  f"{api.endpoint} configured, model={api.model or '?'} "
                  "(probe with POST /api/settings/test-llm)", "", "llm")


def _check_vision() -> Dict[str, Any]:
    """Vision capability (plan M2-T1 four-status). Reads the cached probe
    result written by POST /api/settings/test-llm {mode:"vision"} — doctor
    itself never runs an LLM call. ok stays True when unknown (vision is an
    optional capability); only a DEFINITIVE false probe fails the check."""
    probe = getattr(settings, "last_vision_probe", None)
    if probe is True:
        return _check("vision", True, "endpoint accepts images (probed)", "",
                      "vision")
    if probe is False:
        return _check("vision", False,
                      "endpoint rejected image input (probed)",
                      "use a vision-capable model, or rely on the local WD14 "
                      "tagger (unaffected)", "vision")
    return _check("vision", True,
                  "not probed yet — run Probe Vision in Settings to populate",
                  "", "vision")


def _check_tagger() -> Dict[str, Any]:
    try:
        from .tagger import list_models
        out = list_models()
        ready = [m for m in out["models"] if m["status"] == "ready"]
        if not out["available"]:
            return _check("tagger", False,
                          "onnxruntime missing — " + (out["install_hint"] or ""),
                          _INSTALL_HINT, "tagger")
        if ready:
            src = ", ".join(f"{m['id']} ({m['source']})" for m in ready)
            return _check("tagger", True, f"ready: {src}", "", "tagger")
        return _check("tagger", False,
                      "no model downloaded or found in external dirs",
                      "open Settings → point model_dirs at an existing WD14 "
                      "download (e.g. kohya_ss's wd14_tagger_model), or load a "
                      "model once (first use downloads it)", "tagger")
    except Exception as e:   # pragma: no cover - defensive
        return _check("tagger", False, f"tagger check failed: {e}",
                      _INSTALL_HINT, "tagger")


def run_doctor(probe_network: bool = True, timeout: float = 3.0) -> Dict[str, Any]:
    """Full checkup. probe_network=False skips SwarmUI reachability (used
    when the caller already knows the network is down, or in unit tests)."""
    checks: List[Dict[str, Any]] = [_check_python()]
    checks += _check_core_deps()
    checks += _check_optional_deps()
    checks.append(_check_fonts())
    checks += _check_data_dirs()
    if probe_network:
        checks.append(_check_swarmui(timeout))
    else:
        checks.append(_check("swarmui", False, "not probed (network skipped)",
                             "", "swarmui"))
    checks.append(_check_llm())
    checks.append(_check_vision())
    checks.append(_check_tagger())
    return {"all_ok": all(c["ok"] for c in checks),
            "checks": checks}


if __name__ == "__main__":
    import json
    report = run_doctor()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    fixes = [c["fix"] for c in report["checks"] if not c["ok"] and c["fix"]]
    if fixes:
        print("\nSuggested fixes:")
        for f in fixes:
            print(f"  - {f}")
    sys.exit(0 if report["all_ok"] else 1)
