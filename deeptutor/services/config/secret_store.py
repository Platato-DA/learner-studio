# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Per-home authenticated encryption for settings secrets."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from deeptutor.runtime.home import get_runtime_data_root
from deeptutor.utils.secret_files import ensure_private_directory, open_private_text

ENCRYPTED_SECRET_PREFIX = "enc:v1:"
_SECRET_KEY_NAME = ".settings_secret_key"


def _runtime_data_root_for(path: Path | None) -> Path:
    """Return the encryption namespace root for one settings file.

    Tests instantiate services against temporary file paths outside the active
    runtime home. Those files still need the same isolation contract as a real
    ``--home``, so the namespace is the nearest ``data`` ancestor when present
    and the file's own settings directory otherwise.
    """
    if path is not None:
        resolved = path.resolve()
        for parent in (resolved.parent, *resolved.parents):
            if parent.name == "settings" and parent.parent.name == "user":
                return parent.parent.parent
            if parent.name == "user" and parent.parent.name == "data":
                return parent.parent
        return resolved.parent
    return get_runtime_data_root()


def _key_path(root: Path) -> Path:
    return root / "user" / _SECRET_KEY_NAME


def _read_key(path: Path) -> bytes:
    with open_private_text(path) as handle:
        return handle.read().strip().encode("ascii")


def _load_or_create_key(root: Path) -> bytes:
    path = _key_path(root)
    try:
        return _read_key(path)
    except FileNotFoundError:
        pass
    ensure_private_directory(path.parent)
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".tmp", dir=path.parent)
    temporary = Path(name)
    key = Fernet.generate_key()
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(key + b"\n")
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temporary, path)
        except FileExistsError:
            return _read_key(path)
        return key
    finally:
        temporary.unlink(missing_ok=True)


def is_encrypted_secret(value: Any) -> bool:
    return isinstance(value, str) and value.startswith(ENCRYPTED_SECRET_PREFIX)


def encrypt_secret(value: Any, *, root: Path) -> Any:
    """Encrypt a string or list of strings, leaving empty/non-secret shapes intact."""
    if isinstance(value, str):
        if not value:
            return value
        token = Fernet(_load_or_create_key(root)).encrypt(value.encode("utf-8")).decode("ascii")
        return ENCRYPTED_SECRET_PREFIX + token
    if isinstance(value, list):
        return [encrypt_secret(item, root=root) for item in value]
    if isinstance(value, dict):
        return {key: encrypt_secret(item, root=root) for key, item in value.items()}
    return value


def decrypt_secret(value: Any, *, root: Path) -> Any:
    """Decrypt ``enc:v1`` values; plaintext legacy values pass through unchanged."""
    if isinstance(value, str):
        if not is_encrypted_secret(value):
            return value
        try:
            token = value[len(ENCRYPTED_SECRET_PREFIX) :].encode("ascii")
            return Fernet(_read_key(_key_path(root))).decrypt(token).decode("utf-8")
        except (OSError, ValueError, InvalidToken) as exc:
            raise ValueError(
                "Stored settings secret cannot be decrypted in this runtime home"
            ) from exc
    if isinstance(value, list):
        return [decrypt_secret(item, root=root) for item in value]
    if isinstance(value, dict):
        return {key: decrypt_secret(item, root=root) for key, item in value.items()}
    return value


def secret_file_root(path: Path | None) -> Path:
    """Public namespace resolver for services that encrypt one settings file."""
    return _runtime_data_root_for(path)
