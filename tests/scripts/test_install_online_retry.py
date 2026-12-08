"""Exercise the offline retry commands through a shell in a different directory."""

from hashlib import sha256
import io
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import sys
import tarfile

import pytest

INSTALLER = Path(__file__).parents[2] / "packaging/macos-fast-install/install-online.sh"
WHEEL = "learner_studio-0.9.0b1-py3-none-any.whl"
LOCK = "macos-arm64-py312-core.lock.txt"
PYPI = "https://pypi.org/simple"
TUNA = "https://pypi.tuna.tsinghua.edu.cn/simple"


def executable(path, body):
    path.write_text("#!/bin/bash\n" + body)
    path.chmod(0o755)


def runtime_archive(path, member_name, script):
    body = ("#!/bin/bash\n" + script).encode()
    with tarfile.open(path, "w:gz") as archive:
        member = tarfile.TarInfo(member_name)
        member.mode = 0o755
        member.size = len(body)
        archive.addfile(member, io.BytesIO(body))
    return sha256(path.read_bytes()).hexdigest()


class FailedInstall:
    def __init__(self, root, fault, *, uv_script=None):
        self.root = root
        self.downloads = root / "Student's Downloads"
        self.original_cwd = root / "launch"
        self.assets = self.original_cwd / "verified assets"
        self.other_cwd = root / "other"
        self.program = root / "program"
        self.previous = self.program / "versions/previous"
        self.current = self.program / "current"
        self.data = root / "student-data"
        self.scratch = root / "tmp"
        shims = root / "bin"
        for directory in (
            self.downloads,
            self.assets,
            self.other_cwd,
            self.previous,
            self.data,
            self.scratch,
            shims,
        ):
            directory.mkdir(parents=True)
        self.current.symlink_to(self.previous)
        self.note = self.data / "note.txt"
        self.note.write_text("Saved study note")
        self.previous_exe = self.previous / "learner-studio"
        self.previous_exe.write_text("Previously verified app")
        for name, value in ((WHEEL, b"local test wheel"), (LOCK, b"aiohttp==3.14.5\n")):
            (self.assets / name).write_bytes(value)
            (self.assets / f"{name}.sha256").write_text(f"{sha256(value).hexdigest()}  {name}\n")

        self.script = self.downloads / INSTALLER.name
        source = INSTALLER.read_text()
        if fault == "index" or uv_script is not None:
            # Substitute only the two binary pins in the isolated test copy so
            # real hash, extraction, and command execution paths still run.
            node_version = re.search(r"^node_version=(.+)$", source, re.M)[1]
            node_member = f"node-v{node_version}-darwin-arm64/bin/node"
            pins = {
                "node": runtime_archive(root / "node.tar.gz", node_member, "exit 0\n"),
                "uv": runtime_archive(
                    root / "uv.tar.gz",
                    "uv-aarch64-apple-darwin/uv",
                    uv_script
                    or """\
case "$2" in
  venv) exit 0 ;;
  pip)
    printf '%s\\n' "$@" >> "${UV_CACHE_DIR%/*}/index-args"
    printf '%s\\n' 'internal index diagnostic canary' >&2
    exit 7
    ;;
esac
exit 90
""",
                ),
            }
            for name, digest in pins.items():
                source, replaced = re.subn(
                    rf"^{name}_sha=[0-9a-f]{{64}}$", f"{name}_sha={digest}", source, flags=re.M
                )
                assert replaced == 1
        self.script.write_text(source)

        executable(shims / "uname", 'case "$1" in -s) echo Darwin;; -m) echo arm64;; esac\n')
        executable(
            shims / "curl",
            """\
while [[ "$1" != --output ]]; do shift; done
printf '%s\\n' "$3" >> "$RETRY_FIXTURE/curl-urls"
if [[ "$RETRY_FAULT" == node ]]; then
    printf '%s\\n' 'internal transport diagnostic canary' >&2
    exit 7
fi
case "$3" in
    https://nodejs.org/*) cp "$RETRY_FIXTURE/node.tar.gz" "$2" ;;
    https://releases.astral.sh/*) cp "$RETRY_FIXTURE/uv.tar.gz" "$2" ;;
    *) exit 90 ;;
esac
""",
        )
        self.env = {
            "PATH": f"{shims}:/usr/bin:/bin:/usr/sbin:/sbin",
            "TMPDIR": str(self.scratch),
            "LEARNER_STUDIO_INSTALL_DIR": str(self.program),
            "RETRY_FIXTURE": str(root),
            "RETRY_FAULT": fault,
        }

    def run(self, command, cwd):
        return subprocess.run(
            command, cwd=cwd, env=self.env, capture_output=True, text=True, timeout=15
        )

    def start(self, *mirror_args):
        return self.run(
            [
                "/bin/bash",
                self.script,
                "--assets",
                "unused earlier directory",
                *mirror_args,
                "--assets",
                "verified assets",
            ],
            self.original_cwd,
        )

    def commands(self, result, count, message):
        assert result.returncode == 2, result.stderr
        assert message in result.stderr
        lines = result.stderr.splitlines()
        cmds = [line for line in lines if line.startswith("/bin/bash ")]
        assert len(cmds) == count, result.stderr
        assert all(cmd.count("--assets") == 1 and cmd.count("--mirror tuna") <= 1 for cmd in cmds)
        assert "diagnostic canary" not in result.stdout + result.stderr
        assert "Traceback" not in result.stderr
        return cmds

    def copy_command(self, line):
        return self.run(["/bin/bash", "-c", line], self.other_cwd)

    def verify_existing_install(self):
        assert self.current.resolve() == self.previous.resolve()
        assert self.previous_exe.read_text() == "Previously verified app"
        assert self.note.read_text() == "Saved study note"
        assert list(self.previous.parent.iterdir()) == [self.previous]
        assert list(self.scratch.iterdir()) == []


