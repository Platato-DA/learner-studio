"""Guard the single version and Node.js sources used by release builds."""

from __future__ import annotations

import json
from pathlib import Path
import re

import yaml

from deeptutor.__version__ import __version__

ROOT = Path(__file__).resolve().parents[1]


def test_backend_web_and_frontend_version_sources_agree() -> None:
    package = json.loads((ROOT / "web" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "web" / "package-lock.json").read_text(encoding="utf-8"))
    next_config = (ROOT / "web" / "next.config.js").read_text(encoding="utf-8")
    badge = (ROOT / "web" / "components" / "sidebar" / "VersionBadge.tsx").read_text(
        encoding="utf-8"
    )

    assert package["version"] == __version__
    assert lock["version"] == __version__
    assert lock["packages"][""]["version"] == __version__
    assert "deeptutor/__version__.py" in next_config
    assert __version__ not in badge


def test_node_22_engine_is_the_single_documented_requirement() -> None:
    package = json.loads((ROOT / "web" / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / "web" / "package-lock.json").read_text(encoding="utf-8"))
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    readme_zh = (ROOT / "README.zh-CN.md").read_text(encoding="utf-8")

    assert package["engines"]["node"] == ">=22.0.0 <23.0.0"
    assert lock["packages"][""]["engines"]["node"] == ">=22.0.0 <23.0.0"
    assert re.search(r"Node(?:\.js)? 22 LTS", readme)
    assert re.search(r"Node(?:\.js)? 22 LTS", readme_zh)
    for document in (readme, readme_zh):
        assert not re.search(r"Node(?:\.js)?\s+20\.(?:9|11)\b", document)


def test_ci_node_steps_use_the_installer_major() -> None:
    installer = (ROOT / "packaging/macos-fast-install/install-online.sh").read_text(
        encoding="utf-8"
    )
    (major,) = re.findall(r"^node_version=(\d+)\.\d+\.\d+$", installer, re.MULTILINE)
    for filename, required_jobs in (
        ("tests.yml", {"web-tests", "multi-worker-web"}),
        ("learner-studio-candidate.yml", {"build", "smoke"}),
    ):
        workflow = yaml.load(
            (ROOT / ".github/workflows" / filename).read_text(), Loader=yaml.BaseLoader
        )
        node_jobs = set()
        for job_name, job in workflow["jobs"].items():
            for step in job.get("steps", []):
                if step.get("uses", "").startswith("actions/setup-node@"):
                    node_jobs.add(job_name)
                    assert step.get("with", {}).get("node-version") == major, (filename, job_name)
        assert required_jobs <= node_jobs, (filename, required_jobs - node_jobs)
