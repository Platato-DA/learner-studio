#!/usr/bin/env python3
"""Assemble the offline desktop runtime for Learner Studio.

The output is a relocatable runtime tree containing portable CPython, a
hash-locked Python environment with the current Learner Studio wheel, portable
Node.js, and the prebuilt Next.js standalone web application inside that wheel.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

PROJECT_ROOT = Path(__file__).resolve().parent.parent
LOCK_FILES = {
    "macos-arm64": PROJECT_ROOT / "requirements" / "macos-arm64-py312-core.lock.txt",
    "windows-x64": PROJECT_ROOT / "requirements" / "win-amd64-py312-core.lock.txt",
}
LOCK_FILE = LOCK_FILES["macos-arm64"]
CPYTHON_VERSION = "3.12.13"
NODE_VERSION = "22.23.1"
NODE_SHA256 = {
    "macos-arm64": "ef28d8fab2c0e4314522d4bb1b7173270aa3937e93b92cb7de79c112ac1fa953",
    "windows-x64": "7df0bc9375723f4a86b3aa1b7cc73342423d9677a8df4538aca31a049e309c29",
}
NODE_DIST = {
    "macos-arm64": ("darwin-arm64", "tar.gz"),
    "windows-x64": ("win-x64", "zip"),
}
APP_VERSION = re.search(
    r'^__version__ = "([^"]+)"',
    (PROJECT_ROOT / "deeptutor" / "__version__.py").read_text(encoding="utf-8"),
    re.MULTILINE,
)[1]


class BuildError(RuntimeError):
    pass


def run(command: list[str], *, cwd: Path = PROJECT_ROOT, env: dict[str, str] | None = None) -> None:
    print("+ " + " ".join(command), flush=True)
    subprocess.run(command, cwd=cwd, env=env, check=True)


def capture(command: list[str], *, cwd: Path = PROJECT_ROOT) -> str:
    return subprocess.check_output(command, cwd=cwd, text=True).strip()


def sha256_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def copytree(source: Path, destination: Path) -> None:
    if destination.exists():
        shutil.rmtree(destination)
    shutil.copytree(source, destination, symlinks=True)


def platform_paths(platform_id: str) -> tuple[str, str, str]:
    if platform_id == "windows-x64":
        return "Scripts", "python.exe", "Lib/site-packages"
    return "bin", "python", "lib/python3.12/site-packages"


def venv_python_path(output: Path, platform_id: str) -> Path:
    scripts, executable, _ = platform_paths(platform_id)
    if platform_id == "windows-x64":
        return output / "venv" / scripts / executable
    return output / "venv" / scripts / executable


def base_python_path(output: Path, platform_id: str) -> Path:
    if platform_id == "windows-x64":
        return output / "python" / "python.exe"
    return output / "python" / "bin" / "python3.12"


def clean_python_tree(root: Path, platform_id: str) -> None:
    library = "Lib" if platform_id == "windows-x64" else "lib/python3.12"
    for relative in (
        f"{library}/test",
        f"{library}/turtledemo",
        f"{library}/idlelib",
        "share/man",
        "include",
    ):
        remove_path(root / relative)
    bin_dir = root / ("Scripts" if platform_id == "windows-x64" else "bin")
    for pattern in ("idle*", "2to3*", "pydoc*", "pip*", "python*-config"):
        for path in bin_dir.glob(pattern):
            remove_path(path)


def clean_junk(root: Path) -> None:
    for path in sorted(root.rglob("*"), reverse=True):
        if path.name == "__pycache__" or path.name in {".pytest_cache", ".ruff_cache"}:
            remove_path(path)
        elif path.is_file() and path.suffix in {".pyc", ".pyo"}:
            path.unlink()
    site_packages = root / "venv" / "Lib" / "site-packages"
    if not site_packages.is_dir():
        site_packages = root / "venv" / "lib" / "python3.12" / "site-packages"
    if site_packages.is_dir():
        for child in sorted(site_packages.rglob("tests"), reverse=True):
            if child.is_dir():
                shutil.rmtree(child)


def sanitize_portable_python(python_root: Path, destination: Path, platform_id: str) -> None:
    for config in destination.rglob("_sysconfigdata__*.py"):
        config.write_text(
            config.read_text(encoding="utf-8").replace(str(python_root), "/install"),
            encoding="utf-8",
        )
    remove_path(destination / "lib" / "pkgconfig")
    if platform_id != "macos-arm64":
        return

    def rpath_for(leaked: str) -> str:
        leaked_path = Path(leaked)
        try:
            relative = leaked_path.relative_to(python_root / "lib")
        except ValueError:
            relative = leaked_path.relative_to(python_root)
        return "@rpath/" + relative.as_posix()

    for pattern in ("*.dylib", "*.so"):
        for binary in sorted(destination.rglob(pattern)):
            listing = subprocess.run(
                ["otool", "-L", str(binary)], capture_output=True, text=True, check=False
            )
            if listing.returncode != 0:
                raise BuildError(f"otool could not inspect portable Python binary {binary}")
            identity = subprocess.run(
                ["otool", "-D", str(binary)], capture_output=True, text=True, check=False
            )
            identity_path = ""
            if identity.returncode == 0:
                identity_lines = identity.stdout.splitlines()
                if len(identity_lines) > 1:
                    identity_path = identity_lines[1].strip()
            changed = False
            for line in listing.stdout.splitlines():
                stripped = line.strip()
                if not stripped or stripped.endswith(":"):
                    continue
                old = stripped.split(" ", 1)[0]
                if not old.startswith(str(python_root)):
                    continue
                replacement = rpath_for(old)
                if old == identity_path:
                    run(["install_name_tool", "-id", replacement, str(binary)])
                else:
                    run(["install_name_tool", "-change", old, replacement, str(binary)])
                changed = True
            if changed:
                run(["codesign", "--force", "--sign", "-", "--timestamp=none", str(binary)])


def remove_local_direct_urls(output: Path) -> None:
    for site_packages in (
        output / "venv" / "Lib" / "site-packages",
        output / "venv" / "lib" / "python3.12" / "site-packages",
        output / "python" / "Lib" / "site-packages",
        output / "python" / "lib" / "python3.12" / "site-packages",
    ):
        if not site_packages.is_dir():
            continue
        for direct_url in site_packages.glob("*.dist-info/direct_url.json"):
            try:
                url = json.loads(direct_url.read_text(encoding="utf-8")).get("url", "")
            except (OSError, ValueError):
                url = ""
            if not url.startswith("file:"):
                continue
            direct_url.unlink()
            record = direct_url.parent / "RECORD"
            if record.is_file():
                lines = record.read_text(encoding="utf-8").splitlines()
                kept = [
                    line
                    for line in lines
                    if not line.split(",", 1)[0].endswith("direct_url.json")
                ]
                record.write_text("\n".join(kept) + "\n", encoding="utf-8")


def rewrite_pyvenv_home(output: Path, home: str) -> None:
    configuration = output / "venv" / "pyvenv.cfg"
    if not configuration.is_file():
        raise BuildError(f"missing Python environment configuration: {configuration}")
    lines = configuration.read_text(encoding="utf-8").splitlines()
    for index, line in enumerate(lines):
        if line.startswith("home =") or line.startswith("home="):
            lines[index] = f"home = {home}"
            configuration.write_text("\n".join(lines) + "\n", encoding="utf-8")
            return
    raise BuildError(f"Python environment configuration lacks a home entry: {configuration}")


def assert_no_local_paths(output: Path, python_root: Path, platform_id: str) -> None:
    home = Path.home()
    forbidden = {
        str(python_root),
        str(output),
        str(home),
        str(home.resolve()),
        "file:///",
    }
    username = home.name
    if username:
        forbidden.update(
            {
                f"/Users/{username}",
                f"/home/{username}",
                f"Users/{username}",
                f"Users\\{username}",
            }
        )
    forbidden.discard("")
    candidates = [output / "venv" / "pyvenv.cfg", output / "runtime.json"]
    candidates.extend((output / "python").rglob("_sysconfigdata__*.py"))
    for site_packages in (
        output / "venv" / "Lib" / "site-packages",
        output / "venv" / "lib" / "python3.12" / "site-packages",
    ):
        if site_packages.is_dir():
            candidates.extend(site_packages.glob("*.dist-info/direct_url.json"))
    binary_patterns = ("*.dylib", "*.so") if platform_id == "macos-arm64" else ("*.dll", "*.pyd")
    for pattern in binary_patterns:
        candidates.extend((output / "python").rglob(pattern))
    for candidate in sorted(set(candidates)):
        if not candidate.is_file():
            continue
        data = candidate.read_bytes()
        for token in forbidden:
            if token.encode() in data:
                raise BuildError(
                    f"local path leak in runtime file {candidate.relative_to(output)}: {token}"
                )


def prepare_frontend_and_wheel(work: Path, env: dict[str, str]) -> Path:
    candidate = work / "candidate"
    wheelhouse = work / "wheelhouse"
    wheelhouse.mkdir(parents=True, exist_ok=True)
    run(
        [
            sys.executable,
            "scripts/prepare_web_package.py",
            "--candidate-output",
            str(candidate),
        ],
        env=env,
    )
    uv = shutil.which("uv")
    if not uv:
        raise BuildError("uv is required to build the wheel and install hash-locked dependencies")
    run([uv, "build", "--wheel", "--clear", "--out-dir", str(wheelhouse)])
    expected = wheelhouse / f"learner_studio-{APP_VERSION}-py3-none-any.whl"
    wheels = list(wheelhouse.glob("*.whl"))
    if wheels != [expected]:
        raise BuildError(f"expected exactly {expected.name}, got {[path.name for path in wheels]}")
    return expected


def ensure_portable_python(output: Path, platform_id: str) -> tuple[Path, Path]:
    uv = shutil.which("uv")
    if not uv:
        raise BuildError("uv is required to provision portable CPython")
    run([uv, "python", "install", CPYTHON_VERSION])
    with tempfile.TemporaryDirectory(prefix="learner-studio-python-probe-") as probe:
        interpreter = Path(
            capture(
                [uv, "python", "find", "--no-project", "--managed-python", CPYTHON_VERSION],
                cwd=Path(probe),
            )
        )
    if not interpreter.is_file():
        raise BuildError(f"uv did not provide CPython {CPYTHON_VERSION}: {interpreter}")
    python_root = interpreter.parent if platform_id == "windows-x64" else interpreter.parent.parent
    destination = output / "python"
    copytree(python_root, destination)
    clean_python_tree(destination, platform_id)
    sanitize_portable_python(python_root, destination, platform_id)
    bundled = base_python_path(output, platform_id)
    if not bundled.is_file():
        raise BuildError(f"portable Python is incomplete: missing {bundled}")
    return bundled, python_root


def make_venv(output: Path, python: Path, platform_id: str) -> Path:
    uv = shutil.which("uv")
    venv = output / "venv"
    remove_path(venv)
    run([uv, "venv", "--relocatable", "--python", str(python), str(venv)])
    scripts, executable, _ = platform_paths(platform_id)
    return venv / scripts / executable


def make_venv_relocatable(output: Path, platform_id: str) -> None:
    if platform_id == "windows-x64":
        # The desktop shell repairs the absolute `home` entry at launch because
        # Windows venvs cannot express it relative to the application bundle.
        return
    venv_python = output / "venv" / "bin" / "python"
    if venv_python.is_symlink():
        venv_python.unlink()
        venv_python.symlink_to("../../python/bin/python3.12")
    rewrite_pyvenv_home(output, "../python/bin")
    remove_path(output / "python" / "pyvenv.cfg")


def install_python_runtime(venv_python: Path, wheel: Path, lock_file: Path) -> None:
    uv = shutil.which("uv")
    run(
        [
            uv,
            "pip",
            "install",
            "--python",
            str(venv_python),
            "--requirement",
            str(lock_file),
            "--require-hashes",
        ]
    )
    run([uv, "pip", "install", "--python", str(venv_python), "--no-deps", str(wheel)])


def safe_extract_tar(archive: Path, destination: Path) -> None:
    with tarfile.open(archive, "r:gz") as tar:
        try:
            tar.extractall(destination, filter="data")
        except TypeError:
            tar.extractall(destination)


def safe_extract_zip(archive: Path, destination: Path) -> None:
    with zipfile.ZipFile(archive) as package:
        for member in package.infolist():
            target = destination / member.filename
            if not target.resolve().is_relative_to(destination.resolve()):
                raise BuildError(f"unsafe path in zip archive: {member.filename}")
        package.extractall(destination)


def download_node(work: Path, platform_id: str, archive_override: Path | None) -> Path:
    if platform_id not in NODE_DIST:
        raise BuildError(f"unsupported desktop runtime platform: {platform_id}")
    node_platform, extension = NODE_DIST[platform_id]
    name = f"node-v{NODE_VERSION}-{node_platform}.{extension}"
    archive = archive_override or work / "downloads" / name
    archive.parent.mkdir(parents=True, exist_ok=True)
    if archive_override is None:
        url = f"https://nodejs.org/dist/v{NODE_VERSION}/{name}"
        for attempt in range(1, 4):
            print(f"downloading {url} (attempt {attempt})", flush=True)
            try:
                with (
                    urllib.request.urlopen(url, timeout=120) as response,
                    archive.open("wb") as target,
                ):
                    shutil.copyfileobj(response, target)
            except OSError:
                if attempt == 3:
                    raise
                continue
            if sha256_file(archive) == NODE_SHA256[platform_id]:
                break
            if attempt == 3:
                break
    expected = NODE_SHA256[platform_id]
    actual = sha256_file(archive)
    if actual != expected:
        raise BuildError(f"{name} sha256 mismatch: expected {expected}, got {actual}")
    return archive


def extract_node(work: Path, platform_id: str, archive_override: Path | None) -> Path:
    archive = download_node(work, platform_id, archive_override)
    extract_root = work / "node-extract"
    remove_path(extract_root)
    extract_root.mkdir(parents=True)
    if archive.suffix == ".zip":
        safe_extract_zip(archive, extract_root)
    else:
        safe_extract_tar(archive, extract_root)
    roots = [path for path in extract_root.iterdir() if path.is_dir()]
    if len(roots) != 1:
        raise BuildError("Node.js archive did not contain exactly one top-level directory")
    return roots[0]


def install_node(output: Path, source: Path, platform_id: str) -> None:
    node_dir = output / "node"
    remove_path(node_dir)
    if platform_id == "windows-x64":
        node_dir.mkdir(parents=True)
        shutil.copy2(source / "node.exe", node_dir / "node.exe")
        shutil.copy2(source / "LICENSE", node_dir / "LICENSE")
        shutil.copy2(node_dir / "node.exe", output / "venv" / "Scripts" / "node.exe")
        return
    (node_dir / "bin").mkdir(parents=True)
    shutil.copy2(source / "bin" / "node", node_dir / "bin" / "node")
    shutil.copy2(source / "LICENSE", node_dir / "LICENSE")
    (output / "venv" / "bin" / "node").symlink_to("../../node/bin/node")


def write_manifest(output: Path, wheel: Path, platform_id: str, lock_file: Path) -> None:
    receipt_path = (
        output
        / "venv"
        / ("Lib" if platform_id == "windows-x64" else "lib/python3.12")
        / "site-packages"
        / "deeptutor_web"
        / "corresponding-source.json"
    )
    receipt = json.loads(receipt_path.read_text(encoding="utf-8")) if receipt_path.is_file() else {}
    payload = {
        "schema": 1,
        "app_version": APP_VERSION,
        "platform": platform_id,
        "cpython": CPYTHON_VERSION,
        "node": NODE_VERSION,
        "python_lock": lock_file.name,
        "python_lock_sha256": sha256_file(lock_file),
        "wheel": wheel.name,
        "wheel_sha256": sha256_file(wheel),
        "corresponding_source": receipt,
    }
    (output / "runtime.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def validate_runtime(output: Path, platform_id: str) -> None:
    scripts, executable, site_packages = platform_paths(platform_id)
    venv_python = output / "venv" / scripts / executable
    node = output / "venv" / scripts / ("node.exe" if platform_id == "windows-x64" else "node")
    base_python = base_python_path(output, platform_id)
    for path in (base_python, venv_python, node):
        if not path.is_file():
            raise BuildError(f"runtime validation failed: missing {path}")
    if platform_id == "windows-x64":
        relocation_assert = ""
    else:
        relocation_assert = "assert Path(sys.base_prefix) == Path(sys.executable).parents[2] / 'python', sys.base_prefix; "
    code = (
        "import sys; import deeptutor, deeptutor_web, pymupdf; "
        "from deeptutor.__version__ import __version__; "
        f"assert __version__ == '{APP_VERSION}'; "
        "assert pymupdf.__version__ == '1.26.7', pymupdf.__version__; "
        f"assert (Path(sys.prefix) / '{scripts}' / '{node.name}').is_file(); " + relocation_assert
    )
    validate_env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    run(
        [
            str(venv_python),
            "-c",
            "from pathlib import Path; " + code,
        ],
        env=validate_env,
    )
    run([str(venv_python), "-m", "deeptutor_cli.main", "--version"], env=validate_env)
    version = capture([str(node), "--version"])
    if version != f"v{NODE_VERSION}":
        raise BuildError(f"embedded Node.js version is {version}, expected v{NODE_VERSION}")


def build_runtime(output: Path, platform_id: str, node_archive: Path | None = None) -> None:
    if platform_id == "macos-arm64":
        if sys.platform != "darwin" or platform.machine() != "arm64":
            raise BuildError("macos-arm64 runtime assembly must run on Apple Silicon macOS")
    elif platform_id == "windows-x64":
        if sys.platform != "win32" or platform.machine().lower() not in {"amd64", "x86_64"}:
            raise BuildError("windows-x64 runtime assembly must run on Windows x64")
    else:
        raise BuildError(f"unsupported platform {platform_id}")
    if output.exists():
        shutil.rmtree(output)
    output.mkdir(parents=True)
    with tempfile.TemporaryDirectory(prefix="learner-studio-runtime-") as temporary:
        work = Path(temporary)
        node_source = extract_node(work, platform_id, node_archive)
        build_env = os.environ.copy()
        build_env["PATH"] = str(node_source / "bin") + os.pathsep + build_env.get("PATH", "")
        wheel = prepare_frontend_and_wheel(work, build_env)
        portable_python, python_root = ensure_portable_python(output, platform_id)
        venv_python = make_venv(output, portable_python, platform_id)
        install_python_runtime(venv_python, wheel, LOCK_FILES[platform_id])
        remove_local_direct_urls(output)
        make_venv_relocatable(output, platform_id)
        install_node(output, node_source, platform_id)
        clean_junk(output)
        write_manifest(output, wheel, platform_id, LOCK_FILES[platform_id])
        validate_runtime(output, platform_id)
        if platform_id == "windows-x64":
            rewrite_pyvenv_home(output, "..\\python")
        assert_no_local_paths(output, python_root, platform_id)
    print(f"desktop runtime written to {output}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--platform", choices=["macos-arm64", "windows-x64"], default="macos-arm64")
    parser.add_argument("--node-archive", type=Path, help="Use a pre-downloaded Node.js tar.gz")
    args = parser.parse_args()
    try:
        output = args.output or PROJECT_ROOT / "dist" / "runtime" / args.platform
        build_runtime(output.resolve(), args.platform, args.node_archive)
    except (BuildError, subprocess.CalledProcessError, OSError, tarfile.TarError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
