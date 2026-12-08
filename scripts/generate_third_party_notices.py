#!/usr/bin/env python3
"""Generate THIRD_PARTY_NOTICES.md from machine-readable inputs.

Modes:
  (default)                      write THIRD_PARTY_NOTICES.md
  --check                        fail if the committed file drifts or validation fails (CI gate)
  --verify-wheel PATH            validate a built wheel (or extracted wheel dir) post-build:
                                 sharp/libvips/native binaries fail; node_modules composition
                                 is compared with scripts/licenses/wheel-runtime-manifest.json
  --extract-wheel-manifest PATH  refresh wheel-runtime-manifest.json from a built wheel
  --refresh-python-cache         refresh python-licenses-cache.json from the PyPI JSON API
                                 (network; maintainer use only — generation itself is offline)

Inputs (all committed, all hashed into the generated header):
  web/package-lock.json                        npm production closure + license fields
  requirements/macos-arm64-py312-core.lock.txt online production dependency pins
  requirements/local-runtime.lock.txt          local full-runtime Python pins
  scripts/licenses/overrides.toml              manual license rulings
  scripts/licenses/python-licenses-cache.json  PyPI license metadata cache
  scripts/licenses/wheel-runtime-manifest.json wheel node_modules composition
  scripts/licenses/texts/<id>.txt              canonical license texts
  web/public/*/sources.json                    brand-asset provenance registries

Standard library only, so the CI gate needs no dependency installation.
"""

from __future__ import annotations

import argparse
from email.parser import BytesParser
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import stat
import sys
from tempfile import TemporaryDirectory
import tomllib
import zipfile

if __package__:
    from .check_brand_assets import violations_for
else:
    from check_brand_assets import violations_for

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LICENSES_DIR = PROJECT_ROOT / "scripts" / "licenses"
TARGET = PROJECT_ROOT / "THIRD_PARTY_NOTICES.md"

NPM_LOCK = PROJECT_ROOT / "web" / "package-lock.json"
NPM_LICENSES = "THIRD_PARTY_NPM_LICENSES.txt"
CARGO_MANIFEST = PROJECT_ROOT / "apps" / "desktop" / "src-tauri" / "Cargo.toml"
CARGO_LOCK = PROJECT_ROOT / "apps" / "desktop" / "src-tauri" / "Cargo.lock"
DESKTOP_CARGO_INVENTORY = LICENSES_DIR / "desktop-cargo-inventory.json"
DESKTOP_RUNTIME_MANIFEST = LICENSES_DIR / "desktop-runtimes.json"
DESKTOP_INSTALLER = PROJECT_ROOT / "packaging" / "macos-fast-install" / "install-online.sh"
MINERU_LEGACY_FIXTURE = (
    PROJECT_ROOT / "tests/fixtures/lightrag_bridge/mineru-legacy-official-example/content_list.json"
)
LICENSE_FILES = (
    "LICENSE",
    "LICENSE-APACHE-2.0",
    "NOTICE",
    "MODIFICATIONS.md",
    "THIRD_PARTY_NOTICES.md",
)
WHEEL_MANIFEST = LICENSES_DIR / "wheel-runtime-manifest.json"
PREVIEW_EXTRAS = ("claude-model-sync", "pdf-authoring", "perplexity", "pocketbase")
PY_LOCKS = [
    (
        "default online install (macOS arm64, Python 3.12)",
        PROJECT_ROOT / "requirements" / "macos-arm64-py312-core.lock.txt",
    ),
    (
        "local reference pins (includes development and optional packages)",
        PROJECT_ROOT / "requirements" / "local-runtime.lock.txt",
    ),
]
BRAND_REGISTRIES = [
    ("provider", PROJECT_ROOT / "web" / "public" / "provider-icons" / "sources.json"),
    ("connected-agent", PROJECT_ROOT / "web" / "public" / "agent-icons" / "sources.json"),
    (
        "knowledge-engine",
        PROJECT_ROOT / "web" / "public" / "knowledge-engine-icons" / "sources.json",
    ),
]

# Licenses that must never ship in the distributed closure unless an override
# explicitly accepts them (PyMuPDF AGPL / pyte LGPL are the accepted cases).
COPYLEFT_RE = re.compile(r"GPL|AGPL|LGPL|SSPL|CC-BY-NC", re.IGNORECASE)

VALIDATION_ERRORS: list[str] = []


def fail(message: str) -> None:
    VALIDATION_ERRORS.append(message)


def sha256_text(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# npm production closure
# ---------------------------------------------------------------------------


def _lock_entry_key(packages: dict, name: str, base: str = "") -> str | None:
    cand = base
    while True:
        key = (cand + "/node_modules/" + name) if cand else ("node_modules/" + name)
        if key in packages:
            return key
        if not cand:
            return None
        m = re.match(r"^(.*)/node_modules/[^/]+$", cand)
        cand = m.group(1) if m else ""


def npm_production_closure(packages: dict) -> dict[str, dict]:
    """BFS from the root package's production dependencies.

    Follows dependencies, optionalDependencies and non-optional peerDependencies.
    npm's `dev` flags are intentionally ignored for transitive entries: anything a
    production package depends on is installed for production regardless of how npm
    classified shared dev usage. Over-inclusion in a notices file is harmless;
    under-inclusion is a compliance defect.
    """
    root = packages[""]
    seen: dict[str, dict] = {}
    work = [(name, "") for name in root.get("dependencies", {})]
    while work:
        name, base = work.pop(0)
        key = _lock_entry_key(packages, name, base)
        if key is None or key in seen:
            continue
        entry = packages[key]
        seen[key] = entry
        deps = list(entry.get("dependencies", {})) + list(entry.get("optionalDependencies", {}))
        optional_peers = {
            k for k, v in entry.get("peerDependenciesMeta", {}).items() if v.get("optional")
        }
        peers = [p for p in entry.get("peerDependencies", {}) if p not in optional_peers]
        for dep in deps + peers:
            work.append((dep, key))
    return seen


def closure_unique_items(seen: dict[str, dict]) -> dict[tuple[str, str], dict]:
    """Collapse lock paths to unique (name, version) pairs."""
    items: dict[tuple[str, str], dict] = {}
    for key, entry in seen.items():
        m = re.search(r"node_modules/((?:@[^/]+/)?[^/]+)$", key)
        items.setdefault((m.group(1), entry["version"]), entry)
    return items


# ---------------------------------------------------------------------------
# license expression normalization
# ---------------------------------------------------------------------------

_LICENSE_ALIASES = {
    "mit": "MIT",
    "mit/x11": "MIT",
    "mit license": "MIT",
    "the mit license": "MIT",
    "isc": "ISC",
    "isc license": "ISC",
    "apache-2.0": "Apache-2.0",
    "apache 2.0": "Apache-2.0",
    "apache license, version 2.0": "Apache-2.0",
    "apache license 2.0": "Apache-2.0",
    "apache license version 2.0": "Apache-2.0",
    "bsd": "BSD-3-Clause",
    "bsd license": "BSD-3-Clause",
    "bsd-3-clause": "BSD-3-Clause",
    "bsd-2-clause": "BSD-2-Clause",
    "3-clause bsd license": "BSD-3-Clause",
    "cc0-1.0": "CC0-1.0",
    "cc-by-4.0": "CC-BY-4.0",
    "0bsd": "0BSD",
    "unlicense": "Unlicense",
    "blueoak-1.0.0": "BlueOak-1.0.0",
    "zlib": "Zlib",
    "python-2.0": "Python-2.0",
    "psf-2.0": "PSF-2.0",
    "mpl-2.0": "MPL-2.0",
    "mit-0": "MIT-0",
    "mit-cmu": "MIT-CMU",
}

_LICENSE_OPERATORS = {"AND", "OR", "WITH"}
_LICENSE_EXCEPTIONS = {"LLVM-exception"}


def _strip_outer_parentheses(text: str) -> str:
    """Remove balanced outer parentheses without changing nested expressions."""
    while text.startswith("(") and text.endswith(")"):
        depth = 0
        balanced = True
        for index, char in enumerate(text):
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0 and index != len(text) - 1:
                    balanced = False
                    break
        if not balanced or depth != 0:
            break
        text = text[1:-1].strip()
    return text


def normalize_license(raw: str) -> str | None:
    """Normalize a license string to a canonical SPDX-ish expression.

    Returns None when the string cannot be interpreted — the caller must then
    require an override instead of guessing.
    """
    text = raw.strip()
    if not text:
        return None
    lowered = text.lower().strip("()")
    if lowered in _LICENSE_ALIASES:
        return _LICENSE_ALIASES[lowered]
    # Cargo metadata contains a few historical slash-separated expressions.
    # Treat a slash as the SPDX OR operator after handling the MIT/X11 alias.
    inner = _strip_outer_parentheses(re.sub(r"\s*/\s*", " OR ", text))
    token_re = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\-+]*|[()]")
    tokens = token_re.findall(inner)
    if not tokens or "".join(tokens) != re.sub(r"\s+", "", inner):
        return None
    known_ids = {
        "MIT",
        "ISC",
        "Apache-2.0",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "CC0-1.0",
        "CC-BY-4.0",
        "0BSD",
        "Unlicense",
        "BlueOak-1.0.0",
        "Zlib",
        "Unicode-3.0",
        "Python-2.0",
        "PSF-2.0",
        "MPL-2.0",
        "MIT-0",
        "MIT-CMU",
        "CDLA-Permissive-2.0",
        "LGPL-2.1-or-later",
        "LGPL-3.0-only",
        "LGPL-3.0-or-later",
        "AGPL-3.0-only",
        "AGPL-3.0-or-later",
        "GPL-3.0-or-later",
        "GPL-2.0-or-later",
        "CNRI-Python",
        "LicenseRef-Artifex-Commercial",
        *_LICENSE_EXCEPTIONS,
    }
    normalized: list[str] = []
    for token in tokens:
        if token in _LICENSE_OPERATORS or token in {"(", ")"}:
            normalized.append(token)
            continue
        canonical = _LICENSE_ALIASES.get(token.lower(), token)
        if canonical not in known_ids:
            return None
        normalized.append(canonical)
    return " ".join(normalized).replace("( ", "(").replace(" )", ")")


