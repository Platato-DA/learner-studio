from pathlib import Path

import pytest

from deeptutor.agents.loop.context_budget import detect_counter_name
from deeptutor.services.llm import local_tokens
from deeptutor.services.session.context_builder import count_tokens
from deeptutor.tools.tex_chunker import TexChunker


@pytest.fixture
def network_forbidden(monkeypatch: pytest.MonkeyPatch) -> None:
    def unexpected(*_args, **_kwargs):
        pytest.fail("Tokenizer must never open a remote cache")

    monkeypatch.setattr("tiktoken.load.read_file_cached", unexpected)
    monkeypatch.setattr("requests.get", unexpected)


def test_vocabulary_from_installed_data_preserves_exact_counts(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, network_forbidden: None
) -> None:
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", str(tmp_path))
    assert detect_counter_name() == "cl100k_base"
    assert local_tokens.llamaindex_tokens("Hello, world!") == [9906, 11, 1917, 0]
    assert count_tokens("Hello, world!") == 4
    assert TexChunker("gpt-4o").encoder.name == "o200k_base"
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("corrupt", [False, True])
def test_missing_or_invalid_vocabulary_uses_offline_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, network_forbidden: None, corrupt: bool
) -> None:
    monkeypatch.setenv("TIKTOKEN_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(local_tokens, "_bundled_cache", lambda: None)
    cache = tmp_path / local_tokens._BPE["cl100k_base"][0]
    if corrupt:
        cache.write_bytes(b"not the published vocabulary")
    assert detect_counter_name() == "heuristic"
    assert count_tokens("") == 0
    assert count_tokens("beta " * 100) == 100
    assert count_tokens("w1 " * 100) == 200
    assert count_tokens("条件概率") == 4
    assert TexChunker("gpt-4o").encoder.name == "heuristic"
    assert len(local_tokens.llamaindex_tokens("条件概率")) == 4
    assert cache.exists() is corrupt
    if corrupt:
        assert cache.read_bytes() == b"not the published vocabulary"
