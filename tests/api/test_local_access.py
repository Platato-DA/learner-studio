from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect

from deeptutor.api.local_access import LocalAccessMiddleware


@pytest.fixture
def app() -> FastAPI:
    app = FastAPI()
    app.add_middleware(LocalAccessMiddleware, origins=["http://localhost:3782"])

    @app.get("/")
    @app.post("/")
    @app.get("/api/auth/openai-codex/callback")
    async def endpoint():
        return {"ok": True}

    @app.websocket("/ws")
    @app.websocket("/ws/books")
    async def socket(websocket: WebSocket):
        await websocket.accept()
        await websocket.send_json({"ok": True})

    return app


@pytest.fixture
def client(app: FastAPI) -> TestClient:
    return TestClient(app, base_url="http://127.0.0.1:8001", client=("127.0.0.1", 50000))


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"origin": "http://localhost:3782"},
        {"origin": "http://127.0.0.1:8001"},
        {"origin": "http://localhost:1455", "x-deeptutor-frontend-host": "localhost:1455"},
    ],
)
def test_local_http_and_websocket_are_accepted(client, headers):
    assert client.post("/", headers=headers).json() == {"ok": True}
    for path in ("/ws", "/ws/books"):
        with client.websocket_connect(
            f"ws://127.0.0.1:8001{path}", headers=dict(headers)
        ) as connection:
            assert connection.receive_json() == {"ok": True}


@pytest.mark.parametrize(
    "headers",
    [
        {"host": "example.test", "x-forwarded-host": "localhost"},
        {"host": "localhost:65536"},
        {"host": "localhost@outside.test"},
        {"origin": "https://example.test"},
        {"origin": "http://localhost:9876"},
        {"origin": "http://localhost:3782/"},
        {"origin": "http://localhost.evil.test"},
        {"origin": "null"},
        {"x-deeptutor-frontend-host": "example.test"},
        {"sec-fetch-site": "cross-site"},
    ],
)
def test_unsafe_requests_are_rejected_before_the_route(client, headers):
    assert client.get("/", headers=headers).status_code == 403
    assert client.post("/", headers=headers).status_code == 403
    with (
        pytest.raises(WebSocketDisconnect) as denied,
        client.websocket_connect("ws://127.0.0.1:8001/ws", headers=dict(headers)),
    ):
        pytest.fail("Server accepted a disallowed WebSocket")
    assert denied.value.code == 1008


@pytest.mark.parametrize(
    "headers",
    [
        [("host", "127.0.0.1:8001"), ("host", "localhost:8001")],
        [("origin", "http://localhost:3782"), ("origin", "http://localhost:3782")],
    ],
)
def test_ambiguous_request_headers_are_rejected(client, headers):
    assert client.get("/", headers=headers).status_code == 403


def test_non_loopback_peer_cannot_assert_loopback_with_headers(app):
    client = TestClient(app, base_url="http://127.0.0.1:8001", client=("192.0.2.1", 50000))
    assert client.get("/", headers={"x-forwarded-for": "127.0.0.1"}).status_code == 403
    with pytest.raises(WebSocketDisconnect), client.websocket_connect("ws://127.0.0.1:8001/ws"):
        pytest.fail("Server accepted a non-loopback WebSocket")


def test_callback_navigation_remains_available_for_state_validation(client):
    path = "/api/auth/openai-codex/callback"
    headers = {"sec-fetch-site": "cross-site", "sec-fetch-mode": "navigate"}
    assert client.get(path, headers=headers).json() == {"ok": True}
    assert client.post(path, headers=headers).status_code == 403
    assert client.get("/", headers=headers).status_code == 403
    assert client.get(path, headers={**headers, "origin": "null"}).status_code == 403
