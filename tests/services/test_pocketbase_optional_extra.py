"""Missing-SDK behavior for the opt-in `pocketbase` extra.

When an operator configures integrations.pocketbase_url without installing the
extra, every backend decision must fail loudly naming the extra — never as an
"invalid token" (which would lock users out unexplained) and never as a silent
SQLite fallback (which would split user data across backends).
"""

from __future__ import annotations

import builtins

import pytest


def _block_pocketbase_import(monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = builtins.__import__

    def without_pocketbase(name, *args, **kwargs):
        if name == "pocketbase" or name.startswith("pocketbase."):
            raise ModuleNotFoundError(f"No module named {name!r}", name=name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without_pocketbase)


def _configure_pocketbase_url(monkeypatch: pytest.MonkeyPatch) -> None:
    from deeptutor.services import pocketbase_client

    monkeypatch.setattr(
        pocketbase_client,
        "load_integrations_settings",
        lambda: {
            "pocketbase_url": "http://127.0.0.1:8090",
            "pocketbase_admin_email": "",
            "pocketbase_admin_password": "",
        },
    )


def test_validate_token_without_sdk_raises_extra_error_not_invalid_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _block_pocketbase_import(monkeypatch)
    _configure_pocketbase_url(monkeypatch)
    from deeptutor.services import pocketbase_client

    with pytest.raises(RuntimeError, match="learner-studio\\[pocketbase\\]"):
        pocketbase_client.validate_pb_token("any-token")


def test_get_pb_client_without_sdk_raises_extra_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _block_pocketbase_import(monkeypatch)
    _configure_pocketbase_url(monkeypatch)
    from deeptutor.services import pocketbase_client

    with pytest.raises(RuntimeError, match="learner-studio\\[pocketbase\\]"):
        pocketbase_client.get_pb_client()


def test_session_store_selection_without_sdk_raises_instead_of_silently_switching(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _block_pocketbase_import(monkeypatch)
    _configure_pocketbase_url(monkeypatch)
    from deeptutor.services.session import get_session_store

    with pytest.raises(RuntimeError, match="learner-studio\\[pocketbase\\]"):
        get_session_store()


def test_require_pocketbase_sdk_returns_class_when_installed() -> None:
    pytest.importorskip("pocketbase", reason="optional pocketbase extra not installed")
    import pocketbase

    from deeptutor.services.pocketbase_client import require_pocketbase_sdk

    assert require_pocketbase_sdk() is pocketbase.PocketBase