# ---------------------------------------------------------------------------
# python pin parsing + PyPI cache refresh
# ---------------------------------------------------------------------------


def parse_python_pins(lock_path: Path) -> list[tuple[str, str]]:
    pins = []
    for line in lock_path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^([A-Za-z0-9_.\-]+)==(\S+?)\s*\\?$", line.strip())
        if m:
            pins.append((m.group(1), m.group(2)))
    return pins


def refresh_python_cache() -> int:
    import urllib.request

    cache_path = LICENSES_DIR / "python-licenses-cache.json"
    pins: dict[tuple[str, str], str] = {}
    for _, lock in PY_LOCKS:
        for name, version in parse_python_pins(lock):
            pins.setdefault((name.lower(), version), name)
    cached = {}
    if cache_path.exists():
        cached = json.loads(cache_path.read_text())["packages"]
    errors = []
    for (lower, version), original in sorted(pins.items()):
        key = f"{lower}@{version}"
        if key in cached:
            continue
        url = f"https://pypi.org/pypi/{original}/{version}/json"
        try:
            with urllib.request.urlopen(url, timeout=30) as response:
                info = json.load(response)["info"]
            cached[key] = {
                "name": original,
                "version": version,
                "license_expression": info.get("license_expression") or None,
                "license_legacy": (info.get("license") or "").strip() or None,
                "license_classifiers": [
                    c for c in info.get("classifiers", []) if c.startswith("License")
                ],
                "home_page": info.get("home_page") or info.get("project_url"),
            }
            print(f"cached {key}")
        except Exception as exc:  # noqa: BLE001 - report all failures at the end
            errors.append(f"{key}: {exc}")
    if errors:
        print("PyPI refresh failures:", file=sys.stderr)
        print("\n".join(errors), file=sys.stderr)
        return 1
    out = {
        "generated_by": "scripts/generate_third_party_notices.py --refresh-python-cache",
        "source": "PyPI JSON API per pinned version",
        "packages": {k: cached[k] for k in sorted(cached)},
    }
    cache_path.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {cache_path.relative_to(PROJECT_ROOT)} with {len(cached)} entries")
    return 0


# ---------------------------------------------------------------------------
# wheel inspection
# ---------------------------------------------------------------------------


def scan_wheel_node_modules(root: Path) -> tuple[list[dict], list[dict]]:
    """Read every named package manifest in the installed server tree."""
    runtime, compiled = [], []
    for pkg_json in sorted(root.rglob("package.json")):
        data = json.loads(pkg_json.read_text(encoding="utf-8"))
        name = data.get("name")
        if not name:
            continue  # Next emits package.json files containing only a module type.
        rel = pkg_json.parent.relative_to(root).as_posix()
        entry = {
            "name": name,
            "version": data.get("version"),
            "license": data.get("license"),
            "path": rel,
        }
        destination = compiled if rel.startswith("next/dist/compiled/") else runtime
        destination.append(entry)
    compiled.sort(key=lambda x: x["path"])
    runtime.sort(key=lambda x: (x["name"], x["path"]))
    return runtime, compiled


def extract_wheel(target: Path, work: Path) -> Path:
    """Check ZIP member paths before extracting for inspection."""
    if target.is_dir():
        return target
    extract_dir = work / "wheel-extract"
    with zipfile.ZipFile(target) as archive:
        seen = set()
        for member in archive.infolist():
            name = member.filename.removesuffix("/")
            normalized = PurePosixPath(name)
            if (
                name in seen
                or "\\" in name
                or normalized.is_absolute()
                or ".." in normalized.parts
                or normalized.as_posix() != name
                or stat.S_ISLNK(member.external_attr >> 16)
            ):
                raise ValueError("Wheel contains a duplicate, unsafe or noncanonical ZIP member.")
            seen.add(name)
        archive.extractall(extract_dir)
    return extract_dir


NATIVE_RE = re.compile(
    r"\.(?:node|dylib|dll|exe|pyd|so(?:\.\d+)*|a|o|obj|lib|bundle)$", re.IGNORECASE
)
FORBIDDEN_PACKAGE = re.compile(r"(?:^|[-_.])(?:sharp|libvips)(?:$|[-_.])", re.IGNORECASE)
NEXT_SHARP_ADAPTER = Path("deeptutor_web/node_modules/next/dist/server/image-optimizer/sharp.js")


def is_forbidden_package_part(part: str) -> bool:
    return bool(FORBIDDEN_PACKAGE.search(part))


def is_forbidden_wheel_path(relative: Path) -> bool:
    if relative == NEXT_SHARP_ADAPTER:
        return False
    return any(is_forbidden_package_part(part) for part in relative.parts)


NATIVE_MAGIC = {
    bytes.fromhex(value)
    for value in (
        "7f454c46",
        "feedface",
        "cefaedfe",
        "feedfacf",
        "cffaedfe",
        "cafebabe",
        "bebafeca",
        "cafebabf",
        "bfbafeca",
    )
}
NPM_NOTICE_FILE = re.compile(
    r"^(?:licen[sc]e|copying|copyright|notice|ofl)(?:$|[._-])", re.IGNORECASE
)


def is_native(path: Path) -> bool:
    if NATIVE_RE.search(path.name):
        return True
    with path.open("rb") as file:
        header = file.read(8)
    return header[:4] in NATIVE_MAGIC or header.startswith((b"MZ", b"!<arch>\n", b"!<thin>\n"))


