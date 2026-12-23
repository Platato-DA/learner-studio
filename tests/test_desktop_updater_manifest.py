# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Exercise the updater manifest CLI with local Tauri signatures."""

from __future__ import annotations

import base64
from datetime import UTC, datetime
from functools import lru_cache
import hashlib
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tarfile

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "generate_updater_manifest.py"
MERGE_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "merge_updater_manifests.py"
VERSION = "0.9.0-beta.2"
PUB_DATE = "2026-12-07T12:34:56.123+01:30"
HTTPS_URL = "https://downloads.example.invalid/learner-studio"
PRIVATE_KEY_ENV = "TAURI_SIGNING_PRIVATE_KEY"  # pragma: allowlist secret
PASSWORD_ENV = "TAURI_SIGNING_PRIVATE_KEY_PASSWORD"  # pragma: allowlist secret


def offline_env(tmp_path: Path) -> dict[str, str]:
    env = os.environ.copy()
    for name in (PRIVATE_KEY_ENV, PASSWORD_ENV, "TAURI_SIGNING_PRIVATE_KEY_PATH"):
        env.pop(name, None)
    env["CARGO_NET_OFFLINE"] = "true"
    for name in ("TMPDIR", "TEMP", "TMP"):
        env[name] = str(tmp_path)
    return env


