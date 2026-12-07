import asyncio
from datetime import datetime, timedelta, timezone
from threading import Event
from types import SimpleNamespace

from fastapi import Depends, FastAPI, WebSocket, WebSocketDisconnect
from fastapi.testclient import TestClient
from jose import jwt
import pytest

from deeptutor.api.routers import (
    attachments,
    file_preview,
    sessions,
    settings,
    task_board,
    unified_ws,
)
from deeptutor.api.routers import auth as routes
from deeptutor.multi_user import grants, identity
from deeptutor.multi_user.context import (
    get_current_user,
    reset_current_user,
    set_current_user,
    user_from_token_payload,
)
from deeptutor.services import auth
from deeptutor.services.config.test_runner import TestRun as ConfigRun
from deeptutor.services.session import get_session_store
from deeptutor.services.storage import attachment_store
from deeptutor.services.task_board import CreateCard, TaskBoardStore


@pytest.fixture
def authenticated_client(mu_isolated_root, monkeypatch):
    monkeypatch.setattr(auth, "AUTH_ENABLED", True)
    monkeypatch.setattr(auth, "AUTH_SECRET", "synthetic-test-secret")
    monkeypatch.setattr(auth, "POCKETBASE_ENABLED", False)
    monkeypatch.setattr(routes, "AUTH_ENABLED", True)
    monkeypatch.setattr(routes, "POCKETBASE_ENABLED", False)
    administrator = identity.save_user("admin", "synthetic-admin-hash", role="admin")
    student = identity.save_user("student", "synthetic-student-hash", role="student")
    push = Event()
    received = []
    app = FastAPI()

    @app.get("/identity", dependencies=[Depends(routes.require_auth)])
    async def show_identity():
        return get_current_user().public_dict()

    @app.websocket("/authenticated")
    async def authenticated_socket(socket: WebSocket):
        context = await routes.ws_require_auth(socket)
        if context is routes.ws_auth_failed:
            return
        await socket.accept()
        try:
            await socket.send_json({"role": get_current_user().role})
            command = await socket.receive_json()
            received.append(command)
            await socket.send_json({"accepted": True})
            if command.get("subscribe"):
                if await asyncio.to_thread(push.wait, 3):
                    await socket.send_json({"private": "existing work"})
        except WebSocketDisconnect:
            pass
        finally:
            reset_current_user(context)

    with TestClient(app) as client:
        yield client, administrator, student, push, received
    push.set()


def test_demote_and_restore_role_cannot_restore_old_jwt(authenticated_client):
    client, administrator, _, _, _ = authenticated_client
    token = auth.create_token("admin", "admin", administrator["id"])
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/identity", headers=headers).json()["role"] == "admin"
    assert identity.set_role("admin", "user")
    assert client.get("/identity", headers=headers).status_code == 401
    assert identity.set_role("admin", "admin")
    assert client.get("/identity", headers=headers).status_code == 401
    fresh = auth.create_token("admin", "admin", administrator["id"])
    assert client.get("/identity", headers={"Authorization": f"Bearer {fresh}"}).status_code == 200


def test_legacy_token_is_valid_only_with_the_current_stable_account_id(authenticated_client):
    client, _, student, _, _ = authenticated_client
    claims = {
        "sub": "student",
        "role": "student",
        "exp": datetime.now(timezone.utc) + timedelta(minutes=5),
    }
    uidless = jwt.encode(claims, auth.AUTH_SECRET, algorithm="HS256")
    assert (
        client.get("/identity", headers={"Authorization": f"Bearer {uidless}"}).status_code == 401
    )
    stable = jwt.encode({**claims, "uid": student["id"]}, auth.AUTH_SECRET, algorithm="HS256")
    assert client.get("/identity", headers={"Authorization": f"Bearer {stable}"}).status_code == 200
    assert identity.delete_user("student")
    recreated = identity.save_user("student", "synthetic-new-hash", role="student")
    assert recreated["id"] != student["id"]
    assert client.get("/identity", headers={"Authorization": f"Bearer {stable}"}).status_code == 401


