"""P10: first task-board GET and SSE keep legacy snapshots visible without writes."""

import asyncio
from contextlib import closing, contextmanager, nullcontext
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import secrets
from shutil import copyfile
import sqlite3
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit
from uuid import NAMESPACE_URL, uuid5
from zipfile import ZipFile

from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
import pytest

from deeptutor.api.main import app
from deeptutor.api.routers import auth
from deeptutor.app.container import ApplicationContainer, StoreProvider
from deeptutor.multi_user.context import user_from_token_payload
from deeptutor.multi_user.identity import save_user
from deeptutor.multi_user.paths import get_path_service_for_scope
from deeptutor.services import auth as credentials
from deeptutor.services.path_service import PathService
from deeptutor.services.study_backup.service import TASKS_PATH
from deeptutor.services.task_board import (
    AmbiguousLegacyTask,
    CreateCard,
    TaskBoardStore,
    UpdateCard,
)
from tests.multi_user.conftest import mu_isolated_root as mu_isolated_root


@pytest.fixture
def people(mu_isolated_root, monkeypatch):
    monkeypatch.setenv("DEEPTUTOR_HOME", str(mu_isolated_root))
    monkeypatch.setattr(PathService, "_instance", PathService(mu_isolated_root / "data"))
    monkeypatch.setattr(auth, "AUTH_ENABLED", True)
    monkeypatch.setattr(credentials, "POCKETBASE_ENABLED", False)
    monkeypatch.setattr(credentials, "AUTH_SECRET", secrets.token_hex(32))
    monkeypatch.setattr("deeptutor.services.pocketbase_client.is_pocketbase_enabled", lambda: False)
    people = []
    for name, role in [("board-owner", "admin"), ("board-student", "user")]:
        record = save_user(name, "unused-synthetic-hash", role=role)
        token = credentials.create_token(name, role, record["id"])
        user = user_from_token_payload(credentials.decode_token(token))
        people.append(
            (get_path_service_for_scope(user.scope), {"Authorization": "Bearer " + token})
        )
    return people


@pytest.fixture
def client():
    with closing(
        TestClient(app, base_url="http://127.0.0.1:8001", client=("127.0.0.1", 50000))
    ) as client:
        yield client


def _start():
    # Exercise the same complete migration sequence used by the API lifespan.
    # Its only container dependency is the real per-account session store.
    container = object.__new__(ApplicationContainer)
    container.store_provider = StoreProvider()
    return asyncio.run(container.run_startup_data_migrations())


def _central(paths):
    return paths.get_runtime_state_dir() / "task-board" / "tasks.sqlite"


def _legacy(directory, card_id, title, updated_at="2025-02-02"):
    """Old workspace-local card rows, with no account-wide import record yet."""
    file = directory / "task-board" / "cards.sqlite"
    file.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(file)) as conn, conn:
        conn.execute(
            "CREATE TABLE cards (id TEXT PRIMARY KEY,title TEXT,note TEXT,status TEXT,"
            "archived INTEGER,created_at TEXT,updated_at TEXT,artifact TEXT)"
        )
        conn.execute(
            "INSERT INTO cards VALUES (?,?,?,'doing',0,'2025-01-01',?,?)",
            (card_id, title, "Retained " + title, updated_at, "Artifact " + title),
        )
    return file


def _board_from_130(path, card=None):
    """130dcf0's account schema has no plan_card_keys and uses user_version 0."""
    temporary = path.with_name("old-account.sqlite")
    created = TaskBoardStore(temporary).create(
        card or CreateCard(title="Central task", artifact="Draft")
    )
    with closing(sqlite3.connect(temporary)) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        conn.execute("PRAGMA journal_mode=DELETE")
        conn.execute("DROP TABLE plan_card_keys")
        conn.execute("PRAGMA user_version=0")
    temporary.replace(path)
    return created.created_card_id


