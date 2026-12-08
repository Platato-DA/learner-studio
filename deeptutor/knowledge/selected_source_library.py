"""Local original-file libraries, explicitly separate from ready AI indexes."""

from __future__ import annotations

from datetime import datetime
import hashlib
import os
from pathlib import Path
import re
import stat
from typing import Any

from deeptutor.learning.selected_reading import MAX_FILE_BYTES, SELECTED_EXTENSIONS

SOURCE_EXTENSIONS = set(SELECTED_EXTENSIONS)
MAX_SOURCE_FILE_BYTES = MAX_FILE_BYTES
MAX_SOURCE_UPLOAD_FILES = 12


class SourceVersionChanged(ValueError):
    """The original changed since the provided digest was recorded."""


def publish_source_library(manager: Any, name: str) -> None:
    """Register stored originals without an index version or embedding receipt."""
    now = datetime.now().isoformat()
    with manager._catalog_lock:
        manager.config = manager._load_config()
        entry = manager.config.setdefault("knowledge_bases", {}).setdefault(name, {})
        entry.update(
            path=name,
            status="source_ready",
            source_reading=True,
            source_only=True,
            reading_status="stored",
            retrieval_mode="selected_text",
            index_ready=False,
            needs_reindex=False,
            updated_at=now,
        )
        entry.setdefault("created_at", now)
        entry.setdefault("description", f"原文资料：{name}")
        entry.setdefault("rag_provider", "llamaindex")
        # These are transient processing errors, not a history of successful
        # vector indexing. An originals-only library never writes such history.
        entry.pop("progress", None)
        manager._save_config()


def source_library_info(name: str, kb_dir: Path, entry: dict, default: str | None) -> dict:
    from deeptutor.knowledge.manifest import iter_kb_documents

    raw = kb_dir / "raw"
    count = sum(1 for _ in iter_kb_documents(raw)) if raw.is_dir() else 0
    metadata = {
        "name": name,
        "description": entry.get("description", f"原文资料：{name}"),
        "rag_provider": entry.get("rag_provider", "llamaindex"),
        "source_reading": True,
        "source_only": True,
        "reading_status": "stored",
        "retrieval_mode": "selected_text",
        "index_ready": False,
        "needs_reindex": False,
        "created_at": entry.get("created_at"),
        "last_updated": entry.get("updated_at"),
    }
    return {
        "name": name,
        "path": str(kb_dir),
        "is_default": name == default,
        "metadata": metadata,
        "status": "source_ready",
        "progress": None,
        "statistics": {
            "raw_documents": count,
            "images": 0,
            "content_lists": 0,
            "rag_initialized": False,
            "index_ready": False,
            "source_reading": True,
            "rag_provider": metadata["rag_provider"],
            "needs_reindex": False,
            "index_versions": [],
            "active_signature": None,
            "active_match": False,
            "status": "source_ready",
            "progress": None,
        },
    }


def read_original_snapshot(path: Path, *, max_bytes: int = MAX_SOURCE_FILE_BYTES) -> bytes:
    """Read a stable byte snapshot after the caller has confined the path."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        before = os.fstat(fd)
        if not stat.S_ISREG(before.st_mode) or before.st_size > max_bytes:
            raise ValueError("The referenced original exceeds the safe preview limit.")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            data = handle.read(max_bytes + 1)
        after = os.fstat(fd)
        if len(data) > max_bytes or (before.st_size, before.st_mtime_ns, before.st_ino) != (
            after.st_size,
            after.st_mtime_ns,
            after.st_ino,
        ):
            raise SourceVersionChanged(
                "The referenced source has changed. Select its current version explicitly."
            )
        return data
    finally:
        os.close(fd)


def read_versioned_original(path: Path, expected_digest: str) -> bytes:
    """Return the same bytes that passed the version check."""
    if not re.fullmatch(r"[0-9a-f]{64}", expected_digest):
        raise ValueError("Invalid source version. Select a valid source reference.")
    data = read_original_snapshot(path)
    if hashlib.sha256(data).hexdigest() != expected_digest:
        raise SourceVersionChanged(
            "The referenced source has changed. Select its current version explicitly."
        )
    return data
