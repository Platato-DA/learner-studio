"""Unit tests for scripts/check_brand_assets.py."""

from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPOSITORY_ROOT / "scripts" / "check_brand_assets.py"

spec = importlib.util.spec_from_file_location("check_brand_assets", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def make_brand_dir(base: Path, files: dict[str, bytes], registry: dict) -> Path:
    directory = base / "provider-icons"
    directory.mkdir(parents=True)
    for name, content in files.items():
        (directory / name).write_bytes(content)
    (directory / "sources.json").write_text(json.dumps(registry))
    return directory


def registry_for(
    name: str, content: bytes, source: str = "@lobehub/icons-static-svg 1.95.1 (MIT)"
) -> dict:
    return {
        "assets": {
            name: {
                "url": "https://unpkg.com/example",
                "sha256": hashlib.sha256(content).hexdigest(),
                "source": source,
            }
        }
    }


def test_real_brand_directories_pass() -> None:
    violations = []
    for directory in mod.BRAND_DIRS:
        violations.extend(mod.violations_for(directory))
    assert violations == [], f"unexpected violations: {violations}"


def test_unregistered_asset_fails(tmp_path: Path) -> None:
    directory = make_brand_dir(tmp_path, {"rogue.svg": b"<svg/>"}, {"assets": {}})
    violations = mod.violations_for(directory)
    assert any("not registered" in v for v in violations)


def test_sha256_mismatch_fails(tmp_path: Path) -> None:
    content = b"<svg/>"
    directory = make_brand_dir(tmp_path, {"a.svg": content}, registry_for("a.svg", b"different"))
    violations = mod.violations_for(directory)
    assert any("sha256 mismatch" in v for v in violations)


def test_official_website_asset_source_fails(tmp_path: Path) -> None:
    content = b"<svg/>"
    directory = make_brand_dir(
        tmp_path,
        {"a.svg": content},
        registry_for("a.svg", content, source="Official website asset"),
    )
    violations = mod.violations_for(directory)
    assert any("license-clean" in v for v in violations)


def test_llama_brand_asset_fails(tmp_path: Path) -> None:
    content = b"<svg/>"
    registry = registry_for("llama-cpp.svg", content)
    directory = make_brand_dir(tmp_path, {"llama-cpp.svg": content}, registry)
    violations = mod.violations_for(directory)
    assert any("llama" in v for v in violations)


def test_cc_by_nc_provenance_fails(tmp_path: Path) -> None:
    content = b"<svg/>"
    registry = registry_for("a.svg", content)
    registry["assets"]["a.svg"]["source"] = "@lobehub/icons-static-svg 1.95.1 (MIT)"
    registry["assets"]["a.svg"]["license"] = "CC-BY-NC-4.0"
    directory = make_brand_dir(tmp_path, {"a.svg": content}, registry)
    violations = mod.violations_for(directory)
    assert any("CC-BY-NC" in v for v in violations)


def test_registered_but_missing_file_fails(tmp_path: Path) -> None:
    content = b"<svg/>"
    directory = make_brand_dir(tmp_path, {}, registry_for("ghost.svg", content))
    violations = mod.violations_for(directory)
    assert any("file is missing" in v for v in violations)


def test_clean_directory_passes(tmp_path: Path) -> None:
    content = b"<svg/>"
    directory = make_brand_dir(tmp_path, {"a.svg": content}, registry_for("a.svg", content))
    assert mod.violations_for(directory) == []


def test_ollama_and_llamaindex_are_not_llama_brand(tmp_path: Path) -> None:
    content = b"<svg/>"
    registry = {"assets": {}}
    for name in ("ollama.svg", "llamaindex-color.svg"):
        registry["assets"][name] = registry_for(name, content)["assets"][name]
    directory = make_brand_dir(
        tmp_path, {"ollama.svg": content, "llamaindex-color.svg": content}, registry
    )
    assert mod.violations_for(directory) == []
