#!/usr/bin/env python3
"""Fail if unregistered or license-noncompliant brand assets enter web/public.

Rules for each brand directory (provider-icons, agent-icons,
knowledge-engine-icons):

1. Every image asset file must be registered in the directory's sources.json
   with a matching sha256 — provenance is mandatory, drift is a failure.
2. Every sources.json asset entry must name a file that exists.
3. The recorded source must be a license-clean redistribution channel:
   @lobehub/icons-static-svg (MIT) or simple-icons (CC0-1.0). Anything else —
   notably "Official website asset" captures without a redistribution license —
   is a failure.
4. CC-BY-NC material (e.g. the ggml-org/llama.brand marks) must never return:
   no llama files, no CC-BY-NC strings anywhere in the registries.
5. No extra license texts for removed brands may linger in the directories.

The retired upstream banner must not ship as the product's public banner.

Standard library only; run as `python3 scripts/check_brand_assets.py`.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import sys

PROJECT_ROOT = Path(__file__).resolve().parent.parent

BRAND_DIRS = [
    PROJECT_ROOT / "web" / "public" / "provider-icons",
    PROJECT_ROOT / "web" / "public" / "agent-icons",
    PROJECT_ROOT / "web" / "public" / "knowledge-engine-icons",
]
DESKTOP_ICON_DIR = PROJECT_ROOT / "apps" / "desktop" / "src-tauri" / "icons"

ASSET_SUFFIXES = {".svg", ".png", ".jpg", ".jpeg", ".ico", ".webp", ".gif", ".avif"}
ALLOWED_SOURCES = (
    "@lobehub/icons-static-svg",
    "simple-icons",
)
# Files that are part of the provenance infrastructure rather than assets.
INFRA_FILES = {"sources.json", "README.md", "LICENSE.lobehub"}
FORBIDDEN_FILES = {
    "llama-cpp.svg",
    "llama-cpp-dark.svg",
    "LICENSE.llama-brand",
    "llama-BRAND-USAGE.txt",
}
FORBIDDEN_NAME_RE = re.compile(r"^llama[-_.]|llama-brand", re.IGNORECASE)
UPSTREAM_BANNER_SHA256 = "124fe7b5754b17a5720cbc561bf3c82717e21bd4c6e3466d6ff3d60dbdaf2598"


def violations_for(directory: Path) -> list[str]:
    violations: list[str] = []
    registry_path = directory / "sources.json"
    if not registry_path.exists():
        return [f"{directory}: missing sources.json provenance registry"]
    registry = json.loads(registry_path.read_text(encoding="utf-8"))
    assets = registry.get("assets", {})

    for entry in assets.values():
        provenance_blob = " ".join(
            str(entry.get(key, "")) for key in ("source", "license", "attribution")
        ).lower()
        if "cc-by-nc" in provenance_blob or "cc by-nc" in provenance_blob:
            violations.append(
                f"{registry_path}: an asset entry references CC-BY-NC, which must never ship"
            )
            break

    files = set()
    for path in directory.rglob("*"):
        relative = path.relative_to(directory).as_posix()
        if path.is_symlink():
            violations.append(f"{directory}/{relative}: symlink in a brand directory")
        elif path.is_file() and relative not in INFRA_FILES:
            if relative.endswith(".modification.md") and relative.removesuffix(
                ".modification.md"
            ) in {
                "sources.json",
                *assets,
            }:
                continue
            files.add(relative)
    registered = set(assets)

    for name in sorted(files):
        if any(
            part in FORBIDDEN_FILES or FORBIDDEN_NAME_RE.search(part) for part in Path(name).parts
        ):
            violations.append(
                f"{directory}/{name}: llama.brand assets are CC-BY-NC and must not ship"
            )
        suffix = Path(name).suffix.lower()
        if suffix not in ASSET_SUFFIXES:
            violations.append(f"{directory}/{name}: unexpected file type in brand directory")
            continue
        if name not in registered:
            violations.append(f"{directory}/{name}: asset is not registered in sources.json")
            continue
        entry = assets[name]
        digest = hashlib.sha256((directory / name).read_bytes()).hexdigest()
        if entry.get("sha256") != digest:
            violations.append(
                f"{directory}/{name}: sha256 mismatch — file is {digest[:12]}…, registry says {str(entry.get('sha256'))[:12]}…"
            )
        source = str(entry.get("source", ""))
        expected_license = next(
            (
                license_id
                for prefix, license_id in zip(ALLOWED_SOURCES, ("MIT", "CC0-1.0"))
                if source.startswith(prefix)
            ),
            None,
        )
        recorded_license = entry.get("license") or (source.rsplit("(", 1)[-1].removesuffix(")"))
        if not expected_license or recorded_license != expected_license:
            violations.append(
                f"{directory}/{name}: source {source!r} is not a license-clean redistribution channel "
                "(expected @lobehub/icons-static-svg (MIT) or simple-icons (CC0-1.0))"
            )
        if not entry.get("url"):
            violations.append(f"{directory}/{name}: registry entry has no upstream url")

    for name in sorted(registered - files):
        violations.append(f"{directory}/{name}: registered in sources.json but the file is missing")

    return violations


def desktop_icon_violations() -> list[str]:
    violations: list[str] = []
    directory = DESKTOP_ICON_DIR
    registry_path = directory / "sources.json"
    if not registry_path.is_file():
        return [f"{registry_path}: missing desktop icon provenance registry"]
    try:
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
    except ValueError:
        return [f"{registry_path}: invalid JSON"]
    assets = registry.get("assets", {})
    if not isinstance(assets, dict):
        return [f"{registry_path}: assets must be an object"]
    vector = PROJECT_ROOT / str(registry.get("vector", ""))
    if vector != PROJECT_ROOT / "web" / "public" / "learner-studio.svg" or not vector.is_file():
        violations.append(f"{registry_path}: vector must be web/public/learner-studio.svg")
    elif registry.get("vector_sha256") != hashlib.sha256(vector.read_bytes()).hexdigest():
        violations.append(f"{registry_path}: vector_sha256 does not match {vector}")
    if registry.get("generator") != "scripts/generate_desktop_icons.py":
        violations.append(f"{registry_path}: generator must be scripts/generate_desktop_icons.py")

    files = {
        path.name
        for path in directory.iterdir()
        if path.is_file() and path.suffix.lower() in {".png", ".icns", ".ico"}
    }
    required = {"32x32.png", "128x128.png", "128x128@2x.png", "icon.png", "icon.icns", "icon.ico"}
    for name in sorted(required - files):
        violations.append(f"{directory}/{name}: required desktop icon missing")
    for name in sorted(files):
        entry = assets.get(name)
        if not isinstance(entry, dict):
            violations.append(f"{directory}/{name}: asset is not registered in sources.json")
            continue
        digest = hashlib.sha256((directory / name).read_bytes()).hexdigest()
        if entry.get("sha256") != digest:
            violations.append(f"{directory}/{name}: sha256 mismatch in sources.json")
        if "first-party Learner Studio artwork" not in str(entry.get("source", "")):
            violations.append(
                f"{directory}/{name}: source is not first-party Learner Studio artwork"
            )
        if entry.get("license") != "AGPL-3.0-only":
            violations.append(f"{directory}/{name}: license must be AGPL-3.0-only")
    for name in sorted(set(assets) - files):
        violations.append(f"{directory}/{name}: registered in sources.json but the file is missing")
    return violations


def main() -> int:
    violations: list[str] = []
    banner = PROJECT_ROOT / "web" / "public" / "banner.png"
    if (
        banner.is_file()
        and hashlib.sha256(banner.read_bytes()).hexdigest() == UPSTREAM_BANNER_SHA256
    ):
        violations.append(f"{banner}: retired upstream wordmark")
    for directory in BRAND_DIRS:
        if not directory.is_dir():
            violations.append(f"{directory}: brand directory missing")
            continue
        violations.extend(violations_for(directory))
    violations.extend(desktop_icon_violations())
    if violations:
        print("brand asset hygiene check failed:", file=sys.stderr)
        for violation in violations:
            print(f"- {violation}", file=sys.stderr)
        return 1
    print(
        "brand asset hygiene check passed: all assets registered with license-clean provenance and matching sha256"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
