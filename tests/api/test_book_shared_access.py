# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
from __future__ import annotations

from copy import deepcopy

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers import auth as auth_router
from deeptutor.api.routers import dashboard
from deeptutor.book.models import Block, BlockStatus, BlockType, Book, Page, PageStatus
from deeptutor.book.storage import BookStorage
from deeptutor.multi_user.book_permission import BookPermission
from deeptutor.services.auth import TokenPayload


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def shared_env(tmp_path, monkeypatch):
    from deeptutor.book import storage as storage_module
    from deeptutor.multi_user import audit, grants, identity, paths
    from deeptutor.multi_user.grants import learner_grant, save_grant
    from deeptutor.multi_user.identity import save_user, set_book_permission
    from deeptutor.multi_user.paths import get_admin_path_service
    from deeptutor.services import auth as auth_service

    admin_root = (tmp_path / "data").resolve()
    system_root = admin_root / "system"
    monkeypatch.setattr(paths, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(paths, "ADMIN_WORKSPACE_ROOT", admin_root)
    monkeypatch.setattr(paths, "USERS_ROOT", admin_root / "users")
    monkeypatch.setattr(paths, "SYSTEM_ROOT", system_root)
    monkeypatch.setattr(paths, "LEGACY_MULTI_USER_ROOT", tmp_path / "multi-user")
    monkeypatch.setattr(paths, "_path_services", {})
    monkeypatch.setattr(identity, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(identity, "SYSTEM_ROOT", system_root)
    monkeypatch.setattr(identity, "AUTH_DIR", system_root / "auth")
    monkeypatch.setattr(identity, "USERS_FILE", system_root / "auth" / "users.json")
    monkeypatch.setattr(identity, "SECRET_FILE", system_root / "auth" / "auth_secret")
    monkeypatch.setattr(identity, "LEGACY_USERS_FILE", tmp_path / "missing-users.json")
    monkeypatch.setattr(identity, "LEGACY_SECRET_FILE", tmp_path / "missing-secret")
    monkeypatch.setattr(grants, "GRANTS_DIR", system_root / "grants")
    monkeypatch.setattr(audit, "SYSTEM_ROOT", system_root)
    monkeypatch.setattr(auth_service, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth_router, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth_router, "POCKETBASE_ENABLED", False)
    monkeypatch.setattr(auth_service, "AUTH_USERNAME", "")
    monkeypatch.setattr(auth_service, "AUTH_PASSWORD_HASH", "")
    storage_module._storages.clear()

    root = save_user("root", "hash", role="admin")
    alice = save_user("alice", "hash", role="user")
    bob = save_user("bob", "hash", role="user")
    editor = save_user("editor", "hash", role="user")
    default_learner = save_user("default-learner", "hash", role="user", preset="learner")
    books_without_acl = save_user("books-without-acl", "hash", role="user", preset="learner")
    reader = save_user("reader", "hash", role="user", preset="learner")
    set_book_permission("alice", BookPermission(books=(("bk_shared", "read"),)))
    set_book_permission("bob", BookPermission(books=(("bk_shared", "read"),)))
    set_book_permission("editor", BookPermission(books=(("bk_shared", "edit"),)))
    set_book_permission("default-learner", BookPermission(create=False))
    set_book_permission("books-without-acl", BookPermission(create=False))
    set_book_permission("reader", BookPermission(create=False, books=(("bk_shared", "read"),)))
    books_grant = deepcopy(learner_grant(reader["id"]))
    books_grant["learning_policy"]["allowed_surfaces"] = ["chat", "reading", "books"]
    save_grant(books_without_acl["id"], deepcopy(books_grant))
    save_grant(reader["id"], books_grant)

    tokens = {
        "root": TokenPayload(username="root", role="admin", user_id=root["id"]),
        "alice": TokenPayload(username="alice", role="user", user_id=alice["id"]),
        "bob": TokenPayload(username="bob", role="user", user_id=bob["id"]),
        "editor": TokenPayload(username="editor", role="user", user_id=editor["id"]),
        "default-learner": TokenPayload(
            username="default-learner", role="user", user_id=default_learner["id"]
        ),
        "books-without-acl": TokenPayload(
            username="books-without-acl", role="user", user_id=books_without_acl["id"]
        ),
        "reader": TokenPayload(username="reader", role="user", user_id=reader["id"]),
    }
    monkeypatch.setattr(auth_router, "decode_token", lambda token: tokens.get(token))

    shared = BookStorage(path_service=get_admin_path_service())
    shared.save_book(Book(id="bk_shared", title="Shared", page_count=1))
    shared.save_page(
        Page(
            id="pg_1",
            book_id="bk_shared",
            title="Page",
            status=PageStatus.READY,
            blocks=[
                Block(
                    id="blk_1",
                    type=BlockType.TEXT,
                    status=BlockStatus.READY,
                    payload={"body": "Original"},
                )
            ],
        )
    )

    app = FastAPI()
    app.include_router(auth_router.router, prefix="/api/auth")
    app.include_router(
        dashboard.router,
        prefix="/api/dashboard",
        dependencies=[
            Depends(auth_router.require_auth),
            Depends(auth_router.require_learning_surface),
        ],
    )
    return TestClient(app), shared


def test_learner_books_surface_requires_explicit_grant(shared_env) -> None:
    client, _ = shared_env

    denied = client.get(
        "/api/dashboard/learning-library/books", headers=_headers("default-learner")
    )
    allowed = client.get("/api/dashboard/learning-library/books", headers=_headers("reader"))

    assert denied.status_code == 403
    assert allowed.status_code == 200


def test_learner_with_books_surface_still_requires_shared_acl(shared_env) -> None:
    client, _ = shared_env

    response = client.get(
        "/api/dashboard/learning-library/books", headers=_headers("books-without-acl")
    )

    assert response.status_code == 200
    assert response.json()["items"] == []
    assert response.json()["can_create"] is False


def test_assigned_shared_book_is_read_only_for_learner(shared_env) -> None:
    client, _ = shared_env

    listing = client.get("/api/dashboard/learning-library/books", headers=_headers("reader")).json()
    assert [book["id"] for book in listing["items"]] == ["bk_shared"]
    assert listing["can_create"] is False
    assert listing["items"][0]["source"] == "shared"
    assert listing["items"][0]["permission"] == "read"
    assert listing["items"][0]["can_edit"] is False
    assert listing["items"][0]["can_delete"] is False

    for method, path in (
        ("POST", "/api/books"),
        ("POST", "/api/books/update-block"),
        ("DELETE", "/api/books/bk_shared"),
    ):
        assert client.request(method, path, headers=_headers("reader")).status_code == 404


def test_saved_edition_preserves_each_readers_progress_and_access(shared_env) -> None:
    from deeptutor.book.context import build_book_context
    from deeptutor.book.models import Progress
    from deeptutor.multi_user.book_access import resolve_book
    from deeptutor.multi_user.identity import get_user
    from deeptutor.multi_user.paths import user_context
    from deeptutor.services.partners.interaction import actor_for_account

    client, _ = shared_env
    alice = actor_for_account(get_user("alice")["id"])
    assert alice is not None
    with user_context(alice):
        access = resolve_book("bk_shared")
        assert access is not None and access.is_shared
        access.learning.save_progress(
            Progress(book_id="bk_shared", current_page_id="pg_1", visited_page_ids=["pg_1"])
        )
        access.learning.set_page_chat_session("bk_shared", "pg_1", "alice-session")
        context = build_book_context([{"book_id": "bk_shared", "page_ids": ["pg_1"]}])
        assert not context.warnings

    endpoint = "/api/dashboard/archived-books/bk_shared"
    read = client.get(endpoint, headers=_headers("alice"))
    assert read.status_code == 200, read.text
    assert read.json()["progress"]["visited_page_ids"] == ["pg_1"]
    assert read.json()["book"]["metadata"]["page_chat_sessions"] == {"pg_1": "alice-session"}
    other = client.get(endpoint, headers=_headers("bob"))
    assert other.status_code == 200, other.text
    assert other.json()["progress"]["visited_page_ids"] == []
    assert other.json()["book"]["metadata"]["page_chat_sessions"] == {}
    assert client.get(endpoint, headers=_headers("books-without-acl")).status_code == 404
    assert client.get(endpoint, headers=_headers("default-learner")).status_code == 403
