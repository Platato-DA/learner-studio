"""Unit tests for scripts/generate_third_party_notices.py."""

from __future__ import annotations

from email.message import EmailMessage
import json
from pathlib import Path
import shutil
import tomllib

import pytest

from scripts import generate_third_party_notices as gen

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]


# ---------------------------------------------------------------------------
# npm closure
# ---------------------------------------------------------------------------


def test_npm_production_closure_size_and_key_entries() -> None:
    lock = json.loads((REPOSITORY_ROOT / "web" / "package-lock.json").read_text())
    closure = gen.npm_production_closure(lock["packages"])
    items = gen.closure_unique_items(closure)

    # Regression guard: the closure must stay large and stable. The exact count
    # shifts with dependency updates, so assert a sane floor instead.
    assert len(items) > 440, f"closure collapsed unexpectedly: {len(items)}"

    names = {name for name, _ in items}
    # key packages that must be attributed
    for expected in [
        "next",
        "react",
        "mermaid",
        "pdfjs-dist",
        "jszip",
        "dompurify",
        "caniuse-lite",
        "katex",
        "postcss",
        "khroma",
        "buffers",
        "format",
        "sharp",  # present in closure, excluded from the wheel
    ]:
        assert expected in names, f"{expected} missing from production closure"

    versions = {name: version for name, version in items}
    assert versions["postcss"] == "8.5.23", "postcss@8.5.23 must stay attributed"

    # dev-only packages must not enter the closure
    for dev_only in ["vitest", "playwright", "eslint", "typescript", "@playwright/test"]:
        assert dev_only not in names, f"dev-only package {dev_only} leaked into production closure"


def test_npm_closure_has_no_unresolved_licenses() -> None:
    lock = json.loads((REPOSITORY_ROOT / "web" / "package-lock.json").read_text())
    closure = gen.npm_production_closure(lock["packages"])
    items = gen.closure_unique_items(closure)
    overrides = gen.load_overrides()

    gen.VALIDATION_ERRORS.clear()
    unresolved = []
    for (name, version), entry in sorted(items.items()):
        lic, _ = gen.resolve_npm_license(name, version, entry, overrides)
        if lic == "MISSING":
            unresolved.append(f"{name}@{version}")
    assert not unresolved, f"unresolved npm licenses: {unresolved}"


# ---------------------------------------------------------------------------
# license normalization
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("MIT", "MIT"),
        ("MIT/X11", "MIT"),
        ("ISC", "ISC"),
        ("Apache-2.0", "Apache-2.0"),
        ("Apache 2.0", "Apache-2.0"),
        ("BSD", "BSD-3-Clause"),
        ("BSD-3-Clause", "BSD-3-Clause"),
        ("(MIT OR GPL-3.0-or-later)", "MIT OR GPL-3.0-or-later"),
        ("(MPL-2.0 OR Apache-2.0)", "MPL-2.0 OR Apache-2.0"),
        ("(MIT AND Zlib)", "MIT AND Zlib"),
        (
            "BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0",
            "BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0",
        ),
        ("CC-BY-4.0", "CC-BY-4.0"),
        ("MIT-CMU", "MIT-CMU"),
    ],
)
def test_license_normalization_accepts_known(raw: str, expected: str) -> None:
    assert gen.normalize_license(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "SEE LICENSE IN LICENSE.md",
        "proprietary",
        "MIT OR SEE LICENSE IN FEEL-FREE.md",
        "whatever the author wants",
    ],
)
def test_license_normalization_rejects_unparseable(raw: str) -> None:
    assert gen.normalize_license(raw) is None


# ---------------------------------------------------------------------------
# high-risk gates
# ---------------------------------------------------------------------------


def test_copyleft_in_python_closure_requires_acceptance() -> None:
    overrides = gen.load_overrides()
    py_overrides = overrides.get("python", {})
    accepted = {
        key.lower(): value for key, value in py_overrides.items() if value.get("accept_copyleft")
    }
    assert any("pymupdf" in key for key in accepted), "PyMuPDF AGPL acceptance must be recorded"
    assert any("pyte" in key for key in accepted), "pyte LGPL acceptance must be recorded"


