import importlib.util
import json
from pathlib import Path
import tarfile

import pytest


def load_builder():
    path = Path(__file__).resolve().parents[1] / "scripts" / "build_desktop_runtime.py"
    spec = importlib.util.spec_from_file_location("desktop_runtime_builder", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_clean_junk_removes_python_caches_and_site_package_tests(tmp_path):
    builder = load_builder()
    root = tmp_path / "runtime"
    cache = root / "venv/lib/python3.12/site-packages/deeptutor/__pycache__"
    cache.mkdir(parents=True)
    (cache / "module.pyc").write_bytes(b"pyc")
    tests = root / "venv/lib/python3.12/site-packages/example/tests"
    tests.mkdir(parents=True)
    (tests / "test_example.py").write_text("", encoding="utf-8")
    keep = root / "venv/lib/python3.12/site-packages/example/testing"
    keep.mkdir(parents=True)
    (keep / "runtime_helper.py").write_text("", encoding="utf-8")

    builder.clean_junk(root)

    assert not cache.exists()
    assert not tests.exists()
    assert (keep / "runtime_helper.py").is_file()


def test_node_archive_hash_is_enforced(tmp_path, monkeypatch):
    builder = load_builder()
    archive = tmp_path / "node.tar.gz"
    archive.write_bytes(b"not-node")
    monkeypatch.setitem(builder.NODE_SHA256, "macos-arm64", "0" * 64)

    with pytest.raises(builder.BuildError, match="sha256 mismatch"):
        builder.download_node(tmp_path, "macos-arm64", archive)


def test_extract_node_requires_one_top_level_directory(tmp_path, monkeypatch):
    builder = load_builder()
    archive = tmp_path / "node.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        payload = tmp_path / "payload"
        payload.write_text("payload", encoding="utf-8")
        tar.add(payload, arcname="payload")
    monkeypatch.setitem(builder.NODE_SHA256, "macos-arm64", builder.sha256_file(archive))

    with pytest.raises(builder.BuildError, match="exactly one top-level"):
        builder.extract_node(tmp_path / "work", "macos-arm64", archive)


def test_manifest_contains_lock_wheel_and_source_receipt(tmp_path):
    builder = load_builder()
    output = tmp_path / "runtime"
    receipt_dir = output / "venv/lib/python3.12/site-packages/deeptutor_web"
    receipt_dir.mkdir(parents=True)
    receipt = {"commit": "abc", "tree": "def", "version": builder.APP_VERSION, "sha256": "123"}
    (receipt_dir / "corresponding-source.json").write_text(json.dumps(receipt), encoding="utf-8")
    wheel = tmp_path / f"learner_studio-{builder.APP_VERSION}-py3-none-any.whl"
    wheel.write_bytes(b"wheel")

    builder.write_manifest(output, wheel, "macos-arm64", builder.LOCK_FILES["macos-arm64"])

    manifest = json.loads((output / "runtime.json").read_text(encoding="utf-8"))
    assert manifest["app_version"] == builder.APP_VERSION
    assert manifest["cpython"] == builder.CPYTHON_VERSION
    assert manifest["node"] == builder.NODE_VERSION
    assert manifest["python_lock_sha256"] == builder.sha256_file(builder.LOCK_FILE)
    assert manifest["wheel_sha256"] == builder.sha256_file(wheel)
    assert manifest["corresponding_source"] == receipt


def test_windows_platform_paths_use_scripts_and_lib_layout():
    builder = load_builder()

    scripts, executable, site_packages = builder.platform_paths("windows-x64")

    assert scripts == "Scripts"
    assert executable == "python.exe"
    assert site_packages == "Lib/site-packages"
    assert builder.base_python_path(Path("runtime"), "windows-x64") == Path(
        "runtime/python/python.exe"
    )


def test_windows_lock_is_generated_for_python_312_hashes():
    builder = load_builder()
    lock = builder.LOCK_FILES["windows-x64"]
    text = lock.read_text(encoding="utf-8")

    assert lock.is_file()
    assert "--generate-hashes" in text
    assert "--python-platform x86_64-pc-windows-msvc" in text
    assert "pymupdf==1.26.7" in text


def test_portable_python_sysconfig_is_rewritten_and_pkgconfig_removed(tmp_path):
    builder = load_builder()
    python_root = tmp_path / "uv-python"
    destination = tmp_path / "runtime" / "python"
    config = destination / "lib" / "python3.12" / "_sysconfigdata__darwin_darwin.py"
    config.parent.mkdir(parents=True)
    config.write_text(f"build_time_vars = {{'prefix': '{python_root}'}}\n", encoding="utf-8")
    pkgconfig = destination / "lib" / "pkgconfig"
    pkgconfig.mkdir(parents=True)
    (pkgconfig / "python-3.12.pc").write_text(str(python_root), encoding="utf-8")

    builder.sanitize_portable_python(python_root, destination, "macos-arm64")

    assert str(python_root) not in config.read_text(encoding="utf-8")
    assert "/install" in config.read_text(encoding="utf-8")
    assert not pkgconfig.exists()


def test_local_wheel_direct_url_and_record_entry_are_removed(tmp_path):
    builder = load_builder()
    output = tmp_path / "runtime"
    dist_info = (
        output
        / "venv"
        / "lib"
        / "python3.12"
        / "site-packages"
        / "learner_studio-0.9.0b2.dist-info"
    )
    dist_info.mkdir(parents=True)
    (dist_info / "direct_url.json").write_text(
        '{"url": "file:///private/tmp/wheelhouse/learner_studio.whl"}', encoding="utf-8"
    )
    (dist_info / "RECORD").write_text(
        "learner_studio/__init__.py,sha256=abc,1\n"
        "learner_studio-0.9.0b2.dist-info/direct_url.json,sha256=def,2\n"
        "learner_studio-0.9.0b2.dist-info/RECORD,,\n",
        encoding="utf-8",
    )

    builder.remove_local_direct_urls(output)

    assert not (dist_info / "direct_url.json").exists()
    record = (dist_info / "RECORD").read_text(encoding="utf-8")
    assert "direct_url.json" not in record
    assert "learner_studio/__init__.py" in record
    assert "dist-info/RECORD" in record


def test_pyvenv_home_rewrite_requires_existing_home_entry(tmp_path):
    builder = load_builder()
    output = tmp_path / "runtime"
    (output / "venv").mkdir(parents=True)
    configuration = output / "venv" / "pyvenv.cfg"
    configuration.write_text(
        "home = /builder/python/bin\ninclude-system-site-packages = false\n", encoding="utf-8"
    )

    builder.rewrite_pyvenv_home(output, "../python/bin")

    assert configuration.read_text(encoding="utf-8").startswith("home = ../python/bin\n")
    configuration.write_text("include-system-site-packages = false\n", encoding="utf-8")
    with pytest.raises(builder.BuildError, match="lacks a home entry"):
        builder.rewrite_pyvenv_home(output, "../python/bin")


def test_no_local_paths_gate_accepts_relocatable_runtime_and_rejects_leaks(tmp_path):
    builder = load_builder()
    output = tmp_path / "runtime"
    python_root = tmp_path / "uv-python"
    (output / "venv").mkdir(parents=True)
    (output / "venv" / "pyvenv.cfg").write_text("home = ../python/bin\n", encoding="utf-8")
    (output / "runtime.json").write_text("{}\n", encoding="utf-8")

    builder.assert_no_local_paths(output, python_root, "macos-arm64")

    (output / "venv" / "pyvenv.cfg").write_text(f"home = {python_root}/bin\n", encoding="utf-8")
    with pytest.raises(builder.BuildError, match="local path leak"):
        builder.assert_no_local_paths(output, python_root, "macos-arm64")


def test_local_path_gate_does_not_match_bare_runner_username(tmp_path, monkeypatch):
    builder = load_builder()
    output = tmp_path / "runtime"
    python_root = tmp_path / "uv-python"
    (output / "venv").mkdir(parents=True)
    configuration = output / "venv" / "pyvenv.cfg"
    configuration.write_text(
        "home = ../python/bin\n# unittest runner documentation\n", encoding="utf-8"
    )
    (output / "runtime.json").write_text("{}\n", encoding="utf-8")
    fake_home = builder.Path("/", "Users", "runner")
    monkeypatch.setattr(builder.Path, "home", classmethod(lambda cls: fake_home))

    builder.assert_no_local_paths(output, python_root, "macos-arm64")

    configuration.write_text(f"home = {fake_home}/secret/bin\n", encoding="utf-8")
    with pytest.raises(builder.BuildError, match="local path leak"):
        builder.assert_no_local_paths(output, python_root, "macos-arm64")
