"""Bundled example projects.

A fresh clone starts with an empty ``data/``: no project to open, nothing in
the showcase, and no way to see what a finished comic looks like in the
composer. The bundled example is imported once — on the first start of an
empty data directory — so a new user lands on a real comic they can take
apart. An install that already has projects is never touched.
"""
import json
import logging
import uuid
from pathlib import Path
from typing import Any, Dict

from .core.config import BASE_DIR, DATA_DIR, PROJECTS_DIR

logger = logging.getLogger(__name__)

EXAMPLES_DIR = BASE_DIR / "examples"
_ASSET_URL_PREFIX = "/api/assets/file/"


def _rewrite_asset_urls(node: Any, mapping: Dict[str, str]) -> Any:
    """Point every bundled asset reference at its freshly registered copy."""
    if isinstance(node, dict):
        return {k: _rewrite_asset_urls(v, mapping) for k, v in node.items()}
    if isinstance(node, list):
        return [_rewrite_asset_urls(v, mapping) for v in node]
    if isinstance(node, str) and node.startswith(_ASSET_URL_PREFIX):
        return mapping.get(node[len(_ASSET_URL_PREFIX):], node)
    return node


def _import(example: Path) -> None:
    from .storage.asset_store import asset_store
    from .storage.manager import StorageManager

    project = json.loads((example / "project.json").read_text(encoding="utf-8"))
    project_id = uuid.uuid4().hex

    mapping = {}
    for asset in sorted((example / "assets").glob("*")):
        entry = asset_store.save_bytes(
            asset.read_bytes(), ext=asset.suffix.lstrip("."),
            project_id=project_id, kind="example")
        mapping[asset.stem] = asset_store.url_for(entry["asset_id"])

    project = _rewrite_asset_urls(project, mapping)
    project["id"] = project_id
    project["name"] = f"{project.get('name', example.name)}（示例）"
    StorageManager.save_project(project)


def seed_examples() -> None:
    """Import the bundled examples into an empty data directory, once."""
    marker = DATA_DIR / ".examples-seeded"
    if marker.exists() or not EXAMPLES_DIR.is_dir():
        return
    if any(p.is_dir() for p in PROJECTS_DIR.iterdir()):
        return
    try:
        for example in sorted(EXAMPLES_DIR.iterdir()):
            if (example / "project.json").is_file():
                _import(example)
                logger.info("seeded example project from %s", example.name)
        marker.touch()
    except Exception as e:
        logger.warning("example seeding skipped (%s)", e)