def test_disabled_account_cannot_use_a_signed_token_or_password(authenticated_client, monkeypatch):
    client, _, student, _, _ = authenticated_client
    token = auth.create_token("student", "student", student["id"])
    users = identity.load_users()
    users["student"]["disabled"] = True
    identity._write_users(users)
    monkeypatch.setattr(auth, "verify_password", lambda *_: True)
    assert auth.authenticate("student", "synthetic-password") is None
    assert client.get("/identity", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_password_change_invalidates_signed_session_and_in_progress_login(
    authenticated_client, monkeypatch
):
    client, _, _, _, _ = authenticated_client
    monkeypatch.setattr(auth, "verify_password", lambda *_: True)
    authenticated = auth.authenticate("student", "synthetic-password")
    assert authenticated is not None
    token = auth.create_token(authenticated.username, authenticated.role, authenticated.user_id)
    assert identity.set_password("student", "synthetic-reset-hash")
    signed_after_reset = auth.create_token(
        authenticated.username,
        authenticated.role,
        authenticated.user_id,
        auth_version=authenticated.auth_version,
    )
    for stale in (token, signed_after_reset):
        assert (
            client.get("/identity", headers={"Authorization": f"Bearer {stale}"}).status_code == 401
        )


def test_open_socket_refuses_commands_after_account_deletion(authenticated_client):
    client, _, student, _, received = authenticated_client
    token = auth.create_token("student", "student", student["id"])
    with client.websocket_connect("/authenticated", cookies={"dt_token": token}) as socket:
        assert socket.receive_json() == {"role": "student"}
        assert identity.delete_user("student")
        socket.send_json({"request": "private"})
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
        assert closed.value.code == 4001
    assert received == []


def test_open_socket_rechecks_permission_before_sending_an_existing_subscription(
    authenticated_client,
):
    client, administrator, _, push, _ = authenticated_client
    token = auth.create_token("admin", "admin", administrator["id"])
    with client.websocket_connect("/authenticated", cookies={"dt_token": token}) as socket:
        assert socket.receive_json() == {"role": "admin"}
        socket.send_json({"subscribe": True})
        assert socket.receive_json() == {"accepted": True}
        assert identity.set_role("admin", "user")
        push.set()
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
        assert closed.value.code == 4001


def test_stale_expected_user_header_cannot_write_as_a_new_cookie_account(
    mu_isolated_root,
    monkeypatch,
):
    monkeypatch.setattr(auth, "AUTH_SECRET", "synthetic-test-secret")
    monkeypatch.setattr(auth, "POCKETBASE_ENABLED", False)
    monkeypatch.setattr(routes, "AUTH_ENABLED", True)
    identity.save_user("admin", "synthetic-admin-hash", role="admin")
    alice = identity.save_user("alice", "synthetic-owner-hash", role="student")
    bob = identity.save_user("bob", "synthetic-other-hash", role="student")
    bob_token = auth.create_token("bob", "student", bob["id"])
    store = TaskBoardStore(mu_isolated_root / "synthetic-task-board.db")
    monkeypatch.setattr(task_board, "get_task_board_store", lambda: store)
    app = FastAPI()
    app.include_router(
        task_board.router,
        prefix="/api/task-board",
        dependencies=[Depends(routes.require_learning_surface)],
    )
    with TestClient(app) as client:
        url = "/api/task-board/cards"
        assert (
            client.post(
                url,
                json={"title": "Must not write"},
                headers={
                    "X-DeepTutor-Expected-User": alice["id"],
                },
            ).status_code
            == 401
        )
        client.cookies.set("dt_token", bob_token)
        assert (
            client.post(
                url,
                json={"title": "Must not write"},
                headers={
                    "X-DeepTutor-Expected-User": alice["id"],
                },
            ).status_code
            == 409
        )
        assert store.read().cards == []
        assert (
            client.post(
                url,
                json={"title": "Intended user"},
                headers={
                    "X-DeepTutor-Expected-User": bob["id"],
                },
            ).status_code
            == 201
        )
        assert len(store.read().cards) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("revocation", ["idle", "new_frame", "learning_grant", "local"])
async def test_open_task_board_stream_rechecks_the_signed_in_account(
    mu_isolated_root,
    monkeypatch,
    revocation,
    local_admin_token,
):
    enabled = revocation != "local"
    monkeypatch.setattr(auth, "AUTH_SECRET", "synthetic-test-secret")
    monkeypatch.setattr(auth, "POCKETBASE_ENABLED", False)
    monkeypatch.setattr(routes, "AUTH_ENABLED", enabled)
    identity.save_user("admin", "synthetic-admin-hash", role="admin")
    student = identity.save_user("student", "synthetic-student-hash", role="student")
    token = auth.create_token("student", "student", student["id"]) if enabled else local_admin_token
    store = TaskBoardStore(mu_isolated_root / "synthetic-task-board.db")
    store.create(CreateCard(title="Before revocation"))
    monkeypatch.setattr(task_board, "get_task_board_store", lambda: store)

    app = FastAPI()
    app.include_router(
        task_board.router,
        prefix="/api/task-board",
        dependencies=[Depends(routes.require_learning_surface)],
    )
    payloads: list[bytes] = []
    disconnected = asyncio.Event()

    async def receive():
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] != "http.response.body" or not message["body"]:
            return
        payloads.append(message["body"])
        if len(payloads) == 1:
            if revocation == "learning_grant":
                grant = grants.learner_grant(student["id"])
                grant["learning_policy"]["allowed_surfaces"] = ["reading"]
                grants.save_grant(student["id"], grant)
            elif enabled:
                assert identity.set_role("student", "user")
            if revocation != "idle":
                store.create(CreateCard(title="After revocation"))
        elif revocation == "local":
            disconnected.set()

    await asyncio.wait_for(
        app(
            {
                "type": "http",
                "asgi": {"version": "3.0", "spec_version": "2.4"},
                "method": "GET",
                "path": "/api/task-board/events",
                "query_string": b"",
                "headers": [(b"authorization", f"Bearer {token}".encode())],
            },
            receive,
            send,
        ),
        timeout=4,
    )
    assert payloads and b"Before revocation" in payloads[0]
    if enabled:
        assert len(payloads) == 1
    else:
        assert len(payloads) == 2 and b"After revocation" in payloads[1]