def shipped_assets(web: Path) -> dict[str, dict[str, str]]:
    fonts, pdfjs = {}, {}
    for path in sorted((web / ".next").rglob("*")):
        if not path.is_file():
            continue
        relative = path.relative_to(web).as_posix()
        if relative.startswith(".next/static/media/KaTeX_"):
            fonts[relative] = sha256_text(path)
        elif path.name.startswith("pdf.worker.min.") and path.suffix == ".mjs":
            pdfjs[relative] = sha256_text(path)
    for path in sorted((web / "public" / "pdfjs").rglob("*")):
        if path.is_file():
            pdfjs[path.relative_to(web).as_posix()] = sha256_text(path)
    return {"katex_fonts": fonts, "pdfjs_assets": pdfjs}


def _reviewed_optional_notice(key: str, entry: dict, overrides: dict) -> Path:
    name = key.rsplit("node_modules/", 1)[-1]
    label = f"{name}@{entry['version']}"
    saved = overrides.get("npm_notice_files", {}).get(label)
    if not entry.get("optional") or not saved or entry.get("integrity") != saved["integrity"]:
        raise ValueError(
            f"Missing {label}: install the locked package or supply its verified original notice."
        )
    path = LICENSES_DIR / saved["file"]
    if not path.is_file() or sha256_text(path) != saved["sha256"]:
        raise ValueError(f"The retained npm notice for {label} is missing or has changed.")
    return path


def write_npm_notices(web: Path, output: Path) -> None:
    """Preserve upstream license files dropped by standalone tracing/minification."""
    packages = json.loads((web / "package-lock.json").read_text(encoding="utf-8"))["packages"]
    overrides = load_overrides()
    parts = ["Third-party npm license texts and attribution for Learner Studio\n"]
    seen: set[tuple[str, str]] = set()

    def append(path: Path, label: str) -> None:
        parts.extend(
            (f"\n===== {label} · {path.name} =====\n", path.read_text(encoding="utf-8-sig"))
        )

    for key, entry in sorted(npm_production_closure(packages).items()):
        directory = web / key
        if any(
            FORBIDDEN_PACKAGE.search(part) for part in directory.relative_to(web).parts
        ) or key.startswith(("node_modules/@next/swc-", "node_modules/@napi-rs/canvas-")):
            continue  # Build-only and unused optional native packages.
        manifest_path = directory / "package.json"
        if not manifest_path.is_file():
            notice = _reviewed_optional_notice(key, entry, overrides)
            name, version = key.rsplit("node_modules/", 1)[-1], entry["version"]
            if (name, version) not in seen:
                append(notice, f"{name}@{version}")
                seen.add((name, version))
            continue
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        name, version = manifest["name"], manifest["version"]
        if version != entry["version"]:
            raise ValueError(f"Installed npm version differs from the lock at {key}.")
        if (name, version) in seen:
            continue
        seen.add((name, version))
        notices = sorted(
            file
            for file in directory.iterdir()
            if file.is_file() and NPM_NOTICE_FILE.match(file.name)
        )
        for notice in notices:
            append(notice, f"{name}@{version}")
        if not notices:
            # Some npm tarballs only carry a license identifier and attribution.
            license_id, _ = resolve_npm_license(name, version, entry, overrides)
            author = manifest.get("author")
            if isinstance(author, dict):
                author = author.get("name")
            repository = manifest.get("repository")
            if isinstance(repository, dict):
                repository = repository.get("url")
            parts.append(f"\n===== {name}@{version} · {license_id} =====\n")
            parts.append(f"Upstream attribution: {author or repository or name}\n")
            for identifier in license_ids_in_expression(license_id):
                parts.append(load_license_text(identifier) or "")
    compiled = web / "node_modules" / "next" / "dist" / "compiled"
    for notice in sorted(compiled.rglob("*")):
        if notice.is_file() and NPM_NOTICE_FILE.match(notice.name):
            append(notice, f"Next.js vendored {notice.parent.relative_to(compiled).as_posix()}")
    parts.extend(
        (
            "\n===== KaTeX fonts · OFL-1.1 =====\n",
            "Copyright (c) 2009-2010, Design Science, Inc. (<www.mathjax.org>)",
            "Copyright (c) 2014-2018 Khan Academy (<www.khanacademy.org>)",
            "Reserved Font Names are recorded in the fonts, including KaTeX_AMS, KaTeX_Main and KaTeX_Math.",
            load_license_text("OFL-1.1"),
            "\n===== QuickJS (PDF.js WASM) · MIT =====\n",
            (load_license_text("MIT") or "").replace(
                "Copyright (c) <year> <copyright holders>",
                "Copyright (c) 2017-2021 Fabrice Bellard and Charlie Gordon",
            ),
        )
    )
    (output / NPM_LICENSES).write_text("\n".join(parts), encoding="utf-8")


def verify_python_metadata(root: Path) -> list[str]:
    project = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))[
        "project"
    ]
    version = re.search(
        r'^__version__ = "([^"]+)"',
        (PROJECT_ROOT / "deeptutor/__version__.py").read_text(),
        re.MULTILINE,
    )[1]
    info = root / f"learner_studio-{version}.dist-info"
    if sorted(path.name for path in root.glob("*.dist-info")) != [info.name]:
        return ["The wheel has unexpected distribution metadata paths."]
    results = []
    for name in LICENSE_FILES:
        shipped = info / "licenses" / name
        if not shipped.is_file() or sha256_text(shipped) != sha256_text(PROJECT_ROOT / name):
            results.append(f"Required license document missing or changed: {name}.")
    metadata = BytesParser().parsebytes((info / "METADATA").read_bytes())
    if (
        metadata["Name"] != project["name"]
        or metadata["Version"] != version
        or metadata["License-Expression"] != project["license"]
        or set((metadata["Requires-Python"] or "").split(","))
        != set(project["requires-python"].split(","))
        or set(metadata.get_all("License-File", [])) != set(LICENSE_FILES)
    ):
        results.append("The built distribution identity, Python range or license metadata changed.")
    extras = project["optional-dependencies"]
    if set(metadata.get_all("Provides-Extra", [])) != {key.replace("_", "-") for key in extras}:
        results.append("The built distribution extras differ from pyproject.toml.")
    lock_names = {name.lower() for name, _ in parse_python_pins(PY_LOCKS[0][1])}
    local_pins = dict(parse_python_pins(PY_LOCKS[1][1]))

    def name(requirement: str) -> str:
        return re.match(r"[\w.-]+", requirement)[0].lower().replace("_", "-")

    def groups(requirements: list[str]) -> dict[str, set[str]]:
        result: dict[str, set[str]] = {"": set()}
        for requirement in requirements:
            extra = re.search(r"""\bextra\s*==\s*['"]([^'"]+)['"]""", requirement)
            result.setdefault(extra[1] if extra else "", set()).add(name(requirement))
        return result

    actual = groups(metadata.get_all("Requires-Dist", []))
    default_direct = {name(line) for line in project["dependencies"]}
    windows_only = {
        name(line) for line in project["dependencies"] if "sys_platform == 'win32'" in line
    }
    if actual[""] != default_direct or not default_direct - windows_only <= lock_names:
        results.append(
            "The wheel's default direct dependencies differ from the project or online lock."
        )
    blocked = {
        "rapidocr-onnxruntime",
        "onnxruntime",
        "pymupdf4llm",
        "opencv-python",
        "shapely",
        "pyclipper",
    }
    if blocked & lock_names or dict(parse_python_pins(PY_LOCKS[0][1])).get("pymupdf") != "1.26.7":
        results.append(
            "The default lock must retain PyMuPDF 1.26.7 without optional OCR or PyMuPDF4LLM."
        )
    for extra in PREVIEW_EXTRAS:
        expected = {name(line) for line in extras[extra]}
        if (
            actual.get(extra) != expected
            or expected & lock_names
            or not expected <= local_pins.keys()
        ):
            results.append(
                f"Declared opt-in {extra} disagrees with wheel metadata or the scoped locks."
            )
    return results


