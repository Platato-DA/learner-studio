# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""WebSocket routes must not inherit HTTP-only application dependencies."""

from deeptutor.api.main import app
from deeptutor.api.routers.auth import require_learning_surface
from tests.api.route_introspection import iter_effective_websocket_routes


def test_websocket_routes_share_one_canonical_namespace() -> None:
    expected_paths = {"/ws", "/ws/knowledge-bases/{kb_name}/progress"}
    retired_paths = {
        "/ws/books",
        "/ws/questions/mimic",
        "/ws/questions/generate",
        "/ws/questions/judge",
        "/ws/mastery-paths",
        "/ws/partners/{partner_id}",
        "/ws/partner-groups/{group_id}",
    }
    websocket_routes = {route.path: route for route in iter_effective_websocket_routes(app)}

    assert set(websocket_routes) == expected_paths
    assert retired_paths.isdisjoint(websocket_routes)
    for route in websocket_routes.values():
        assert all(
            dependency.call is not require_learning_surface
            for dependency in route.dependant.dependencies
        )