def test_shared_attachment_requires_an_owned_session_for_download_and_office_preview(
    mu_isolated_root,
    monkeypatch,
    local_admin_token,
):
    monkeypatch.setattr(auth, "AUTH_SECRET", "synthetic-test-secret")
    monkeypatch.setattr(auth, "POCKETBASE_ENABLED", False)
    monkeypatch.setattr(routes, "AUTH_ENABLED", True)
    monkeypatch.setattr(routes, "POCKETBASE_ENABLED", False)
    identity.save_user("admin", "synthetic-admin-hash", role="admin")
    alice = identity.save_user("alice", "synthetic-owner-hash", role="student", preset="learner")
    bob = identity.save_user("bob", "synthetic-other-hash", role="student", preset="learner")
    alice_token = auth.create_token("alice", "student", alice["id"])
    bob_token = auth.create_token("bob", "student", bob["id"])
    shared_root = mu_isolated_root / "shared-attachment-root"
    monkeypatch.setattr(
        attachment_store, "load_system_settings", lambda: {"chat_attachment_dir": str(shared_root)}
    )

    async def seed_owned_file():
        context = set_current_user(user_from_token_payload(auth.decode_token(alice_token)))
        try:
            session = await get_session_store().create_session()
            return await attachment_store.get_attachment_store().put(
                session_id=session["id"],
                attachment_id="attachment",
                filename="report.docx",
                data=b"private synthetic file",
            )
        finally:
            reset_current_user(context)

    async def render(data, _filename, _cache):
        assert data == b"private synthetic file"
        return b"%PDF-1.7 private synthetic file"

    monkeypatch.setattr(file_preview, "render_office_pdf", render)
    url = asyncio.run(seed_owned_file())
    app = FastAPI()
    app.include_router(
        attachments.router,
        prefix="/files/attachments",
        dependencies=[Depends(routes.require_learning_surface)],
    )
    app.include_router(
        file_preview.router, prefix="/api/file-preview", dependencies=[Depends(routes.require_auth)]
    )
    with TestClient(app) as client:
        for endpoint, params in ((url, {}), ("/api/file-preview/pdf", {"source": url})):
            assert (
                client.get(
                    endpoint, params=params, headers={"Authorization": f"Bearer {alice_token}"}
                ).status_code
                == 200
            )
            assert (
                client.get(
                    endpoint, params=params, headers={"Authorization": f"Bearer {bob_token}"}
                ).status_code
                == 404
            )
        assert identity.delete_user("alice")
        assert (
            client.get(url, headers={"Authorization": f"Bearer {alice_token}"}).status_code == 401
        )
        monkeypatch.setattr(routes, "AUTH_ENABLED", False)
        assert client.get(url).status_code == 401
        local = client.get(url, headers={"Authorization": f"Bearer {local_admin_token}"})
        assert local.status_code == 200
        assert local.content == b"private synthetic file"


