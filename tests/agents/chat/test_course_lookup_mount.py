"""course_lookup is mounted only for a course-bound conversation."""

from __future__ import annotations

from deeptutor.agents._shared.tool_composition import ToolMountFlags, compose_enabled_tools
from deeptutor.runtime.registry.tool_registry import ToolRegistry


def _surface(flags: ToolMountFlags) -> list[str]:
    return compose_enabled_tools(
        registry=ToolRegistry(),
        requested_tools=None,
        optional_whitelist=[],
        mount_flags=flags,
    )


def test_the_course_tool_is_absent_without_a_course() -> None:
    names = _surface(ToolMountFlags())

    assert "course_lookup" not in names


def test_the_course_tool_is_mounted_with_a_course() -> None:
    names = _surface(ToolMountFlags(has_course=True))

    assert "course_lookup" in names


def test_the_course_tool_has_a_working_definition() -> None:
    registry = ToolRegistry()
    registry.load_builtins()
    schemas = {
        schema["function"]["name"]: schema
        for schema in registry.build_openai_schemas(["course_lookup"])
    }

    parameters = schemas["course_lookup"]["function"]["parameters"]
    properties = parameters["properties"]
    assert parameters["required"] == []
    assert properties["action"]["enum"] == ["search", "contents", "read"]
    assert properties["question"]["type"] == ["string", "null"]
    assert {"material_id", "version", "chapter_id", "page", "offset"} <= properties.keys()
    assert {"course_id", "_course_id"}.isdisjoint(properties)
