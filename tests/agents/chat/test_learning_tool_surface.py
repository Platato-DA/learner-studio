from deeptutor.agents._shared.tool_composition import ToolMountFlags, compose_enabled_tools
from deeptutor.runtime.registry.tool_registry import ToolRegistry


def test_chat_advertises_workspace_and_configured_optional_tools():
    registry = ToolRegistry()
    registry.load_builtins()
    optional = ["reason", "web_search", "paper_search", "imagegen", "videogen"]
    names = compose_enabled_tools(
        registry=registry,
        requested_tools=optional,
        optional_whitelist=optional,
        mount_flags=ToolMountFlags(
            has_kb=True,
            has_learner_task=True,
            has_exec=True,
            has_deferred_tools=True,
        ),
        capability_owned=["inspect_setup", "run_setup_job", "read_material"],
        forced=["mcp_pageindex_search"],
    )
    schemas = {schema["function"]["name"] for schema in registry.build_openai_schemas(names)}
    assert {"workspace_read", "workspace_search", "learner_task", "reason", "rag"} <= schemas
    assert "read_material" in names

    assert {
        "web_search",
        "paper_search",
        "imagegen",
        "videogen",
        "web_fetch",
        "github",
        "exec",
        "load_tools",
        "inspect_setup",
        "run_setup_job",
        "mcp_pageindex_search",
    } <= set(names)
    assert "web_search" in schemas
