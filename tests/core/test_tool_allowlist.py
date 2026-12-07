from types import SimpleNamespace

from deeptutor.agents._shared.tool_composition import ToolMountFlags, compose_enabled_tools
from deeptutor.core.turn_request import TurnRequest


def _compose(allowed: set[str]) -> list[str]:
    return compose_enabled_tools(
        registry=SimpleNamespace(get_enabled=lambda _names: []),
        requested_tools=[],
        optional_whitelist=[],
        mount_flags=ToolMountFlags(),
        builtin_whitelist=allowed,
    )


def test_a_turn_can_carry_a_builtin_allowlist_without_gaining_tools() -> None:
    request = TurnRequest(content="hello", allowed_builtin_tools=["ask_user"])
    payload = request.to_payload()
    assert payload["allowed_builtin_tools"] == ["ask_user"]
    assert "allowed_builtin_tools" not in TurnRequest(content="hello").to_payload()


def test_an_empty_allowlist_drops_network_and_repository_tools() -> None:
    tools = _compose(set())
    assert "web_fetch" not in tools
    assert "github" not in tools
    assert "cron" not in tools
    # The local workspace baseline remains; the interaction floor is gated too.
    assert "workspace_read" in tools
    assert "ask_user" not in tools


def test_the_allowlist_keeps_only_named_auto_mounts() -> None:
    tools = _compose({"ask_user", "learning_status"})
    assert "ask_user" in tools and "learning_status" in tools
    assert "write_memory" not in tools
    assert "web_fetch" not in tools