def _register(client, headers, folder):
    folder.mkdir(parents=True, exist_ok=True)
    result = client.post(
        "/api/settings/workspace/registrations",
        json={"name": folder.name, "path": str(folder)},
        headers=headers,
    )
    assert result.status_code == 200, result.text
    return result.json()["workspace"]["workspace_id"]


def _workspace_files(folder):
    return folder / ".deeptutor" / "data" / "user" / "workspace"


def _projected_id(workspace, old_id):
    return uuid5(NAMESPACE_URL, f"{workspace}:{old_id}").hex


@contextmanager
def _trace_board_sql(monkeypatch):
    statements = []
    original = sqlite3.connect

    def connect(database, *args, **kwargs):
        connection = original(database, *args, **kwargs)
        path = str(database)
        if path.startswith("file:"):
            path = unquote(urlsplit(path).path)
        if Path(path).parent.name == "task-board":
            connection.set_trace_callback(statements.append)
        return connection

    with monkeypatch.context() as local:
        local.setattr(sqlite3, "connect", connect)
        yield statements
    for sql in statements:
        text = sql.upper().strip()
        assert text.startswith(("SELECT ", "BEGIN", "ROLLBACK", "COMMIT", "PRAGMA ")), sql
        assert not text.startswith(("BEGIN IMMEDIATE", "BEGIN EXCLUSIVE")), sql
        if text.startswith("PRAGMA "):
            assert "=" not in text, sql


async def _sse_snapshots(headers, after_first=None):
    """Disconnect the real authenticated ASGI stream after one or two complete data frames."""
    disconnected = asyncio.Event()
    received = False
    status = None
    pending = bytearray()
    frames = []

    async def receive():
        nonlocal received
        if not received:
            received = True
            return {"type": "http.request", "body": b"", "more_body": False}
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]
        elif message["type"] == "http.response.body":
            pending.extend(message.get("body", b""))
            while b"\n\n" in pending:
                raw, _, rest = pending.partition(b"\n\n")
                pending[:] = rest
                for line in raw.splitlines():
                    if line.startswith(b"data: "):
                        frames.append(json.loads(line[6:]))
                        if len(frames) == 1 and after_first is not None:
                            after_first()
                        else:
                            disconnected.set()

    path = "/api/task-board/events"
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8001),
        "headers": [
            (b"host", b"127.0.0.1:8001"),
            (b"authorization", headers["Authorization"].encode()),
        ],
    }
    await asyncio.wait_for(app(scope, receive, send), timeout=5)
    assert status == 200, pending.decode()
    return frames


def _get_and_stream(client, headers):
    response = client.get("/api/task-board", headers=headers)
    assert response.status_code == 200, response.text
    board = response.json()
    assert asyncio.run(_sse_snapshots(headers)) == [board]
    rows = board["cards"]
    assert len(rows) == len({row["id"] for row in rows}) == len({row["title"] for row in rows})
    return {row["title"]: row for row in rows}


