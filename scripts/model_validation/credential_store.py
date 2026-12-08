"""Safe loader for dotenv-style credential files.

The file is expected to be a regular, non-symlink file readable only by its
owner (no group/other permission bits, e.g. mode 0600). Values are returned
to the caller and never appear in exceptions, logs, or anywhere else.
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import stat
import sys

DEFAULT_CREDENTIALS_PATH = Path.home() / ".learner-studio" / "credentials" / "opencode-go.env"


class CredentialStoreError(Exception):
    """Raised when the credential file is missing, unsafe, or malformed.

    Messages never include credential values.
    """


def _check_file_safety(path: Path) -> None:
    try:
        st = os.lstat(path)
    except FileNotFoundError:
        raise CredentialStoreError(f"credential file does not exist: {path}") from None
    except OSError as exc:
        raise CredentialStoreError(
            f"cannot stat credential file: {path} ({type(exc).__name__})"
        ) from None

    if stat.S_ISLNK(st.st_mode):
        raise CredentialStoreError(f"credential file must not be a symlink: {path}")
    if not stat.S_ISREG(st.st_mode):
        raise CredentialStoreError(f"credential file must be a regular file: {path}")
    if os.name == "posix" and (st.st_mode & 0o077):
        raise CredentialStoreError(
            f"credential file permissions are too open: {path} "
            f"(mode {oct(st.st_mode & 0o777)}; group/other bits must be unset, e.g. 0600)"
        )


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        return value[1:-1]
    return value


def parse_credentials_text(text: str) -> dict[str, str]:
    """Parse dotenv-style ``KEY=VALUE`` lines.

    Blank lines and ``#`` comments are ignored; an optional ``export `` prefix
    and simple single/double quoting of the value are supported.
    """
    result: dict[str, str] = {}
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].lstrip()
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep:
            raise CredentialStoreError(f"malformed line {lineno}: expected KEY=VALUE")
        if (
            not key
            or not (key[0].isalpha() or key[0] == "_")
            or not all(c.isalnum() or c == "_" for c in key)
        ):
            raise CredentialStoreError(f"malformed key on line {lineno}")
        result[key] = _unquote(value.strip())
    return result


def load_credentials(path: str | os.PathLike[str] | None = None) -> dict[str, str]:
    """Load credentials from *path* (default: the OpenCode Go credential file).

    Raises :class:`CredentialStoreError` for a missing file, a symlink, a
    non-regular file, overly broad permissions, or malformed content. Error
    messages never contain credential values.
    """
    cred_path = Path(path) if path is not None else DEFAULT_CREDENTIALS_PATH
    _check_file_safety(cred_path)
    try:
        text = cred_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CredentialStoreError(
            f"cannot read credential file: {cred_path} ({type(exc).__name__})"
        ) from None
    return parse_credentials_text(text)


def require_keys(credentials: dict[str, str], *keys: str) -> dict[str, str]:
    """Return the values for *keys*, raising if any is missing or empty."""
    missing = [k for k in keys if not credentials.get(k)]
    if missing:
        raise CredentialStoreError(f"missing required credential keys: {', '.join(missing)}")
    return {k: credentials[k] for k in keys}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Validate a dotenv-style credential file. Prints key names only, never values."
    )
    parser.add_argument("path", nargs="?", default=str(DEFAULT_CREDENTIALS_PATH))
    args = parser.parse_args(argv)
    try:
        creds = load_credentials(args.path)
    except CredentialStoreError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"ok: {len(creds)} key(s) in {args.path}")
    for key in sorted(creds):
        print(f"  {key}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
