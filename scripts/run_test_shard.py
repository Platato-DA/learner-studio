#!/usr/bin/env python3
"""Run one deterministic, size-balanced shard of the repository test suite."""

from __future__ import annotations

import argparse
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
TEST_ROOTS = (ROOT / "tests", ROOT / "deeptutor" / "learning" / "tests")


def discover_test_files() -> list[Path]:
    """Return every pytest file in the same roots as the CI test command."""
    files: list[Path] = []
    for root in TEST_ROOTS:
        files.extend(root.rglob("test_*.py"))
    return sorted(files, key=lambda path: path.as_posix())


def assign_shards(files: list[Path], shard_count: int) -> list[list[Path]]:
    """Assign each file exactly once, greedily balancing file size.

    File size is only a proxy for runtime, but it keeps the shards deterministic
    without adding a pytest plugin or hard-coding a directory split that new
    tests can accidentally escape.
    """
    if shard_count < 1:
        raise ValueError("shard count must be positive")
    shards: list[list[Path]] = [[] for _ in range(shard_count)]
    weights = [0] * shard_count
    sized = []
    for path in files:
        sized.append((path.stat().st_size, path.as_posix(), path))
    for size, _, path in sorted(sized, reverse=True):
        index = min(range(shard_count), key=lambda candidate: (weights[candidate], candidate))
        shards[index].append(path)
        weights[index] += size
    return [sorted(shard, key=lambda path: path.as_posix()) for shard in shards]


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--shard", type=int, required=True, help="one-based shard number to run")
    result.add_argument("--shards", type=int, default=4, help="total number of shards")
    result.add_argument(
        "--list",
        action="store_true",
        help="print the files in this shard instead of running pytest",
    )
    return result


def main(argv: list[str] | None = None) -> int:
    arguments, pytest_args = parser().parse_known_args(argv)
    if pytest_args and pytest_args[0] == "--":
        pytest_args = pytest_args[1:]
    if not 1 <= arguments.shard <= arguments.shards:
        raise SystemExit(f"Shard must be between 1 and {arguments.shards}: {arguments.shard}")

    files = discover_test_files()
    shard = assign_shards(files, arguments.shards)[arguments.shard - 1]
    if not shard:
        raise SystemExit(f"Shard {arguments.shard}/{arguments.shards} is empty")
    relative = [path.relative_to(ROOT).as_posix() for path in shard]
    if arguments.list:
        print("\n".join(relative))
        return 0

    total_bytes = sum(path.stat().st_size for path in shard)
    print(
        f"Running pytest shard {arguments.shard}/{arguments.shards}: "
        f"{len(shard)} files, {total_bytes} bytes",
        flush=True,
    )
    command = [sys.executable, "-m", "pytest", "-q", *pytest_args, *relative]
    return subprocess.call(command, cwd=ROOT)


if __name__ == "__main__":
    raise SystemExit(main())