def verify_wheel(target: Path) -> list[str]:
    """Validate the full candidate wheel, returning categorical violations."""
    try:
        with TemporaryDirectory() as tmp:
            root = extract_wheel(target, Path(tmp))
            return inspect_wheel(root)
    except (ValueError, OSError, TypeError, AttributeError, KeyError, zipfile.BadZipFile) as error:
        return [f"The wheel could not be checked ({type(error).__name__})."]


def inspect_wheel(root: Path) -> list[str]:
    violations = verify_python_metadata(root)
    wheel_web = root / "deeptutor_web"
    for path in root.rglob("*"):
        relative = path.relative_to(root)
        if path.is_symlink():
            violations.append(f"Symlink must not ship: {relative}")
        elif is_forbidden_wheel_path(relative):
            violations.append(f"sharp/libvips must not ship: {relative}")
        elif path.is_file() and is_native(path):
            violations.append(f"Native binary must not ship: {relative}")

    manifest = json.loads(WHEEL_MANIFEST.read_text(encoding="utf-8"))
    runtime, compiled = scan_wheel_node_modules(wheel_web / "node_modules")
    for key, packages in (("runtime_packages", runtime), ("next_compiled_packages", compiled)):
        actual = {entry["path"]: entry for entry in packages}
        expected = {entry["path"]: entry for entry in manifest[key]}
        for path in sorted(actual.keys() | expected.keys()):
            if actual.get(path) != expected.get(path):
                violations.append(f"{key} name/path/version/license drift: {path}")

    for kind, assets in shipped_assets(wheel_web).items():
        expected = manifest[kind]
        for relative in sorted(assets.keys() | expected.keys()):
            if assets.get(relative) != expected.get(relative):
                violations.append(f"{kind} missing, added or changed: {relative}")
    notices = wheel_web / NPM_LICENSES
    if not notices.is_file() or sha256_text(notices) != manifest["npm_licenses_sha256"]:
        violations.append("The bundled npm copyright and license texts are missing or changed.")

    for _, registry in BRAND_REGISTRIES:
        directory = wheel_web / "public" / registry.parent.name
        violations.extend(violations_for(directory))
        for path in registry.parent.rglob("*"):
            if path.is_file():
                relative = path.relative_to(registry.parent)
                shipped = directory / relative
                if not shipped.is_file() or sha256_text(path) != sha256_text(shipped):
                    violations.append(
                        f"Brand metadata or asset missing or changed: {directory.name}/{relative}"
                    )
    return violations


def extract_wheel_manifest(target: Path) -> int:
    with TemporaryDirectory() as tmp:
        root = extract_wheel(target, Path(tmp))
        web = root / "deeptutor_web"
        runtime, compiled = scan_wheel_node_modules(web / "node_modules")
        data = {
            "generated_by": "scripts/generate_third_party_notices.py --extract-wheel-manifest",
            "reference_wheel": target.name,
            "notes": "Next.js vendored package metadata and exact shipped PDF.js, KaTeX and npm license bytes.",
            "runtime_packages": runtime,
            "next_compiled_packages": compiled,
            **shipped_assets(web),
            "npm_licenses_sha256": sha256_text(web / NPM_LICENSES),
        }
    WHEEL_MANIFEST.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(
        f"wrote {WHEEL_MANIFEST.relative_to(PROJECT_ROOT)}: {len(runtime)} runtime + {len(compiled)} compiled packages"
    )
    return 0


# ---------------------------------------------------------------------------
# input loading
# ---------------------------------------------------------------------------


def load_overrides() -> dict:
    return tomllib.loads((LICENSES_DIR / "overrides.toml").read_text(encoding="utf-8"))


def load_cargo_lock() -> dict:
    with CARGO_LOCK.open("rb") as handle:
        return tomllib.load(handle)


def cargo_package_key(package: dict) -> tuple[str, str, str, str | None]:
    return (
        package.get("name", ""),
        package.get("version", ""),
        package.get("source", ""),
        package.get("checksum"),
    )


def validate_desktop_cargo_inventory() -> list[dict]:
    """Validate the offline Cargo metadata snapshot against Cargo.lock."""
    if not DESKTOP_CARGO_INVENTORY.exists():
        fail(f"missing desktop Cargo inventory: {DESKTOP_CARGO_INVENTORY}")
        return []
    inventory = json.loads(DESKTOP_CARGO_INVENTORY.read_text(encoding="utf-8"))
    if inventory.get("schema_version") != 1:
        fail("desktop Cargo inventory has an unsupported schema_version")
    expected_lock_name = str(CARGO_LOCK.relative_to(PROJECT_ROOT))
    if inventory.get("lockfile") != expected_lock_name:
        fail(
            f"desktop Cargo inventory points to {inventory.get('lockfile')!r}, "
            f"expected {expected_lock_name!r}"
        )
    actual_lock_sha = sha256_text(CARGO_LOCK)
    if inventory.get("lock_sha256") != actual_lock_sha:
        fail(
            "desktop Cargo inventory is stale: its Cargo.lock sha256 does not match "
            f"{expected_lock_name}"
        )

    lock_packages = load_cargo_lock().get("package", [])
    registry_packages = [
        package for package in lock_packages if package.get("source", "").startswith("registry+")
    ]
    recorded = inventory.get("packages")
    if not isinstance(recorded, list):
        fail("desktop Cargo inventory packages must be a list")
        return []
    expected_keys = {cargo_package_key(package) for package in registry_packages}
    recorded_keys = {cargo_package_key(package) for package in recorded}
    if len(recorded_keys) != len(recorded):
        fail("desktop Cargo inventory contains duplicate package identities")
    missing = expected_keys - recorded_keys
    extra = recorded_keys - expected_keys
    if missing:
        fail(f"desktop Cargo inventory is missing {len(missing)} Cargo.lock packages")
    if extra:
        fail(f"desktop Cargo inventory has {len(extra)} packages absent from Cargo.lock")
    if inventory.get("workspace_package_count") != len(lock_packages):
        fail("desktop Cargo inventory workspace_package_count disagrees with Cargo.lock")
    if inventory.get("registry_package_count") != len(registry_packages):
        fail("desktop Cargo inventory registry_package_count disagrees with Cargo.lock")

    for package in recorded:
        raw_license = package.get("license")
        if not raw_license:
            fail(
                f"desktop crate {package.get('name')}@{package.get('version')} has no license metadata"
            )
            continue
        if normalize_license(str(raw_license)) is None:
            fail(
                f"desktop crate {package.get('name')}@{package.get('version')} license "
                f"{raw_license!r} does not normalize"
            )
    return recorded


def load_desktop_runtime_manifest() -> dict:
    if not DESKTOP_RUNTIME_MANIFEST.exists():
        fail(f"missing desktop runtime manifest: {DESKTOP_RUNTIME_MANIFEST}")
        return {"runtimes": [], "webview2": {}}
    manifest = json.loads(DESKTOP_RUNTIME_MANIFEST.read_text(encoding="utf-8"))
    if manifest.get("schema_version") != 1:
        fail("desktop runtime manifest has an unsupported schema_version")
    runtimes = manifest.get("runtimes")
    if not isinstance(runtimes, list) or not runtimes:
        fail("desktop runtime manifest must contain at least one runtime")
        runtimes = []
    installer_text = DESKTOP_INSTALLER.read_text(encoding="utf-8")
    for runtime in runtimes:
        for field in ("id", "name", "version", "license", "artifact", "source_url", "note"):
            if not runtime.get(field):
                fail(f"desktop runtime entry is missing {field}: {runtime.get('id', '?')}")
        license_id = normalize_license(str(runtime.get("license", "")))
        if license_id is None:
            fail(f"desktop runtime {runtime.get('id', '?')} license does not normalize")
        variable = runtime.get("installer_variable")
        if variable:
            match = re.search(rf"(?m)^{re.escape(variable)}=([^\n]+)$", installer_text)
            if match is None:
                fail(
                    f"desktop runtime {runtime.get('id', '?')} installer variable {variable} is absent"
                )
            elif match.group(1).strip() != str(runtime.get("version")):
                fail(
                    f"desktop runtime {runtime.get('id', '?')} version {runtime.get('version')} "
                    f"disagrees with {variable}={match.group(1).strip()}"
                )
    webview2 = manifest.get("webview2")
    if not isinstance(webview2, dict) or not webview2.get("name") or not webview2.get("note"):
        fail("desktop runtime manifest must include a WebView2 bootstrapper note")
    return manifest


