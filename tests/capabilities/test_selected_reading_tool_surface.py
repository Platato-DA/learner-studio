"""Only the originals-reading pilot narrows native advertised tool schemas."""

from __future__ import annotations

import pytest

from deeptutor.agents.loop.pipeline import AgenticLoopPipeline
from deeptutor.capabilities.mastery.pipeline import MasteryLoopPipeline
from deeptutor.core.context import UnifiedContext

OUTLINE = {
    "read_source",
    "ask_user",
    "mastery_status",
    "mastery_build",
    "mastery_profile",
    "mastery_mode",
    "mastery_revise",
}
STUDY = {
    "read_source",
    "ask_user",
    "mastery_status",
    "mastery_prepare_lesson",
    "mastery_quiz",
    "mastery_note_explained",
    "mastery_grade",
    "mastery_skip_question",
    "mastery_repair_question",
    "mastery_defer_objective",
    "mastery_assess",
    "mastery_mode",
}
EXTRAS = {
    "workspace_list",
    "workspace_read",
    "workspace_search",
    "workspace_present",
    "mastery_topics",
    "mastery_sessions",
    "mastery_open_session",
    "mastery_new_session",
    "mastery_paths",
    "mastery_switch",
    "mastery_leave",
    "learning_status",
    "learning_update",
    "rag",
    "web_search",
    "exec",
    "kb_files",
    "load_tools",
}


def surface(monkeypatch, *, flag, mode, candidates=None, deferred=()):
    if flag is None:
        monkeypatch.delenv("DEEPTUTOR_SELECTED_READING", raising=False)
    else:
        monkeypatch.setenv("DEEPTUTOR_SELECTED_READING", flag)
    candidates = candidates if candidates is not None else sorted(OUTLINE | STUDY | EXTRAS)
    seen = []

    def composed(self, context):
        seen.append(context)
        return list(candidates)

    monkeypatch.setattr(AgenticLoopPipeline, "_compose_enabled_tools", composed)
    pipeline = object.__new__(MasteryLoopPipeline)
    pipeline._deferred_outline_names = set(deferred)
    context = UnifiedContext(metadata={"mastery_session_mode": mode})
    return pipeline._compose_enabled_tools(context), seen, context


@pytest.mark.parametrize("flag", [None, "", "0", "true"])
def test_default_nonpilot_preserves_composition_and_order(monkeypatch, flag):
    candidates = [
        "workspace_list",
        "mastery_quiz",
        "exec",
        "mastery_build",
        "read_source",
        "ask_user",
    ]
    result, seen, context = surface(monkeypatch, flag=flag, mode="outline", candidates=candidates)
    assert result == candidates
    assert seen == [context]


def test_original_deferred_filter_is_preserved_when_flag_off(monkeypatch):
    result, _, _ = surface(
        monkeypatch,
        flag=None,
        mode="study",
        candidates=["mastery_build", "read_source", "workspace_read"],
        deferred=["mastery_build"],
    )
    assert result == ["read_source", "workspace_read"]


def test_outline_advertises_only_its_seven_tools(monkeypatch):
    result, _, _ = surface(monkeypatch, flag="1", mode="outline")
    assert set(result) == OUTLINE
    assert not set(result) & EXTRAS


@pytest.mark.parametrize("mode", ["study", "review", "unknown", ""])
def test_study_review_and_legacy_default_advertise_only_twelve_tools(monkeypatch, mode):
    result, _, _ = surface(monkeypatch, flag="1", mode=mode)
    assert set(result) == STUDY
    assert not set(result) & EXTRAS


def test_filter_does_not_grant_unavailable_or_deferred_tools(monkeypatch):
    result, _, _ = surface(
        monkeypatch,
        flag="1",
        mode="outline",
        candidates=["ask_user", "workspace_read", "mastery_build", "read_source"],
        deferred=["mastery_build"],
    )
    assert result == ["ask_user", "read_source"]


def test_mode_is_read_from_current_context_on_each_composition(monkeypatch):
    monkeypatch.setenv("DEEPTUTOR_SELECTED_READING", "1")
    monkeypatch.setattr(
        AgenticLoopPipeline, "_compose_enabled_tools", lambda *_: sorted(OUTLINE | STUDY | EXTRAS)
    )
    pipeline = object.__new__(MasteryLoopPipeline)
    context = UnifiedContext(metadata={"mastery_session_mode": "outline"})
    assert set(pipeline._compose_enabled_tools(context)) == OUTLINE
    context.metadata["mastery_session_mode"] = "review"
    assert set(pipeline._compose_enabled_tools(context)) == STUDY
