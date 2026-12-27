"""Setuptools entry point adding Learner Studio wheel asset validation."""

from __future__ import annotations

from pathlib import Path
import shutil
import sys
from zipfile import ZipFile

from setuptools import setup
from setuptools.command.bdist_wheel import bdist_wheel
from setuptools.command.build_py import build_py

PROJECT_ROOT = Path(__file__).absolute().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from deeptutor.packaging.web_assets import (  # noqa: E402
    assert_valid_web_package_tree,
    assert_valid_web_package_wheel,
)
from deeptutor.services.reasoning_labs.pack import (  # noqa: E402
    RESOURCE_NAMES,
    checked_mode,
    require_regular_file,
)


class LearnerStudioBuildPy(build_py):
    """Stage only the reviewed pack resources, outside the source package."""

    def run(self) -> None:
        sources = {name: PROJECT_ROOT / "packs" / name for name in RESOURCE_NAMES}
        for source in sources.values():
            require_regular_file(source)
        target = Path(self.build_lib) / "deeptutor/services/reasoning_labs/builtin_packs"
        try:
            checked_mode(target / "examples")
        except FileNotFoundError:
            pass
        super().run()
        if self.dry_run:
            return
        # Recreate only the generated subtree, regardless of destination mtimes.
        try:
            checked_mode(target)
        except FileNotFoundError:
            pass
        else:
            shutil.rmtree(target)
        (target / "examples").mkdir(parents=True)
        for name, source in sources.items():
            shutil.copyfile(source, target / name)
        staged = {}
        for path in target.rglob("*"):
            if path == target / "examples":
                checked_mode(path)
                continue
            require_regular_file(path)
            staged[path.relative_to(target).as_posix()] = path.read_bytes()
        if staged != {name: source.read_bytes() for name, source in sources.items()}:
            raise OSError("Study Pack build differs from the reviewed resources")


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
                # Validate the emitted zip as well as build_lib. A packaging filter
                # can drop a resource after the build_py staging check.
                prefix = "deeptutor/services/reasoning_labs/builtin_packs/"
                with ZipFile(artifact) as wheel:
                    names = sorted(
                        n.removeprefix(prefix)
                        for n in wheel.namelist()
                        if n.startswith(prefix) and not n.endswith("/")
                    )
                    if names != sorted(RESOURCE_NAMES) or any(
                        wheel.read(prefix + name) != (PROJECT_ROOT / "packs" / name).read_bytes()
                        for name in names
                    ):
                        raise OSError("Study Pack wheel differs from the reviewed resources")


setup(cmdclass={"bdist_wheel": LearnerStudioBdistWheel, "build_py": LearnerStudioBuildPy})
