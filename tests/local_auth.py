"""Explicit credentials for tests that exercise local access through its real gate."""

from pathlib import Path

import pytest

from deeptutor.services import local_auth


@pytest.fixture
def local_admin_token(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    """Mint a real token with a per-test on-disk home for the credential only."""
    monkeypatch.setattr(local_auth, "_user_file", lambda name: tmp_path / "local-auth" / name)
    return local_auth.load_or_create_local_admin_token()