def test_first_get_and_sse_after_startup_keep_each_accounts_old_sources(
    people, client, monkeypatch, tmp_path
):
    (owner, owner_auth), (student, student_auth) = people
    central = _central(owner)
    original = _board_from_130(central)
    original_digest = sha256(central.read_bytes()).digest()
    _legacy(owner.get_workspace_dir(), "default-source", "Default notes")
    folder = tmp_path / "Registered course"
    workspace = _register(client, owner_auth, folder)
    _legacy(_workspace_files(folder), "workspace-source", "Course notes")
    _legacy(student.get_workspace_dir(), "default-source", "Student notes")

    def unchanged():
        assert sha256(central.read_bytes()).digest() == original_digest
        with closing(sqlite3.connect(central.as_uri() + "?mode=ro", uri=True)) as connection:
            assert connection.execute("PRAGMA user_version").fetchone()[0] == 0
        assert not _central(student).exists()

    for _ in range(2):
        _start()
        unchanged()
    with _trace_board_sql(monkeypatch) as sql:
        by_title = _get_and_stream(client, owner_auth)
        other = _get_and_stream(client, student_auth)
    assert any(statement.upper().startswith("SELECT ") for statement in sql)
    assert set(by_title) == {"Central task", "Default notes", "Course notes"}
    assert by_title["Central task"]["id"] == original
    assert by_title["Central task"]["artifact"] == "Draft"
    assert by_title["Default notes"]["workspace_id"] == ""
    assert by_title["Default notes"]["id"] == _projected_id("", "default-source")
    assert by_title["Course notes"]["workspace_id"] == workspace
    assert by_title["Course notes"]["note"] == "Retained Course notes"
    assert set(other) == {"Student notes"}
    assert other["Student notes"]["id"] == _projected_id("", "default-source")
    for headers, card in (
        (owner_auth, by_title["Default notes"]),
        (student_auth, other["Student notes"]),
    ):
        old = client.get("/api/task-board/cards/default-source/resolve", headers=headers)
        assert old.status_code == 200, old.text
        assert old.json() == card
    unchanged()

    def edit_while_streaming():
        unchanged()
        edited = client.patch(
            f"/api/task-board/cards/{original}", headers=owner_auth, json={"note": "Revised note"}
        )
        assert edited.status_code == 200, edited.text

    before, after = asyncio.run(_sse_snapshots(owner_auth, edit_while_streaming))
    assert {card["title"]: card for card in before["cards"]} == by_title
    saved = {card["title"]: card for card in after["cards"]}
    assert {title: row["id"] for title, row in saved.items()} == {
        title: row["id"] for title, row in by_title.items()
    }
    assert saved["Central task"]["note"] == "Revised note"
    assert saved["Central task"]["artifact"] == "Draft"
    assert saved["Course notes"] == by_title["Course notes"]
    assert saved["Default notes"] == by_title["Default notes"]
    old = client.get("/api/task-board/cards/default-source/resolve", headers=owner_auth)
    assert old.json() == saved["Default notes"]
    with closing(sqlite3.connect(central.as_uri() + "?mode=ro", uri=True)) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] >= 1
    assert not _central(student).exists()


def test_cold_get_and_stream_do_not_create_a_board_and_newly_registered_old_cards_are_visible(
    people, client, monkeypatch, tmp_path
):
    (owner, headers), _ = people
    central = _central(owner)
    _start()
    with _trace_board_sql(monkeypatch):
        assert _get_and_stream(client, headers) == {}
    assert not central.exists()

    folder = tmp_path / "Old folder"
    _legacy(_workspace_files(folder), "old-file-card", "Registration restores me")
    workspace = _register(client, headers, folder)
    with _trace_board_sql(monkeypatch) as sql:
        cards = _get_and_stream(client, headers)
    assert any(statement.upper().startswith("SELECT ") for statement in sql)
    assert cards["Registration restores me"]["id"] == _projected_id(workspace, "old-file-card")
    assert cards["Registration restores me"]["workspace_id"] == workspace


