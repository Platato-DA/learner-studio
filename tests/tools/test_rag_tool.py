# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Factory + tool-wrapper layer tests (llamaindex-only)."""

from __future__ import annotations

import importlib
import importlib.util

import pytest

from deeptutor.services.rag import factory as factory_module
from deeptutor.services.rag.factory import (
    DEFAULT_PROVIDER,
    get_pipeline,
    list_pipelines,
    llamaindex_available,
    normalize_provider_name,
    pageindex_available,
    require_pipeline_dependency,
)
from deeptutor.tools.rag_tool import (
    RAGService,
    get_available_providers,
    get_current_provider,
)


class TestNormalizeProviderName:
    """`normalize_provider_name` is now a stub: every input collapses to llamaindex."""

    @pytest.mark.parametrize(
        "value",
        [
            None,
            "",
            "  ",
            "llamaindex",
            "LlamaIndex",
            "raganything",
            "raganything_docling",
            "totally_unknown_xyz",
        ],
    )
    def test_collapses_to_default(self, value) -> None:
        assert normalize_provider_name(value) == DEFAULT_PROVIDER


class TestPipelineFactory:
    def test_list_pipelines_includes_pageindex(self) -> None:
        pipelines = list_pipelines()
        assert isinstance(pipelines, list)
        assert {p["id"] for p in pipelines} == {
            DEFAULT_PROVIDER,
            "pageindex",
            "pageindex-oss",
            "graphrag",
            "lightrag",
            "lightrag-server",
            "ima",
            "weknora",
        }

    def test_get_pipeline_returns_singleton(self) -> None:
        if not llamaindex_available():
            pytest.skip("LlamaIndex optional dependency missing")
        first = get_pipeline()
        second = get_pipeline()
        assert first is second

    def test_get_pipeline_collapses_unknown_to_default_singleton(self) -> None:
        """Unknown / legacy provider names resolve to the default pipeline."""
        if not llamaindex_available():
            pytest.skip("LlamaIndex optional dependency missing")
        a = get_pipeline("llamaindex")
        b = get_pipeline("raganything")  # legacy string → default
        c = get_pipeline("nonexistent_xyz")
        assert a is b is c

    def test_get_pipeline_dispatches_known_provider(self) -> None:
        """A real provider name builds its own pipeline (not the default)."""
        pipe = get_pipeline("lightrag", kb_base_dir="/tmp/kb-test")
        assert type(pipe).__name__ == "LightRagPipeline"