@lru_cache(maxsize=1)
def cargo_tauri_signer_status() -> str:
    cargo = shutil.which("cargo")
    if cargo is None:
        return "missing"
    try:
        result = subprocess.run(
            [cargo, "tauri", "signer", "--help"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "error"
    if result.returncode == 0:
        return "available"
    output = (result.stdout + result.stderr).decode("utf-8", errors="replace").lower()
    if "no such command" in output or "no such subcommand" in output:
        return "missing"
    return "error"


@pytest.fixture
def signing_key(tmp_path: Path, request: pytest.FixtureRequest):
    status = cargo_tauri_signer_status()
    if status == "missing":
        pytest.skip("cargo tauri CLI is not installed in this environment")
    if status != "available":
        pytest.fail("cargo tauri signer --help failed in this environment", pytrace=False)
    private_key = tmp_path / "updater-test.key"
    param = getattr(request, "param", False)
    if param == "leading-hyphen":
        password = f"-{secrets.token_urlsafe(24)}"
    else:
        password = secrets.token_urlsafe(24) if param else None
    command = ["cargo", "tauri", "signer", "generate", "--ci", "--write-keys", str(private_key)]
    if password is not None:
        command.append(f"--password={password}")
    try:
        result = subprocess.run(
            command,
            cwd=tmp_path,
            env=offline_env(tmp_path),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=30,
            check=False,
        )
        if result.returncode or not private_key.is_file():
            pytest.fail("Tauri could not generate a temporary signing key", pytrace=False)
        yield private_key, password
    except subprocess.TimeoutExpired:
        pytest.fail("Tauri test key generation timed out", pytrace=False)
    finally:
        private_key.unlink(missing_ok=True)


def run_manifest(
    tmp_path: Path, *arguments: str, env_overrides: dict[str, str] | None = None
) -> subprocess.CompletedProcess[bytes]:
    env = offline_env(tmp_path)
    if env_overrides:
        env.update(env_overrides)
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--version", VERSION, *arguments],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=30,
        check=False,
    )


DEFAULT_MACOS_MEMBERS = (
    "Learner Studio.app/",
    "Learner Studio.app/Contents/",
    "Learner Studio.app/Contents/MacOS/",
    "Learner Studio.app/Contents/MacOS/learner-studio",
)


def write_macos_app_archive(
    path: Path,
    members: tuple[str, ...] = DEFAULT_MACOS_MEMBERS,
) -> None:
    with tarfile.open(path, "w:gz") as archive:
        for name in members:
            info = tarfile.TarInfo(name)
            if name.endswith("/"):
                info.type = tarfile.DIRTYPE
                info.mode = 0o755
                archive.addfile(info)
            else:
                payload = name.encode("utf-8")
                info.size = len(payload)
                info.mode = 0o755 if name.endswith("learner-studio") else 0o644
                archive.addfile(info, io.BytesIO(payload))


def assert_no_secret(secret: bytes, *outputs: bytes) -> None:
    if any(secret in output for output in outputs):
        pytest.fail("Updater output exposed signing key material", pytrace=False)


def test_signs_both_platforms_and_writes_sidecars(tmp_path: Path, signing_key):
    private_key, _ = signing_key
    mac_name = "Learner: Studio.app.tar.gz" if os.name != "nt" else "Learner Studio.app.tar.gz"
    mac_artifact = tmp_path / mac_name
    windows_artifact = tmp_path / "Learner Studio-setup.exe"
    write_macos_app_archive(mac_artifact)
    windows_artifact.write_bytes(b"dummy Windows installer")
    mac_url = "https://downloads.example.invalid:8443/mac?source=:https://example.invalid/a"
    windows_url = f"{HTTPS_URL}/windows-setup.exe"
    notes = "Updater release notes\n桌面更新\n"
    notes_file = tmp_path / "release-notes.txt"
    notes_file.write_text(notes, encoding="utf-8", newline="\n")
    output = tmp_path / "dist" / "latest.json"

    result = run_manifest(
        tmp_path,
        "--notes-file",
        str(notes_file),
        "--pub-date",
        PUB_DATE,
        "--platform",
        f"darwin-aarch64={mac_artifact}:{mac_url}",
        "--platform",
        f"windows-x86_64={windows_artifact}:{windows_url}",
        "--output",
        str(output),
        "--write-sig-sidecars",
        "--private-key-path",
        str(private_key),
    )

    encoded_key = private_key.read_bytes().strip()
    assert_no_secret(encoded_key, result.stdout, result.stderr)
    assert result.returncode == 0
    manifest_data = output.read_bytes()
    mac_signature = mac_artifact.with_name(f"{mac_artifact.name}.sig").read_bytes()
    windows_signature = windows_artifact.with_name(f"{windows_artifact.name}.sig").read_bytes()
    assert_no_secret(encoded_key, manifest_data, mac_signature, windows_signature)
    assert_no_secret(
        base64.b64decode(encoded_key).splitlines()[-1], manifest_data, result.stdout, result.stderr
    )
    for signature in (mac_signature, windows_signature):
        trusted_comment = base64.b64decode(signature, validate=True).splitlines()[2]
        assert trusted_comment.startswith(b"trusted comment: ")
        assert VERSION.encode("ascii") in trusted_comment
    assert json.loads(manifest_data) == {
        "version": VERSION,
        "notes": notes,
        "pub_date": PUB_DATE,
        "platforms": {
            "darwin-aarch64": {"signature": mac_signature.decode("ascii"), "url": mac_url},
            "windows-x86_64": {"signature": windows_signature.decode("ascii"), "url": windows_url},
        },
    }


@pytest.mark.parametrize("signing_key", [True, "leading-hyphen"], indirect=True)
def test_signs_with_environment_key_and_password_without_sidecars(tmp_path: Path, signing_key):
    private_key, password = signing_key
    artifact = tmp_path / "Learner Studio-setup.exe"
    artifact.write_bytes(b"dummy Windows installer")
    output = tmp_path / "latest.json"
    url = "http://[::1]:8123/Learner-Studio-setup.exe"
    started = datetime.now(UTC).replace(microsecond=0)

    result = run_manifest(
        tmp_path,
        "--notes",
        "Local release",
        "--platform",
        f"windows-x86_64={artifact}:{url}",
        "--allow-loopback-http",
        "--output",
        str(output),
        env_overrides={
            PRIVATE_KEY_ENV: private_key.read_text(encoding="utf-8"),
            PASSWORD_ENV: password,
        },
    )

    encoded_key = private_key.read_bytes().strip()
    assert_no_secret(encoded_key, result.stdout, result.stderr)
    assert result.returncode == 0
    manifest_data = output.read_bytes()
    assert_no_secret(encoded_key, manifest_data)
    assert_no_secret(password.encode("ascii"), manifest_data, result.stdout, result.stderr)
    manifest = json.loads(manifest_data)
    assert manifest["notes"] == "Local release"
    assert manifest["platforms"]["windows-x86_64"]["url"] == url
    assert manifest["pub_date"].endswith("Z")
    assert started <= datetime.fromisoformat(manifest["pub_date"]) <= datetime.now(UTC)
    assert not list(tmp_path.glob("*.sig"))


def test_missing_key_fails_without_publishing(tmp_path: Path, signing_key):
    private_key, _ = signing_key
    artifact = tmp_path / "Learner Studio.app.tar.gz"
    write_macos_app_archive(artifact)
    result = run_manifest(
        tmp_path,
        "--notes",
        "",
        "--platform",
        f"darwin-aarch64={artifact}:{HTTPS_URL}",
        "--output",
        "latest.json",
        "--write-sig-sidecars",
        env_overrides={"TAURI_SIGNING_PRIVATE_KEY_PATH": str(private_key)},
    )
    assert result.returncode != 0
    assert b"TAURI_SIGNING_PRIVATE_KEY is required" in result.stderr
    assert not (tmp_path / "latest.json").exists()
    assert not list(tmp_path.glob("*.sig"))


def test_missing_artifact_fails_without_publishing(tmp_path: Path, signing_key):
    private_key, _ = signing_key
    artifact = tmp_path / "Learner Studio.app.tar.gz"
    write_macos_app_archive(artifact)
    result = run_manifest(
        tmp_path,
        "--notes",
        "",
        "--platform",
        f"darwin-aarch64={artifact}:{HTTPS_URL}",
        "--platform",
        f"windows-x86_64=missing-setup.exe:{HTTPS_URL}",
        "--output",
        "latest.json",
        "--write-sig-sidecars",
        "--private-key-path",
        str(private_key),
    )
    assert result.returncode != 0
    assert b"artifact is missing" in result.stderr
    assert not (tmp_path / "latest.json").exists()
    assert not list(tmp_path.glob("*.sig"))


@pytest.mark.parametrize(
    ("members", "message"),
    [
        (DEFAULT_MACOS_MEMBERS + ("._Learner Studio.app",), b"AppleDouble"),
        (
            DEFAULT_MACOS_MEMBERS + ("Learner Studio.app/Contents/._Info.plist",),
            b"AppleDouble",
        ),
        (
            DEFAULT_MACOS_MEMBERS + ("second-root/Content",),
            b"exactly one top-level .app bundle",
        ),
        (("Learner Studio/Contents/MacOS/learner-studio",), b"exactly one top-level .app bundle"),
        (
            ("./Learner Studio.app/Contents/MacOS/learner-studio",),
            b"exactly one top-level .app bundle",
        ),
        (
            ("/Learner Studio.app/Contents/MacOS/learner-studio",),
            b"exactly one top-level .app bundle",
        ),
    ],
)
def test_rejects_damaged_macos_archive_members(
    tmp_path: Path, signing_key, members: tuple[str, ...], message: bytes
):
    private_key, _ = signing_key
    artifact = tmp_path / "Learner Studio.app.tar.gz"
    write_macos_app_archive(artifact, members)

    result = run_manifest(
        tmp_path,
        "--notes",
        "",
        "--platform",
        f"darwin-aarch64={artifact}:{HTTPS_URL}",
        "--output",
        "latest.json",
        "--write-sig-sidecars",
        "--private-key-path",
        str(private_key),
    )

    assert result.returncode != 0
    assert message in result.stderr
    assert not (tmp_path / "latest.json").exists()
    assert not list(tmp_path.glob("*.sig"))


def test_rejects_macos_artifact_that_is_not_a_tar_gz(tmp_path: Path, signing_key):
    private_key, _ = signing_key
    artifact = tmp_path / "Learner Studio.app.tar.gz"
    artifact.write_bytes(b"not a gzip-compressed tar archive")

    result = run_manifest(
        tmp_path,
        "--notes",
        "",
        "--platform",
        f"darwin-aarch64={artifact}:{HTTPS_URL}",
        "--output",
        "latest.json",
        "--write-sig-sidecars",
        "--private-key-path",
        str(private_key),
    )

    assert result.returncode != 0
    assert b"gzip-compressed tar archive" in result.stderr
    assert not (tmp_path / "latest.json").exists()
    assert not list(tmp_path.glob("*.sig"))


def test_rejects_truncated_macos_archive_without_traceback(tmp_path: Path, signing_key):
    private_key, _ = signing_key
    artifact = tmp_path / "Learner Studio.app.tar.gz"
    write_macos_app_archive(artifact)
    artifact.write_bytes(artifact.read_bytes()[:16])

    result = run_manifest(
        tmp_path,
        "--notes",
        "",
        "--platform",
        f"darwin-aarch64={artifact}:{HTTPS_URL}",
        "--output",
        "latest.json",
        "--write-sig-sidecars",
        "--private-key-path",
        str(private_key),
    )

    assert result.returncode != 0
    assert b"gzip-compressed tar archive" in result.stderr
    assert b"Traceback" not in result.stderr
    assert not (tmp_path / "latest.json").exists()
    assert not list(tmp_path.glob("*.sig"))


@pytest.mark.parametrize(
    ("url", "allow_loopback", "message"),
    [
        ("ftp://downloads.example.invalid/file", False, b"--platform must have the form"),
        ("https:///missing-host", False, b"invalid download URL"),
        ("https://downloads.example.invalid:bogus/file", False, b"invalid download URL"),
        ("http://downloads.example.invalid/file", False, b"download URLs must use HTTPS"),
        ("http://downloads.example.invalid/file", True, b"download URLs must use HTTPS"),
        ("http://127.0.0.1:8123/file", False, b"download URLs must use HTTPS"),
        (r"http://downloads.example.invalid\@localhost/file", True, b"invalid download URL"),
    ],
)
def test_rejects_invalid_download_urls(tmp_path: Path, signing_key, url, allow_loopback, message):
    private_key, _ = signing_key
    artifact = tmp_path / "Learner Studio.app.tar.gz"
    write_macos_app_archive(artifact)
    result = run_manifest(
        tmp_path,
        "--notes",
        "",
        "--platform",
        f"darwin-aarch64={artifact}:{url}",
        "--output",
        "latest.json",
        "--write-sig-sidecars",
        "--private-key-path",
        str(private_key),
        *(["--allow-loopback-http"] if allow_loopback else []),
    )
    assert result.returncode != 0
    assert message in result.stderr
    assert not (tmp_path / "latest.json").exists()
    assert not list(tmp_path.glob("*.sig"))


@pytest.mark.parametrize(
    ("option", "value"),
    [("--version", "0.9.0-beta.02"), ("--pub-date", "2026-02-30T12:34:56Z")],
)
def test_rejects_invalid_release_metadata(tmp_path: Path, option, value):
    result = run_manifest(
        tmp_path,
        "--notes",
        "",
        option,
        value,
        "--platform",
        f"darwin-aarch64=unused.app.tar.gz:{HTTPS_URL}",
        "--output",
        "latest.json",
    )
    assert result.returncode != 0
    assert option.encode("ascii") in result.stderr
    assert not (tmp_path / "latest.json").exists()


def test_signing_failure_preserves_existing_manifest_and_sidecar(tmp_path: Path, signing_key):
    private_key, _ = signing_key
    artifact = tmp_path / "Learner Studio-setup.exe"
    artifact.write_bytes(b"dummy Windows installer")
    sidecar = artifact.with_name(f"{artifact.name}.sig")
    sidecar.write_bytes(b"previous sidecar")
    output = tmp_path / "latest.json"
    output.write_bytes(b"previous manifest")
    key_material = private_key.read_text(encoding="utf-8").strip()
    invalid_key = f"!{key_material}"

    result = run_manifest(
        tmp_path,
        "--notes",
        "",
        "--platform",
        f"windows-x86_64={artifact}:{HTTPS_URL}",
        "--output",
        str(output),
        "--write-sig-sidecars",
        env_overrides={PRIVATE_KEY_ENV: invalid_key},
    )

    assert_no_secret(
        key_material.encode("ascii"),
        result.stdout,
        result.stderr,
        output.read_bytes(),
        sidecar.read_bytes(),
    )
    assert result.returncode != 0
    assert b"Tauri signing failed" in result.stderr
    assert output.read_bytes() == b"previous manifest"
    assert sidecar.read_bytes() == b"previous sidecar"


def test_rejects_signing_key_as_release_notes(tmp_path: Path, signing_key):
    private_key, _ = signing_key
    artifact = tmp_path / "Learner Studio-setup.exe"
    artifact.write_bytes(b"dummy Windows installer")
    result = run_manifest(
        tmp_path,
        f"--notes-file={private_key}",
        f"--platform=windows-x86_64={artifact}:{HTTPS_URL}",
        "--output=latest.json",
        f"--private-key-path={private_key}",
    )
    assert_no_secret(private_key.read_bytes().strip(), result.stdout, result.stderr)
    assert result.returncode != 0
    assert b"release notes and download URLs cannot contain the signing key" in result.stderr
    assert not (tmp_path / "latest.json").exists()


def test_rejects_manifest_path_overwriting_artifact(tmp_path: Path, signing_key):
    private_key, _ = signing_key
    artifact = tmp_path / "Learner Studio-setup.exe"
    artifact.write_bytes(b"dummy Windows installer")
    result = run_manifest(
        tmp_path,
        "--notes=",
        f"--platform=windows-x86_64={artifact}:{HTTPS_URL}",
        f"--output={artifact}",
        f"--private-key-path={private_key}",
    )
    assert result.returncode != 0
    assert b"distinct from each other and from input files" in result.stderr
    assert artifact.read_bytes() == b"dummy Windows installer"


def test_manifest_signature_rejects_tampered_artifact(tmp_path: Path, signing_key):
    openssl = shutil.which("openssl")
    if openssl is None:
        pytest.skip("OpenSSL 3 or later is required for standalone Ed25519 verification")
    version = subprocess.check_output([openssl, "version"], cwd=tmp_path, env=offline_env(tmp_path))
    major = re.match(rb"OpenSSL ([0-9]+)\.", version)
    if major is None or int(major[1]) < 3:
        pytest.skip("OpenSSL 3 or later is required for standalone Ed25519 verification")
    private_key, _ = signing_key
    artifact = tmp_path / "Learner Studio.app.tar.gz"
    write_macos_app_archive(artifact)
    output = tmp_path / "latest.json"
    result = run_manifest(
        tmp_path,
        "--notes",
        "",
        "--platform",
        f"darwin-aarch64={artifact}:{HTTPS_URL}",
        "--output",
        str(output),
        "--private-key-path",
        str(private_key),
    )
    assert_no_secret(private_key.read_bytes().strip(), result.stdout, result.stderr)
    assert result.returncode == 0
    manifest = json.loads(output.read_bytes())

    # Minisign's ED variant signs the BLAKE2b digest with Ed25519. Strip the
    # two-byte algorithm and eight-byte key ID to get the OpenSSL inputs.
    signature_box = base64.b64decode(
        manifest["platforms"]["darwin-aarch64"]["signature"], validate=True
    )
    signature = base64.b64decode(signature_box.splitlines()[1], validate=True)
    public_key_file = private_key.with_name(f"{private_key.name}.pub")
    public_key_box = base64.b64decode(public_key_file.read_bytes(), validate=True)
    public_key = base64.b64decode(public_key_box.splitlines()[1], validate=True)
    assert signature[:10] == b"ED" + public_key[2:10]
    der_key = tmp_path / "test-public-key.der"
    der_key.write_bytes(bytes.fromhex("302a300506032b6570032100") + public_key[10:])
    raw_signature = tmp_path / "test-signature.raw"
    raw_signature.write_bytes(signature[10:])
    digest = tmp_path / "artifact.blake2b"
    verify = [
        openssl,
        "pkeyutl",
        "-verify",
        "-pubin",
        "-rawin",
        "-keyform",
        "DER",
        "-inkey",
        str(der_key),
        "-sigfile",
        str(raw_signature),
        "-in",
        str(digest),
    ]
    digest.write_bytes(hashlib.blake2b(artifact.read_bytes()).digest())
    assert subprocess.run(verify, cwd=tmp_path, capture_output=True, check=False).returncode == 0
    artifact.write_bytes(artifact.read_bytes() + b"tampered")
    digest.write_bytes(hashlib.blake2b(artifact.read_bytes()).digest())
    assert subprocess.run(verify, cwd=tmp_path, capture_output=True, check=False).returncode == 1


def synthetic_minisign_signature(seed: int = 0) -> str:
    """Build a structurally valid minisign text box without any real key material."""
    lines = [
        "untrusted comment: signature from learner studio merge tests",
        base64.b64encode(b"ED" + bytes([seed]) * 8 + b"synthetic-signature-padding" * 3).decode(
            "ascii"
        ),
        "trusted comment: timestamp:1765000000 file:test hashed",
        base64.b64encode(b"global-signature-test-padding" * 3).decode("ascii"),
    ]
    return base64.b64encode(("\n".join(lines) + "\n").encode("ascii")).decode("ascii")


MAC_PLATFORM = "darwin-aarch64"
WINDOWS_PLATFORM = "windows-x86_64"
MAC_URL = "https://downloads.example.invalid/learner-studio/macos.app.tar.gz"
WINDOWS_URL = "https://downloads.example.invalid/learner-studio/windows-setup.exe"
MAC_PUB_DATE = "2026-12-07T10:00:00Z"
WINDOWS_PUB_DATE = "2026-12-07T10:05:00+00:00"


def fragment_document(
    platforms: dict[str, dict[str, str]],
    version: str = VERSION,
    notes: str = "Merge test notes",
    pub_date: str | None = MAC_PUB_DATE,
) -> dict:
    document = {"version": version, "notes": notes}
    if pub_date is not None:
        document["pub_date"] = pub_date
    document["platforms"] = platforms
    return document


def write_fragment(tmp_path: Path, name: str, document: dict | str) -> Path:
    path = tmp_path / name
    if isinstance(document, str):
        path.write_text(document, encoding="utf-8")
    else:
        path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def mac_fragment(tmp_path: Path, name: str = "macos-latest.json", **overrides) -> Path:
    document = fragment_document(
        {MAC_PLATFORM: {"signature": synthetic_minisign_signature(1), "url": MAC_URL}}
    )
    document.update(overrides)
    return write_fragment(tmp_path, name, document)


def windows_fragment(tmp_path: Path, name: str = "windows-latest.json", **overrides) -> Path:
    document = fragment_document(
        {WINDOWS_PLATFORM: {"signature": synthetic_minisign_signature(2), "url": WINDOWS_URL}},
        pub_date=WINDOWS_PUB_DATE,
    )
    document.update(overrides)
    return write_fragment(tmp_path, name, document)


def run_merge(
    tmp_path: Path, *arguments: str, env_overrides: dict[str, str] | None = None
) -> subprocess.CompletedProcess[bytes]:
    env = offline_env(tmp_path)
    if env_overrides:
        env.update(env_overrides)
    return subprocess.run(
        [sys.executable, str(MERGE_SCRIPT), *arguments],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=30,
        check=False,
    )


def merge_inputs(*paths: Path) -> list[str]:
    return [argument for path in paths for argument in ("--input", str(path))]


def test_merge_combines_macos_and_windows_fragments(tmp_path: Path):
    mac = mac_fragment(tmp_path, notes="shared notes")
    windows = windows_fragment(tmp_path, notes="shared notes")
    output = tmp_path / "dist" / "updater" / "latest.json"

    result = run_merge(
        tmp_path,
        *merge_inputs(mac, windows),
        "--require-platform",
        MAC_PLATFORM,
        "--require-platform",
        WINDOWS_PLATFORM,
        "--output",
        str(output),
    )

    assert result.returncode == 0
    assert b"Traceback" not in result.stderr
    mac_document = json.loads(mac.read_bytes())
    windows_document = json.loads(windows.read_bytes())
    assert json.loads(output.read_bytes()) == {
        "version": VERSION,
        "notes": "shared notes",
        "pub_date": WINDOWS_PUB_DATE,
        "platforms": {
            MAC_PLATFORM: mac_document["platforms"][MAC_PLATFORM],
            WINDOWS_PLATFORM: windows_document["platforms"][WINDOWS_PLATFORM],
        },
    }


def test_merge_selects_latest_pub_date_and_matching_notes(tmp_path: Path):
    mac = mac_fragment(tmp_path, notes="older notes")
    windows = windows_fragment(tmp_path, notes="newer notes")
    output = tmp_path / "latest.json"

    result = run_merge(tmp_path, *merge_inputs(mac, windows), "--output", str(output))

    assert result.returncode == 0
    manifest = json.loads(output.read_bytes())
    assert manifest["pub_date"] == WINDOWS_PUB_DATE
    assert manifest["notes"] == "newer notes"
    reversed_output = tmp_path / "reversed.json"
    result = run_merge(tmp_path, *merge_inputs(windows, mac), "--output", str(reversed_output))
    assert result.returncode == 0
    assert json.loads(reversed_output.read_bytes())["notes"] == "newer notes"


def test_merge_end_to_end_with_real_signed_fragments(tmp_path: Path, signing_key):
    private_key, _ = signing_key
    mac_artifact = tmp_path / "Learner Studio.app.tar.gz"
    windows_artifact = tmp_path / "Learner Studio-setup.exe"
    write_macos_app_archive(mac_artifact)
    windows_artifact.write_bytes(b"dummy Windows installer")
    notes = "End-to-end merge notes"
    fragments = []
    for target, artifact, url, pub_date, fragment_name in (
        (MAC_PLATFORM, mac_artifact, MAC_URL, MAC_PUB_DATE, "macos-arm64"),
        (WINDOWS_PLATFORM, windows_artifact, WINDOWS_URL, WINDOWS_PUB_DATE, "windows-x64"),
    ):
        fragment_output = tmp_path / "fragments" / fragment_name / "latest.json"
        result = run_manifest(
            tmp_path,
            "--notes",
            notes,
            "--pub-date",
            pub_date,
            "--platform",
            f"{target}={artifact}:{url}",
            "--output",
            str(fragment_output),
            "--private-key-path",
            str(private_key),
        )
        assert result.returncode == 0
        fragments.append(fragment_output)

    output = tmp_path / "merged" / "latest.json"
    result = run_merge(
        tmp_path,
        *merge_inputs(*fragments),
        "--require-platform",
        MAC_PLATFORM,
        "--require-platform",
        WINDOWS_PLATFORM,
        "--output",
        str(output),
    )

    assert_no_secret(private_key.read_bytes().strip(), result.stdout, result.stderr)
    assert result.returncode == 0
    manifest_data = output.read_bytes()
    assert_no_secret(private_key.read_bytes().strip(), manifest_data)
    manifest = json.loads(manifest_data)
    mac_fragment_document = json.loads(fragments[0].read_bytes())
    windows_fragment_document = json.loads(fragments[1].read_bytes())
    assert manifest == {
        "version": VERSION,
        "notes": notes,
        "pub_date": WINDOWS_PUB_DATE,
        "platforms": {
            MAC_PLATFORM: mac_fragment_document["platforms"][MAC_PLATFORM],
            WINDOWS_PLATFORM: windows_fragment_document["platforms"][WINDOWS_PLATFORM],
        },
    }


def test_merge_rejects_version_conflict_without_publishing(tmp_path: Path):
    mac = mac_fragment(tmp_path)
    windows = windows_fragment(tmp_path, version="0.9.0-beta.7")
    output = tmp_path / "latest.json"

    result = run_merge(tmp_path, *merge_inputs(mac, windows), "--output", str(output))

    assert result.returncode != 0
    assert b"identical version" in result.stderr
    assert b"Traceback" not in result.stderr
    assert not output.exists()


def test_merge_rejects_missing_required_platform(tmp_path: Path):
    mac = mac_fragment(tmp_path)
    windows = windows_fragment(tmp_path)
    output = tmp_path / "latest.json"

    result = run_merge(
        tmp_path,
        *merge_inputs(mac, windows),
        "--require-platform",
        MAC_PLATFORM,
        "--require-platform",
        "linux-x86_64",
        "--output",
        str(output),
    )

    assert result.returncode != 0
    assert b"missing required platform(s): linux-x86_64" in result.stderr
    assert not output.exists()


def test_merge_rejects_duplicate_platform_across_inputs(tmp_path: Path):
    mac = mac_fragment(tmp_path)
    windows = windows_fragment(
        tmp_path,
        platforms={
            WINDOWS_PLATFORM: {"signature": synthetic_minisign_signature(2), "url": WINDOWS_URL},
            MAC_PLATFORM: {"signature": synthetic_minisign_signature(3), "url": MAC_URL},
        },
    )
    output = tmp_path / "latest.json"

    result = run_merge(tmp_path, *merge_inputs(mac, windows), "--output", str(output))

    assert result.returncode != 0
    assert b"more than one input fragment" in result.stderr
    assert b"darwin-aarch64" in result.stderr
    assert not output.exists()


def test_merge_rejects_duplicate_keys_inside_platforms_object(tmp_path: Path):
    entry = json.dumps(
        {"signature": synthetic_minisign_signature(1), "url": MAC_URL}, indent=2
    ).replace("\n", " ")
    document = (
        '{"version": "%s", "notes": "", "pub_date": "%s", "platforms": {'
        '"%s": %s, "%s": %s}}' % (VERSION, MAC_PUB_DATE, MAC_PLATFORM, entry, MAC_PLATFORM, entry)
    )
    duplicate = write_fragment(tmp_path, "duplicate.json", document)
    output = tmp_path / "latest.json"

    result = run_merge(tmp_path, *merge_inputs(duplicate), "--output", str(output))

    assert result.returncode != 0
    assert b"duplicate key" in result.stderr
    assert not output.exists()


@pytest.mark.parametrize(
    "signature",
    [
        "",
        "not valid base64 !!!",
        base64.b64encode(b"untrusted comment: x\nAAAA\ntrusted comment: y").decode("ascii"),
        base64.b64encode(
            b"untrusted comment: x\nAAAA\ntrusted comment: y\nBBBB\nfifth line"
        ).decode("ascii"),
        base64.b64encode(b"misplaced comment: x\nAAAA\ntrusted comment: y\nBBBB").decode("ascii"),
        base64.b64encode(b"untrusted comment: x\nAAAA\nmisplaced: y\nBBBB").decode("ascii"),
        base64.b64encode(b"untrusted comment: x\n!!!!\ntrusted comment: y\nBBBB").decode("ascii"),
        base64.b64encode(b"untrusted comment: x\n\ntrusted comment: y\nBBBB").decode("ascii"),
        base64.b64encode(
            "untrusted comment: x\nAAAA\ntrusted comment: y\nBBBB".encode("utf-16")
        ).decode("ascii"),
    ],
    ids=[
        "empty",
        "outer-not-base64",
        "three-lines",
        "five-lines",
        "no-untrusted-comment",
        "no-trusted-comment",
        "inner-signature-not-base64",
        "empty-inner-signature",
        "non-ascii-text",
    ],
)
def test_merge_rejects_malformed_signatures(tmp_path: Path, signature: str):
    mac = mac_fragment(
        tmp_path,
        platforms={MAC_PLATFORM: {"signature": signature, "url": MAC_URL}},
    )
    output = tmp_path / "latest.json"

    result = run_merge(tmp_path, *merge_inputs(mac), "--output", str(output))

    assert result.returncode != 0
    assert b"signature" in result.stderr
    assert b"Traceback" not in result.stderr
    assert not output.exists()


def test_merge_rejects_non_https_download_url(tmp_path: Path):
    mac = mac_fragment(
        tmp_path,
        platforms={
            MAC_PLATFORM: {
                "signature": synthetic_minisign_signature(1),
                "url": "http://downloads.example.invalid/mac.app.tar.gz",
            }
        },
    )
    output = tmp_path / "latest.json"

    result = run_merge(
        tmp_path,
        *merge_inputs(mac),
        "--allow-loopback-http",
        "--output",
        str(output),
    )

    assert result.returncode != 0
    assert b"download URLs must use HTTPS" in result.stderr
    assert not output.exists()


def test_merge_accepts_loopback_http_only_with_explicit_flag(tmp_path: Path):
    url = "http://127.0.0.1:8123/mac.app.tar.gz"
    platforms = {MAC_PLATFORM: {"signature": synthetic_minisign_signature(1), "url": url}}
    mac = mac_fragment(tmp_path, platforms=platforms)
    output = tmp_path / "latest.json"

    refused = run_merge(tmp_path, *merge_inputs(mac), "--output", str(output))
    assert refused.returncode != 0
    assert b"download URLs must use HTTPS" in refused.stderr
    assert not output.exists()

    accepted = run_merge(
        tmp_path,
        *merge_inputs(mac),
        "--allow-loopback-http",
        "--output",
        str(output),
    )
    assert accepted.returncode == 0
    assert json.loads(output.read_bytes())["platforms"][MAC_PLATFORM]["url"] == url


@pytest.mark.parametrize(
    ("document", "message"),
    [
        ("{not json", b"not valid JSON"),
        (json.dumps(["not", "an", "object"]), b"must be a JSON object"),
        (
            json.dumps(fragment_document({})),
            b"platforms must be a non-empty JSON object",
        ),
    ],
    ids=["garbage-json", "non-object", "empty-platforms"],
)
def test_merge_rejects_malformed_fragments(tmp_path: Path, document: str, message: bytes):
    fragment = write_fragment(tmp_path, "fragment.json", document)
    output = tmp_path / "latest.json"

    result = run_merge(tmp_path, *merge_inputs(fragment), "--output", str(output))

    assert result.returncode != 0
    assert message in result.stderr
    assert b"Traceback" not in result.stderr
    assert not output.exists()


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"version": "0.9.0-beta.02"}, b"version must be a Tauri SemVer version"),
        ({"version": 42}, b"version must be a string"),
        ({"pub_date": "2026-02-30T12:34:56Z"}, b"pub_date must be a valid RFC3339"),
        ({"pub_date": "2026-12-07T10:00:00"}, b"pub_date must be an RFC3339"),
        ({"notes": 42}, b"notes must be a string"),
    ],
    ids=[
        "invalid-semver",
        "non-string-version",
        "invalid-pub-date",
        "timezone-less-pub-date",
        "non-string-notes",
    ],
)
def test_merge_rejects_invalid_fragment_metadata(tmp_path: Path, overrides, message: bytes):
    mac = mac_fragment(tmp_path, **overrides)
    output = tmp_path / "latest.json"

    result = run_merge(tmp_path, *merge_inputs(mac), "--output", str(output))

    assert result.returncode != 0
    assert message in result.stderr
    assert not output.exists()


