"""Setuptools entry point adding Learner Studio wheel asset validation."""

from __future__ import annotations

from pathlib import Path
import sys

from setuptools import setup
from setuptools.command.bdist_wheel import bdist_wheel

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from deeptutor.packaging.web_assets import (  # noqa: E402
    assert_valid_web_package_tree,
    assert_valid_web_package_wheel,
)


class LearnerStudioBdistWheel(bdist_wheel):
    """Refuse to emit the full-app wheel without its real frontend runtime."""

    def run(self) -> None:
        assert_valid_web_package_tree(
            PROJECT_ROOT / "deeptutor_web",
            artifact="deeptutor_web before wheel packaging",
        )
        super().run()
        for kind, _python_tag, artifact in getattr(self.distribution, "dist_files", []):
            if kind == "bdist_wheel":
                assert_valid_web_package_wheel(Path(artifact))


setup(cmdclass={"bdist_wheel": LearnerStudioBdistWheel})
