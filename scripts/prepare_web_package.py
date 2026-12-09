#!/usr/bin/env python
# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Prepare ``deeptutor_web`` package data from a Next.js standalone build."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from urllib.parse import quote

if __package__:
    from .generate_third_party_notices import write_npm_notices
    from .stage_candidate_assets import bundle_source
else:
    from generate_third_party_notices import write_npm_notices
    from stage_candidate_assets import bundle_source

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = PROJECT_ROOT / "web"
PACKAGE_DIR = PROJECT_ROOT / "deeptutor_web"
API_PLACEHOLDER = "__NEXT_PUBLIC_API_BASE_PLACEHOLDER__"
AUTH_PLACEHOLDER = "__NEXT_PUBLIC_AUTH_ENABLED_PLACEHOLDER__"
NATIVE_LIBRARY = re.compile(r"\.(?:node|dylib|dll|exe|pyd|so(?:\.\d+)*)$", re.IGNORECASE)


def _clean_package_dir(package_dir: Path) -> None:
    package_dir.mkdir(parents=True, exist_ok=True)
    for child in package_dir.iterdir():
        if child.name == "__init__.py":
            continue
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()


def _exclude_disabled_image_worker(directory: str, names: list[str]) -> set[str]:
    """Exclude optional platform-specific binaries from the universal wheel."""

    path = Path(directory)
    if path.name == "node_modules":
        return {"sharp", "fsevents", "lightningcss-darwin-arm64"}.intersection(names)
    scoped_exclusions = {
        "@img": lambda name: name.startswith("sharp-"),
        "@napi-rs": lambda name: name.startswith("canvas-"),
        "@next": lambda name: name.startswith("swc-"),
        "@rolldown": lambda name: name.startswith("binding-"),
        "@unrs": lambda name: name.startswith("resolver-binding-"),
    }
    if path.parent.name == "node_modules" and path.name in scoped_exclusions:
        return {name for name in names if scoped_exclusions[path.name](name)}
    if path.parent.name == "node_modules":
        return {"lightningcss-darwin-arm64"}.intersection(names)
    return set()


def _verify_build_settings(dist: Path) -> None:
    try:
        config = json.loads((dist / "required-server-files.json").read_text(encoding="utf-8"))[
            "config"
        ]
    except (OSError, ValueError, KeyError) as exc:
        raise SystemExit("The Next.js standalone build configuration is unavailable.") from exc
    env = config.get("env", {})
    if (
        env.get("NEXT_PUBLIC_API_BASE") != API_PLACEHOLDER
        or env.get("NEXT_PUBLIC_AUTH_ENABLED") != AUTH_PLACEHOLDER
    ):
        raise SystemExit("Build with the API and auth placeholders before packaging.")
    if config.get("images", {}).get("unoptimized") is not True:
        raise SystemExit("Disable the platform-specific Next image optimizer before packaging.")


_ALLOWED_USER_PATH_PLACEHOLDERS = {
    "foo",
    "me",
    "myusername",
    "name",
    "user",
    "username",
    "web_user",
    "you",
}
_PATH_SEPARATORS = tuple(
    sorted(
        (
            "/",
            "\\",
            "\\/",
            "\\\\",
            "\\\\\\\\",
            "%2F",
            "%2f",
            "%5C",
            "%5c",
            "%252F",
            "%252f",
            "%255C",
            "%255c",
        ),
        key=len,
        reverse=True,
    )
)


def _percent_hex_case_variants(encoded: str) -> set[str]:
    lowercase = re.sub(r"%[0-9A-F]{2}", lambda match: match.group(0).lower(), encoded)
    return {encoded, lowercase}


def _path_spelling_variants(path: Path) -> set[str]:
    spellings: set[str] = set()
    for root in {str(path), str(path.resolve())}:
        if root == "/":
            continue
        for form in {root, root.replace("\\", "/")}:
            variants = {
                form,
                form.replace("\\", "\\\\"),
                form.replace("\\", "\\\\\\\\"),
                form.replace("/", "\\/"),
            }
            encoded = quote(form, safe="")
            double_encoded = quote(encoded, safe="")
            variants.update(_percent_hex_case_variants(encoded))
            variants.update(_percent_hex_case_variants(double_encoded))
            spellings.update(variant for variant in variants if variant != "/")
    return spellings


def _local_path_spellings() -> list[str]:
    spellings: set[str] = set()
    for candidate in (WEB_DIR, PROJECT_ROOT, Path.home()):
        spellings.update(_path_spelling_variants(candidate))
    return sorted(spellings, key=len, reverse=True)


def _replace_path_spelling(text: str, spelling: str) -> str:
    scrubbed = text
    for separator in _PATH_SEPARATORS:
        scrubbed = scrubbed.replace(spelling + separator, "/")
    return scrubbed.replace(spelling, "/")


