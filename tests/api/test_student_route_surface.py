"""Check the installed FastAPI application, including WebSocket-only routes."""

from pathlib import Path

from fastapi.routing import APIWebSocketRoute


def test_student_application_mounts_its_core_and_no_retired_routes(monkeypatch, tmp_path):
    monkeypatch.setenv("DEEPTUTOR_HOME", str(tmp_path))
    from deeptutor.api.main import app

    paths = set(app.openapi()["paths"])
    for prefix in (
        "/api/auth",
        "/api/courses",
        "/api/study-libraries",
        "/api/task-board",
        "/api/manual-study",
        "/api/sessions",
        "/api/settings",
    ):
        assert any(path == prefix or path.startswith(prefix + "/") for path in paths), prefix
    retired = {
        "agent_config",
        "book",
        "co_writer",
        "marginnote4",
        "mastery_path",
        "mcp_settings",
        "multi_user",
        "partner_groups",
        "partners",
        "plugins",
        "question",
        "quiz_judge",
        "space_cli_apps",
        "space_mcp",
        "subagents",
        "video_learning",
        "visualizers",
    }
    sockets = set()
    for route in app.routes:
        child = getattr(route, "original_router", None)
        prefix = getattr(getattr(route, "include_context", None), "prefix", "")
        for endpoint in child.routes if child is not None else (route,):
            handler = getattr(endpoint, "endpoint", None)
            if handler:
                assert handler.__module__.rsplit(".", 1)[-1] not in retired
            if isinstance(endpoint, APIWebSocketRoute):
                sockets.add(prefix + endpoint.path)
    assert sockets == {"/ws", "/ws/knowledge-bases/{kb_name}/progress"}


def test_public_assets_contain_no_source_only_notices():
    public = Path(__file__).resolve().parents[2] / "web/public"
    assert not list(public.rglob("*.modification.md"))