@pytest.mark.parametrize("existing_central", [False, True])
def test_late_attached_files_keep_projected_ids_on_first_edit(
    people, client, monkeypatch, tmp_path, existing_central
):
    (owner, headers), _ = people
    central = _central(owner)
    shared = _board_from_130(central) if existing_central else "shared-card"
    a, b = tmp_path / "A", tmp_path / "B"
    ws_a = _register(client, headers, a)
    ws_b = _register(client, headers, b)
    _start()
    # The two registered folders become readable after startup, without a second registration.
    file_a = _legacy(_workspace_files(a), shared, "Late A")
    file_b = _legacy(_workspace_files(b), shared, "Late B")
    originals = file_a.read_bytes(), file_b.read_bytes()
    with _trace_board_sql(monkeypatch) as sql:
        observed = _get_and_stream(client, headers)
        detail = "/api/task-board/cards/" + observed["Late B"]["id"]
        for suffix in ("sources", "suggestions"):
            response = client.get(detail + "/" + suffix, headers=headers)
            assert response.status_code == 200, response.text
            assert response.json()["items"] == []
        history = client.get(detail + "/artifact-versions", headers=headers)
        assert history.status_code == 200, history.text
        assert [
            (row["version"], row["artifact"], row["origin"]) for row in history.json()["items"]
        ] == [
            (1, "Artifact Late B", "legacy"),
        ]
        backup = client.post(
            "/api/study-backup/export", headers={**headers, "X-DeepTutor-Workspace": ws_a}
        )
        assert backup.status_code == 200, backup.text
        with ZipFile(BytesIO(backup.content)) as archive:
            [record] = json.loads(archive.read(TASKS_PATH))
        assert (record["task"]["id"], record["task"]["workspace_id"]) == (
            observed["Late A"]["id"],
            ws_a,
        )
        assert [
            (row["version"], row["artifact"], row["origin"]) for row in record["artifact_versions"]
        ] == [(1, "Artifact Late A", "legacy")]
    assert any(statement.upper().startswith("SELECT ") for statement in sql)
    expected = {"Late A", "Late B"} | ({"Central task"} if existing_central else set())
    assert set(observed) == expected
    assert len({row["id"] for row in observed.values()}) == len(expected)
    assert observed["Late A"]["workspace_id"] == ws_a
    assert observed["Late B"]["workspace_id"] == ws_b
    if existing_central:
        assert observed["Central task"]["id"] == shared
        raw = f"/api/task-board/cards/{shared}/resolve"
        for params, expected_card in (
            ({}, "Central task"),
            ({"workspace_id": ""}, "Central task"),
            ({"workspace_id": ws_a}, "Late A"),
            ({"workspace_id": ws_b}, "Late B"),
        ):
            resolved = client.get(raw, params=params, headers=headers)
            assert resolved.status_code == 200, resolved.text
            assert resolved.json() == observed[expected_card]
        unrelated = _register(client, headers, tmp_path / "Unrelated workspace")
        assert (
            client.get(raw, params={"workspace_id": unrelated}, headers=headers).status_code == 404
        )
    else:
        assert not central.exists()
    assert (file_a.read_bytes(), file_b.read_bytes()) == originals

    card_id = observed["Late B"]["id"]
    changed = client.patch(
        f"/api/task-board/cards/{card_id}", headers=headers, json={"note": "Second draft"}
    )
    assert changed.status_code == 200, changed.text
    with _trace_board_sql(monkeypatch):
        saved = _get_and_stream(client, headers)
    assert {key: row["id"] for key, row in saved.items()} == {
        key: row["id"] for key, row in observed.items()
    }
    assert saved["Late B"]["note"] == "Second draft"
    assert saved["Late A"]["note"] == "Retained Late A"
    assert (file_a.read_bytes(), file_b.read_bytes()) == originals


@pytest.mark.parametrize("change", ["mount", "wal"])
def test_open_stream_observes_legacy_file_changes_before_any_central_board_exists(
    people, client, monkeypatch, tmp_path, change
):
    (owner, headers), _ = people
    folder = tmp_path / "Removable"
    workspace = _register(client, headers, folder)
    _start()
    directory = _workspace_files(folder)
    card_id = _projected_id(workspace, "card")
    dest = directory / "task-board" / "cards.sqlite"
    dest.parent.mkdir(parents=True, exist_ok=True)
    if change == "mount":
        staged = _legacy(tmp_path / "Offline volume", "card", "Reconnected task")
        earlier_ids = []
        handle = nullcontext()
    else:
        _legacy(directory, "card", "Earlier title")
        earlier_ids = [card_id]
        handle = closing(sqlite3.connect(dest))

    with handle as writer:
        if writer:
            assert writer.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
            writer.execute("PRAGMA wal_autocheckpoint=0")
            initial_db_bytes = dest.read_bytes()

        def changed():
            if change == "mount":
                staged.replace(dest)
            else:
                writer.execute("UPDATE cards SET title='Reconnected task' WHERE id='card'")
                writer.commit()
                assert dest.read_bytes() == initial_db_bytes

        with _trace_board_sql(monkeypatch) as sql:
            earlier, latest = asyncio.run(_sse_snapshots(headers, changed))
    assert [row["id"] for row in earlier["cards"]] == earlier_ids
    if earlier_ids:
        assert earlier["cards"][0]["title"] == "Earlier title"
    assert [(row["id"], row["workspace_id"], row["title"]) for row in latest["cards"]] == [
        (card_id, workspace, "Reconnected task"),
    ]
    assert any(statement.upper().startswith("SELECT ") for statement in sql)
    assert not _central(owner).exists()