@pytest.mark.parametrize(
    ("command", "revoke"),
    [
        ("subscribe_turn", "material"),
        ("resume_from", "material"),
        ("subscribe_session", "material"),
        ("check_active_turn", "material"),
        ("subscribe_turn", "chat"),
        ("subscribe_turn", "reading"),
    ],
)
def test_unified_replay_uses_the_historical_material_and_rechecks_live_grants(
    mu_isolated_root,
    monkeypatch,
    command,
    revoke,
):
    monkeypatch.setattr(auth, "AUTH_SECRET", "synthetic-test-secret")
    monkeypatch.setattr(auth, "POCKETBASE_ENABLED", False)
    monkeypatch.setattr(routes, "AUTH_ENABLED", True)
    monkeypatch.setattr(routes, "POCKETBASE_ENABLED", False)
    identity.save_user("admin", "synthetic-admin-hash", role="admin")
    student = identity.save_user("student", "synthetic-student-hash", role="student")
    token = auth.create_token("student", "student", student["id"])
    material_a, material_b = "rm_0123456789ab", "rm_abcdef012345"
    mode = "chat" if revoke == "chat" else "immersive_reading"

    async def seed():
        context = set_current_user(user_from_token_payload(auth.decode_token(token)))
        try:
            store = get_session_store()
            session = await store.create_session()
            sid = session["id"]
            await store.update_session_preferences(
                sid,
                {
                    "workspace_mode": "" if mode == "chat" else mode,
                    "reading_material_id": material_b,
                },
            )
            turn = await store.begin_turn(sid, mode)
            tid = turn["id"]
            user_message = await store.add_message(
                sid,
                "user",
                "Original private question",
                metadata={
                    "turn_id": tid,
                    "request_snapshot": {
                        "workspaceMode": "" if mode == "chat" else mode,
                        "readingMaterialId": material_a if mode != "chat" else "",
                    },
                },
            )
            ordinary = await store.create_session(title="Ordinary conversation")
            await store.add_message(
                ordinary["id"], "user", "Original ordinary question", capability="chat"
            )
            return sid, tid, user_message, ordinary["id"]
        finally:
            reset_current_user(context)

    sid, tid, user_message, ordinary_id = asyncio.run(seed())
    send_next = Event()

    class Turns:
        async def subscribe_turn(self, _turn_id, after_seq=0):
            yield {"type": "content", "content": "Initially authorized", "turn_id": tid}
            if await asyncio.to_thread(send_next.wait, 3):
                yield {"type": "content", "content": "Revoked material", "turn_id": tid}

        async def subscribe_session(self, _session_id, after_seq=0):
            async for frame in self.subscribe_turn(tid, after_seq):
                yield frame

        async def check_active_turn(self, _session_id):
            return {"turn_id": tid, "status": "running"}

    app = FastAPI()
    app.state.application_container = SimpleNamespace(turns=Turns())
    app.include_router(unified_ws.router)
    app.include_router(
        sessions.router,
        prefix="/api/sessions",
        dependencies=[Depends(routes.require_learning_surface)],
    )
    grant = grants.learner_grant(student["id"])
    grant["learning_policy"]["reading"]["material_ids"] = [material_a, material_b]
    grants.save_grant(student["id"], grant)
    envelope = {"type": command, "protocol_version": "2.0"}
    envelope.update(
        {"session_id": sid}
        if command in {"subscribe_session", "check_active_turn"}
        else {"turn_id": tid}
    )
    if command == "resume_from":
        envelope["seq"] = 0
    with TestClient(app, cookies={"dt_token": token}) as client:
        assert client.get(f"/api/sessions/{sid}").status_code == 200
        trace_url = f"/api/sessions/{sid}/messages/{user_message}/events"
        assert client.get(trace_url).status_code == 200
        assert "Original private question" in client.get("/api/sessions/search?q=Original").text
        with client.websocket_connect("/ws") as socket:
            socket.send_json(envelope)
            initial = socket.receive_json()
            assert initial["type"] == (
                "active_turn_info" if command == "check_active_turn" else "content"
            )
            if revoke == "material":
                grant["learning_policy"]["reading"]["material_ids"] = [material_b]
            else:
                grant["learning_policy"]["allowed_surfaces"] = [
                    "reading" if revoke == "chat" else "chat"
                ]
            grants.save_grant(student["id"], grant)
            if command == "check_active_turn":
                socket.send_json(envelope)
            else:
                send_next.set()
            assert socket.receive_json()["error_code"] == "replay_not_allowed"
        assert client.get(f"/api/sessions/{sid}").status_code == 403
        assert client.get(trace_url).status_code == 403
        if revoke != "chat":
            assert client.get(f"/api/sessions/{ordinary_id}").status_code == 200
            for across in ("false", "true"):
                results = client.get(f"/api/sessions/search?q=Original&all_workspaces={across}")
                assert results.status_code == 200
                assert "Original private question" not in results.text
                assert [row["id"] for row in results.json()["sessions"]] == [ordinary_id]
                assert results.json()["total"] == 1
                listed = client.get(f"/api/sessions?all_workspaces={across}")
                assert listed.status_code == 200
                assert "Original private question" not in listed.text
                assert [row["id"] for row in listed.json()["sessions"]] == [ordinary_id]


