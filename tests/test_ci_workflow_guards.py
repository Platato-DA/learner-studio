"""Contract tests for the repository's deterministic CI gates."""

from __future__ import annotations

from fnmatch import fnmatchcase
from pathlib import Path

import yaml

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = REPOSITORY_ROOT / ".github" / "workflows"


def _workflow(name: str) -> dict:
    with (WORKFLOWS / name).open(encoding="utf-8") as file:
        return yaml.load(file, Loader=yaml.BaseLoader)


def test_tests_workflow_covers_main_master_and_pull_requests() -> None:
    triggers = _workflow("tests.yml")["on"]
    for event in ("push", "pull_request"):
        filters = triggers[event] or {}
        branches = filters.get("branches", ["**"])
        for branch in ("main", "master"):
            assert any(fnmatchcase(branch, pattern) for pattern in branches)
        assert any(
            fnmatchcase("scripts/check_secret_changes.py", pattern)
            for pattern in filters.get("paths", ["**"])
        )


def test_python_matrix_is_sharded_below_the_runner_cap() -> None:
    jobs = _workflow("tests.yml")["jobs"]
    python_tests = jobs["python-tests"]
    matrix = python_tests["strategy"]["matrix"]

    assert matrix["python-version"] == ["3.11", "3.12", "3.13", "3.14"]
    assert matrix["shard"] == ["1", "2", "3", "4"]
    assert int(python_tests["timeout-minutes"]) < 360
    run = next(
        step["run"] for step in python_tests["steps"] if step.get("name") == "Run Python test shard"
    )
    assert "scripts/run_test_shard.py" in run
    assert "pytest -q tests deeptutor/learning/tests" not in run


def test_every_tests_workflow_job_has_an_explicit_timeout() -> None:
    jobs = _workflow("tests.yml")["jobs"]

    assert jobs
    assert all(int(job["timeout-minutes"]) < 360 for job in jobs.values())


def test_repository_hygiene_contains_lightweight_quality_gates() -> None:
    jobs = _workflow("repository-hygiene.yml")["jobs"]
    gates = jobs["quality-gates"]
    steps = {step.get("name"): step.get("run", "") for step in gates["steps"]}

    assert int(gates["timeout-minutes"]) < 360
    shell_check = steps["Check shell script syntax"]
    assert "bash -n" in shell_check
    assert "zsh -n" in shell_check
    install = steps["Install lightweight test runner"]
    for dependency in (
        "pytest-asyncio",
        "hypothesis",
        "cryptography",
        "httpx",
        "aiohttp",
        "pydantic",
        "pydantic-settings",
        "loguru",
        "psutil",
    ):
        assert dependency in install
    python_gates = steps["Run brand, wheel frontend artifact, and sharding gates"]
    assert "tests/test_brand_surface_guard.py" in python_gates
    assert "tests/test_prepare_web_package.py" in python_gates
    assert "tests/scripts/test_run_test_shard.py" in python_gates
    assert (
        steps["Check Sec 4(b) modification notices"]
        == "python scripts/check_modification_notices.py"
    )


def test_playwright_browser_jobs_use_a_supported_ubuntu_lts() -> None:
    jobs = _workflow("tests.yml")["jobs"]

    assert jobs["web-tests"]["runs-on"] == "ubuntu-24.04"
    assert jobs["multi-worker-web"]["runs-on"] == "ubuntu-24.04"


def test_n12_navigation_audit_remains_wired_into_the_web_gate() -> None:
    web_steps = _workflow("tests.yml")["jobs"]["web-tests"]["steps"]
    audit = next(
        step["run"] for step in web_steps if "N12 navigation audits" in step.get("name", "")
    )

    assert "n12-navigation.audit.ts" in audit
    assert "npm run audit" in audit
