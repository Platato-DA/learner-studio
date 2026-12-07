#!/usr/bin/env python3
"""Create the tracked-source archive and stage the exact wheel's install kit."""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from deeptutor.packaging.web_assets import validate_web_package_wheel  # noqa: E402

VERSION = re.search(
    r'^__version__ = "([^"]+)"', (ROOT / "deeptutor/__version__.py").read_text(), re.MULTILINE
)[1]
SOURCE = f"learner-studio-{VERSION}-source.tar.gz"
WHEEL = f"learner_studio-{VERSION}-py3-none-any.whl"
APP_ARCHIVE = "corresponding-source.tar.gz"
APP_RECEIPT = "corresponding-source.json"
FORBIDDEN_FRONTEND_NODE_PACKAGES = {
    "typescript",
    "eslint",
    "eslint-scope",
    "@redocly",
    "mermaid",
    "lucide-react",
    "pdfjs-dist",
    "jspdf",
    "exceljs",
    "simple-icons",
}
MAX_WHEEL_MEMBERS = 10_000
MAX_FRONTEND_NODE_MODULES_FILES = 2_500
MAX_FRONTEND_NODE_MODULES_BYTES = 96 * 1024 * 1024


def _frontend_node_package(name: str) -> str | None:
    parts = PurePosixPath(name).parts
    if len(parts) < 4 or parts[:2] != ("deeptutor_web", "node_modules"):
        return None
    if parts[2].startswith("@"):
        return parts[2] if len(parts) < 5 else f"{parts[2]}/{parts[3]}"
    return parts[2]


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()


def sha256(path: Path) -> str:
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def validate_wheel_frontend_assets(wheel: Path) -> None:
    """Check standalone files, runtime metadata and shipped module contents."""

    manifest_path = "deeptutor_web/package.json"
    required = [
        "deeptutor_web/server.js",
        manifest_path,
        "deeptutor_web/.next/BUILD_ID",
        "deeptutor_web/.next/build-manifest.json",
        "deeptutor_web/.next/routes-manifest.json",
        "deeptutor_web/.next/required-server-files.json",
        "deeptutor_web/.next/prerender-manifest.json",
    ]
    problems = validate_web_package_wheel(wheel)
    with ZipFile(wheel) as archive:
        infos = [info for info in archive.infolist() if not info.is_dir()]
        names = {info.filename for info in infos}
        missing = [name for name in required if name not in names]
        if manifest_path in names:
            try:
                manifest = json.loads(archive.read(manifest_path))
            except ValueError:
                manifest = None
            if not isinstance(manifest, dict):
                problems.append(f"{manifest_path}: expected a runtime manifest JSON object")
            else:
                dev_dependencies = manifest.get("devDependencies", {})
                if not isinstance(dev_dependencies, dict):
                    problems.append(
                        f"{manifest_path}: devDependencies must be a JSON object when present"
                    )
                elif dev_dependencies:
                    problems.append(
                        f"{manifest_path}: expected 0 devDependencies entries, found {len(dev_dependencies)}"
                    )
        has_static = any(
            name.startswith("deeptutor_web/.next/static/") and not name.endswith("/")
            for name in names
        )
        has_html = any(
            name.startswith("deeptutor_web/.next/server/") and name.endswith(".html")
            for name in names
        )
        server_size = (
            archive.getinfo("deeptutor_web/server.js").file_size
            if "deeptutor_web/server.js" in names
            else 0
        )
        node_infos = [
            info for info in infos if info.filename.startswith("deeptutor_web/node_modules/")
        ]
        forbidden = sorted(
            {
                package
                for info in node_infos
                if (package := _frontend_node_package(info.filename)) is not None
                and (
                    package in FORBIDDEN_FRONTEND_NODE_PACKAGES
                    or package.split("/", 1)[0] in FORBIDDEN_FRONTEND_NODE_PACKAGES
                )
            }
        )
        node_bytes = sum(info.file_size for info in node_infos)
    if missing:
        problems.append("missing required standalone files: " + ", ".join(missing))
    if not server_size:
        problems.append("deeptutor_web/server.js is empty or absent")
    if not has_static:
        problems.append("no client assets under deeptutor_web/.next/static")
    if not has_html:
        problems.append("no prerendered .html application assets under deeptutor_web/.next/server")
    if forbidden:
        problems.append(
            "development-only frontend dependencies entered deeptutor_web/node_modules: "
            + ", ".join(forbidden)
        )
    if len(node_infos) > MAX_FRONTEND_NODE_MODULES_FILES:
        problems.append(
            f"frontend node_modules has {len(node_infos)} files "
            f"(maximum {MAX_FRONTEND_NODE_MODULES_FILES})"
        )
    if node_bytes > MAX_FRONTEND_NODE_MODULES_BYTES:
        problems.append(
            f"frontend node_modules expands to {node_bytes} bytes "
            f"(maximum {MAX_FRONTEND_NODE_MODULES_BYTES})"
        )
    if len(infos) > MAX_WHEEL_MEMBERS:
        problems.append(f"wheel has {len(infos)} files (maximum {MAX_WHEEL_MEMBERS})")
    if problems:
        detail = "; ".join(problems)
        raise SystemExit(
            "ERROR: wheel frontend assets are incomplete; refusing to stage a hollow package. "
            "Run the Node 22 web production build before packaging. / "
            "错误：wheel 前端资产不完整，已拒绝打包空壳；请先使用 Node 22 完成前端生产构建。 "
            + detail
        )