class TestOptionalDependencyGates:
    """The opt-in retrieval extras drive picker readiness and clear errors."""

    def test_require_pipeline_dependency_accepts_installed_llamaindex(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(factory_module, "llamaindex_available", lambda: True)
        require_pipeline_dependency(DEFAULT_PROVIDER)

    def test_require_pipeline_dependency_missing_llamaindex_names_the_extra(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(factory_module, "llamaindex_available", lambda: False)
        with pytest.raises(RuntimeError, match=r"learner-studio\[rag-vector\]"):
            require_pipeline_dependency(DEFAULT_PROVIDER)

    @pytest.mark.parametrize("provider", ["pageindex", "pageindex-oss"])
    def test_require_pipeline_dependency_missing_pageindex_names_the_extra(
        self, monkeypatch: pytest.MonkeyPatch, provider: str
    ) -> None:
        monkeypatch.setattr(factory_module, "pageindex_available", lambda: False)
        with pytest.raises(RuntimeError, match=r"learner-studio\[rag-pageindex\]"):
            require_pipeline_dependency(provider)

    @pytest.mark.parametrize(
        "provider", ["graphrag", "lightrag", "lightrag-server", "ima", "weknora", "kiwix"]
    )
    def test_require_pipeline_dependency_leaves_other_providers_alone(
        self, monkeypatch: pytest.MonkeyPatch, provider: str
    ) -> None:
        # graphrag/lightrag report their own optional-dependency state, and the
        # remote providers are thin HTTP clients with nothing to install.
        monkeypatch.setattr(factory_module, "llamaindex_available", lambda: False)
        monkeypatch.setattr(factory_module, "pageindex_available", lambda: False)
        require_pipeline_dependency(provider)

    def test_get_pipeline_surfaces_the_install_hint_before_importing(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path
    ) -> None:
        """A fast-install user must get the extras hint, not a ModuleNotFoundError."""
        monkeypatch.setattr(factory_module, "llamaindex_available", lambda: False)
        with pytest.raises(RuntimeError, match=r"learner-studio\[rag-vector\]"):
            get_pipeline("llamaindex", kb_base_dir=str(tmp_path))

    def test_llamaindex_picker_entry_unconfigured_with_extra_hint_when_missing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(factory_module, "llamaindex_available", lambda: False)
        entry = next(p for p in list_pipelines() if p["id"] == DEFAULT_PROVIDER)
        assert entry["configured"] is False
        assert "rag-vector" in entry["description"]

    def test_llamaindex_picker_entry_configured_when_installed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(factory_module, "llamaindex_available", lambda: True)
        entry = next(p for p in list_pipelines() if p["id"] == DEFAULT_PROVIDER)
        assert entry["configured"] is True

    def test_pageindex_cloud_not_configured_without_sdk_even_when_keyed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        config_module = importlib.import_module("deeptutor.services.rag.pipelines.pageindex.config")
        monkeypatch.setattr(config_module, "is_pageindex_configured", lambda: True)
        monkeypatch.setattr(factory_module, "pageindex_available", lambda: False)
        entry = next(p for p in list_pipelines() if p["id"] == "pageindex")
        assert entry["configured"] is False

    def test_pageindex_cloud_configured_when_keyed_and_sdk_present(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        config_module = importlib.import_module("deeptutor.services.rag.pipelines.pageindex.config")
        monkeypatch.setattr(config_module, "is_pageindex_configured", lambda: True)
        monkeypatch.setattr(factory_module, "pageindex_available", lambda: True)
        entry = next(p for p in list_pipelines() if p["id"] == "pageindex")
        assert entry["configured"] is True

    def test_pageindex_oss_readiness_reason_names_the_extra_when_sdk_missing(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(factory_module, "pageindex_available", lambda: False)
        entry = next(p for p in list_pipelines() if p["id"] == "pageindex-oss")
        assert entry["configured"] is False
        assert "rag-pageindex" in entry["readiness_reason"]

    def test_pageindex_oss_configured_when_sdk_and_llm_present(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        client_module = importlib.import_module("deeptutor.services.rag.pipelines.pageindex.client")
        monkeypatch.setattr(factory_module, "pageindex_available", lambda: True)
        monkeypatch.setattr(client_module, "resolve_oss_sdk_config", lambda: ("model", {}))
        entry = next(p for p in list_pipelines() if p["id"] == "pageindex-oss")
        assert entry["configured"] is True
        assert entry["readiness_reason"] == ""

    def test_availability_helpers_follow_find_spec(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The helpers must answer from module resolution, not a stale constant."""
        real_find_spec = importlib.util.find_spec
        watched = {"llama_index", "pageindex"}

        def hiding(name, *args, **kwargs):
            if name in watched:
                return None
            return real_find_spec(name, *args, **kwargs)

        monkeypatch.setattr(importlib.util, "find_spec", hiding)
        assert llamaindex_available() is False
        assert pageindex_available() is False

        def present(name, *args, **kwargs):
            if name in watched:
                return object()  # any non-None spec counts as installed
            return real_find_spec(name, *args, **kwargs)

        monkeypatch.setattr(importlib.util, "find_spec", present)
        assert llamaindex_available() is True
        assert pageindex_available() is True


class TestRAGServiceClassHelpers:
    def test_list_providers_includes_pageindex(self) -> None:
        providers = RAGService.list_providers()
        assert {p["id"] for p in providers} == {
            DEFAULT_PROVIDER,
            "pageindex",
            "pageindex-oss",
            "graphrag",
            "lightrag",
            "lightrag-server",
            "ima",
            "weknora",
        }

    def test_has_provider_default_true(self) -> None:
        assert RAGService.has_provider(DEFAULT_PROVIDER) is True

    def test_has_provider_unknown_false(self) -> None:
        assert RAGService.has_provider("nonexistent") is False
        assert RAGService.has_provider("") is False

    def test_get_current_provider_collapses_unknown_env(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("RAG_PROVIDER", "raganything")  # unknown → default
        assert get_current_provider() == DEFAULT_PROVIDER
        monkeypatch.delenv("RAG_PROVIDER", raising=False)
        assert get_current_provider() == DEFAULT_PROVIDER


class TestToolLayerExports:
    def test_get_available_providers_matches_class_method(self) -> None:
        assert get_available_providers() == RAGService.list_providers()

    def test_rag_search_requires_kb_name(self) -> None:
        import asyncio

        from deeptutor.tools.rag_tool import rag_search

        with pytest.raises(ValueError, match="kb_name"):
            asyncio.run(rag_search(query="hi", kb_name=""))

    def test_rag_search_requires_query(self) -> None:
        import asyncio

        from deeptutor.tools.rag_tool import rag_search

        with pytest.raises(ValueError, match="non-empty"):
            asyncio.run(rag_search(query="", kb_name="any"))
