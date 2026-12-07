"""Tests for deterministic CI test sharding."""

from __future__ import annotations

from pathlib import Path

import pytest

from scripts.run_test_shard import assign_shards, discover_test_files


def test_assign_shards_covers_every_file_exactly_once(tmp_path: Path) -> None:
    files = []
    for index, size in enumerate((100, 90, 80, 70, 60, 50, 40, 30, 20, 10)):
        path = tmp_path / f"test_{index}.py"
        path.write_bytes(b"x" * size)
        files.append(path)

    shards = assign_shards(files, 3)

    assert sorted(path for shard in shards for path in shard) == sorted(files)
    weights = [sum(path.stat().st_size for path in shard) for shard in shards]
    assert max(weights) - min(weights) <= 100


def test_assign_shards_rejects_an_empty_shard_count(tmp_path: Path) -> None:
    path = tmp_path / "test_example.py"
    path.write_text("", encoding="utf-8")

    with pytest.raises(ValueError, match="positive"):
        assign_shards([path], 0)


def test_repository_shards_cover_the_pytest_roots_exactly_once() -> None:
    files = discover_test_files()
    shards = assign_shards(files, 4)

    assert files
    assert sorted(path for shard in shards for path in shard) == files
