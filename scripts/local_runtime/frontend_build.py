"""Bind the local production preview to the frontend sources it was built from."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
RECEIPT = ROOT / ".local/study-workflow-v2-2026-10-30/build/frontend-fingerprint.json"
SERVER = ROOT / "web/.next-study-workflow-v2/standalone/server.js"


def fingerprint():
    files = {}
    for folder, directories, names in os.walk(ROOT / "web", followlinks=False):
        directories[:] = sorted(
            name
            for name in directories
            if not name.startswith(".next")
            and name not in {"node_modules", "tests", "test-results", "playwright-report", ".git"}
        )
        for name in sorted(names):
            path = Path(folder) / name
            rel = path.relative_to(ROOT / "web")
            # Finder/iCloud may leave dataless "asset 2.js" copies in this
            # ignored, generated PDF.js directory. The bundle references the
            # canonical names only. Keep checking every canonical asset and
            # every application source, without opening unrelated duplicates.
            if rel.parts[:2] == ("public", "pdfjs") and re.search(
                r" [2-9][0-9]*(?=\.[^.]+$)", name
            ):
                continue
            if name in {"tsconfig.json", "next-env.d.ts"} or path.is_symlink():
                continue
            if path.suffix not in {".ts", ".tsx", ".js", ".mjs", ".cjs", ".css", ".json"}:
                continue
            files[str(rel)] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest(), files


def production_ready():
    if not SERVER.is_file():
        return False
    try:
        current = fingerprint()[0]
    except (OSError, ValueError):
        return False
    # Keep a second successful-build receipt outside the build-log directory.
    # It is valid only for the exact current inputs and an existing bundle.
    fallback = ROOT / ".local/study-workflow-v2-2026-10-30/accepted-frontend-fingerprint.json"
    for path in (RECEIPT, fallback):
        try:
            if json.loads(path.read_text())["sha256"] == current:
                return True
        except (OSError, ValueError, KeyError):
            continue
    return False
