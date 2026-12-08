#!/usr/bin/env python3
# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Sign final desktop artifacts and generate a Tauri v2 updater manifest.

Requires a cargo tauri signer that supports --app-version.
"""

from __future__ import annotations

import argparse
import base64
from contextlib import ExitStack
from datetime import UTC, datetime
from ipaddress import ip_address
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

TARGETS = frozenset(("darwin-aarch64", "windows-x86_64"))
PRIVATE_KEY_ENV = "TAURI_SIGNING_PRIVATE_KEY"  # pragma: allowlist secret
PRERELEASE_ID = r"(?:0|[1-9][0-9]*|[0-9]*[A-Za-z-][0-9A-Za-z-]*)"
VERSION = re.compile(
    r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    rf"(?:-{PRERELEASE_ID}(?:\.{PRERELEASE_ID})*)?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)
RFC3339 = re.compile(
    r"[0-9]{4}-[0-9]{2}-[0-9]{2}[Tt][0-9]{2}:[0-9]{2}:[0-9]{2}"
    r"(?:\.[0-9]+)?(?:[Zz]|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])"
)
URL_SEPARATOR = re.compile(r":https?://", re.IGNORECASE)


class ManifestError(Exception):
    """An error safe to report without including signing inputs."""


def validate_version(version: str) -> None:
    match = VERSION.fullmatch(version)
    if not match or any(len(part) > 20 or int(part) > 2**64 - 1 for part in match.groups()):
        raise ManifestError("--version must be a Tauri SemVer version such as 0.9.0-beta.3")


def publication_date(value: str | None) -> str:
    if value is None:
        return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    if not RFC3339.fullmatch(value):
        raise ManifestError("--pub-date must be an RFC3339 date and time with a time zone")
    try:
        datetime.fromisoformat(value.upper())
    except ValueError as error:
        raise ManifestError("--pub-date must be a valid RFC3339 date and time") from error
    return value


def is_loopback(hostname: str) -> bool:
    if hostname in {"localhost", "localhost."}:
        return True
    try:
        return ip_address(hostname).is_loopback
    except ValueError:
        return False


def validate_url(url: str, allow_loopback_http: bool) -> None:
    # Reject characters that URL parsers can strip or interpret as path delimiters.
    if any(
        character.isspace() or ord(character) < 32 or character in "\\\x7f" for character in url
    ):
        raise ManifestError("invalid download URL")
    try:
        parsed = urlsplit(url)
        hostname = parsed.hostname
        _ = parsed.port  # Accessing the port checks its syntax and range.
    except ValueError as error:
        raise ManifestError("invalid download URL") from error
    if (
        not hostname
        or parsed.username is not None
        or (
            parsed.netloc.startswith("[")
            and not re.fullmatch(r"\[[0-9A-Fa-f:.]+\](?::[0-9]*)?", parsed.netloc)
        )
    ):
        raise ManifestError("invalid download URL host or credentials")
    if parsed.scheme == "https":
        return
    if parsed.scheme != "http" or not allow_loopback_http or not is_loopback(hostname):
        raise ManifestError(
            "download URLs must use HTTPS, with HTTP allowed only for opted-in loopback URLs"
        )


def parse_platforms(
    specifications: list[str], allow_loopback_http: bool
) -> dict[str, tuple[Path, str]]:
    platforms = {}
    for specification in specifications:
        target, _, location = specification.partition("=")
        if target not in TARGETS:
            raise ManifestError("--platform target must be darwin-aarch64 or windows-x86_64")
        if target in platforms:
            raise ManifestError(f"--platform target is repeated ({target})")
        separator = URL_SEPARATOR.search(location)
        if separator is None or separator.start() == 0:
            raise ManifestError("--platform must have the form TARGET=ARTIFACT_PATH:HTTPS_URL")
        artifact = Path(location[: separator.start()]).absolute()
        url = location[separator.start() + 1 :]
        validate_url(url, allow_loopback_http)
        if not artifact.is_file():
            raise ManifestError(f"release artifact is missing or is not a file for {target}")
        platforms[target] = (artifact, url)
    return platforms


def signature_path(artifact: Path) -> Path:
    return artifact.with_name(f"{artifact.name}.sig")


def validate_macos_app_archive(artifact: Path) -> None:
    try:
        with tarfile.open(artifact, mode="r:gz") as archive:
            members = archive.getmembers()
    except (EOFError, OSError, tarfile.TarError) as error:
        raise ManifestError(
            "darwin-aarch64 artifact must be a readable gzip-compressed tar archive"
        ) from error

    top_level_roots = set()
    for member in members:
        parts = member.name.split("/")
        if any(part.startswith("._") for part in parts):
            raise ManifestError("darwin-aarch64 artifact contains AppleDouble metadata entries")
        top_level_roots.add(parts[0] if parts else "")

    if len(top_level_roots) != 1 or not next(iter(top_level_roots), "").endswith(".app"):
        raise ManifestError(
            "darwin-aarch64 artifact must contain exactly one top-level .app bundle"
        )


def sign_artifact(artifact: Path, target: str, command: list[str], env: dict[str, str]) -> str:
    # The signer always writes a sidecar next to its input. Sign a private copy
    # so the original artifact and its sidecar stay untouched during signing.
    with TemporaryDirectory(prefix="learner-studio-updater-") as directory:
        staged_artifact = Path(directory) / artifact.name
        shutil.copyfile(artifact, staged_artifact)
        try:
            result = subprocess.run(
                [*command, str(staged_artifact)],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
            )
        except FileNotFoundError as error:
            raise ManifestError("cargo tauri signer is required") from error
        if result.returncode:
            raise ManifestError(f"Tauri signing failed for {target} (exit {result.returncode})")
        try:
            signature = signature_path(staged_artifact).read_text(encoding="ascii").strip()
            decoded_signature = base64.b64decode(signature, validate=True)
        except (OSError, ValueError) as error:
            raise ManifestError(f"Tauri signer produced no valid signature for {target}") from error
        if (
            not decoded_signature.startswith(b"untrusted comment: ")
            or len(decoded_signature.splitlines()) != 4
        ):
            raise ManifestError(f"Tauri signer produced no valid signature for {target}")
        return signature


def write_outputs(outputs: dict[Path, str]) -> None:
    # Stage every file before replacing any destination. Publish latest.json last.
    with ExitStack() as temporary_directories:
        staged_files = []
        for destination, content in outputs.items():
            destination.parent.mkdir(parents=True, exist_ok=True)
            if destination.is_dir():
                raise ManifestError("an updater output path points to a directory")
            directory = temporary_directories.enter_context(
                TemporaryDirectory(prefix=".updater-", dir=destination.parent)
            )
            staged_file = Path(directory) / destination.name
            staged_file.write_text(content, encoding="utf-8", newline="\n")
            staged_files.append((staged_file, destination))
        for staged_file, destination in staged_files:
            staged_file.replace(destination)


def generate_manifest(args: argparse.Namespace) -> None:
    validate_version(args.version)
    pub_date = publication_date(args.pub_date)
    platforms = parse_platforms(args.platform, args.allow_loopback_http)
    notes = args.notes if args.notes_file is None else args.notes_file.read_bytes().decode("utf-8")

    signing_env = os.environ.copy()
    signing_env.pop("TAURI_SIGNING_PRIVATE_KEY_PATH", None)
    command = ["cargo", "tauri", "signer", "sign", "--app-version", args.version]
    if args.private_key_path is None:
        private_key = signing_env.get(PRIVATE_KEY_ENV, "").strip()
        if not private_key:
            raise ManifestError(f"{PRIVATE_KEY_ENV} is required")
    else:
        signing_env.pop(PRIVATE_KEY_ENV, None)
        if not args.private_key_path.is_file():
            raise ManifestError("--private-key-path must point to a local test key file")
        private_key = args.private_key_path.read_text(encoding="utf-8").strip()
        if not private_key:
            raise ManifestError("--private-key-path contains an empty test key")
        command.extend(("--private-key-path", str(args.private_key_path.absolute())))
    if private_key in notes or any(private_key in url for _, url in platforms.values()):
        raise ManifestError("release notes and download URLs cannot contain the signing key")

    artifacts = {artifact for artifact, _ in platforms.values()}
    input_paths = {
        path.resolve()
        for path in (*artifacts, args.notes_file, args.private_key_path)
        if path is not None
    }
    output_paths = [args.output.resolve()]
    if args.write_sig_sidecars:
        output_paths.extend(signature_path(artifact).resolve() for artifact in artifacts)
    if len(set(output_paths)) != len(output_paths) or input_paths.intersection(output_paths):
        raise ManifestError(
            "updater output paths must be distinct from each other and from input files"
        )

    signatures = {}
    manifest_platforms = {}
    for target, (artifact, url) in platforms.items():
        if target == "darwin-aarch64":
            validate_macos_app_archive(artifact)
        if artifact not in signatures:
            signatures[artifact] = sign_artifact(artifact, target, command, signing_env)
        manifest_platforms[target] = {"signature": signatures[artifact], "url": url}
    manifest = {
        "version": args.version,
        "notes": notes,
        "pub_date": pub_date,
        "platforms": manifest_platforms,
    }
    outputs = {}
    if args.write_sig_sidecars:
        outputs.update(
            (signature_path(artifact), signature) for artifact, signature in signatures.items()
        )
    outputs[args.output] = json.dumps(manifest, ensure_ascii=False, indent=2) + "\n"
    write_outputs(outputs)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, help="Tauri SemVer release version")
    notes = parser.add_mutually_exclusive_group(required=True)
    notes.add_argument("--notes", help="Release notes text")
    notes.add_argument("--notes-file", type=Path, help="UTF-8 release notes file")
    parser.add_argument("--pub-date", help="RFC3339 publication time (defaults to current UTC)")
    parser.add_argument(
        "--platform",
        action="append",
        required=True,
        metavar="TARGET=ARTIFACT_PATH:DOWNLOAD_URL",
        help=(
            "Artifact and URL for darwin-aarch64 or windows-x86_64. Repeat for each target. "
            "The first :https:// or :http:// separates the path and URL. Other colons are allowed."
        ),
    )
    parser.add_argument("--output", type=Path, required=True, help="Destination for latest.json")
    parser.add_argument(
        "--write-sig-sidecars", action="store_true", help="Also write <artifact>.sig files"
    )
    parser.add_argument(
        "--allow-loopback-http", action="store_true", help="Allow HTTP loopback download URLs"
    )
    parser.add_argument(
        "--private-key-path",
        type=Path,
        help=(
            f"Key file for offline local tests only. By default use {PRIVATE_KEY_ENV}. "
            "Set TAURI_SIGNING_PRIVATE_KEY_PASSWORD when the key is encrypted."
        ),
    )
    args = parser.parse_args()
    try:
        generate_manifest(args)
    except ManifestError as error:
        parser.exit(1, f"error: {error}\n")
    except (OSError, UnicodeError):
        parser.exit(1, "error: could not read a signing input or write an updater output\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
