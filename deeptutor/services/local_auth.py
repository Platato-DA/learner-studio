# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Per-runtime-home local access tokens for passwordless loopback use."""

from __future__ import annotations

from pathlib import Path
import secrets

from deeptutor.services.path_service import get_path_service
from deeptutor.services.study_backup.locking import study_data_lock
from deeptutor.utils.secret_files import open_private_text, write_secret_text

_ADMIN_TOKEN_NAME = ".local_auth_token"
_BOOTSTRAP_TOKEN_NAME = ".local_bootstrap_token"


def _user_file(name: str) -> Path:
    return get_path_service().get_user_root() / name


def _read_token(path: Path) -> str:
    try:
        with open_private_text(path) as handle:
            value = handle.read().strip()
            return value if value.isascii() else ""
    except FileNotFoundError:
        return ""


def load_or_create_local_admin_token() -> str:
    path = _user_file(_ADMIN_TOKEN_NAME)
    token = _read_token(path)
    if len(token) >= 32:
        return token
    with study_data_lock(path.parent / ".local-auth"):
        token = _read_token(path)
        if len(token) < 32:
            token = secrets.token_urlsafe(48)
            write_secret_text(path, token + "\n")
        return token


def rotate_local_bootstrap_token() -> str:
    path = _user_file(_BOOTSTRAP_TOKEN_NAME)
    with study_data_lock(path.parent / ".local-auth"):
        token = secrets.token_urlsafe(32)
        write_secret_text(path, token + "\n")
        return token


def consume_local_bootstrap_token(token: str) -> bool:
    if not token or not token.isascii():
        return False
    path = _user_file(_BOOTSTRAP_TOKEN_NAME)
    with study_data_lock(path.parent / ".local-auth"):
        expected = _read_token(path)
        if not expected or not secrets.compare_digest(expected, token):
            return False
        path.unlink()
        return True


def is_valid_local_admin_token(token: str | None) -> bool:
    if not token or not token.isascii():
        return False
    try:
        expected = _read_token(_user_file(_ADMIN_TOKEN_NAME))
    except OSError:
        return False
    return len(expected) >= 32 and secrets.compare_digest(expected, token)