def test_merge_rejects_fragment_without_pub_date(tmp_path: Path):
    document = fragment_document(
        {MAC_PLATFORM: {"signature": synthetic_minisign_signature(1), "url": MAC_URL}},
        pub_date=None,
    )
    assert "pub_date" not in document
    fragment = write_fragment(tmp_path, "no-pub-date.json", document)
    output = tmp_path / "latest.json"

    result = run_merge(tmp_path, *merge_inputs(fragment), "--output", str(output))

    assert result.returncode != 0
    assert b"pub_date is required" in result.stderr
    assert not output.exists()


def test_merge_rejects_conflicting_notes_at_the_latest_pub_date(tmp_path: Path):
    mac = mac_fragment(tmp_path, notes="first notes")
    windows = windows_fragment(tmp_path, notes="second notes", pub_date=MAC_PUB_DATE)
    output = tmp_path / "latest.json"

    result = run_merge(tmp_path, *merge_inputs(mac, windows), "--output", str(output))

    assert result.returncode != 0
    assert b"conflicting notes" in result.stderr
    assert not output.exists()


def test_merge_failure_preserves_existing_output(tmp_path: Path):
    mac = mac_fragment(tmp_path)
    windows = windows_fragment(tmp_path, version="0.9.0-beta.7")
    output = tmp_path / "latest.json"
    output.write_bytes(b"previous merged manifest")

    result = run_merge(tmp_path, *merge_inputs(mac, windows), "--output", str(output))

    assert result.returncode != 0
    assert output.read_bytes() == b"previous merged manifest"


