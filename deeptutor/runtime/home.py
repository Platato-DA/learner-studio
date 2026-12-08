# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Runtime home resolution for installed and source runs."""

from __future__ import annotations

from importlib import metadata
import os
from pathlib import Path
import sys

DEEPTUTOR_HOME_ENV = "DEEPTUTOR_HOME"
PACKAGE_ROOT = Path(__file__).resolve().parents[2]
STUDIO_DISTRIBUTION = "learner-studio"


def installed_studio_wheel() -> bool:
    # Keep existing source and editable runs beside the caller's working directory.
    if (PACKAGE_ROOT / "pyproject.toml").is_file():
        return False
    try:
        distribution = metadata.distribution(STUDIO_DISTRIBUTION)
    except metadata.PackageNotFoundError:
        return False
    installed_module = distribution.locate_file("deeptutor/runtime/home.py")
    return Path(installed_module).resolve() == Path(__file__).resolve()


def _installed_data_home() -> Path:
    user_home = Path.home()
    if sys.platform == "darwin":
        return user_home / "Library" / "Application Support" / "Learner Studio"
    if sys.platform == "win32":
        roaming = Path(os.environ.get("APPDATA", ""))
        return (
            roaming if roaming.is_absolute() else user_home / "AppData" / "Roaming"
        ) / "Learner Studio"
    data = Path(os.environ.get("XDG_DATA_HOME", ""))
    return (data if data.is_absolute() else user_home / ".local" / "share") / "learner-studio"


def validate_runtime_home(home: str | Path) -> None:
    """Reject runtime homes that point inside this checkout's data tree."""

    resolved = Path(home).expanduser().resolve()
    invalid_homes = {
        PACKAGE_ROOT / "data",
        PACKAGE_ROOT / "data" / "user",
    }
    if resolved in invalid_homes:
        raise ValueError(
            f"Invalid Learner Studio runtime home: {resolved}. Runtime data must live under "
            f"{PACKAGE_ROOT / 'data'} without nesting. Run "
            f'learner-studio start --home "{PACKAGE_ROOT}".'
        )


def get_runtime_home(home: str | Path | None = None) -> Path:
    """Return the directory that owns runtime data for this process.

    Priority:
    1. Explicit *home* argument.
    2. ``DEEPTUTOR_HOME`` environment variable.
    3. The installed Learner Studio user data folder, or the current working
       directory for a source run.

    The returned path is the workspace root; runtime data lives below
    ``<home>/data``.
    """

    raw = home if home is not None else os.getenv(DEEPTUTOR_HOME_ENV)
    if raw is None or str(raw).strip() == "":
        if installed_studio_wheel():
            return _installed_data_home().resolve()
        return Path.cwd().resolve()
    return Path(raw).expanduser().resolve()


def get_runtime_data_root(home: str | Path | None = None) -> Path:
    """Return ``<runtime-home>/data``."""

    return get_runtime_home(home) / "data"


__all__ = [
    "DEEPTUTOR_HOME_ENV",
    "PACKAGE_ROOT",
    "get_runtime_home",
    "get_runtime_data_root",
    "validate_runtime_home",
]
