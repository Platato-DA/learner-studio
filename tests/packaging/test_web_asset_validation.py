from __future__ import annotations

import json
from pathlib import Path
from zipfile import ZipFile

from deeptutor.packaging.web_assets import (
    APP_PATHS_MANIFEST,
    REQUIRED_APP_ROUTES,
    format_validation_failure,
    validate_web_package_tree,
    validate_web_package_wheel,
)


def complete_web_tree(root: Path) -> Path:
    package = root / "deeptutor_web"
    routes = {f"/(main){route}/page": f"app/(main){route}/page.js" for route in REQUIRED_APP_ROUTES}
    for relative, content in {
        APP_PATHS_MANIFEST: json.dumps(routes),
        **{f".next/server/{module}": "// compiled page" for module in routes.values()},
        "server.js": "// server\n",
        "package.json": "{}\n",
        "public/learner-studio-32.png": "png",
        ".next/BUILD_ID": "build\n",
        ".next/required-server-files.json": "{}\n",
        ".next/routes-manifest.json": "{}\n",
        ".next/prerender-manifest.json": "{}\n",
        ".next/server/server-reference-manifest.json": "{}\n",
        ".next/server/app/index.html": "<html></html>\n",
        ".next/server/app/studio.html": "<html>studio</html>\n",
        ".next/server/app/studio/page.js": "// studio\n",
        ".next/static/chunks/app.js": "console.log('app')\n",
        "node_modules/next/package.json": "{}\n",
    }.items():
        path = package / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    return package


def test_empty_web_package_tree_fails_with_bilingual_remedy(tmp_path: Path) -> None:
    package = tmp_path / "deeptutor_web"
    package.mkdir()
    (package / "__init__.py").touch()

    errors = validate_web_package_tree(package)

    assert any("server.js" in error for error in errors)
    message = format_validation_failure(errors, artifact="test")
    assert "frontend asset validation failed" in message
    assert "前端资源校验失败" in message
    assert "prepare_web_package.py" in message


def test_complete_web_package_tree_passes(tmp_path: Path) -> None:
    assert validate_web_package_tree(complete_web_tree(tmp_path)) == []


def test_wheel_validation_requires_web_assets_and_rejects_local_paths(tmp_path: Path) -> None:
    package = complete_web_tree(tmp_path)
    wheel = tmp_path / "learner_studio-0.9.0b1-py3-none-any.whl"
    with ZipFile(wheel, "w") as archive:
        for path in package.rglob("*"):
            if path.is_file():
                archive.write(path, f"deeptutor_web/{path.relative_to(package).as_posix()}")

    assert validate_web_package_wheel(wheel) == []

    local_home = "/".join(("", "Users", "sample-builder", "project"))
    (package / ".next" / "static" / "chunks" / "app.js").write_text(
        f"const p='{local_home}';\n", encoding="utf-8"
    )
    dirty = tmp_path / "dirty.whl"
    with ZipFile(dirty, "w") as archive:
        for path in package.rglob("*"):
            if path.is_file():
                archive.write(path, f"deeptutor_web/{path.relative_to(package).as_posix()}")

    errors = validate_web_package_wheel(dirty)
    assert any("local absolute-path residue" in error for error in errors)


def test_build_hook_requires_each_page_module_and_correct_manifest_target(tmp_path: Path) -> None:
    package = complete_web_tree(tmp_path)
    manifest = package / APP_PATHS_MANIFEST
    routes = json.loads(manifest.read_text())
    del routes["/(main)/courses/[courseId]/page"]
    routes["/(main)/chat/page"] = routes["/(main)/tasks/page"]
    (package / ".next/server" / routes["/(main)/learning/practice/page"]).write_bytes(b"")
    manifest.write_text(json.dumps(routes))

    errors = validate_web_package_tree(package)

    assert any(error.startswith("/courses/[courseId]: missing from") for error in errors)
    assert any(error.startswith("/chat: compiled page module") for error in errors)
    assert any(error.startswith("/learning/practice: compiled page module") for error in errors)
