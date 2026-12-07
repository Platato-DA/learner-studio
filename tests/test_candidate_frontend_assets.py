"""Negative and positive checks for wheel frontend completeness."""

from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from hypothesis import given, settings
from hypothesis import strategies as st
import pytest

from deeptutor.packaging.web_assets import APP_PATHS_MANIFEST, REQUIRED_APP_ROUTES
from scripts.stage_candidate_assets import installer_for_version, validate_wheel_frontend_assets


def _wheel(path: Path, members: dict[str, bytes]) -> Path:
    with ZipFile(path, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return path


def test_wheel_frontend_assertion_rejects_missing_next_assets(tmp_path: Path) -> None:
    wheel = _wheel(tmp_path / "empty.whl", {"deeptutor_web/server.js": b"node server"})
    with pytest.raises(SystemExit, match="frontend assets are incomplete"):
        validate_wheel_frontend_assets(wheel)


def _complete_members() -> dict[str, bytes]:
    routes = {f"/(main){route}/page": f"app/(main){route}/page.js" for route in REQUIRED_APP_ROUTES}
    return {
        f"deeptutor_web/{APP_PATHS_MANIFEST}": json.dumps(routes).encode(),
        **{f"deeptutor_web/.next/server/{module}": b"compiled page" for module in routes.values()},
        "deeptutor_web/public/learner-studio-32.png": b"icon",
        "deeptutor_web/node_modules/next/package.json": b"{}",
        "deeptutor_web/.next/server/server-reference-manifest.json": b"{}",
        "deeptutor_web/server.js": b"node server",
        "deeptutor_web/package.json": b'{"dependencies":{"next":"16.2.3"}}',
        "deeptutor_web/.next/BUILD_ID": b"build",
        "deeptutor_web/.next/build-manifest.json": b"{}",
        "deeptutor_web/.next/routes-manifest.json": b"{}",
        "deeptutor_web/.next/required-server-files.json": b"{}",
        "deeptutor_web/.next/prerender-manifest.json": b"{}",
        "deeptutor_web/.next/static/chunks/app.js": b"client",
        "deeptutor_web/.next/server/app/studio.html": b"<html></html>",
    }


def test_wheel_frontend_assertion_accepts_standalone_shape(tmp_path: Path) -> None:
    wheel = _wheel(tmp_path / "complete.whl", _complete_members())
    validate_wheel_frontend_assets(wheel)


@pytest.mark.parametrize(
    ("manifest", "message"),
    [
        (
            {"devDependencies": {"@playwright/test": "^1.53.2"}},
            "expected 0 devDependencies entries, found 1",
        ),
        ({"devDependencies": None}, "devDependencies must be a JSON object"),
        ([], "expected a runtime manifest JSON object"),
    ],
)
def test_wheel_frontend_assertion_rejects_invalid_runtime_manifest(
    tmp_path: Path, manifest: object, message: str
) -> None:
    members = _complete_members() | {"deeptutor_web/package.json": json.dumps(manifest).encode()}
    wheel = _wheel(tmp_path / "runtime-manifest.whl", members)

    with pytest.raises(SystemExit, match=message):
        validate_wheel_frontend_assets(wheel)


def test_wheel_frontend_assertion_rejects_shipped_development_modules(tmp_path: Path) -> None:
    members = _complete_members() | {
        "deeptutor_web/node_modules/eslint-scope/lib/index.js": b"module.exports = {}",
        "deeptutor_web/node_modules/typescript/package.json": b"{}",
    }
    wheel = _wheel(tmp_path / "devdeps.whl", members)

    with pytest.raises(SystemExit, match="development-only frontend dependencies"):
        validate_wheel_frontend_assets(wheel)


def test_wheel_frontend_assertion_rejects_node_modules_bloat(tmp_path: Path) -> None:
    members = _complete_members() | {
        f"deeptutor_web/node_modules/runtime/files/{index}.js": b"x" for index in range(2_501)
    }
    wheel = _wheel(tmp_path / "bloated.whl", members)

    with pytest.raises(SystemExit, match="frontend node_modules has 2502 files"):
        validate_wheel_frontend_assets(wheel)


@settings(max_examples=35, deadline=None)
@given(
    route=st.sampled_from(sorted(REQUIRED_APP_ROUTES)),
    failure=st.sampled_from(("absent", "empty", "misrouted")),
)
def test_staging_requires_matching_nonempty_module_for_every_student_page(
    route: str, failure: str
) -> None:
    members = _complete_members()
    key = f"/(main){route}/page"
    module = f"deeptutor_web/.next/server/app{key}.js"
    if failure == "absent":
        del members[module]
    elif failure == "empty":
        members[module] = b""
    else:
        manifest_key = f"deeptutor_web/{APP_PATHS_MANIFEST}"
        manifest = json.loads(members[manifest_key])
        manifest[key] = "app/other/page.js"
        members["deeptutor_web/.next/server/app/other/page.js"] = b"another valid page"
        members[manifest_key] = json.dumps(manifest).encode()

    with TemporaryDirectory() as scratch:
        with pytest.raises(SystemExit) as error:
            validate_wheel_frontend_assets(_wheel(Path(scratch) / "missing-page.whl", members))
    assert f"{route}: compiled page module" in str(error.value)


@pytest.mark.parametrize("version", ["1.0.0", "1.0.1rc3", "1.0.2b12"])
def test_staged_installer_selects_matching_wheel(version: str) -> None:
    template = (
        Path(__file__).resolve().parents[1] / "packaging/macos-fast-install/install-online.sh"
    ).read_text()
    script = installer_for_version(template, version)
    assert [line for line in script.splitlines() if line.startswith("version=")] == [
        f"version={version}"
    ]
    assert 'wheel="learner_studio-${version}-py3-none-any.whl"' in script
