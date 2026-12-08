# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Tests for RAG/KB consistency at the capability layer.

After the refactor, RAG is no longer a user-selectable tool — its availability
is derived from whether any knowledge bases are attached for the turn.
These tests pin the contract that:

* ``deep_solve`` now runs on the chat agent loop (solve loop capability), reusing
  chat's *full* tool surface unchanged: ``rag`` auto-mounts iff a KB is
  attached, and user-toggleable tools (web_search, …) appear only when the
  user enabled them — exactly as in a plain chat turn. The plugin only *adds*
  its own ``solve_*`` tools on top.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from deeptutor.agents.chat.agentic_pipeline import AgenticChatPipeline
from deeptutor.core.context import UnifiedContext

# ---------------------------------------------------------------------------
# deep_solve: rag presence is keyed on attached KB
# ---------------------------------------------------------------------------


def _solve_pipeline(monkeypatch: pytest.MonkeyPatch) -> AgenticChatPipeline:
    """A bare pipeline whose only wired surface is tool composition."""
    monkeypatch.setattr(
        "deeptutor.services.memory.get_memory_store",
        lambda: SimpleNamespace(read_raw=lambda *_a, **_k: ""),
    )
    monkeypatch.setattr(
        "deeptutor.services.notebook.get_notebook_manager",
        lambda: SimpleNamespace(list_notebooks=lambda: []),
    )
    pipeline = AgenticChatPipeline.__new__(AgenticChatPipeline)
    pipeline._deferred_loader = None
    pipeline._exec_enabled = False
    pipeline.registry = SimpleNamespace(
        get_enabled=lambda selected: [SimpleNamespace(name=n) for n in selected]
    )
    return pipeline


def test_deep_solve_omits_rag_when_no_knowledge_base(monkeypatch: pytest.MonkeyPatch) -> None:
    # Solve reuses chat's full surface: no KB → rag absent, and a user-toggle
    # tool the user did not enable (web_search) stays absent — the plugin never
    # force-mounts. Only its own solve_* tools are added.
    pipeline = _solve_pipeline(monkeypatch)
    context = UnifiedContext(
        user_message="solve x^2 = 4",
        metadata={"solve_mode": True, "solve_session_id": "turn-1"},
        knowledge_bases=[],
    )
    tools = pipeline._compose_enabled_tools(context)
    assert "rag" not in tools
    assert "web_search" not in tools  # not toggled on → not mounted (respects user)
    assert "solve_plan" in tools


def test_deep_solve_mounts_rag_when_knowledge_base_attached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pipeline = _solve_pipeline(monkeypatch)
    context = UnifiedContext(
        user_message="solve x^2 = 4",
        metadata={"solve_mode": True, "solve_session_id": "turn-1"},
        knowledge_bases=["my-kb"],
    )
    tools = pipeline._compose_enabled_tools(context)
    assert "rag" in tools
    assert "solve_plan" in tools