def _scrub_local_absolute_paths(text: str) -> str:
    scrubbed = text
    for spelling in _local_path_spellings():
        scrubbed = _replace_path_spelling(scrubbed, spelling)
    return scrubbed


def _validate_no_local_paths_or_env_files(bundle: Path) -> None:
    violations: list[str] = []
    needles = [(spelling, spelling.encode("utf-8")) for spelling in _local_path_spellings()]
    personal_home_patterns = (
        rb"(?<![\w/.-])/Users/([A-Za-z0-9._-]+)",
        rb"(?<![\w/.-])/home/([A-Za-z0-9._-]+)",
        rb"(?i)(?<![\w/.-])[a-z]:[\\/]+users[\\/]+([a-z0-9._-]+)",
    )
    for packaged_file in bundle.rglob("*"):
        if not packaged_file.is_file():
            continue
        relative = packaged_file.relative_to(bundle).as_posix()
        if packaged_file.name == ".env" or packaged_file.name.startswith(".env."):
            violations.append(f"{relative}: environment files must not be packaged")
        data = packaged_file.read_bytes()
        for spelling, needle in needles:
            if needle in data:
                violations.append(f"{relative}: local build path remains")
        usernames = set()
        for pattern in personal_home_patterns:
            usernames.update(
                match.group(1).decode("ascii", errors="ignore").lower()
                for match in re.finditer(pattern, data)
            )
        if any(username not in _ALLOWED_USER_PATH_PLACEHOLDERS for username in usernames):
            violations.append(f"{relative}: personal home path remains")
    if violations:
        raise SystemExit(
            "Packaged frontend contains machine-local paths or environment files:\n"
            + "\n".join(violations[:30])
        )


def _validate_self_contained_standalone(standalone: Path) -> None:
    """Refuse to expand a symlinked shared dependency install into the wheel."""

    root = standalone.resolve()
    escaping: list[str] = []
    for directory, dirnames, filenames in os.walk(standalone, followlinks=False):
        for name in [*dirnames, *filenames]:
            path = Path(directory) / name
            if not path.is_symlink():
                continue
            raw_target = os.readlink(path)
            target = Path(raw_target)
            resolved = (target if target.is_absolute() else path.parent / target).resolve()
            try:
                resolved.relative_to(root)
            except ValueError:
                escaping.append(f"{path.relative_to(standalone).as_posix()} -> {raw_target}")
    if escaping:
        raise SystemExit(
            "The Next.js standalone output contains a symlink outside its own tree; "
            "copying it would expand the dependency installation instead of the traced runtime. "
            "Build with a real web/node_modules install, not a shared symlink.\n"
            + "\n".join(escaping[:20])
        )


def _clear_build_preview_keys(bundle: Path) -> None:
    """Give each installed runtime its own Next.js preview and action keys."""
    prerender = bundle / ".next" / "prerender-manifest.json"
    references = bundle / ".next" / "server" / "server-reference-manifest.json"
    preview_manifest = json.loads(prerender.read_bytes())
    for field in ("previewModeId", "previewModeSigningKey", "previewModeEncryptionKey"):
        preview_manifest["preview"][field] = f"__LEARNER_STUDIO_NEXT_{field.upper()}__"
    prerender.write_text(json.dumps(preview_manifest), encoding="utf-8")
    preview_props = bundle / ".next" / "server" / "preview-props.json"
    if preview_props.is_file():
        props = json.loads(preview_props.read_bytes())
        for field in ("previewModeId", "previewModeSigningKey", "previewModeEncryptionKey"):
            props[field] = f"__LEARNER_STUDIO_NEXT_{field.upper()}__"
        preview_props.write_text(json.dumps(props), encoding="utf-8")
    reference_manifest = json.loads(references.read_bytes())
    if reference_manifest["node"] or reference_manifest["edge"]:
        raise SystemExit(
            "Review server-action key handling before packaging Next.js server actions."
        )
    reference_manifest["encryptionKey"] = "__LEARNER_STUDIO_NEXT_ENCRYPTIONKEY__"
    references.write_text(json.dumps(reference_manifest), encoding="utf-8")


