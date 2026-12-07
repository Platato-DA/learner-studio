"""The vectorless pilot rejects uncovered KB routes before provider access."""

from __future__ import annotations

import pytest

from deeptutor.services.rag.selected_reading_guard import selected_reading_enabled
from deeptutor.services.rag.service import RAGService
from deeptutor.tools.builtin import RAGTool, ReadSourceTool


def _forbidden(*args, **kwargs):
    raise AssertionError("an uncovered KB/embedding/visual route was accessed")


@pytest.mark.parametrize("provider", ["llamaindex", "pageindex-oss", "lightrag", "ima"])
@pytest.mark.asyncio
async def test_service_gate_precedes_binding_and_provider(tmp_path, monkeypatch, provider):
    monkeypatch.setenv("DEEPTUTOR_SELECTED_READING", "1")
    from deeptutor.services.rag import embedding_binding

    monkeypatch.setattr(embedding_binding, "load_catalog", _forbidden)
    monkeypatch.setattr(embedding_binding, "get_embedding_config", _forbidden)
    service = RAGService(kb_base_dir=str(tmp_path), provider=provider)
    monkeypatch.setattr(service, "_resolve_provider", _forbidden)
    monkeypatch.setattr(service, "_get_pipeline", _forbidden)
    result = await service.search("query", "unselected-library", rewrite=True)
    assert result["error_type"] == "selected_reading_requires_explicit_files"
    assert result["sources"] == []
    assert result["embedding_used"] is False


@pytest.mark.parametrize("operation", ["initialize", "add_documents"])
@pytest.mark.asyncio
async def test_indexing_gate_does_not_call_pipeline(tmp_path, monkeypatch, operation):
    monkeypatch.setenv("DEEPTUTOR_SELECTED_READING", "1")
    service = RAGService(kb_base_dir=str(tmp_path))
    monkeypatch.setattr(service, "_resolve_provider", _forbidden)
    monkeypatch.setattr(service, "_get_pipeline", _forbidden)
    with pytest.raises(ValueError, match="明确选择"):
        await getattr(service, operation)("kb", ["private.pdf"])


@pytest.mark.parametrize(
    "selectors",
    [
        {},
        {"source_path": "not-selected.pdf", "page": 1},
        {"asset_id": "forged", "figure": "Figure 1"},
        {"document_keys": ["not-selected.md"], "_selected_reading_scope": {"kb": ["secret"]}},
    ],
)
@pytest.mark.asyncio
async def test_builtin_visual_and_model_authored_scope_cannot_bypass(monkeypatch, selectors):
    monkeypatch.setenv("DEEPTUTOR_SELECTED_READING", "1")
    from deeptutor.services.rag import source_visuals
    from deeptutor.tools import rag_tool

    monkeypatch.setattr(source_visuals, "retrieve_visual", _forbidden)
    monkeypatch.setattr(rag_tool, "rag_search", _forbidden)
    result = await RAGTool().execute(query="show Figure 1", kb_name="kb", **selectors)
    assert result.success is False
    assert result.sources == []
    assert result.model_message is None
    assert result.metadata["error_type"] == "selected_reading_requires_explicit_files"


def test_flag_is_explicit_and_opt_in(monkeypatch):
    monkeypatch.delenv("DEEPTUTOR_SELECTED_READING", raising=False)
    assert selected_reading_enabled() is False
    monkeypatch.setenv("DEEPTUTOR_SELECTED_READING", "true")
    assert selected_reading_enabled() is False
    monkeypatch.setenv("DEEPTUTOR_SELECTED_READING", "1")
    assert selected_reading_enabled() is True


@pytest.mark.asyncio
async def test_read_source_refresh_replaces_stale_scope_before_lookup():
    async def refresh():
        return {"ft-A": "current A"}

    result = await ReadSourceTool().execute(
        source_id="ft-B",
        source_index={"ft-B": "old B"},
        _refresh_mastery_source_index=refresh,
        _mastery_source_context=True,
    )
    assert result.success is False
    assert "old B" not in result.content


@pytest.mark.asyncio
async def test_read_source_refresh_failure_does_not_fall_back():
    async def refresh():
        raise ValueError("original changed")

    result = await ReadSourceTool().execute(
        source_id="ft-A",
        source_index={"ft-A": "stale original"},
        _refresh_mastery_source_index=refresh,
        _mastery_source_context=True,
    )
    assert result.success is False
    assert "stale original" not in result.content
    assert "sources" not in result.public_result


@pytest.mark.asyncio
async def test_teaching_presentation_uses_only_server_verified_rows():
    calls = []

    async def present(source_id, purpose):
        calls.append((source_id, purpose))
        return [{"kind": "selected_text", "quote": "verified A"}]

    result = await ReadSourceTool().execute(
        source_id="ft-A",
        source_index={"ft-A": "complete current A"},
        presentation="teaching",
        _mastery_source_context=True,
        _present_selected_source=present,
    )
    assert result.success is True
    assert calls == [("ft-A", "teaching")]
    assert result.public_result["sources"] == [
        {"kind": "selected_text", "quote": "verified A", "presentation": "teaching"}
    ]


@pytest.mark.asyncio
async def test_rejected_presentation_emits_no_public_citation():
    async def present(*args):
        raise ValueError("pending independent question blocks revealing the answer")

    result = await ReadSourceTool().execute(
        source_id="ft-A",
        source_index={"ft-A": "private current A"},
        presentation="reveal",
        _mastery_source_context=True,
        _present_selected_source=present,
    )
    assert result.success is False
    assert "sources" not in result.public_result
