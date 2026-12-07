"""The learning records that live in the account's conversation database.

Courseware sits in files, so :mod:`deeptutor.services.learning_data` can count and
remove it by walking the workspace. The rest of what a student produced —
conversations, the review schedule built from their practice, and the learner
profile they filled in — lives in ``chat_history.db`` and in the account record.
This module owns those, with the same contract: count first, delete second, and
never report a row as removed that is still there.

It takes an explicit database path and username so the caller — the request that
already resolved "whose data is this" — decides the account, rather than this
module guessing from process state.
"""

from __future__ import annotations

from contextlib import closing, contextmanager
from pathlib import Path
import sqlite3
from typing import Iterable

SURFACE_CONVERSATIONS = "conversations"
SURFACE_PRACTICE_REVIEW = "practice_review"
SURFACE_LEARNER_PROFILE = "learner_profile"

#: Ordered the way the deletion runs: conversations first (they reference turns
#: and messages), then the review schedule, then the profile.
RECORD_SURFACES: tuple[str, ...] = (
    SURFACE_CONVERSATIONS,
    SURFACE_PRACTICE_REVIEW,
    SURFACE_LEARNER_PROFILE,
)

_CONVERSATION_TABLES = ("turn_events", "turns", "turn_submissions", "messages", "sessions")
_PRACTICE_TABLES = ("practice_review_events", "practice_review_state")


@contextmanager
def _connect(db_path: Path, *, writable: bool = False):
    uri = f"{db_path.absolute().as_uri()}?mode={'rw' if writable else 'ro'}"
    with closing(sqlite3.connect(uri, uri=True, timeout=5)) as connection:
        connection.row_factory = sqlite3.Row
        if writable:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA synchronous=NORMAL")
        with connection:
            yield connection


def _table_exists(connection: sqlite3.Connection, name: str) -> bool:
    row = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)
    ).fetchone()
    return row is not None


def _count(connection: sqlite3.Connection, table: str) -> int:
    if not _table_exists(connection, table):
        return 0
    row = connection.execute(f"SELECT COUNT(*) AS total FROM {table}").fetchone()
    return int(row["total"] or 0) if row is not None else 0


def record_counts(db_path: Path | str | None) -> dict[str, int]:
    """How many rows each record surface holds for this account.

    A missing database is not an error: an account that never opened a
    conversation has nothing stored, which is exactly what it reports.
    """
    counts = {SURFACE_CONVERSATIONS: 0, SURFACE_PRACTICE_REVIEW: 0}
    path = Path(db_path) if db_path else None
    if path is None or not path.is_file():
        return counts
    with _connect(path) as connection:
        counts[SURFACE_CONVERSATIONS] = _count(connection, "sessions")
        counts[SURFACE_PRACTICE_REVIEW] = _count(connection, "practice_review_state")
    return counts


def conversation_rows(db_path: Path | str | None) -> dict[str, int]:
    """Per-table row counts, for the receipt that says what actually went."""
    path = Path(db_path) if db_path else None
    rows = {table: 0 for table in _CONVERSATION_TABLES}
    if path is None or not path.is_file():
        return rows
    with _connect(path) as connection:
        for table in _CONVERSATION_TABLES:
            rows[table] = _count(connection, table)
    return rows


def running_turn_ids(db_path: Path | str | None) -> list[str]:
    """Turns still writing. Conversations cannot go while one of them is live."""
    path = Path(db_path) if db_path else None
    if path is None or not path.is_file():
        return []
    with _connect(path) as connection:
        if not _table_exists(connection, "turns"):
            return []
        rows = connection.execute(
            "SELECT id FROM turns WHERE status = 'running' ORDER BY created_at"
        ).fetchall()
    return [str(row["id"]) for row in rows]


def delete_conversations(db_path: Path | str | None) -> dict[str, int]:
    """Remove every conversation row, children first, in one transaction."""
    path = Path(db_path) if db_path else None
    if path is None or not path.is_file():
        return {"sessions": 0}
    removed: dict[str, int] = {}
    with _connect(path, writable=True) as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            for table in _CONVERSATION_TABLES:
                if not _table_exists(connection, table):
                    continue
                removed[table] = connection.execute(
                    f"DELETE FROM {table}"  # nosec B608 - table names are literals above
                ).rowcount
            connection.commit()
        except Exception:
            connection.rollback()
            raise
    return removed


def delete_practice_review(db_path: Path | str | None) -> dict[str, int]:
    """Remove the review schedule built from practice, keeping the notebook."""
    path = Path(db_path) if db_path else None
    if path is None or not path.is_file():
        return {"practice_review_state": 0}
    removed: dict[str, int] = {}
    with _connect(path, writable=True) as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            for table in _PRACTICE_TABLES:
                if not _table_exists(connection, table):
                    continue
                removed[table] = connection.execute(
                    f"DELETE FROM {table}"  # nosec B608 - table names are literals above
                ).rowcount
            connection.commit()
        except Exception:
            connection.rollback()
            raise
    return removed


def _sum_rows(values: Iterable[int]) -> int:
    return sum(int(value or 0) for value in values)


__all__ = [
    "RECORD_SURFACES",
    "SURFACE_CONVERSATIONS",
    "SURFACE_LEARNER_PROFILE",
    "SURFACE_PRACTICE_REVIEW",
    "conversation_rows",
    "delete_conversations",
    "delete_practice_review",
    "record_counts",
    "running_turn_ids",
]