@pytest.mark.asyncio
@pytest.mark.parametrize("next_event", [False, True])
async def test_open_platform_diagnostics_rechecks_idle_and_data_frames(
    mu_isolated_root,
    monkeypatch,
    next_event,
):
    monkeypatch.setattr(auth, "AUTH_SECRET", "synthetic-test-secret")
    monkeypatch.setattr(auth, "POCKETBASE_ENABLED", False)
    monkeypatch.setattr(routes, "AUTH_ENABLED", True)
    admin = identity.save_user("admin", "synthetic-admin-hash", role="admin")
    token = auth.create_token("admin", "admin", admin["id"])
    run = ConfigRun(id="run", service="llm")
    run.emit("progress", "Before revocation")
    monkeypatch.setattr(
        settings, "get_config_test_runner", lambda: SimpleNamespace(get=lambda _run_id: run)
    )
    app = FastAPI()
    app.include_router(
        settings.router,
        prefix="/api/settings",
        dependencies=[Depends(routes.require_learning_surface)],
    )
    payloads: list[bytes] = []

    async def receive():
        await asyncio.Future()

    async def send(message):
        if message["type"] == "http.response.body" and message["body"]:
            payloads.append(message["body"])
            if len(payloads) == 1:
                assert identity.set_role("admin", "user")
                if next_event:
                    run.emit("progress", "After revocation")

    await asyncio.wait_for(
        app(
            {
                "type": "http",
                "asgi": {"version": "3.0", "spec_version": "2.4"},
                "method": "GET",
                "path": "/api/settings/tests/llm/run/events",
                "query_string": b"",
                "headers": [(b"authorization", f"Bearer {token}".encode())],
            },
            receive,
            send,
        ),
        timeout=3,
    )
    assert len(payloads) == 1 and b"Before revocation" in payloads[0]