def test_pymupdf_stays_pinned_and_agpl() -> None:
    pins = dict()
    for _, lock in gen.PY_LOCKS:
        for name, version in gen.parse_python_pins(lock):
            pins.setdefault(name.lower(), set())
            pins[name.lower()].add(version)
    assert pins.get("pymupdf") == {"1.26.7"}, "Route 2 keeps PyMuPDF 1.26.7 pinned"
    overrides = gen.load_overrides()
    entry = overrides["python"]["pymupdf@1.26.7"]
    assert "AGPL" in entry["license"]


def test_generated_notices_cover_required_topics() -> None:
    document = gen.build_document()
    assert not gen.VALIDATION_ERRORS, f"validation errors: {gen.VALIDATION_ERRORS}"
    for needle in [
        "PyMuPDF",
        "AGPL",
        "Artifex",  # PyMuPDF AGPL/commercial
        "postcss` | 8.5.23",  # postcss row
        "jszip",
        "dompurify",
        "elects",  # elections
        "caniuse-lite",
        "CC-BY-4.0",  # attribution
        "khroma",
        "buffers",
        "format",  # review status
        "quickjs",
        "QuickJS",  # quickjs MIT
        "pdfjs-dist",
        "Apache-2.0",  # pdfjs
        "OFL-1.1",
        "KaTeX",  # fonts
        "sharp",
        "libvips",  # exclusion
        "llama",  # removal note
        "@lobehub/icons-static-svg",
        "simple-icons",  # icon provenance
        "Python dependencies installed separately",
        "default online install",
        "claude-model-sync",
        "Corresponding Source",
    ]:
        assert needle in document, f"notices missing required topic: {needle}"


def test_committed_notices_are_current() -> None:
    document = gen.build_document()
    committed = (REPOSITORY_ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert committed == document, (
        "THIRD_PARTY_NOTICES.md drifted; run scripts/generate_third_party_notices.py"
    )


def test_every_license_id_has_a_text() -> None:
    document = gen.build_document()
    assert not gen.VALIDATION_ERRORS
    texts = {p.stem for p in (REPOSITORY_ROOT / "scripts" / "licenses" / "texts").glob("*.txt")}
    for license_id in [
        "MIT",
        "ISC",
        "Apache-2.0",
        "BSD-3-Clause",
        "CC-BY-4.0",
        "OFL-1.1",
        "AGPL-3.0-only",
        "LGPL-3.0-only",
    ]:
        assert license_id in texts, f"license text missing: {license_id}"


# ---------------------------------------------------------------------------
# wheel verification
# ---------------------------------------------------------------------------


def test_verify_wheel_rejects_sharp(tmp_path: Path) -> None:
    wheel_web = tmp_path / "deeptutor_web"
    nm = wheel_web / "node_modules"
    sharp = nm / "sharp" / "lib"
    sharp.mkdir(parents=True)
    (sharp / "index.js").write_text("// native")
    violations = gen.verify_wheel(tmp_path)
    assert any("sharp" in violation for violation in violations)


def test_forbidden_sharp_matching_distinguishes_next_adapter_from_packages_and_native_files() -> (
    None
):
    assert gen.is_forbidden_package_part("sharp")
    assert gen.is_forbidden_package_part("sharp-darwin-arm64")
    assert gen.is_forbidden_package_part("libvips.dylib")
    assert gen.is_forbidden_package_part("libvips.wasm")
    assert gen.is_forbidden_package_part("sharp.wasm")
    assert gen.is_forbidden_package_part("sharp.js")
    assert not gen.is_forbidden_wheel_path(gen.NEXT_SHARP_ADAPTER)
    assert gen.is_forbidden_wheel_path(Path("deeptutor_web/node_modules/other/sharp.js"))


def test_verify_wheel_rejects_standalone_sharp_and_libvips_wasm(tmp_path: Path) -> None:
    for name in ("sharp.wasm", "libvips.wasm"):
        target = tmp_path / "deeptutor_web" / "node_modules" / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"wasm")
        violations = gen.verify_wheel(tmp_path)
        assert any(name in violation and "sharp/libvips" in violation for violation in violations)
        target.unlink()


