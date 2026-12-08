# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Helpers for files that hold secrets."""

from __future__ import annotations

import contextlib
import errno
import os
from pathlib import Path
import stat
from typing import Iterator, TextIO

SECRET_FILE_MODE = 0o600
SECRET_DIR_MODE = 0o700


def ensure_private_directory(path: Path) -> Path:
    """Create *path* and keep it accessible only to its owner when possible."""
    path.mkdir(parents=True, exist_ok=True, mode=SECRET_DIR_MODE)
    with contextlib.suppress(OSError):
        path.chmod(SECRET_DIR_MODE)
    return path


def ensure_private_file(path: Path) -> Path:
    """Tighten an existing file to owner-only access when the OS supports it."""
    with contextlib.suppress(OSError):
        path.chmod(SECRET_FILE_MODE)
    return path


def _open_nonblocking(path: str, flags: int) -> int:
    return os.open(path, flags | os.O_NONBLOCK)


@contextlib.contextmanager
def open_private_text(path: Path) -> Iterator[TextIO]:
    """Open a UTF-8 secret file, tightening existing POSIX mode bits before reading.

    Inspect and chmod the open file so a concurrent atomic replacement does
    not change which file receives the permission update. Retain a stricter
    owner mode, such as read-only. Windows uses the profile directory's ACL.
    """
    posix = os.name == "posix"
    with open(path, encoding="utf-8", opener=_open_nonblocking if posix else None) as handle:
        if posix:
            fd = handle.fileno()
            mode = os.fstat(fd).st_mode
            if not stat.S_ISREG(mode):
                raise OSError(errno.EINVAL, "Secret settings must be a regular file", path)
            permissions = stat.S_IMODE(mode)
            private_permissions = permissions & SECRET_FILE_MODE
            if private_permissions != permissions:
                os.fchmod(fd, private_permissions)
        yield handle


def write_secret_text(path: Path, text: str) -> None:
    """Write *text* to *path*, readable only by the owner.

    The mode is applied at creation rather than by a later ``chmod``, which
    would leave the contents world-readable in between.
    """
    ensure_private_directory(path.parent)

    # O_CREAT does not apply the mode to an existing file, so a leftover from an
    # interrupted run must be replaced rather than truncated.
    with contextlib.suppress(FileNotFoundError):
        path.unlink()

    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, SECRET_FILE_MODE)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
    except BaseException:
        with contextlib.suppress(OSError):
            path.unlink()
        raise