def bundle_source(bundle: Path, output: Path) -> None:
    """Archive only the frozen Git tree, including its editable build inputs."""
    if git("status", "--porcelain", "--untracked-files=no"):
        raise SystemExit("Commit all tracked changes before generating Corresponding Source.")
    commit, tree = git("rev-parse", "HEAD", "HEAD^{tree}").splitlines()
    output.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory() as temporary:
        tar = Path(temporary) / "source.tar"
        subprocess.run(
            [
                "git",
                "archive",
                "--format=tar",
                f"--prefix=learner-studio-{VERSION}/",
                f"--output={tar}",
                commit,
            ],
            cwd=ROOT,
            check=True,
        )
        with tar.open("rb") as plain, (output / SOURCE).open("wb") as target:
            with gzip.GzipFile(filename="", fileobj=target, mode="wb", mtime=0) as compressed:
                shutil.copyfileobj(plain, compressed)
    digest = sha256(output / SOURCE)
    shutil.copyfile(output / SOURCE, bundle / APP_ARCHIVE)
    receipt = {"commit": commit, "tree": tree, "version": VERSION, "sha256": digest}
    (bundle / APP_RECEIPT).write_text(json.dumps(receipt, indent=2) + "\n", encoding="ascii")


def installer_for_version(template: str, version: str) -> str:
    """Pin the downloadable installer to the wheel staged alongside it."""
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:(?:b|rc)[0-9]+)?", version):
        raise SystemExit("Expected a stable, beta or rc Learner Studio version.")
    script, matches = re.subn(r"^version=\S+$", f"version={version}", template, flags=re.MULTILINE)
    if matches != 1:
        raise SystemExit("The macOS installer must declare exactly one application version.")
    return script


def stage_install_kit(output: Path) -> None:
    wheel = output / WHEEL
    if list(output.glob("*.whl")) != [wheel]:
        raise SystemExit("Expected exactly one universal Learner Studio wheel.")
    validate_wheel_frontend_assets(wheel)
    with ZipFile(wheel) as archive:
        receipt = json.loads(archive.read(f"deeptutor_web/{APP_RECEIPT}"))
        with archive.open(f"deeptutor_web/{APP_ARCHIVE}") as source:
            embedded_digest = hashlib.file_digest(source, "sha256").hexdigest()
        build_id = archive.read("deeptutor_web/.next/BUILD_ID").decode("ascii").strip()
    commit, tree = git("rev-parse", "HEAD", "HEAD^{tree}").splitlines()
    if receipt != {"commit": commit, "tree": tree, "version": VERSION, "sha256": embedded_digest}:
        raise SystemExit("The wheel's source receipt does not match this checkout.")
    if sha256(output / SOURCE) != embedded_digest:
        raise SystemExit("The companion source archive differs from the wheel's embedded copy.")
    lock = output / "macos-arm64-py312-core.lock.txt"
    shutil.copyfile(ROOT / "requirements" / lock.name, lock)
    installer = output / "install-online.sh"
    template = (ROOT / "packaging/macos-fast-install" / installer.name).read_text(encoding="utf-8")
    installer.write_text(installer_for_version(template, VERSION), encoding="utf-8")
    digests = {}
    for asset in (wheel, output / SOURCE, lock, installer):
        digests[asset.name] = sha256(asset)
        (output / f"{asset.name}.sha256").write_text(
            f"{digests[asset.name]}  {asset.name}\n", encoding="ascii"
        )
    (output / "sha256.txt").write_text(digests[wheel.name] + "\n", encoding="ascii")
    (output / "RELEASE-COORDINATES.md").write_text(
        f"# Learner Studio {VERSION} candidate\n\n"
        f"- Git commit `{commit}`\n- Git tree `{tree}`\n- Page Build ID `{build_id}`\n\n"
        "| Asset | SHA-256 |\n| --- | --- |\n"
        + "".join(f"| `{name}` | `{value}` |\n" for name, value in digests.items()),
        encoding="ascii",
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    stage_install_kit(parser.parse_args().output)
