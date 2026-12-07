"""Executable contracts for the public installation, documentation and launcher entry points."""

from __future__ import annotations

from contextlib import ExitStack
from fnmatch import fnmatchcase
import io
import json
from pathlib import Path
import re
import shutil
import socket
import struct
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch
import venv

from hypothesis import assume, example, given, settings
from hypothesis import strategies as st
import pytest
from typer.testing import CliRunner
import yaml

from deeptutor.__version__ import __version__
from deeptutor.runtime import launcher
from deeptutor_cli.main import app
from scripts.stage_candidate_assets import installer_for_version
from tests.scripts.test_install_online_retry import WHEEL, FailedInstall, executable
from tests.test_release_workflow_guards import _validator

ROOT = Path(__file__).resolve().parents[2]
folders = st.text(alphabet="abcxyz0123 -'é课程", min_size=1, max_size=16).filter(
    lambda s: bool(s.strip())
)
slugs = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=10)


def _check_download_and_extra_commands(assets, version, filename):
    guides = (ROOT / "docs-for-user/INSTALL-MACOS.md").read_text().split("## macOS 安装指南")
    assert len(guides) == 2
    install_root = assets.parent / "Starter's install"
    runtime = install_root / "current"
    venv.EnvBuilder(with_pip=False).create(runtime)
    python = runtime / "bin/python"
    purelib = subprocess.check_output(
        [python, "-I", "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"], text=True
    ).strip()
    metadata = Path(purelib) / f"learner_studio-{version}.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text(f"Name: learner-studio\nVersion: {version}\n")
    executable(runtime / "bin/uv", 'printf "%s\\n" "$@"')
    (assets / WHEEL).write_bytes(b"other release in the download folder")
    for guide in guides:
        (download_entry,) = [
            line for line in guide.splitlines() if line.startswith("- ") and ".whl`" in line
        ]
        (download_pattern,) = re.findall(r"`([^`]+\.whl)`", download_entry)
        assert "RELEASE-COORDINATES.md" in download_entry and fnmatchcase(
            filename, download_pattern
        )
        (command,) = [
            body for body in re.findall(r"```sh\n(.*?)\n```", guide, re.S) if "[graphrag]" in body
        ]
        arguments = subprocess.check_output(
            ["bash", "-eu", "-c", command],
            cwd=assets,
            env={
                "PATH": "/usr/bin:/bin",
                "HOME": str(install_root.parent),
                "LEARNER_STUDIO_INSTALL_DIR": str(install_root),
            },
            text=True,
        ).splitlines()
        assert arguments == ["pip", "install", "--python", str(python), f"./{filename}[graphrag]"]


@settings(max_examples=15, deadline=None)
@given(
    folder=folders,
    release=st.integers(1, 20),
    stage=st.sampled_from(("", "b2", "rc3")),
    tuna=st.booleans(),
)
def test_installer_retries_for_its_actual_wheel_after_moving_to_a_new_shell(
    folder, release, stage, tuna
):
    """P0-01. The real Bash entry must find the staged wheel and produce usable recovery."""
    version = f"1.2.{release}{stage}"
    with TemporaryDirectory() as tmp:
        install = FailedInstall(Path(tmp) / folder, "node")
        install.script.write_text(installer_for_version(install.script.read_text(), version))
        filename = f"learner_studio-{version}-py3-none-any.whl"
        (install.assets / WHEEL).rename(install.assets / filename)
        old_sidecar = install.assets / f"{WHEEL}.sha256"
        (install.assets / f"{filename}.sha256").write_text(
            old_sidecar.read_text().replace(WHEEL, filename)
        )
        old_sidecar.unlink()
        result = install.start(*(["--mirror", "tuna"] if tuna else []))
        (line,) = install.commands(result, 1, "Download of node-")
        assert ("--mirror tuna" in line) == tuna
        retried = install.copy_command(line)
        assert install.commands(retried, 1, "Download of node-") == [line]
        install.verify_existing_install()
        _check_download_and_extra_commands(install.assets, version, filename)