def input_hashes() -> dict[str, str]:
    files = [
        NPM_LOCK,
        PROJECT_ROOT / "pyproject.toml",
        *(lock for _, lock in PY_LOCKS),
        CARGO_MANIFEST,
        CARGO_LOCK,
        DESKTOP_CARGO_INVENTORY,
        DESKTOP_RUNTIME_MANIFEST,
        DESKTOP_INSTALLER,
        MINERU_LEGACY_FIXTURE,
        LICENSES_DIR / "overrides.toml",
        LICENSES_DIR / "python-licenses-cache.json",
        LICENSES_DIR / "wheel-runtime-manifest.json",
        *(path for _, path in BRAND_REGISTRIES),
    ]
    return {str(f.relative_to(PROJECT_ROOT)): sha256_text(f)[:12] for f in files if f.exists()}


# ---------------------------------------------------------------------------
# license resolution
# ---------------------------------------------------------------------------


def resolve_npm_license(
    name: str, version: str, entry: dict, overrides: dict
) -> tuple[str, str | None]:
    """Return (license expression, note). Requires the license to normalize."""
    key_nv = f"{name}@{version}".lower()
    key_any = f"{name}@*".lower()
    npm_over = {k.lower(): v for k, v in overrides.get("npm", {}).items()}
    note = None
    raw = entry.get("license")
    if key_nv in npm_over:
        raw = npm_over[key_nv]["license"]
        note = npm_over[key_nv].get("election") or npm_over[key_nv].get("review")
    elif key_any in npm_over:
        raw = npm_over[key_any]["license"]
        note = npm_over[key_any].get("election") or npm_over[key_any].get("review")
    if not raw:
        fail(f"npm package {name}@{version} has no license metadata and no override")
        return "MISSING", note
    normalized = normalize_license(str(raw))
    if normalized is None:
        fail(f"npm package {name}@{version} license {raw!r} does not normalize; add an override")
        return str(raw), note
    return normalized, note


def resolve_python_license(
    name: str, version: str, meta: dict | None, overrides: dict
) -> tuple[str, str | None]:
    key_nv = f"{name}@{version}".lower()
    key_any = f"{name}@*".lower()
    py_over = {k.lower(): v for k, v in overrides.get("python", {}).items()}
    if key_nv in py_over:
        return py_over[key_nv]["license"], py_over[key_nv].get("review")
    if key_any in py_over:
        return py_over[key_any]["license"], py_over[key_any].get("review")
    if meta is None:
        fail(f"python package {name}@{version} missing from PyPI cache; run --refresh-python-cache")
        return "MISSING", None
    if meta.get("license_expression"):
        normalized = normalize_license(meta["license_expression"])
        if normalized:
            return normalized, None
        fail(
            f"python package {name}@{version} license-expression {meta['license_expression']!r} does not normalize; add an override"
        )
        return meta["license_expression"], None
    legacy = (meta.get("license_legacy") or "").strip()
    # legacy strings are often full license texts; only interpret short ones
    if legacy and len(legacy) < 60:
        normalized = normalize_license(legacy)
        if normalized:
            return normalized, None
    classifiers = meta.get("license_classifiers") or []
    classifier_map = {
        "mit license": "MIT",
        "apache software license": "Apache-2.0",
        "bsd license": "BSD-3-Clause",
        "isc license (iscl)": "ISC",
        "python software foundation license": "Python-2.0",
        "mozilla public license 2.0 (mpl 2.0)": "MPL-2.0",
    }
    if len(classifiers) == 1:
        tail = classifiers[0].split("::")[-1].strip().lower()
        if tail in classifier_map:
            return classifier_map[tail], None
    fail(
        f"python package {name}@{version} license unresolved (legacy={legacy[:40]!r}, classifiers={classifiers}); add an override"
    )
    return "MISSING", None


def license_ids_in_expression(expression: str) -> list[str]:
    return [
        t
        for t in re.findall(r"[A-Za-z0-9][A-Za-z0-9.\-+]*", expression)
        if t not in _LICENSE_OPERATORS and t not in _LICENSE_EXCEPTIONS
    ]


# ---------------------------------------------------------------------------
# document rendering
# ---------------------------------------------------------------------------


def load_license_text(license_id: str) -> str | None:
    path = LICENSES_DIR / "texts" / f"{license_id}.txt"
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    return None


def render_table(rows: list[tuple[str, str, str]]) -> list[str]:
    lines = ["| Package | Version | License |", "| --- | --- | --- |"]
    for name, version, lic in rows:
        lines.append(f"| `{name}` | {version} | {lic} |")
    return lines