def test_merge_rejects_output_overwriting_an_input(tmp_path: Path):
    mac = mac_fragment(tmp_path)
    original = mac.read_bytes()

    result = run_merge(tmp_path, *merge_inputs(mac), "--output", str(mac))

    assert result.returncode != 0
    assert b"must differ from every input fragment" in result.stderr
    assert mac.read_bytes() == original


def test_merge_rejects_missing_input_file(tmp_path: Path):
    result = run_merge(
        tmp_path,
        "--input",
        str(tmp_path / "missing.json"),
        "--output",
        str(tmp_path / "latest.json"),
    )

    assert result.returncode != 0
    assert b"missing or is not a file" in result.stderr
    assert b"Traceback" not in result.stderr
    assert not (tmp_path / "latest.json").exists()


def test_merge_script_is_importable_as_a_module():
    import importlib.util

    scripts_dir = str(MERGE_SCRIPT.parent)
    added = scripts_dir not in sys.path
    if added:
        sys.path.insert(0, scripts_dir)
    try:
        spec = importlib.util.spec_from_file_location("merge_updater_manifests", MERGE_SCRIPT)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    finally:
        if added:
            sys.path.remove(scripts_dir)

    assert callable(module.main)
    assert callable(module.merge_manifests)
    assert callable(module.validate_signature_shape)
    assert module.ManifestError.__name__ == "ManifestError"