@settings(max_examples=18, deadline=None)
@given(folder=folders, locale=st.sampled_from(("en", "zh")), source_available=st.booleans())
def test_student_setup_and_readme_destinations_resolve_in_a_relocated_checkout(
    folder, locale, source_available
):
    """P0-10/P1-23. Resolve what readers and the copied setup prompt can actually open."""
    with TemporaryDirectory() as tmp:
        checkout = Path(tmp) / folder
        checkout.symlink_to(ROOT, target_is_directory=True)
        readme = checkout / ("README.md" if locale == "en" else "README.zh-CN.md")
        doc = readme.read_text()
        screenshots = re.findall(r"!\[[^\]]+\]\(([^)]+)\)", doc)
        assert screenshots
        for link in screenshots:
            raw = (readme.parent / link).read_bytes()
            assert raw[:8] == b"\x89PNG\r\n\x1a\n"
            width, height = struct.unpack(">II", raw[16:24])
            assert width >= 320 and height >= 240
        links = {s.split("#")[0] for s in re.findall(r"\[[^\]]+\]\(([^)]+)\)", doc)}
        for guide in ("FAQ", "QUICKSTART", "INSTALL-MACOS"):
            target = f"docs-for-user/{guide}.md"
            assert target in links and (checkout / target).stat().st_size > 0
        prompt = json.loads((checkout / f"web/locales/{locale}/app.json").read_text())[
            "settings.agentSetup.prompt"
        ]
        assert "learner-studio" in prompt and "--help" in prompt and "--home" in prompt
        assert "HKUDS/DeepTutor" not in prompt
        if source_available:
            targets = re.findall(r"(?<![\w./-])((?:[\w.-]+/)*[\w.-]+\.md)\b", prompt)
            assert targets
            for target in targets:
                assert (checkout / target).is_file(), target
        else:
            assert ("matching local checkout" if locale == "en" else "本机有对应源码") in prompt


@settings(max_examples=16, deadline=None)
@given(name=slugs, suffix=st.sampled_from(("js", "json", "map", "html")))
def test_public_source_can_add_guides_but_omits_generated_trees(name, suffix):
    """P0-12/P3-04. Compare a real Git archive with the intended release contents."""
    import tarfile

    with TemporaryDirectory() as tmp:
        checkout = Path(tmp)
        git = ["git", "-C", str(checkout)]
        subprocess.run([*git, "init", "-q"], check=True)
        shutil.copyfile(ROOT / ".gitignore", checkout / ".gitignore")
        should_ship = {
            f"docs/guides/{name}.md",
            f"docs-for-user/{name}.md",
            "LICENSE",
            "LICENSE-APACHE-2.0",
            "NOTICE",
            "CITATION.cff",
        }
        generated = {
            f"web/.next-{name}/static/{name}.{suffix}",
            f"web/.next/server/{name}.{suffix}",
            f"web/node_modules/{name}/index.js",
            f"dist/{name}.whl",
            f"docs/plans/{name}.md",
        }
        for relative in sorted(should_ship | generated):
            path = checkout / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            if (ROOT / relative).is_file():
                shutil.copyfile(ROOT / relative, path)
            else:
                path.write_text("fixture")
        subprocess.run([*git, "add", "--all"], check=True)
        tree = subprocess.check_output([*git, "write-tree"], text=True).strip()
        archive = subprocess.check_output([*git, "archive", "--format=tar", tree])
        with tarfile.open(fileobj=io.BytesIO(archive)) as source:
            paths = set(source.getnames())
            assert should_ship <= paths and not paths.intersection(generated)
            for filename in ("LICENSE", "LICENSE-APACHE-2.0", "NOTICE"):
                assert source.extractfile(filename).read() == (ROOT / filename).read_bytes()
    guidance = (ROOT / "docs-for-user/INSTALL-MACOS.md").read_text()
    for pattern in ("*.command", "*compose*.y*ml"):
        roots = sorted(ROOT.glob(pattern))
        assert len(roots) <= 1
        assert all(path.name in guidance for path in roots)


@settings(max_examples=40)
@given(
    prefix=st.sampled_from(("feat", "release", "fix", "fork")),
    name=slugs,
    event=st.sampled_from(("push", "pull_request")),
    area=st.sampled_from(("web", "docs-for-user", "packaging", "scripts", "tests", "deeptutor")),
)
def test_ci_accepts_contributor_branches_and_public_package_changes(prefix, name, event, area):
    """P1-22. Ask the actual workflow filters whether a changed branch and path receive tests."""
    flow = yaml.load((ROOT / ".github/workflows/tests.yml").read_text(), Loader=yaml.BaseLoader)
    assert flow["permissions"] == {"contents": "read"}
    trigger = flow["on"][event] or {}
    branch, path = f"{prefix}/{name}", f"{area}/{name}.md"
    for key, value in (("branches", branch), ("paths", path)):
        assert any(fnmatchcase(value, pattern) for pattern in trigger.get(key, ["**"]))
        assert not any(fnmatchcase(value, pattern) for pattern in trigger.get(key + "-ignore", []))
    assert all(0 < int(job["timeout-minutes"]) <= 90 for job in flow["jobs"].values())