@pytest.mark.parametrize("change", ["settings", "deployment"])
def test_open_stream_observes_workspace_settings_and_deployment_changes(
    people, client, monkeypatch, tmp_path, change
):
    (owner, headers), _ = people
    first, second = tmp_path / "Physics", tmp_path / "Art"
    _legacy(_workspace_files(first), "chapter", "Momentum")
    _legacy(_workspace_files(second), "chapter", "Portraits")
    monkeypatch.delenv("DEEPTUTOR_WORKSPACE_ROOT", raising=False)

    def select(folder):
        if change == "settings":
            response = client.put(
                "/api/settings/workspace", json={"path": str(folder)}, headers=headers
            )
            assert response.status_code == 200, response.text
        else:
            monkeypatch.setenv("DEEPTUTOR_WORKSPACE_ROOT", str(folder))

    select(first)
    with _trace_board_sql(monkeypatch):
        before, after = asyncio.run(_sse_snapshots(headers, lambda: select(second)))
    assert [row["title"] for row in before["cards"]] == ["Momentum"]
    expected = {"Momentum", "Portraits"} if change == "settings" else {"Portraits"}
    assert {row["title"] for row in after["cards"]} == expected
    assert {
        row["title"] for row in client.get("/api/task-board", headers=headers).json()["cards"]
    } == expected
    assert not _central(owner).exists()


def test_open_stream_observes_catalog_detach_and_return_with_unchanged_old_card(
    people, client, tmp_path
):
    (owner, headers), _ = people
    folder = tmp_path / "Library"
    _register(client, headers, folder)
    old_file = _legacy(_workspace_files(folder), "revision", "Flashcards")
    fingerprint = sha256(old_file.read_bytes()).digest()
    catalog = owner.get_runtime_state_dir() / "workspaces.sqlite3"
    detached = tmp_path / "detached-registry"
    before, without = asyncio.run(_sse_snapshots(headers, lambda: catalog.rename(detached)))
    assert [row["title"] for row in before["cards"]] == ["Flashcards"]
    assert without["cards"] == [] and not catalog.exists()
    empty, restored = asyncio.run(_sse_snapshots(headers, lambda: detached.rename(catalog)))
    assert empty == without and restored == before
    assert sha256(old_file.read_bytes()).digest() == fingerprint
    assert not _central(owner).exists()


