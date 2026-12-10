"""Gestion du stockage persistant des archives ZIP (/data/exports) et previews (/data/previews)."""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
from uuid import UUID

DEFAULT_EXPORTS_DIR = "/data/exports"
DEFAULT_PREVIEWS_DIR = "/data/previews"
DEFAULT_RETENTION_COUNT = 20

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def get_exports_dir() -> Path:
    raw = os.getenv("EXPORTS_STORAGE_DIR", "").strip() or DEFAULT_EXPORTS_DIR
    path = Path(raw)
    path.mkdir(parents=True, exist_ok=True)
    return path


def get_previews_dir() -> Path:
    raw = os.getenv("PREVIEWS_STORAGE_DIR", "").strip() or DEFAULT_PREVIEWS_DIR
    path = Path(raw)
    path.mkdir(parents=True, exist_ok=True)
    return path


def sanitize_download_filename(raw_name: str | None) -> str:
    """Réduit strictement le nom de fichier à [A-Za-z0-9._-] (aucune injection d'en-tête HTTP)."""
    cleaned = _SAFE_FILENAME_RE.sub("_", (raw_name or "").strip())
    cleaned = re.sub(r"_+", "_", cleaned).strip("._-")[:80]
    if not cleaned:
        cleaned = "export"
    if not cleaned.lower().endswith(".zip"):
        cleaned = f"{cleaned}.zip"
    return cleaned


def prune_project_exports(project_id: UUID, keep: int = DEFAULT_RETENTION_COUNT) -> None:
    """Conserve uniquement les `keep` archives ZIP les plus récentes d'un projet."""
    proj_dir = get_exports_dir() / str(project_id)
    if not proj_dir.is_dir():
        return
    zips = sorted(
        (p for p in proj_dir.iterdir() if p.is_file() and p.suffix == ".zip"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old_zip in zips[keep:]:
        try:
            old_zip.unlink()
        except OSError:
            pass


def cleanup_project_artifacts(project_id: UUID) -> None:
    """Supprime les archives ZIP et la preview associées à un projet supprimé."""
    for base in (get_exports_dir(), get_previews_dir()):
        target = base / str(project_id)
        if target.exists():
            shutil.rmtree(target, ignore_errors=True)
