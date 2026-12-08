#!/usr/bin/env python3
# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Merge platform-specific Tauri v2 updater manifest fragments into one manifest.

Each input fragment is a latest.json produced per platform (for example
dist/updater/macos-arm64/latest.json and dist/updater/windows-x64/latest.json).
The merged output is the standard cross-platform latest.json. Validation is
strict because the output feeds the desktop updater: fragments must be JSON
objects without duplicate keys, versions must be identical Tauri SemVer, every
platform entry needs a minisign-shaped signature and an HTTPS download URL,
and the output is written atomically.
"""

from __future__ import annotations

import argparse
import base64
import binascii
from datetime import datetime
import json
from pathlib import Path

try:  # Executable as `python scripts/merge_updater_manifests.py`.
    from generate_updater_manifest import (
        RFC3339,
        ManifestError,
        validate_url,
        validate_version,
        write_outputs,
    )
except ImportError:  # Importable as scripts.merge_updater_manifests in tests.
    from scripts.generate_updater_manifest import (
        RFC3339,
        ManifestError,
        validate_url,
        validate_version,
        write_outputs,
    )

SIGNATURE_LINES = 4


def reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ManifestError(f"duplicate key {key!r} in a JSON object")
        result[key] = value
    return result


def parse_fragment_date(value: object, path: Path) -> tuple[str, datetime]:
    if not isinstance(value, str) or not RFC3339.fullmatch(value):
        raise ManifestError(f"{path}: pub_date must be an RFC3339 date and time with a time zone")
    try:
        parsed = datetime.fromisoformat(value.upper())
    except ValueError as error:
        raise ManifestError(f"{path}: pub_date must be a valid RFC3339 date and time") from error
    if parsed.tzinfo is None:
        raise ManifestError(f"{path}: pub_date must be an RFC3339 date and time with a time zone")
    return value, parsed


def validate_signature_shape(signature: object, path: Path, platform: str) -> None:
    context = f"{path}: platform {platform!r}"
    if not isinstance(signature, str) or not signature:
        raise ManifestError(f"{context} signature must be a non-empty base64 string")
    try:
        decoded = base64.b64decode(signature, validate=True)
    except (binascii.Error, ValueError) as error:
        raise ManifestError(f"{context} signature must be a non-empty base64 string") from error
    try:
        text = decoded.decode("ascii")
    except UnicodeDecodeError as error:
        raise ManifestError(f"{context} signature must decode to ASCII minisign text") from error
    lines = text.splitlines()
    if len(lines) != SIGNATURE_LINES:
        raise ManifestError(f"{context} signature must have {SIGNATURE_LINES} minisign lines")
    if not lines[0].startswith("untrusted comment: "):
        raise ManifestError(f"{context} signature must start with an untrusted comment line")
    if not lines[2].startswith("trusted comment: "):
        raise ManifestError(f"{context} signature line 3 must be a trusted comment line")
    for line in (lines[1], lines[3]):
        try:
            payload = base64.b64decode(line, validate=True)
        except (binascii.Error, ValueError) as error:
            raise ManifestError(
                f"{context} signature lines 2 and 4 must be non-empty base64"
            ) from error
        if not payload:
            raise ManifestError(f"{context} signature lines 2 and 4 must be non-empty base64")


def validate_platform_entry(entry: object, path: Path, platform: str) -> dict:
    context = f"{path}: platform {platform!r}"
    if not isinstance(entry, dict):
        raise ManifestError(f"{context} entry must be a JSON object")
    validate_signature_shape(entry.get("signature"), path, platform)
    url = entry.get("url")
    if not isinstance(url, str) or not url:
        raise ManifestError(f"{context} url must be a non-empty string")
    return dict(entry)


def load_fragment(path: Path, allow_loopback_http: bool) -> dict:
    if not path.is_file():
        raise ManifestError(f"input fragment is missing or is not a file: {path}")
    try:
        document = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise ManifestError(f"could not read input fragment: {path}") from error
    try:
        fragment = json.loads(document, object_pairs_hook=reject_duplicate_keys)
    except json.JSONDecodeError as error:
        raise ManifestError(f"{path}: input fragment is not valid JSON") from error
    except ManifestError as error:
        raise ManifestError(f"{path}: {error}") from error
    if not isinstance(fragment, dict):
        raise ManifestError(f"{path}: input fragment must be a JSON object")

    version = fragment.get("version")
    if not isinstance(version, str):
        raise ManifestError(f"{path}: version must be a string")
    try:
        validate_version(version)
    except ManifestError as error:
        raise ManifestError(f"{path}: version must be a Tauri SemVer version") from error

    notes = fragment.get("notes", "")
    if not isinstance(notes, str):
        raise ManifestError(f"{path}: notes must be a string")

    if "pub_date" not in fragment:
        raise ManifestError(f"{path}: pub_date is required in an updater fragment")
    pub_date, parsed_pub_date = parse_fragment_date(fragment["pub_date"], path)

    platforms = fragment.get("platforms")
    if not isinstance(platforms, dict) or not platforms:
        raise ManifestError(f"{path}: platforms must be a non-empty JSON object")
    entries = {}
    for platform, entry in platforms.items():
        if not platform.strip():
            raise ManifestError(f"{path}: platform keys must be non-empty strings")
        entries[platform] = validate_platform_entry(entry, path, platform)
        try:
            validate_url(entries[platform]["url"], allow_loopback_http)
        except ManifestError as error:
            raise ManifestError(f"{path}: platform {platform!r} url: {error}") from error

    return {
        "path": path,
        "version": version,
        "notes": notes,
        "pub_date": pub_date,
        "parsed_pub_date": parsed_pub_date,
        "platforms": entries,
    }


def merge_manifests(args: argparse.Namespace) -> None:
    inputs = [path.absolute() for path in args.input]
    fragments = [load_fragment(path, args.allow_loopback_http) for path in inputs]

    versions = {fragment["version"] for fragment in fragments}
    if len(versions) != 1:
        raise ManifestError("all input fragments must carry the identical version")
    version = fragments[0]["version"]

    platforms = {}
    origins = {}
    for fragment in fragments:
        for platform, entry in fragment["platforms"].items():
            if platform in platforms:
                raise ManifestError(
                    f"platform {platform!r} is present in more than one input fragment "
                    f"({origins[platform]} and {fragment['path']})"
                )
            platforms[platform] = entry
            origins[platform] = fragment["path"]

    missing = sorted(set(args.require_platform or ()) - set(platforms))
    if missing:
        raise ManifestError(
            "missing required platform(s): "
            + ", ".join(missing)
            + "; present platform(s): "
            + (", ".join(sorted(platforms)) or "none")
        )

    latest = max(fragment["parsed_pub_date"] for fragment in fragments)
    newest = [fragment for fragment in fragments if fragment["parsed_pub_date"] == latest]
    notes_values = {fragment["notes"] for fragment in newest}
    if len(notes_values) != 1:
        raise ManifestError("input fragments share the latest pub_date but carry conflicting notes")
    notes = newest[0]["notes"]
    pub_date = newest[0]["pub_date"]

    output = args.output.absolute()
    input_paths = {path.resolve() for path in inputs}
    if output.resolve() in input_paths:
        raise ManifestError("the merged output path must differ from every input fragment")

    manifest = {
        "version": version,
        "notes": notes,
        "pub_date": pub_date,
        "platforms": {platform: platforms[platform] for platform in sorted(platforms)},
    }
    write_outputs({args.output: json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"})


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        action="append",
        required=True,
        type=Path,
        metavar="FRAGMENT",
        help="Platform-specific latest.json fragment. Repeat for each fragment.",
    )
    parser.add_argument(
        "--output", type=Path, required=True, help="Destination for the merged latest.json"
    )
    parser.add_argument(
        "--require-platform",
        action="append",
        metavar="TARGET",
        help="Platform target that must be present after merging, such as darwin-aarch64. "
        "Repeat for each required target.",
    )
    parser.add_argument(
        "--allow-loopback-http",
        action="store_true",
        help="Allow HTTP loopback download URLs (offline tests only)",
    )
    args = parser.parse_args()
    try:
        merge_manifests(args)
    except ManifestError as error:
        parser.exit(1, f"error: {error}\n")
    except (OSError, UnicodeError):
        parser.exit(1, "error: could not read an input fragment or write the merged output\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
