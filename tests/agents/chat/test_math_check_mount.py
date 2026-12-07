"""A server-resolved STEM space enables the mathematical check tool."""

import pytest

from deeptutor.agents._shared.tool_composition import ToolMountFlags, compose_enabled_tools
from deeptutor.runtime.registry.tool_registry import ToolRegistry
from deeptutor.services import courses
from deeptutor.services.math_check import is_stem_space
from deeptutor.tools.math_check import MathCheckTool


def test_context_gate_exposes_math_check_only_in_stem():
    registry = ToolRegistry()
    registry.load_builtins()
    assert registry.get("math_check") is not None
    for stem in (True, False):
        tools = compose_enabled_tools(
            registry=registry,
            requested_tools=["math_check"],
            optional_whitelist=[],
            mount_flags=ToolMountFlags(has_course=True, has_stem_space=stem),
        )
        assert ("math_check" in tools) is stem


@pytest.mark.asyncio
async def test_tool_rechecks_space_and_emits_trusted_math_receipt(tmp_path, monkeypatch):
    service = courses.CourseService(root=tmp_path / "courses")
    monkeypatch.setattr(courses, "get_course_service", lambda: service)
    stem = service.create(name="Motion", subject_family="stem")
    arts = service.create(name="Reading", subject_family="humanities")
    tool = MathCheckTool()
    params = tool.get_definition().to_openai_schema()["function"]["parameters"]["properties"]
    assert "course_id" not in params and "_course_id" not in params

    denied = await tool.execute(operation="simplify", expression="x+x", _course_id=arts.id)
    assert denied.success is False
    assert denied.metadata["math_check"]["reason"] == "requires_stem_space"
    allowed = await tool.execute(operation="simplify", expression="x+x", _course_id=stem.id)
    report = allowed.metadata["math_check"]
    assert (report["status"], report["result"], report["scope"]) == (
        "verified",
        "2*x",
        "real_common_domain",
    )
    service.set_status(stem.id, "archived")
    assert not is_stem_space(stem.id)