def test_projection_is_readable_while_a_first_writer_has_not_committed_its_schema(
    people, client, monkeypatch, tmp_path
):
    (owner, headers), _ = people
    folder = tmp_path / "Old project"
    workspace = _register(client, headers, folder)
    _start()
    original = _legacy(_workspace_files(folder), "existing", "Keep reading")
    original_bytes = original.read_bytes()

    central = _central(owner)
    central.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(central)) as first_writer:
        first_writer.execute("PRAGMA journal_mode=WAL")
        first_writer.execute("BEGIN IMMEDIATE")
        first_writer.execute("CREATE TABLE cards (id TEXT PRIMARY KEY)")
        with _trace_board_sql(monkeypatch) as sql:
            board = _get_and_stream(client, headers)
            assert board["Keep reading"]["id"] == _projected_id(workspace, "existing")
            assert board["Keep reading"]["workspace_id"] == workspace
            for suffix in ("sources", "suggestions", "artifact-versions"):
                details = client.get(f"/api/task-board/cards/existing/{suffix}", headers=headers)
                assert details.status_code == 200, details.text
                items = details.json()["items"]
                if suffix == "artifact-versions":
                    assert [(row["version"], row["artifact"]) for row in items] == [
                        (1, "Artifact Keep reading")
                    ]
                else:
                    assert items == []
        assert any(statement.upper().startswith("SELECT ") for statement in sql)
        first_writer.rollback()
        assert (
            first_writer.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
            == []
        )
    assert original.read_bytes() == original_bytes


@pytest.mark.parametrize(
    "first", [0, 1], ids=["first-registered-online-first", "last-registered-online-first"]
)
@pytest.mark.parametrize(
    "include_default", [False, True], ids=["two-registered", "default-and-registered"]
)
def test_card_receipts_and_old_links_survive_reconnecting_a_copy(
    people, client, tmp_path, first, include_default
):
    (owner, auth), (_, other_auth) = people
    folders = [tmp_path / "Registered A", tmp_path / "Registered B"]
    ids = [
        "" if include_default else _register(client, auth, folders[0]),
        _register(client, auth, folders[1]),
    ]
    directories = [
        owner.get_workspace_dir() if include_default else _workspace_files(folders[0]),
        _workspace_files(folders[1]),
    ]
    _start()
    old_id = "copied-card"
    original = _legacy(tmp_path / "Original volume", old_id, "Same copied card")
    files = [directory / "task-board" / "cards.sqlite" for directory in directories]
    for file in files:
        file.parent.mkdir(parents=True, exist_ok=True)
    copyfile(original, files[first])
    other = 1 - first
    kept, reattached = ids[first], ids[other]
    old_link = f"/api/task-board/cards/{old_id}"
    canonical = _projected_id(kept, old_id)

    def resolve(card_id, workspace=None, headers=auth):
        return client.get(
            f"/api/task-board/cards/{card_id}/resolve",
            params={} if workspace is None else {"workspace_id": workspace},
            headers=headers,
        )

    def rows():
        response = client.get("/api/task-board", headers=auth)
        assert response.status_code == 200, response.text
        return {row["workspace_id"]: row for row in response.json()["cards"]}

    receipt = rows()[kept]
    assert receipt["id"] == canonical
    assert resolve(old_id).json() == resolve(old_id, kept).json() == receipt
    before, after = asyncio.run(_sse_snapshots(auth, lambda: copyfile(original, files[other])))
    assert before["cards"] == [receipt]
    mounted = {row["workspace_id"]: row for row in after["cards"]}
    assert mounted[kept] == receipt
    assert mounted[reattached]["id"] == _projected_id(reattached, old_id)
    assert mounted[reattached]["updated_at"] == receipt["updated_at"]
    conflict = resolve(old_id)
    assert conflict.status_code == 409
    assert conflict.json()["detail"]["code"] == "ambiguous_legacy_task"
    assert resolve(old_id, kept).json() == resolve(canonical).json() == receipt
    assert resolve(old_id, reattached).json() == mounted[reattached]
    assert resolve(old_id, kept, other_auth).status_code == 404
    assert not _central(owner).exists()

    # An old bookmark for a currently absent folder must never select the remaining copy.
    detached = tmp_path / "Temporarily detached.sqlite"
    files[first].replace(detached)
    assert resolve(canonical).status_code == resolve(old_id, kept).status_code == 404
    assert resolve(old_id).json() == mounted[reattached]
    detached.replace(files[first])

    changes = {
        "expected_updated_at": receipt["updated_at"],
        "note": "Edit intended for first receipt",
    }
    ambiguous = client.patch(old_link, json=changes, headers=auth)
    assert ambiguous.status_code == 409, ambiguous.text
    assert ambiguous.json()["detail"]["code"] == "ambiguous_legacy_task"
    assert rows() == mounted
    if first == 0:
        edited = client.patch(old_link, params={"workspace_id": kept}, json=changes, headers=auth)
    else:
        edited = client.patch(f"/api/task-board/cards/{canonical}", json=changes, headers=auth)
    assert edited.status_code == 200, edited.text
    saved = rows()
    assert saved[kept]["id"] == canonical
    assert saved[kept]["note"] == changes["note"]
    assert saved[kept]["artifact"] == receipt["artifact"]
    assert saved[reattached] == mounted[reattached]
    # Once imported, historical aliases still work when the removable originals go offline.
    for index, file in enumerate(files):
        file.replace(tmp_path / f"Disconnected {index}.sqlite")
    assert resolve(old_id, kept).json() == saved[kept]
    assert resolve(old_id, reattached).json() == saved[reattached]
    assert resolve(old_id).status_code == 409


