# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Runtime-home-aware logging bootstrap for CLI commands."""

from __future__ import annotations

import os
from pathlib import Path
import sys

from deeptutor.logging import configure_logging
from deeptutor.runtime.home import DEEPTUTOR_HOME_ENV, get_runtime_home, validate_runtime_home


def configure_runtime_logging(home: str | Path | None = None) -> Path:
    """Select the runtime home before opening the managed log handlers."""
    runtime_home = get_runtime_home(home)
    validate_runtime_home(runtime_home)
    os.environ[DEEPTUTOR_HOME_ENV] = str(runtime_home)

    from deeptutor.runtime.cache_reset import reset_runtime_singletons

    reset_runtime_singletons()
    configure_logging(force=True, console_stream=sys.stderr)
    return runtime_home