def _validate_complete_bundle(bundle: Path) -> None:
    """Reject hollow or partial Next standalone assets before they enter a wheel."""

    required = [
        bundle / "server.js",
        bundle / "package.json",
        bundle / ".next" / "BUILD_ID",
        bundle / ".next" / "build-manifest.json",
        bundle / ".next" / "routes-manifest.json",
        bundle / ".next" / "required-server-files.json",
        bundle / ".next" / "prerender-manifest.json",
    ]
    missing = [path.relative_to(bundle).as_posix() for path in required if not path.is_file()]
    static_files = (
        [path for path in (bundle / ".next" / "static").rglob("*") if path.is_file()]
        if (bundle / ".next" / "static").is_dir()
        else []
    )
    html_files = (
        [path for path in (bundle / ".next" / "server").rglob("*.html") if path.is_file()]
        if (bundle / ".next" / "server").is_dir()
        else []
    )
    problems = []
    if missing:
        problems.append("missing required standalone files: " + ", ".join(missing))
    if (bundle / "server.js").is_file() and (bundle / "server.js").stat().st_size == 0:
        problems.append("server.js is empty")
    if not static_files:
        problems.append("no browser assets under .next/static")
    if not html_files:
        problems.append("no prerendered .html application assets under .next/server")
    if problems:
        detail = "; ".join(problems)
        raise SystemExit(
            "ERROR: frontend package assets are incomplete; refusing to produce a hollow wheel. "
            "Build the frontend with Node 22 first. / "
            "错误：前端打包资产不完整，已拒绝生成空壳 wheel；请先使用 Node 22 完成生产构建。 "
            + detail
        )


def prepare_web_package(*, skip_build: bool = False, candidate_output: Path | None = None) -> None:
    if not skip_build:
        npm = shutil.which("npm")
        if npm is None:
            raise SystemExit("Install Node.js and npm to build the frontend package.")
        env = dict(
            os.environ,
            DEEPTUTOR_NEXT_DIST_DIR=".next",
            NEXT_PUBLIC_API_BASE=API_PLACEHOLDER,
            NEXT_PUBLIC_API_BASE_EXTERNAL=API_PLACEHOLDER,
            NEXT_PUBLIC_AUTH_ENABLED=AUTH_PLACEHOLDER,
            NEXT_TELEMETRY_DISABLED="1",
        )
        subprocess.run([npm, "run", "build"], cwd=WEB_DIR, env=env, check=True)

    dist = WEB_DIR / ".next"
    standalone = dist / "standalone"
    static_dir = dist / "static"
    public_dir = WEB_DIR / "public"
    if not (standalone / "server.js").is_file() or not static_dir.is_dir():
        raise SystemExit(
            "The standalone server or static assets are missing. Omit --skip-build to build them."
        )
    _verify_build_settings(dist)
    _validate_self_contained_standalone(standalone)

    with TemporaryDirectory(prefix=".web-package-", dir=PACKAGE_DIR.parent) as temporary:
        bundle = Path(temporary) / "bundle"
        shutil.copytree(standalone, bundle, ignore=_exclude_disabled_image_worker)
        shutil.copytree(static_dir, bundle / ".next" / "static", dirs_exist_ok=True)
        if public_dir.is_dir():
            shutil.copytree(public_dir, bundle / "public", dirs_exist_ok=True)
        _validate_complete_bundle(bundle)
        runtime_manifest = bundle / "package.json"
        manifest = json.loads(runtime_manifest.read_bytes())
        manifest.pop("devDependencies", None)
        runtime_manifest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        native_files = sorted(
            str(path.relative_to(bundle))
            for path in bundle.rglob("*")
            if path.is_file() and NATIVE_LIBRARY.search(path.name)
        )
        if native_files:
            raise SystemExit(
                "Cannot build a universal wheel with native frontend libraries:\n"
                + "\n".join(native_files)
            )
        if candidate_output is not None:
            write_npm_notices(WEB_DIR, bundle)
            _clear_build_preview_keys(bundle)
        for packaged_file in bundle.rglob("*"):
            if not packaged_file.is_file():
                continue
            try:
                scrubbed = packaged_file.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            original = scrubbed
            scrubbed = _scrub_local_absolute_paths(scrubbed)
            if scrubbed != original:
                packaged_file.write_text(scrubbed, encoding="utf-8")
        _validate_no_local_paths_or_env_files(bundle)
        if candidate_output is not None:
            bundle_source(bundle, candidate_output)
        (bundle / "BUILD_INFO").write_text(
            "Generated by scripts/prepare_web_package.py from web/.next/standalone.\n",
            encoding="utf-8",
        )
        _clean_package_dir(PACKAGE_DIR)
        for child in bundle.iterdir():
            shutil.move(child, PACKAGE_DIR / child.name)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--skip-build",
        action="store_true",
        help="Copy an existing web/.next/standalone build without running npm.",
    )
    parser.add_argument(
        "--candidate-output",
        type=Path,
        help="Bundle the clean Git commit's source and put a matching archive in this folder.",
    )
    args = parser.parse_args()
    prepare_web_package(skip_build=args.skip_build, candidate_output=args.candidate_output)


if __name__ == "__main__":
    main()
