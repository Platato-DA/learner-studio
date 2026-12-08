# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Contract tests for the read-only Learner Studio candidate workflow."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory

from hypothesis import given, settings
from hypothesis import strategies as st
import pytest
import yaml

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = REPOSITORY_ROOT / ".github" / "workflows"


def _workflow() -> dict:
    with (WORKFLOWS / "learner-studio-candidate.yml").open(encoding="utf-8") as file:
        return yaml.load(file, Loader=yaml.BaseLoader)


def _validator(tag: str, cwd: Path = REPOSITORY_ROOT) -> subprocess.CompletedProcess[str]:
    step = next(
        step
        for step in _workflow()["jobs"]["build"]["steps"]
        if step.get("name") == "Check candidate name and version"
    )
    assert step["shell"] == "python"
    return subprocess.run(
        [sys.executable, "-c", step["run"]],
        cwd=cwd,
        env={**os.environ, "GITHUB_REF_NAME": tag},
        capture_output=True,
        text=True,
        check=False,
    )


def test_candidate_uses_one_scoped_read_only_tag_workflow() -> None:
    assert not (WORKFLOWS / "pypi-release.yml").exists()
    assert not (WORKFLOWS / "docker-release.yml").exists()
    workflow = _workflow()
    assert workflow["on"] == {"push": {"tags": ["learner-studio-v*"]}}
    assert workflow["permissions"] == {"contents": "read"}
    approved_actions = {
        "actions/checkout@v4",
        "actions/setup-python@v5",
        "actions/setup-node@v4",
        "actions/upload-artifact@v4",
        "actions/download-artifact@v4",
    }
    for job in workflow["jobs"].values():
        assert "permissions" not in job and "environment" not in job
        for step in job["steps"]:
            if "uses" in step:
                assert step["uses"] in approved_actions
            if step.get("uses") == "actions/checkout@v4":
                assert step["with"]["persist-credentials"] == "false"


def test_contribution_guide_names_the_distributed_and_upstream_licenses() -> None:
    guide = (REPOSITORY_ROOT / "CONTRIBUTING.md").read_text(encoding="utf-8")
    assert guide.count("[AGPL-3.0-only](LICENSE)") == 2
    assert guide.count("(LICENSE-APACHE-2.0)") == 2
    assert not re.search(r"\[[^\]]*Apache[^\]]*\]\(LICENSE\)", guide)


def test_version_tag_must_match_the_beta_source_version() -> None:
    code = (REPOSITORY_ROOT / "deeptutor" / "__version__.py").read_text(encoding="utf-8")
    version = re.search(r'^__version__ = "([^"]+)"$', code, re.MULTILINE)
    assert version is not None
    result = _validator(f"learner-studio-v{version[1]}")
    assert result.returncode == 0, result.stderr


@settings(max_examples=30, deadline=None)
@given(
    major=st.integers(min_value=0, max_value=100),
    minor=st.integers(min_value=0, max_value=100),
    patch=st.integers(min_value=0, max_value=100),
    channel=st.sampled_from(("", "b", "rc")),
    sequence=st.integers(min_value=0, max_value=100),
    content=st.binary(min_size=1, max_size=512),
)
def test_matching_release_names_and_digest_identify_the_exact_wheel(
    major, minor, patch, channel, sequence, content
) -> None:
    from scripts.smoke_learner_studio_wheel import _candidate

    version = f"{major}.{minor}.{patch}" + (f"{channel}{sequence}" if channel else "")
    with TemporaryDirectory() as scratch:
        root = Path(scratch)
        package = root / "deeptutor"
        package.mkdir()
        (package / "__version__.py").write_text(f'__version__ = "{version}"\n')
        (root / "pyproject.toml").write_text('[project]\nname = "learner-studio"\n')
        (root / "web").mkdir()
        (root / "web/package.json").write_text(json.dumps({"version": version}))
        (root / "web/package-lock.json").write_text(
            json.dumps({"version": version, "packages": {"": {"version": version}}})
        )
        (root / "CITATION.cff").write_text(f'version: "{version}"\n')
        result = _validator(f"learner-studio-v{version}", root)
        assert result.returncode == 0, result.stderr
        wheel = root / f"learner_studio-{version}-py3-none-any.whl"
        wheel.write_bytes(content)
        digest = hashlib.sha256(content).hexdigest()
        (root / "sha256.txt").write_text(digest)
        assert _candidate(root) == (wheel, digest)
        wheel.write_bytes(content + b"x")
        with pytest.raises(ValueError, match="SHA-256"):
            _candidate(root)


@pytest.mark.parametrize(
    "tag",
    [
        "v0.9.0b1",
        "learner-studio-v99.99.99b1",
        "learner-studio-v0.9.0",
        "learner-studio-v0.9.0rc1",
        "learner-studio-v0.9.0b01",
        "learner-studio-v00.9.0b1",
        "learner-studio-v0.9.0b1+arbitrary",
    ],
)
def test_upstream_mismatching_or_malformed_tags_fail_the_guard(tag: str) -> None:
    result = _validator(tag)
    assert result.returncode != 0
    assert repr(tag) in result.stderr


def test_all_three_operating_systems_download_the_same_build_artifact() -> None:
    jobs = _workflow()["jobs"]
    build, smoke = jobs["build"], jobs["smoke"]
    build_run = next(
        step["run"] for step in build["steps"] if step.get("name") == "Build the universal wheel"
    )
    assert "generate_third_party_notices.py --verify-wheel" in build_run
    assert "check_secret_changes.py --release --wheel" in build_run
    assert "stage_candidate_assets.py" in build_run
    stage_assets = (REPOSITORY_ROOT / "scripts/stage_candidate_assets.py").read_text(
        encoding="utf-8"
    )
    for asset in (
        "sha256.txt",
        ".sha256",
        "macos-arm64-py312-core.lock.txt",
        "install-online.sh",
        "RELEASE-COORDINATES.md",
    ):
        assert asset in stage_assets
    name = next(
        step["with"]["name"]
        for step in build["steps"]
        if step.get("uses") == "actions/upload-artifact@v4"
    )
    download = next(
        step for step in smoke["steps"] if step.get("uses") == "actions/download-artifact@v4"
    )
    assert download["with"]["name"] == name
    assert smoke["needs"] == "build"
    assert set(smoke["strategy"]["matrix"]["os"]) == {
        "ubuntu-latest",
        "macos-latest",
        "windows-latest",
    }