@pytest.fixture(autouse=True)
def mac_installer_shell():
    if not all(shutil.which(cmd, path="/usr/bin:/bin") for cmd in ("bash", "shasum", "tar")):
        pytest.skip("requires Bash, shasum, and tar")


@pytest.mark.parametrize("mirror_args", [(), ("--mirror", "tuna", "--mirror", "tuna")])
def test_node_failure_emits_one_copyable_command(tmp_path, mirror_args):
    install = FailedInstall(tmp_path, "node")
    result = install.start(*mirror_args)
    [command] = install.commands(result, 1, "Download of node-")
    assert command.endswith("--mirror tuna") == bool(mirror_args)
    retry = install.copy_command(command)
    assert install.commands(retry, 1, "Download of node-") == [command]
    assert len((tmp_path / "curl-urls").read_text().splitlines()) == 2
    assert not (install.program / "index-args").exists()
    install.verify_existing_install()


def test_index_failure_emits_distinct_pypi_and_tsinghua_commands(tmp_path):
    install = FailedInstall(tmp_path, "index")
    initial = install.start()
    pypi, tuna = install.commands(initial, 2, "Dependency installation did not finish.")
    assert "--mirror" not in pypi
    assert tuna == f"{pypi} --mirror tuna"
    assert install.commands(
        install.copy_command(pypi), 2, "Dependency installation did not finish."
    ) == [pypi, tuna]
    assert install.commands(
        install.copy_command(tuna), 1, "Dependency installation did not finish."
    ) == [tuna]
    args = (install.program / "index-args").read_text().splitlines()
    actual_indexes = [args[index + 1] for index, arg in enumerate(args) if arg == "--default-index"]
    assert actual_indexes == [PYPI, PYPI, TUNA]
    assert args.count("--require-hashes") == 3
    assert args.count("--only-binary") == 3
    install.verify_existing_install()


@pytest.mark.parametrize("step", ["venv", "pip"])
def test_uv_failure_reports_the_cause_without_echoing_private_input(tmp_path, step):
    sample_url = (
        "https://" + "sample:fixture-only@" + "mirror.example.invalid/private?key=tail-private"
    )
    context = (
        "Failed to download `aiohttp==3.14.5`" if step == "pip" else "Failed to download Python"
    )
    uv_script = f"""\
[[ "$2" == {step} ]] || exit 0
printf '%s\\n' 'Permission denied'
for ((i=0; i<72; i++)); do echo 'progress'; done
cat >&2 <<'END_DIAGNOSTIC'
error: {context}
Caused by: failed to download `private-package==9.9`
Caused by: HTTP status server error (503 Service Unavailable) for url ({sample_url})
Caused by: operation timed out (os error 60) while reading {tmp_path}/private-wrapper
Authorization: Bearer example-header
uv --password private-argument --index-url {sample_url}
error: arbitrary diagnostic canary
END_DIAGNOSTIC
exit 7
"""
    install = FailedInstall(tmp_path, step, uv_script=uv_script)
    result = install.start()
    message = "Dependency installation" if step == "pip" else "Python runtime download"
    install.commands(result, 2 if step == "pip" else 1, f"{message} did not finish.")
    assert "uv exited with status 7" in result.stderr
    assert "HTTP 503" in result.stderr
    assert "operation timed out" in result.stderr.lower()
    assert "os error 60" in result.stderr.lower()
    assert ("aiohttp==3.14.5" in result.stderr) == (step == "pip")
    for private in (
        "fixture-only",
        "tail-private",
        "private-wrapper",
        "private-argument",
        "example-header",
        "mirror.example.invalid",
        "permission denied",
        "private-package",
    ):
        assert private not in (result.stdout + result.stderr).lower()
    install.verify_existing_install()


def test_successful_uv_diagnostics_do_not_interrupt_atomic_activation(tmp_path):
    uv_script = f"""\
case "$2" in
  venv)
    target="${{!#}}"
    mkdir -p "$target/bin"
    ln -s {shlex.quote(sys.executable)} "$target/bin/python"
    cp /usr/bin/true "$target/bin/learner-studio"
    echo 'Local environment created.'
    ;;
  pip) echo 'Package operation complete.' ;;
  *) exit 90 ;;
esac
"""
    install = FailedInstall(tmp_path, "success", uv_script=uv_script)
    result = install.start()
    assert result.returncode == 0, result.stderr
    assert "Local environment created." in result.stdout
    assert "Package operation complete." in result.stdout
    assert "uv exited with status" not in result.stdout + result.stderr
    assert install.current.resolve().parent == install.previous.parent
    assert install.current.resolve() != install.previous
    assert (install.current / "bin/learner-studio").exists()
    assert install.previous_exe.read_text() == "Previously verified app"
    assert install.note.read_text() == "Saved study note"
    assert list(install.scratch.iterdir()) == []