def test_already_imported_workspace_keeps_its_original_id_when_another_copy_appears(
    people, client, tmp_path
):
    (owner, auth), _ = people
    folder_a = tmp_path / "Copied workspace"
    ws_a = _register(client, auth, folder_a)
    ws_b = _register(client, auth, tmp_path / "Original workspace")
    central = _central(owner)
    old_id = _board_from_130(central)
    old_path = f"/api/task-board/cards/{old_id}"
    with closing(sqlite3.connect(central)) as connection, connection:
        connection.execute("UPDATE cards SET workspace_id=?, updated_at='2025-02-02'", (ws_b,))
        connection.execute("INSERT INTO legacy_imports VALUES (?,?,?)", (ws_b, old_id, old_id))
    _legacy(_workspace_files(folder_a), old_id, "Reconnected copy")
    _start()

    initial = _get_and_stream(client, auth)
    original, copy = initial["Central task"], initial["Reconnected copy"]
    assert original["id"] == old_id
    assert copy["id"] == _projected_id(ws_a, old_id)
    assert original["updated_at"] == copy["updated_at"]
    for params, expected in (
        ({}, original),
        ({"workspace_id": ws_b}, original),
        ({"workspace_id": ws_a}, copy),
    ):
        opened = client.get(old_path + "/resolve", params=params, headers=auth)
        assert opened.status_code == 200, opened.text
        assert opened.json() == expected
    change = {"note": "Edit original", "expected_updated_at": original["updated_at"]}
    response = client.patch(old_path, json=change, headers=auth)
    assert response.status_code == 200, response.text
    saved = _get_and_stream(client, auth)
    assert saved["Central task"]["note"] == "Edit original"
    assert saved["Central task"]["id"] == old_id
    assert saved["Reconnected copy"] == copy