def test_verify_wheel_rejects_native_binaries(tmp_path: Path) -> None:
    wheel_web = tmp_path / "deeptutor_web"
    nm = wheel_web / "node_modules" / "fakepkg"
    nm.mkdir(parents=True)
    (nm / "binding.node").write_bytes(b"\x00")
    violations = gen.verify_wheel(tmp_path)
    assert any("native" in violation.lower() for violation in violations)


def test_verify_wheel_clean_tree_passes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    manifest = json.loads(
        (REPOSITORY_ROOT / "scripts" / "licenses" / "wheel-runtime-manifest.json").read_text()
    )
    web = tmp_path / "deeptutor_web"
    nm = web / "node_modules"
    for entry in manifest["runtime_packages"] + manifest["next_compiled_packages"]:
        pkg_dir = nm / entry["path"]
        pkg_dir.mkdir(parents=True, exist_ok=True)
        payload = {"name": entry["name"]}
        if entry.get("version"):
            payload["version"] = entry["version"]
        if entry.get("license"):
            payload["license"] = entry["license"]
        (pkg_dir / "package.json").write_text(json.dumps(payload))

    dist = tmp_path / "learner_studio-0.9.0b4.dist-info"
    licenses = dist / "licenses"
    licenses.mkdir(parents=True)
    project = tomllib.loads((REPOSITORY_ROOT / "pyproject.toml").read_text())["project"]
    metadata = EmailMessage()
    metadata["Name"] = project["name"]
    metadata["Version"] = "0.9.0b4"
    metadata["License-Expression"] = project["license"]
    metadata["Requires-Python"] = project["requires-python"]
    for name in gen.LICENSE_FILES:
        metadata["License-File"] = name
        shutil.copyfile(REPOSITORY_ROOT / name, licenses / name)
    for requirement in project["dependencies"]:
        metadata["Requires-Dist"] = requirement
    for extra in project["optional-dependencies"]:
        metadata["Provides-Extra"] = extra
    for extra in gen.PREVIEW_EXTRAS:
        for requirement in project["optional-dependencies"][extra]:
            metadata["Requires-Dist"] = requirement + f"; extra == '{extra}'"
    (dist / "METADATA").write_bytes(metadata.as_bytes())

    for _, registry in gen.BRAND_REGISTRIES:
        shutil.copytree(registry.parent, web / "public" / registry.parent.name)
    for name in (".next/static/media/KaTeX_TEST.woff", "public/pdfjs/wasm/test.wasm"):
        path = web / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture")
    notice = web / gen.NPM_LICENSES
    notice.write_text("fixture license text")
    manifest.update(gen.shipped_assets(web))
    manifest["npm_licenses_sha256"] = gen.sha256_text(notice)
    manifest_path = tmp_path / "reference.json"
    manifest_path.write_text(json.dumps(manifest))
    monkeypatch.setattr(gen, "WHEEL_MANIFEST", manifest_path)
    violations = gen.verify_wheel(tmp_path)
    assert violations == [], f"unexpected violations: {violations}"


def test_uninstalled_optional_npm_notice_must_match_the_locked_tarball_and_local_copy(
    tmp_path, monkeypatch
):
    lock = json.loads(gen.NPM_LOCK.read_text())["packages"]
    key = "node_modules/@emnapi/runtime"
    entry = lock[key]
    rules = gen.load_overrides()
    notice = gen._reviewed_optional_notice(key, entry, rules)
    assert "Copyright (c) 2021-present Toyobayashi" in notice.read_text()

    with pytest.raises(ValueError, match="supply its verified original notice"):
        gen._reviewed_optional_notice(key, {**entry, "integrity": "changed"}, rules)
    with pytest.raises(ValueError, match="supply its verified original notice"):
        gen._reviewed_optional_notice(key, {**entry, "optional": False}, rules)

    monkeypatch.setattr(gen, "LICENSES_DIR", tmp_path)
    label = f"@emnapi/runtime@{entry['version']}"
    altered = tmp_path / rules["npm_notice_files"][label]["file"]
    altered.parent.mkdir(parents=True)
    altered.write_text("wrong notice")
    with pytest.raises(ValueError, match="has changed"):
        gen._reviewed_optional_notice(key, entry, rules)