def build_document() -> str:
    VALIDATION_ERRORS.clear()
    overrides = load_overrides()
    hashes = input_hashes()
    desktop_packages = validate_desktop_cargo_inventory()
    desktop_runtime_manifest = load_desktop_runtime_manifest()

    lock = json.loads(NPM_LOCK.read_text(encoding="utf-8"))
    packages = lock["packages"]
    next_version = packages["node_modules/next"]["version"]
    closure = npm_production_closure(packages)
    items = closure_unique_items(closure)
    postcss_version = next(version for name, version in items if name == "postcss")

    # --- npm closure resolution -------------------------------------------
    sharp_family = re.compile(r"^@img/sharp|^sharp$")
    npm_rows: list[tuple[str, str, str]] = []
    npm_notes: dict[str, str] = {}
    npm_election_keys: set[str] = set()
    excluded_rows: list[tuple[str, str, str]] = []
    elections: list[str] = []
    python_acceptances: dict[str, str] = {}
    for key, value in overrides.get("python", {}).items():
        if value.get("accept_copyleft"):
            python_acceptances[key] = value["accept_copyleft"]

    used_license_ids: set[str] = set()
    for (name, version), entry in sorted(items.items()):
        lic, note = resolve_npm_license(name, version, entry, overrides)
        if sharp_family.match(name):
            excluded_rows.append((name, version, lic))
            continue
        npm_rows.append((name, version, lic))
        for lid in license_ids_in_expression(lic):
            used_license_ids.add(lid)
        if note:
            npm_notes[f"{name}@{version}"] = note
            npm_over = {k.lower(): v for k, v in overrides.get("npm", {}).items()}
            ov = npm_over.get(f"{name}@{version}".lower())
            if ov and ov.get("election"):
                elections.append(f"**{name} {version}** — {ov['election']}")
                npm_election_keys.add(f"{name}@{version}")

    # sharp policy: excluded entries must not be needed for runtime; their
    # licenses are recorded for transparency but the appendix does not need LGPL
    # for them because they are not redistributed.

    # --- wheel runtime + vendored compiled ---------------------------------
    manifest = json.loads(
        (LICENSES_DIR / "wheel-runtime-manifest.json").read_text(encoding="utf-8")
    )
    runtime_rows = []
    for entry in manifest["runtime_packages"]:
        lic = entry["license"] or "MIT"
        normalized = normalize_license(lic) or lic
        runtime_rows.append((entry["name"], entry.get("version") or "(unversioned)", normalized))
        for lid in license_ids_in_expression(normalized):
            used_license_ids.add(lid)
    compiled_rows = []
    next_compiled_over = overrides.get("next-compiled", {})
    for entry in manifest["next_compiled_packages"]:
        lic = entry["license"]
        if not lic and entry["name"] in next_compiled_over:
            lic = next_compiled_over[entry["name"]]["license"]
        if not lic:
            fail(f"next vendored compiled package {entry['name']} has no license and no override")
            lic = "MISSING"
        normalized = normalize_license(lic) or lic
        label = (
            entry["name"]
            if entry["path"] == entry["name"]
            else f"{entry['name']} ({entry['path']})"
        )
        compiled_rows.append((label, entry.get("version") or "(unversioned)", normalized))
        for lid in license_ids_in_expression(normalized):
            used_license_ids.add(lid)

    # --- python pins ---------------------------------------------------------
    cache = json.loads((LICENSES_DIR / "python-licenses-cache.json").read_text(encoding="utf-8"))[
        "packages"
    ]
    python_sections: list[tuple[str, list[tuple[str, str, str]], list[str]]] = []
    python_review_notes: dict[str, str] = {}
    for label, lock_path in PY_LOCKS:
        rows = []
        notes: list[str] = []
        for name, version in sorted(parse_python_pins(lock_path), key=lambda x: x[0].lower()):
            meta = cache.get(f"{name.lower()}@{version}")
            lic, note = resolve_python_license(name, version, meta, overrides)
            rows.append((name, version, lic))
            for lid in license_ids_in_expression(lic):
                if lid != "LicenseRef-Artifex-Commercial":
                    used_license_ids.add(lid)
            if note:
                python_review_notes[f"{name} {version}"] = note
        python_sections.append((label, rows, notes))

    # KaTeX fonts are OFL-1.1 and pdfjs pulls in no additional license ids, but
    # the fonts/decoder texts are referenced by prose sections rather than table
    # rows, so force-include them in the appendix.
    used_license_ids.add("OFL-1.1")

    # --- high-risk policy ----------------------------------------------------
    py_over = {k.lower(): v for k, v in overrides.get("python", {}).items()}
    for label, rows, _ in python_sections:
        for name, version, lic in rows:
            if COPYLEFT_RE.search(lic):
                key_nv = f"{name}@{version}".lower()
                key_any = f"{name}@*".lower()
                ov = py_over.get(key_nv) or py_over.get(key_any)
                if not (ov and ov.get("accept_copyleft")):
                    fail(
                        f"copyleft license {lic} in python closure: {name}@{version} ({label}) "
                        "without an accept_copyleft override"
                    )
    for name, version, lic in npm_rows:
        if COPYLEFT_RE.search(lic):
            fail(
                f"copyleft license {lic} in npm closure: {name}@{version} — dual-license election must be recorded in overrides"
            )

    # --- brand assets --------------------------------------------------------
    brand_sections = []
    for label, registry_path in BRAND_REGISTRIES:
        registry = json.loads(registry_path.read_text(encoding="utf-8"))
        assets = registry.get("assets", {})
        rows = [
            (name, a.get("source", "?"), a.get("sha256", "?")[:12])
            for name, a in sorted(assets.items())
        ]
        brand_sections.append((label, registry_path.parent.name, rows))

    # --- render --------------------------------------------------------------
    lines: list[str] = []
    lines.append(
        "<!-- Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md. -->"
    )
    lines.append("# Third-party notices")
    lines.append("")
    lines.append(
        "<!-- GENERATED BY scripts/generate_third_party_notices.py — DO NOT EDIT MANUALLY -->"
    )
    lines.append(
        "<!-- regenerate after changing any input: python3 scripts/generate_third_party_notices.py -->"
    )
    inputs = "; ".join(f"{name}@{digest}" for name, digest in sorted(hashes.items()))
    lines.append(f"<!-- inputs: {inputs} -->")
    lines.append("")
    lines.append(
        "This distribution ships third-party software and media as part of the "
        "application. The sections below enumerate every redistributed component "
        "and its license. The application itself is licensed AGPL-3.0-only (see "
        "LICENSE); upstream DeepTutor code is Apache-2.0 (see LICENSE-APACHE-2.0 "
        "and NOTICE)."
    )
    lines.append("")
    lines.append(
        "The wheel carries npm upstream license and copyright files in "
        "`deeptutor_web/THIRD_PARTY_NPM_LICENSES.txt`. This document records the "
        "package inventory, license expressions and additional attributions."
    )
    lines.append("")

    # PyMuPDF — the defining licensing fact of this distribution
    lines.append(
        "## PyMuPDF — AGPL / commercial dual license, and what it means for this distribution"
    )
    lines.append("")
    lines.append(
        "This application uses **PyMuPDF 1.26.7** (wheel `pymupdf`, by Artifex Software, Inc.). "
        "The online installer fetches it separately from PyPI or the chosen mirror by hash. "
        "PyMuPDF is dual-licensed:"
    )
    lines.append("")
    lines.append("- **GNU Affero General Public License version 3** (AGPL-3.0), or")
    lines.append("- a **commercial license** from Artifex Software, Inc.")
    lines.append("")
    lines.append(
        "This distribution does not hold an Artifex commercial license, so the "
        "AGPL-3.0 branch applies. As required, the application as a whole — "
        "including all modifications to the upstream Apache-2.0 DeepTutor code — "
        "is distributed under the GNU Affero General Public License version 3 "
        "only (AGPL-3.0-only). See `LICENSE` for the complete text. "
        "The candidate wheel contains the exact Learner Studio Corresponding Source. "
        'Download it from Settings → About or run `"$HOME/.learner-studio-install/current/bin/learner-studio" source`. '
        "The matching source archive is also a candidate asset."
    )
    lines.append("")
    lines.append(
        "PyMuPDF copyright (c) Artifex Software, Inc. The full AGPL-3.0 text in "
        "`LICENSE` applies to it; PyMuPDF additionally carries third-party "
        "notices for its bundled libraries (MuPDF, Tesseract-trained data "
        "exclusions, and others) inside its own distribution."
    )
    lines.append("")

    # npm wheel runtime
    lines.append("## 1. Node.js runtime packages shipped inside the wheel")
    lines.append("")
    lines.append(
        "The wheel embeds the Next.js standalone server (`deeptutor_web/`). Its "
        "`node_modules` directory contains exactly these runtime packages. "
        "The bundled npm license file preserves the supplied upstream notices "
        "that standalone tracing drops."
    )
    lines.append("")
    lines.extend(render_table(runtime_rows))
    lines.append("")
    lines.append(
        f"`next` itself is MIT-licensed and embeds **{len(compiled_rows)} vendored "
        "compiled dependencies** inside `next/dist/compiled/` as part of its own "
        "published distribution (webpack-bundled single files, mostly without "
        f"version metadata — they are components of the Next.js {next_version} release):"
    )
    lines.append("")
    lines.extend(render_table(compiled_rows))
    lines.append("")

    # npm production closure
    lines.append("## 2. npm production dependencies compiled into the browser bundle")
    lines.append("")
    lines.append(
        f"The production dependency closure of `web/package-lock.json` — "
        f"**{len(npm_rows)} unique packages** — is compiled into the `.next/static` "
        "client chunks and server bundles. The closure is an inventory of "
        "eligible dependencies and can include modules that were not selected "
        "by the bundler. See the bundled npm license file for supplied upstream "
        "texts, including the exact copyright and permission notice of "
        f"`postcss@{postcss_version}`."
    )
    lines.append("")
    lines.extend(render_table(npm_rows))
    lines.append("")
    if elections:
        lines.append("### License elections for dual-licensed packages")
        lines.append("")
        for election in elections:
            lines.append(f"- {election}")
        lines.append("")
    lines.append(
        "- **caniuse-lite** is CC-BY-4.0: attribution is hereby given to the "
        "caniuse-lite authors (original work: https://caniuse.com/, data "
        "redistributed unmodified inside the Next.js build)."
    )
    lines.append("")
    lines.append("### Reviewed license-metadata gaps")
    lines.append("")
    for key in sorted(npm_notes):
        if key in npm_election_keys:
            continue
        lines.append(f"- **{key}** — {npm_notes[key]}")
    lines.append("")
    lines.append("### Excluded from the wheel: sharp / libvips")
    lines.append("")
    lines.append(
        f"{len(excluded_rows)} optional platform packages of the `sharp` image "
        "optimizer family appear in the production closure because Next.js "
        "declares them as optional dependencies. They are **not redistributed**: "
        "`scripts/prepare_web_package.py` excludes them (`images.unoptimized=true`), "
        "and the post-build wheel gate (`--verify-wheel`) fails if any sharp or "
        "libvips artifact — several of which are LGPL-3.0-or-later — enters the wheel:"
    )
    lines.append("")
    lines.extend(render_table(excluded_rows))
    lines.append("")

    # python sections
    lines.append("## 3. Python dependencies installed separately")
    lines.append("")
    lines.append(
        "The main online installer uses the macOS arm64 lock. The wheel "
        "does not contain third-party Python distributions. License metadata is per the PyPI cache "
        "(`scripts/licenses/python-licenses-cache.json`) with manual rulings in "
        "`scripts/licenses/overrides.toml`. Full license texts are in the appendix."
    )
    lines.append("")
    lines.append(
        "The Stage 1 opt-ins are `claude-model-sync`, `pdf-authoring`, `perplexity` and `pocketbase`."
    )
    lines.append(
        "Other extras in wheel metadata are independent opt-ins or development dependencies. The local lock is a reference inventory, not a compatibility claim for every extra."
    )
    lines.append("")
    for label, rows, notes in python_sections:
        lines.append(f"### Python pins — {label} ({len(rows)} packages)")
        lines.append("")
        lines.extend(render_table(rows))
        lines.append("")
    lines.append("### Copyleft-bearing Python packages and their acceptance")
    lines.append("")
    for key, acceptance in sorted(python_acceptances.items()):
        lines.append(f"- **{key}** — {acceptance}")
    lines.append("")
    if python_review_notes:
        lines.append("### Reviewed Python license-metadata gaps")
        lines.append("")
        for key in sorted(python_review_notes):
            lines.append(f"- **{key}** — {python_review_notes[key]}")
        lines.append("")

    # desktop shell and packaged runtime -------------------------------------
    desktop_rows: list[tuple[str, str, str]] = []
    for package in sorted(
        desktop_packages,
        key=lambda item: (item.get("name", "").lower(), item.get("version", "")),
    ):
        raw_license = str(package.get("license", ""))
        normalized = normalize_license(raw_license) or raw_license or "MISSING"
        desktop_rows.append((package["name"], package["version"], normalized))
        for lid in license_ids_in_expression(normalized):
            used_license_ids.add(lid)

    desktop_runtimes = []
    for runtime in desktop_runtime_manifest.get("runtimes", []):
        normalized = normalize_license(str(runtime["license"])) or str(runtime["license"])
        desktop_runtimes.append((runtime, normalized))
        for lid in license_ids_in_expression(normalized):
            used_license_ids.add(lid)

    # pdf.js assets
    lines.append("## 4. PDF.js viewer assets")
    lines.append("")
    lines.append(
        "`pdfjs-dist` (Apache-2.0, Mozilla) ships the viewer compiled into the "
        "client bundle, plus runtime decoder assets copied to `web/public/pdfjs/` "
        "at build time:"
    )
    lines.append("")
    lines.append(
        "- `cmaps/` — Adobe character maps; the Adobe BSD-style license ships as `cmaps/LICENSE` (copyright 1990-2009 Adobe Systems Incorporated)."
    )
    lines.append(
        "- `wasm/jbig2.wasm` — PDFium JBIG2 decoder; BSD-style license ships as `wasm/LICENSE_JBIG2` and `wasm/LICENSE_PDFJS_JBIG2`."
    )
    lines.append(
        "- `wasm/openjpeg.wasm` — OpenJPEG JPEG 2000 decoder; license ships as `wasm/LICENSE_OPENJPEG` / `wasm/LICENSE_PDFJS_OPENJPEG`."
    )
    lines.append(
        "- `wasm/qcms_bg.wasm` — qcms color management (Mozilla / Marti Maria); MIT-style license ships as `wasm/LICENSE_QCMS` / `wasm/LICENSE_PDFJS_QCMS`."
    )
    lines.append(
        "- `wasm/quickjs-eval.wasm` — the **QuickJS** JavaScript engine compiled to "
        "WebAssembly. QuickJS is MIT-licensed (copyright (c) 2017-2021 Fabrice "
        "Bellard and Charlie Gordon); no license file travels with this artifact "
        "upstream, so the MIT text is carried in the appendix of this document."
    )
    lines.append("")
    lines.append(
        "The upstream Apache-2.0 license for `pdfjs-dist` is in the bundled npm license file."
    )
    lines.append("")

    # KaTeX fonts
    lines.append("## 5. KaTeX fonts")
    lines.append("")
    lines.append(
        "Mathematical typesetting uses **KaTeX** (MIT, Khan Academy) via "
        "`rehype-katex`. The KaTeX font files embedded in the application are "
        "licensed under the **SIL Open Font License 1.1** (OFL-1.1). "
        "The KaTeX notice and full license travel in the bundled npm license file."
    )
    lines.append("")

    # brand assets
    lines.append("## 6. Brand and trademark assets")
    lines.append("")
    lines.append(
        "Bundled brand marks identify the services they represent and imply no "
        "endorsement; trademark rights remain with their owners. Only assets "
        "with explicit redistribution licenses ship: byte-exact copies from "
        "@lobehub/icons-static-svg (MIT) and simple-icons (CC0-1.0) derivatives, "
        "each registered with sha256 provenance in a per-directory `sources.json` "
        "and enforced by `scripts/check_brand_assets.py`. Non-free brand assets "
        "(including the CC-BY-NC-4.0 llama.brand marks previously bundled) were "
        "removed; affected providers render a neutral generic icon instead."
    )
    lines.append("")
    for label, dirname, rows in brand_sections:
        lines.append(f"### {label} icons (`web/public/{dirname}/`)")
        lines.append("")
        lines.append("| Asset | Source | sha256 (first 12) |")
        lines.append("| --- | --- | --- |")
        for name, source, digest in rows:
            lines.append(f"| `{name}` | {source} | `{digest}` |")
        lines.append("")
    lines.append(
        "The MIT license text covering the LobeHub assets ships as "
        "`web/public/provider-icons/LICENSE.lobehub` and in the appendix. "
        "simple-icons is CC0-1.0 (no attribution required); the three derived "
        "search-provider marks (brave, duckduckgo, searxng) use unmodified path "
        "data with the brand fill color injected, as documented per file in "
        "`provider-icons/sources.json`."
    )
    lines.append("")
    lines.append(
        "Inline connected-agent glyphs in `web/components/agents/agent-icons.tsx` "
        "use license-clean path data: Claude's sunburst is byte-identical to "
        "simple-icons `claude` (CC0-1.0), the Codex tile is byte-identical to "
        "@lobehub/icons-static-svg `codex-color` (MIT), and the Gemini spark is "
        "simple-icons `googlegemini` (CC0-1.0) rendered in the brand gradient."
    )
    lines.append("")

    # vendored source components — preserved hand-written attributions
    lines.append("## 7. Vendored and adapted source components")
    lines.append("")
    lines.append("### SymPy and mpmath")
    lines.append("")
    lines.append(
        "- [SymPy](https://github.com/sympy/sympy) provides symbolic mathematics for the local STEM worker. BSD-3-Clause. Copyright (c) 2006-2023 SymPy Development Team."
    )
    lines.append(
        "- [mpmath](https://github.com/mpmath/mpmath) is a SymPy runtime dependency. BSD-3-Clause. Copyright (c) 2005-2021 Fredrik Johansson and mpmath contributors."
    )
    lines.append("")
    lines.append("### MinerU official legacy schema example fixture")
    lines.append("")
    lines.append(
        "- Fixture: `tests/fixtures/lightrag_bridge/mineru-legacy-official-example/content_list.json` (3,407 bytes)"
    )
    lines.append("- Project: [opendatalab/MinerU](https://github.com/opendatalab/MinerU)")
    lines.append("- Source commit: `61cc6886fe3edda8aa1c5b8bd2b6eaedddb8af99`")
    lines.append("- License: AGPL-3.0-only")
    lines.append(
        "- Use: byte-exact official documentation example retained only as test evidence for the LightRAG parser bridge; it is not a runtime dependency or live parser capture."
    )
    lines.append("")
    lines.append("### CSSwitch")
    lines.append("")
    lines.append("- Project: [SuperJJ007/CSSwitch](https://github.com/SuperJJ007/CSSwitch)")
    lines.append("- Source commit: `4e0af6ba7909dca22f1257b168172ecbe4af4836`")
    lines.append("- License: MIT — Copyright (c) 2026 shanjunjie")
    lines.append(
        "- Adapted concepts: PKCE loopback login, auth generations, atomic credential updates, model-catalog cache invalidation, and redacted operation states."
    )
    lines.append("")
    lines.append(
        "DeepTutor's Codex OAuth support draws on the design concepts listed above and "
        "implements them independently against DeepTutor's own settings directory, model "
        "catalog, and provider lifecycle."
    )
    lines.append("")
    lines.append("### Hermes Agent")
    lines.append("")
    lines.append(
        "- Project: [NousResearch/hermes-agent](https://github.com/NousResearch/hermes-agent)"
    )
    lines.append("- Source commit: `7d6db4efb885856078e4d19f804035226df81e0d`")
    lines.append("- License: MIT — Copyright (c) 2025 Nous Research")
    lines.append(
        "- Adapted concepts: Feishu/Lark device-code bot registration and the WeCom AI Bot QR creation flow, including their retry and terminal-error semantics."
    )
    lines.append("")
    lines.append(
        "DeepTutor implements these protocols with its own async HTTP service, in-memory "
        "session model, partner configuration merge, and Web administration interface."
    )
    lines.append("")
    lines.append("### thinking-orbs")
    lines.append("")
    lines.append(
        "- Project: [Jakubantalik/Libraries](https://github.com/Jakubantalik/Libraries) (`packages/thinking-orbs`)"
    )
    lines.append("- Source commit: `3862ffa345217443b63696a8c331a0664eea4b04`")
    lines.append("- License: MIT — Copyright (c) 2026 Jakub Antalik")
    lines.append("- Vendored files: `web/vendor/thinking-orbs/`")
    lines.append("")
    lines.append(
        "DeepTutor vendors this package's source rather than depending on the published "
        "`thinking-orbs` npm package, so the dotted thought-orbs can take the host row's "
        "`currentColor` instead of a flat greyscale ramp. Those local changes are listed at "
        "the top of `web/vendor/thinking-orbs/index.ts` and marked at each site. Everything "
        "else is upstream's, unmodified."
    )
    lines.append("")
    lines.append("The MIT license text in the appendix covers all four MIT-licensed entries above.")
    lines.append("")

    # desktop shell and packaged runtime
    lines.append("## 8. Desktop shell and embedded runtime")
    lines.append("")
    lines.append(
        "The desktop shell is a Tauri 2/Rust binary. This inventory is generated "
        "from the offline `cargo metadata` snapshot in "
        "`scripts/licenses/desktop-cargo-inventory.json` and is validated against "
        "every registry package in `apps/desktop/src-tauri/Cargo.lock`; lock drift "
        "fails generation. The local Learner Studio shell crate itself is AGPL-3.0-only "
        "as part of this distribution and is therefore not a third-party row."
    )
    lines.append("")
    lines.extend(render_table(desktop_rows))
    lines.append("")
    lines.append("### Embedded language runtimes")
    lines.append("")
    lines.append("| Runtime | Version | License | Redistribution note |")
    lines.append("| --- | --- | --- | --- |")
    for runtime, normalized in desktop_runtimes:
        lines.append(
            f"| `{runtime['name']}` | {runtime['version']} | {normalized} | {runtime['note']} |"
        )
    lines.append("")
    webview2 = desktop_runtime_manifest.get("webview2", {})
    if webview2:
        lines.append("### Microsoft Edge WebView2")
        lines.append("")
        lines.append(str(webview2["note"]))
        lines.append("")

    # appendix
    lines.append("## Appendix: license texts")
    lines.append("")
    lines.append(
        "Canonical texts per SPDX identifier, deduplicated across all sections. "
        "Package-specific copyright holders are named upstream and — where the "
        "distribution format preserves them — inside each package's own metadata."
    )
    lines.append("")
    missing_texts = []
    for lid in sorted(used_license_ids):
        text = load_license_text(lid)
        if text is None:
            if lid.startswith("LicenseRef-"):
                continue
            missing_texts.append(lid)
            continue
        lines.append(f"### {lid}")
        lines.append("")
        lines.append("```text")
        # Normalize trailing blanks in the rendering. The canonical texts stay verbatim.
        lines.extend(line.rstrip(" \t") for line in text.splitlines())
        lines.append("```")
        lines.append("")
    if missing_texts:
        fail("license texts missing for: " + ", ".join(missing_texts))

    return "\n".join(lines).rstrip() + "\n"


