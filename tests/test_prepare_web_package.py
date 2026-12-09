import json
from pathlib import Path
import shutil
import subprocess

import pytest

from scripts import prepare_web_package as packaging


@pytest.fixture
def standalone(monkeypatch, tmp_path):
    web_dir = tmp_path / "web"
    package_dir = tmp_path / "deeptutor_web"
    monkeypatch.setattr(packaging, "WEB_DIR", web_dir)
    monkeypatch.setattr(packaging, "PACKAGE_DIR", package_dir)
    dist = web_dir / ".next"
    standalone = dist / "standalone"
    standalone.mkdir(parents=True)
    (standalone / "server.js").write_text("// built frontend\n", encoding="utf-8")
    manifest = json.dumps(
        {"dependencies": {"next": "16.2.3"}, "devDependencies": {"typescript": "^5"}}
    )
    (web_dir / "package.json").write_text(manifest, encoding="utf-8")
    (standalone / "package.json").write_text(manifest, encoding="utf-8")
    (dist / "static").mkdir()
    (dist / "static" / "asset.js").touch()
    packaged_next = standalone / ".next"
    packaged_next.mkdir()
    (packaged_next / "BUILD_ID").write_text("test-build\n", encoding="utf-8")
    for name in ("build-manifest.json", "routes-manifest.json", "prerender-manifest.json"):
        (packaged_next / name).write_text("{}", encoding="utf-8")
    server_dir = packaged_next / "server"
    server_dir.mkdir()
    (server_dir / "index.html").write_text("<html></html>\n", encoding="utf-8")
    (web_dir / "public").mkdir()
    (web_dir / "public" / "example.png").touch()
    (dist / "required-server-files.json").write_text(
        json.dumps(
            {
                "config": {
                    "images": {"unoptimized": True},
                    "env": {
                        "NEXT_PUBLIC_API_BASE": packaging.API_PLACEHOLDER,
                        "NEXT_PUBLIC_AUTH_ENABLED": packaging.AUTH_PLACEHOLDER,
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    (packaged_next / "required-server-files.json").write_text(
        (dist / "required-server-files.json").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    package_dir.mkdir()
    (package_dir / "__init__.py").touch()
    return standalone, package_dir


def _add_file(root: Path, relative: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()


def test_only_disabled_image_worker_dependencies_are_removed(standalone):
    build, package = standalone
    _add_file(build, "node_modules/sharp/index.js")
    _add_file(build, "node_modules/@img/sharp-darwin-arm64/lib/sharp.node")
    _add_file(build, "node_modules/@img/sharp-libvips-darwin-arm64/lib/libvips.dylib")
    _add_file(build, "node_modules/@img/colour/index.js")
    packaging.prepare_web_package(skip_build=True)

    assert not (package / "node_modules" / "sharp").exists()
    assert [path.name for path in (package / "node_modules" / "@img").iterdir()] == ["colour"]
    for name in ("server.js", ".next/static/asset.js", "public/example.png", "__init__.py"):
        assert (package / name).is_file()


def test_only_staged_runtime_manifest_drops_dev_dependencies(standalone):
    build, package = standalone
    source_manifest = build.parents[1] / "package.json"
    original_manifest = source_manifest.read_bytes()

    packaging.prepare_web_package(skip_build=True)

    assert source_manifest.read_bytes() == original_manifest
    assert (build / "package.json").read_bytes() == original_manifest
    expected = json.loads(original_manifest)
    del expected["devDependencies"]
    assert json.loads((package / "package.json").read_bytes()) == expected


def test_other_native_libraries_fail_before_overwriting_a_previous_package(standalone):
    build, package = standalone
    (package / "server.js").write_text("// previous build\n", encoding="utf-8")
    _add_file(build, "node_modules/some-library/node_modules/addon/runtime.node")

    with pytest.raises(SystemExit, match="addon/runtime.node|addon\\\\runtime.node"):
        packaging.prepare_web_package(skip_build=True)

    assert (package / "server.js").read_text(encoding="utf-8") == "// previous build\n"


@pytest.mark.parametrize("setting", ["images", "env"])
def test_build_must_disable_image_native_worker_and_use_runtime_placeholders(standalone, setting):
    build, package = standalone
    path = build.parent / "required-server-files.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["config"].pop(setting)
    path.write_text(json.dumps(data), encoding="utf-8")

    expected = "optimizer" if setting == "images" else "placeholders"
    with pytest.raises(SystemExit, match=expected):
        packaging.prepare_web_package(skip_build=True)

    assert not (package / "server.js").exists()


def test_clear_build_preview_keys_includes_preview_props(tmp_path):
    bundle = tmp_path / "bundle"
    server = bundle / ".next" / "server"
    server.mkdir(parents=True)
    fields = ("previewModeId", "previewModeSigningKey", "previewModeEncryptionKey")
    (bundle / ".next" / "prerender-manifest.json").write_text(
        json.dumps({"preview": {field: "build-secret" for field in fields}}),
        encoding="utf-8",
    )
    (server / "preview-props.json").write_text(
        json.dumps({field: "build-secret" for field in fields}),
        encoding="utf-8",
    )
    (server / "server-reference-manifest.json").write_text(
        json.dumps({"node": {}, "edge": {}, "encryptionKey": "build-secret"}),
        encoding="utf-8",
    )

    packaging._clear_build_preview_keys(bundle)

    for path, values in (
        (
            bundle / ".next" / "prerender-manifest.json",
            json.loads((bundle / ".next" / "prerender-manifest.json").read_text())["preview"],
        ),
        (server / "preview-props.json", json.loads((server / "preview-props.json").read_text())),
    ):
        assert values == {field: f"__LEARNER_STUDIO_NEXT_{field.upper()}__" for field in fields}


def test_packaging_strips_local_absolute_paths_without_rewriting_examples(
    standalone, monkeypatch, tmp_path
):
    build, package = standalone
    monkeypatch.setattr(packaging, "PROJECT_ROOT", tmp_path)
    web_root = str(tmp_path / "web")
    home_root = str(Path.home())
    (build / "server.js").write_text(
        '{"outputFileTracingRoot":"' + web_root + '",'
        '"turbopack":{"root":"' + web_root + '"},'
        '"cache":"' + home_root + '/.cache/build",'
        '"example":"/Users/name/Documents or ~/notes"}\n',
        encoding="utf-8",
    )

    packaging.prepare_web_package(skip_build=True)

    packaged = (package / "server.js").read_text(encoding="utf-8")
    assert '"outputFileTracingRoot":"/"' in packaged
    assert '"root":"/"' in packaged
    assert '"cache":"/.cache/build"' in packaged
    assert '"/Users/name/Documents or ~/notes"' in packaged
    assert web_root not in packaged
    assert home_root not in packaged


def test_encoded_local_absolute_paths_are_scrubbed(standalone, monkeypatch, tmp_path):
    build, package = standalone
    monkeypatch.setattr(packaging, "PROJECT_ROOT", tmp_path)
    web_root = str(tmp_path / "web")
    slash_escaped = web_root.replace("/", "\\/")
    percent_encoded = packaging.quote(web_root, safe="")
    (build / "server.js").write_text(
        '{"slash":"' + slash_escaped + '","percent":"' + percent_encoded + '"}\n',
        encoding="utf-8",
    )

    packaging.prepare_web_package(skip_build=True)

    packaged = (package / "server.js").read_text(encoding="utf-8")
    assert slash_escaped not in packaged
    assert percent_encoded not in packaged
    assert web_root not in packaged


def test_windows_escaped_manifest_paths_are_scrubbed_without_breaking_javascript(
    monkeypatch, tmp_path
):
    windows_root = "D:\\a\\learner-studio\\learner-studio\\web"
    forward_root = windows_root.replace("\\", "/")
    variants = {
        windows_root,
        windows_root.replace("\\", "\\\\"),
        windows_root.replace("\\", "\\\\\\\\"),
        forward_root,
        forward_root.replace("/", "\\/"),
    }
    monkeypatch.setattr(
        packaging,
        "_local_path_spellings",
        lambda: sorted(variants, key=len, reverse=True),
    )
    root_key = windows_root + "\\"
    payload = {
        "clientModules": {windows_root + "\\app\\page.tsx": {"id": "page"}},
        "entryCSSFiles": {
            root_key: [],
            windows_root + "\\app\\not-found": [],
        },
        "nestedJson": json.dumps({"entryCSSFiles": {root_key: []}}),
    }
    manifest = tmp_path / "page_client-reference-manifest.js"
    prefix = "globalThis.__RSC_MANIFEST="
    manifest.write_text(
        prefix + json.dumps(payload, separators=(",", ":")) + ";\n",
        encoding="utf-8",
    )

    scrubbed = packaging._scrub_local_absolute_paths(manifest.read_text(encoding="utf-8"))
    manifest.write_text(scrubbed, encoding="utf-8")

    node = shutil.which("node")
    assert node is not None
    syntax = subprocess.run(
        [
            node,
            "-e",
            'const fs=require("fs"),vm=require("vm");new vm.Script(fs.readFileSync(process.argv[1],"utf8"));',
            str(manifest),
        ],
        capture_output=True,
        text=True,
    )
    assert syntax.returncode == 0, syntax.stderr
    parsed = json.loads(scrubbed.removeprefix(prefix).rstrip().removesuffix(";"))
    assert parsed["entryCSSFiles"]["/"] == []
    assert parsed["entryCSSFiles"]["/app\\not-found"] == []
    assert parsed["clientModules"]["/app\\page.tsx"] == {"id": "page"}
    assert json.loads(parsed["nestedJson"])["entryCSSFiles"]["/"] == []
    assert "D:\\a\\learner-studio" not in scrubbed
    assert "D:\\\\a\\\\learner-studio" not in scrubbed
    assert "D:\\\\\\\\a\\\\\\\\learner-studio" not in scrubbed


def test_foreign_user_build_paths_fail_before_packaging(standalone):
    build, package = standalone
    (package / "server.js").write_text("// previous build\n", encoding="utf-8")
    (build / "server.js").write_text(
        '{"outputFileTracingRoot":"/Users/otherbuilder/checkout/web","home":"/home/runner/work"}\n',
        encoding="utf-8",
    )

    with pytest.raises(SystemExit, match="personal home path"):
        packaging.prepare_web_package(skip_build=True)

    assert (package / "server.js").read_text(encoding="utf-8") == "// previous build\n"


def test_symlinked_shared_node_modules_fail_instead_of_expanding(standalone, tmp_path):
    build, package = standalone
    (package / "server.js").write_text("// previous build\n", encoding="utf-8")
    shared = tmp_path / "shared-node-modules"
    shared.mkdir()
    (build / "node_modules").symlink_to(shared, target_is_directory=True)

    with pytest.raises(SystemExit, match="shared symlink"):
        packaging.prepare_web_package(skip_build=True)

    assert (package / "server.js").read_text(encoding="utf-8") == "// previous build\n"


def test_environment_files_fail_before_overwriting_previous_package(standalone):
    build, package = standalone
    (package / "server.js").write_text("// previous build\n", encoding="utf-8")
    (build / ".env.production").write_text("SECRET=value\n", encoding="utf-8")

    with pytest.raises(SystemExit, match="environment files"):
        packaging.prepare_web_package(skip_build=True)

    assert (package / "server.js").read_text(encoding="utf-8") == "// previous build\n"