def test_coursework_opens_the_correct_legacy_copy_and_only_versions_its_own_draft(
    people, client, tmp_path
):
    (owner, auth), _ = people
    folders = [tmp_path / "Writing A", tmp_path / "Writing B"]
    workspaces = [_register(client, auth, folder) for folder in folders]
    headers = [{**auth, "X-DeepTutor-Workspace": ws} for ws in workspaces]
    courses = []
    for scoped in headers:
        response = client.post("/api/courses", headers=scoped, json={"name": "Writing class"})
        assert response.status_code == 200, response.text
        courses.append(response.json()["course"]["id"])
    sources = [_workspace_files(folder) / "task-board" / "cards.sqlite" for folder in folders]
    raw = _board_from_130(
        sources[0], CreateCard(title="Old essay", kind="coursework", note="My assignment")
    )
    sources[1].parent.mkdir(parents=True, exist_ok=True)
    copyfile(sources[0], sources[1])
    artifacts = ["Text saved in the first workspace", "Text saved in the second workspace"]
    for source, course, artifact in zip(sources, courses, artifacts, strict=True):
        with closing(sqlite3.connect(source)) as connection, connection:
            connection.execute(
                "UPDATE cards SET course_id=?, artifact=? WHERE id=?", (course, artifact, raw)
            )

    routes = [f"/api/learner/course-work/{course}/{raw}" for course in courses]
    drafts = []
    for route, scoped, ws, artifact in zip(routes, headers, workspaces, artifacts, strict=True):
        response = client.get(route, headers=scoped)
        assert response.status_code == 200, response.text
        draft = response.json()
        assert draft["task_id"] == _projected_id(ws, raw)
        assert draft["draft"]["artifact"] == artifact
        drafts.append(draft)
    assert drafts[0]["task_updated_at"] == drafts[1]["task_updated_at"]
    assert not _central(owner).exists()
    text = "My edited second essay"
    edited = client.patch(
        routes[1] + "/draft",
        headers=headers[1],
        json={"artifact": text, "expected_updated_at": drafts[1]["task_updated_at"]},
    )
    assert edited.status_code == 200, edited.text
    assert edited.json()["draft"]["artifact"] == text
    assert client.get(routes[0], headers=headers[0]).json()["draft"]["artifact"] == artifacts[0]
    for ws, expected in zip(workspaces, [[artifacts[0]], [text, artifacts[1]]], strict=True):
        response = client.get(
            f"/api/task-board/cards/{raw}/artifact-versions",
            params={"workspace_id": ws},
            headers=auth,
        )
        assert response.status_code == 200, response.text
        assert [row["artifact"] for row in response.json()["items"]] == expected


@settings(max_examples=25, deadline=None)
@given(
    workspaces=st.lists(
        st.text(alphabet="abc123-研习", max_size=9), min_size=2, max_size=4, unique=True
    ),
    raw=st.text(alphabet="0123456789abc_-笔记", min_size=1, max_size=14),
    date=st.dates(),
    data=st.data(),
)
def test_generated_legacy_aliases_keep_each_copy_across_mounts_and_first_write(
    workspaces, raw, date, data
):
    order = list(data.draw(st.permutations(workspaces), label="attachment order"))
    subset = data.draw(
        st.lists(st.sampled_from(workspaces), unique=True), label="initially visible"
    )
    stamp = date.isoformat()
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        paths = {
            ws: _legacy(directory / str(i), raw, "Shared old task", stamp)
            for i, ws in enumerate(workspaces)
        }
        visible = []
        store = TaskBoardStore(
            directory / "account" / "tasks.sqlite",
            legacy_sources=lambda: [(ws, paths[ws]) for ws in visible],
        )
        for visible in (subset, order[:1], list(reversed(order)), order):
            cards = {card.workspace_id: card for card in store.read().cards}
            assert set(cards) == set(visible)
            for ws in visible:
                card = cards[ws]
                assert (card.id, card.updated_at) == (_projected_id(ws, raw), stamp)
                assert store.card(card.id) == store.card(raw, workspace_id=ws) == card
            if not visible:
                with pytest.raises(KeyError):
                    store.card(raw)
            elif len(visible) == 1:
                assert store.card(raw) == cards[visible[0]]
            else:
                with pytest.raises(AmbiguousLegacyTask):
                    store.card(raw)
        assert not store.path.exists()
        chosen = data.draw(st.sampled_from(order), label="edit receipt")
        store.update(cards[chosen].id, UpdateCard(note="My revision", expected_updated_at=stamp))
        for path in paths.values():
            path.replace(path.with_name("offline.sqlite"))
        visible = []
        with pytest.raises(AmbiguousLegacyTask):
            store.card(raw)
        for ws, original in cards.items():
            current = store.card(raw, workspace_id=ws)
            assert current.id == original.id
            assert current.artifact == original.artifact
            assert current.note == ("My revision" if ws == chosen else original.note)