# ---------------------------------------------------------------------------
# main
# ---------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="fail on drift or validation errors")
    parser.add_argument(
        "--verify-wheel", metavar="PATH", help="validate a built wheel or extracted wheel dir"
    )
    parser.add_argument(
        "--extract-wheel-manifest",
        metavar="PATH",
        help="refresh the wheel manifest from a built wheel",
    )
    parser.add_argument(
        "--refresh-python-cache",
        action="store_true",
        help="refresh PyPI license metadata cache (network)",
    )
    args = parser.parse_args()

    if args.refresh_python_cache:
        return refresh_python_cache()
    if args.extract_wheel_manifest:
        return extract_wheel_manifest(Path(args.extract_wheel_manifest))
    if args.verify_wheel:
        violations = verify_wheel(Path(args.verify_wheel))
        if violations:
            print("wheel verification failed:", file=sys.stderr)
            for violation in violations:
                print(f"- {violation}", file=sys.stderr)
            return 1
        print(
            "wheel verification passed: distribution, npm packages, licenses, PDF.js, fonts, brands and native-file checks"
        )
        return 0

    document = build_document()

    if VALIDATION_ERRORS:
        print("third-party notices validation failed:", file=sys.stderr)
        for error in VALIDATION_ERRORS:
            print(f"- {error}", file=sys.stderr)
        return 1

    if args.check:
        current = TARGET.read_text(encoding="utf-8") if TARGET.exists() else ""
        if current != document:
            print(
                "THIRD_PARTY_NOTICES.md is out of date. Regenerate with:\n"
                "  python3 scripts/generate_third_party_notices.py",
                file=sys.stderr,
            )
            diff_hint = "regeneration would change the file"
            if current:
                for index, (a, b) in enumerate(zip(current.splitlines(), document.splitlines())):
                    if a != b:
                        diff_hint = f"first difference at line {index + 1}:\n  committed: {a[:100]}\n  generated: {b[:100]}"
                        break
                else:
                    diff_hint = "line count differs"
            print(diff_hint, file=sys.stderr)
            return 1
        print("THIRD_PARTY_NOTICES.md is up to date; validation passed")
        return 0

    TARGET.write_text(document, encoding="utf-8")
    print(f"wrote {TARGET.relative_to(PROJECT_ROOT)} ({len(document.splitlines())} lines)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