@settings(max_examples=24, deadline=None)
@given(
    host=st.sampled_from(("127.0.0.1", "localhost", "::1")),
    port=st.integers(1024, 65535),
    folder=folders,
    detached=st.booleans(),
    browser=st.booleans(),
)
def test_real_cli_forwards_documented_start_options_without_losing_the_version(
    host, port, folder, detached, browser
):
    """P1-24. Parse documented invocations using Typer, including spaces and IPv6."""
    runner = CliRunner()
    with TemporaryDirectory() as tmp, patch.object(launcher, "start") as start:
        home = Path(tmp) / folder
        args = [
            "start",
            "--port",
            str(port),
            "--host",
            host,
            "--home",
            str(home),
            "--open-browser" if browser else "--no-browser",
        ]
        if detached:
            args.append("--detach")
        result = runner.invoke(app, args)
        assert result.exit_code == 0, result.output
        parsed = start.call_args.kwargs
        assert (
            parsed["host"],
            parsed["port"],
            parsed["home"],
            parsed["detach"],
            parsed["open_browser"],
        ) == (host, port, home, detached, browser)
    assert runner.invoke(app, ["--version"]).stdout.strip() == f"learner-studio {__version__}"


@settings(max_examples=24, deadline=None)
@given(
    base=st.one_of(st.integers(24000, 55000), st.just(65534)),
    occupied=st.sets(st.sampled_from(("backend", "frontend")), min_size=1),
    pin_backend=st.booleans(),
    pin_frontend=st.booleans(),
)
@example(base=65534, occupied={"backend", "frontend"}, pin_backend=False, pin_frontend=False)
def test_noninteractive_port_conflicts_preserve_owned_listeners_and_pins(
    base, occupied, pin_backend, pin_frontend
):
    """P2-08. The conflict must occur on real loopback sockets owned by this example."""
    frontend = base + 1
    ports = {"backend": base, "frontend": frontend}
    with ExitStack() as stack, TemporaryDirectory() as tmp:
        listeners = {}
        for role in occupied:
            listener = stack.enter_context(socket.socket())
            try:
                listener.bind(("127.0.0.1", ports[role]))
            except OSError:
                assume(False)
            listener.listen(16)
            listeners[role] = listener
        stack.enter_context(patch.object(launcher.sys, "stdin", io.StringIO()))
        stack.enter_context(patch.object(launcher, "_port_listeners", return_value=[]))
        options = dict(
            backend_port=base,
            frontend_port=frontend,
            check_frontend=True,
            settings_dir=Path(tmp),
            pin_backend=pin_backend,
            pin_frontend=pin_frontend,
        )
        if (pin_backend and "backend" in occupied) or (pin_frontend and "frontend" in occupied):
            with pytest.raises(SystemExit):
                launcher._resolve_port_conflicts(**options)
        else:
            backend_new, frontend_new = launcher._resolve_port_conflicts(**options)
            assert backend_new != frontend_new
            assert all(
                1 <= port <= 65535 and not launcher._port_accepts_connection(port)
                for port in (backend_new, frontend_new)
            )
            if pin_backend:
                assert backend_new == base
            if pin_frontend:
                assert frontend_new == frontend
        assert all(listener.fileno() >= 0 for listener in listeners.values())


@settings(max_examples=15, deadline=None)
@given(
    release=st.integers(1, 50),
    channel=st.sampled_from(("", "b3", "rc1")),
    stale=st.sampled_from(("web", "lock", "npm_root", "citation")),
)
def test_ci_rejects_a_single_stale_frontend_lock_or_citation_version(release, channel, stale):
    """P0-12/P2-06. Change one input in an otherwise coherent candidate and run the actual CI guard."""
    version = f"1.4.{release}{channel}"
    fields = dict.fromkeys(("web", "lock", "npm_root", "citation"), version)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "deeptutor").mkdir()
        (root / "web").mkdir()
        (root / "deeptutor/__version__.py").write_text(f'__version__ = "{version}"\n')
        (root / "pyproject.toml").write_text('[project]\nname = "learner-studio"\n')
        for expected in (0, 1):
            (root / "web/package.json").write_text(json.dumps({"version": fields["web"]}))
            (root / "web/package-lock.json").write_text(
                json.dumps(
                    {"version": fields["lock"], "packages": {"": {"version": fields["npm_root"]}}}
                )
            )
            (root / "CITATION.cff").write_text(f'version: "{fields["citation"]}"\n')
            result = _validator(f"learner-studio-v{version}", root)
            assert result.returncode == expected, result.stderr
            if expected:
                assert "web package, npm lock or citation" in result.stderr
            fields[stale] = f"1.4.{release + 1}{channel}"
