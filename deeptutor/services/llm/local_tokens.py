"""Count tokens from verified local data, with a deterministic offline fallback."""

from __future__ import annotations

from base64 import b64decode
from collections.abc import Sequence
from functools import lru_cache
import hashlib
from importlib.metadata import PackageNotFoundError, distribution
import os
from pathlib import Path
import re
from tempfile import gettempdir
from typing import Protocol


class LocalEncoding(Protocol):
    name: str

    def encode(self, text: str) -> Sequence[object]: ...


# Public tiktoken 0.12 vocabulary hashes and ordinary-text patterns. Read the
# verified bytes directly: tiktoken's cache loader downloads on cache misses.
_BPE = {
    "cl100k_base": (
        "9b5ad71b2ce5302211f9c61530b329a4922fc6a4",  # pragma: allowlist secret
        "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7",  # pragma: allowlist secret
        r"'(?i:[sdmt]|ll|ve|re)|[^\r\n\p{L}\p{N}]?+\p{L}++|\p{N}{1,3}+| ?[^\s\p{L}\p{N}]++[\r\n]*+|\s++$|\s*[\r\n]|\s+(?!\S)|\s",
    ),
    "o200k_base": (
        "fb374d419588a4632f3f557e76b4b70aebbca790",  # pragma: allowlist secret
        "446a9538cb6c348e3516120d7c08b09f57c36495e2acfffe59a5bf8b0cfb1a2d",  # pragma: allowlist secret
        "|".join(
            (
                r"[^\r\n\p{L}\p{N}]?[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]*[\p{Ll}\p{Lm}\p{Lo}\p{M}]+(?i:'s|'t|'re|'ve|'m|'ll|'d)?",
                r"[^\r\n\p{L}\p{N}]?[\p{Lu}\p{Lt}\p{Lm}\p{Lo}\p{M}]+[\p{Ll}\p{Lm}\p{Lo}\p{M}]*(?i:'s|'t|'re|'ve|'m|'ll|'d)?",
                r"\p{N}{1,3}",
                r" ?[^\s\p{L}\p{N}]+[\r\n/]*",
                r"\s*[\r\n]+",
                r"\s+(?!\S)",
                r"\s+",
            )
        ),
    ),
}
_MAX_VOCAB_BYTES = 4_000_000
# Keep short English words together and account separately for numbers, symbols
# and non-ASCII text. Pure chars/4 underestimates multilingual and numeric work.
_APPROXIMATE_PIECES = re.compile(
    r"[A-Za-z]{1,6}|[0-9]{1,3}|[^\sA-Za-z0-9]|[^\S\r\n]{4,}|[\r\n]{2,}"
)


class _EstimatedEncoding:
    name = "heuristic"

    def encode(self, text: str) -> range:
        return range(estimate_tokens(text))


def estimate_tokens(text: str) -> int:
    if not text:
        return 0
    return max(1, len(text) // 6, sum(1 for _ in _APPROXIMATE_PIECES.finditer(text)))


@lru_cache(maxsize=1)
def _bundled_cache() -> Path | None:
    # LlamaIndex already ships both licensed vocabularies inside its wheel.
    # Discover them as files without importing LlamaIndex.
    try:
        return Path(
            distribution("llama-index-core").locate_file("llama_index/core/_static/tiktoken_cache")
        )
    except PackageNotFoundError:
        return None


@lru_cache(maxsize=8)
def _load_encoding(name: str, locations: tuple[Path, ...]) -> LocalEncoding | None:
    filename, expected_hash, pattern = _BPE[name]
    for location in locations:
        path = location / filename
        if not path.is_file():
            continue
        try:
            with path.open("rb") as stream:
                data = stream.read(_MAX_VOCAB_BYTES + 1)
            if len(data) > _MAX_VOCAB_BYTES or hashlib.sha256(data).hexdigest() != expected_hash:
                continue
            import tiktoken

            return tiktoken.Encoding(
                name,
                pat_str=pattern,
                mergeable_ranks={
                    b64decode(token): int(rank)
                    for token, rank in (line.split() for line in data.splitlines() if line)
                },
                special_tokens={},
            )
        except (OSError, ImportError, ValueError):
            continue
    return None


def local_encoding(*, model: str | None = None) -> LocalEncoding:
    """Return a local BPE encoding when its vocabulary is present and intact."""
    requested = "cl100k_base"
    if model:
        try:
            from tiktoken.model import encoding_name_for_model

            requested = encoding_name_for_model(model)
        except (ImportError, KeyError):
            pass
    raw_cache = os.environ.get("TIKTOKEN_CACHE_DIR", os.environ.get("DATA_GYM_CACHE_DIR"))
    explicit_cache = Path(raw_cache) if raw_cache else None
    fallback_cache = Path(gettempdir()) / "data-gym-cache" if raw_cache is None else None
    locations = tuple(
        path for path in (explicit_cache, _bundled_cache(), fallback_cache) if path is not None
    )
    if requested == "o200k_harmony":
        requested = "o200k_base"
    if requested == "o200k_base":
        if encoding := _load_encoding(requested, locations):
            return encoding
    return _load_encoding("cl100k_base", locations) or _EstimatedEncoding()


def llamaindex_tokens(text: str) -> list[object]:
    """LlamaIndex uses the length of these tokens for history and chunking."""
    return list(local_encoding().encode(text))
