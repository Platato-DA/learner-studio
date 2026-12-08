"""Read the exact source archive and receipt generated for a candidate wheel."""

import json
from pathlib import Path

from deeptutor.__version__ import __version__

ARCHIVE = "corresponding-source.tar.gz"
RECEIPT = "corresponding-source.json"


def corresponding_source() -> tuple[Path, dict[str, str]] | None:
    web_package = Path(__file__).resolve().parents[2] / "deeptutor_web"
    archive = web_package / ARCHIVE
    if not archive.is_file():
        return None
    try:
        receipt = json.loads((web_package / RECEIPT).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if receipt.get("version") != __version__:
        return None
    return archive, receipt
