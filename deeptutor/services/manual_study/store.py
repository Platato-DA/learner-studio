"""SQLite practice snapshots. This store never imports a model or mastery service."""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
import time
from uuid import uuid4

from deeptutor.services.study_backup.locking import study_data_lock

from .models import REVIEW_SECONDS, AttemptRequest, ExercisePatch, StudyLinks, day_bounds


class ManualStudyConflict(ValueError):
    pass


class ManualStudyNotFound(LookupError):
    pass


ATTEMPT_FIELDS = (
    "id",
    "exercise_id",
    "revision",
    "topic",
    "question",
    "answer",
    "reflection",
    "rating",
    "created_at",
    "due_at",
    "source",
)


class ManualStudyStore:
    def __init__(self, path: Path):
        self.path = Path(path).resolve()

    @staticmethod
    def _prepare_schema(db: sqlite3.Connection) -> None:
        # All writers hold the same workspace lock. Publish both tables and the
        # legacy columns together so a concurrent reader sees one schema.
        db.execute("PRAGMA journal_mode=WAL")
        exercise_columns = {row[1] for row in db.execute("PRAGMA table_info(exercises)")}
        attempt_columns = {row[1] for row in db.execute("PRAGMA table_info(attempts)")}
        if {"status", "metadata"} <= exercise_columns and "metadata" in attempt_columns:
            return
        db.executescript("""
                BEGIN IMMEDIATE;
                CREATE TABLE IF NOT EXISTS exercises (
                    id TEXT PRIMARY KEY, topic TEXT NOT NULL, question TEXT NOT NULL,
                    revision INTEGER NOT NULL, due_at REAL NOT NULL,
                    last_attempt_id TEXT NOT NULL, attempt_count INTEGER NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS attempts (
                    id TEXT PRIMARY KEY, request_id TEXT NOT NULL UNIQUE,
                    payload_sha256 TEXT NOT NULL, exercise_id TEXT NOT NULL REFERENCES exercises(id),
                    revision INTEGER NOT NULL, topic TEXT NOT NULL, question TEXT NOT NULL,
                    answer TEXT NOT NULL, reflection TEXT NOT NULL, rating TEXT NOT NULL,
                    created_at REAL NOT NULL, due_at REAL NOT NULL,
                    source TEXT NOT NULL CHECK(source='self_assessment'),
                    exercise_snapshot TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS manual_attempt_exercise ON attempts(exercise_id,created_at);
                CREATE INDEX IF NOT EXISTS manual_exercise_due ON exercises(due_at);
            """)
        # Additive v2 migration: old attempt hashes and response snapshots
        # are retained byte-for-byte, so a v1 request can still replay.
        if "status" not in exercise_columns:
            db.execute("ALTER TABLE exercises ADD COLUMN status TEXT NOT NULL DEFAULT 'active'")
        if "metadata" not in exercise_columns:
            db.execute("ALTER TABLE exercises ADD COLUMN metadata TEXT NOT NULL DEFAULT '{}'")
        if "metadata" not in attempt_columns:
            db.execute("ALTER TABLE attempts ADD COLUMN metadata TEXT NOT NULL DEFAULT '{}'")
        db.commit()

    @contextmanager
    def _connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=5)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA synchronous=NORMAL")
            db.execute("PRAGMA foreign_keys=ON")
            self._prepare_schema(db)
            with db:
                yield db
        finally:
            db.close()

    @contextmanager
    def _read_connection(self):
        if not self.path.is_file():
            yield None
            return
        try:
            db = sqlite3.connect(f"{self.path.as_uri()}?mode=ro", uri=True, timeout=5)
        except sqlite3.OperationalError:
            if self.path.exists():
                raise
            yield None
            return
        try:
            db.row_factory = sqlite3.Row
            db.execute("BEGIN")
            # A first writer may have created the file but not committed its tables.
            exists = db.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='exercises'"
            ).fetchone()
            yield db if exists else None
        finally:
            db.close()

    @staticmethod
    def _attempt(row):
        return {**{name: row[name] for name in ATTEMPT_FIELDS}, **ManualStudyStore._links(row)}

    @staticmethod
    def _links(row):
        metadata = json.loads(row["metadata"]) if "metadata" in row.keys() else {}
        return StudyLinks.model_validate(metadata).model_dump(mode="json", exclude_none=True)

    @staticmethod
    def _exercise(row):
        item = {
            key: row[key]
            for key in (
                "id",
                "topic",
                "question",
                "revision",
                "due_at",
                "last_attempt_id",
                "attempt_count",
                "updated_at",
            )
        }
        item["status"] = row["status"] if "status" in row.keys() else "active"
        return item | ManualStudyStore._links(row)

    def submit(self, request: AttemptRequest, *, now: float | None = None) -> dict:
        request = AttemptRequest.model_validate(request)
        payload = request.model_dump(mode="json", exclude={"request_id"}, exclude_none=True)
        # v1 included exercise_id/expected_revision as explicit nulls.
        payload.setdefault("exercise_id", None)
        payload.setdefault("expected_revision", None)
        fingerprint = hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        request_id = str(request.request_id)
        with study_data_lock(self.path.parent.parent), self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            prior = db.execute(
                "SELECT * FROM attempts WHERE request_id=?", (request_id,)
            ).fetchone()
            if prior is not None:
                if prior["payload_sha256"] != fingerprint:
                    raise ManualStudyConflict("This request ID belongs to different content.")
                return {
                    "attempt": self._attempt(prior),
                    "exercise": json.loads(prior["exercise_snapshot"]),
                    "replayed": True,
                }
            links = {}
            if request.exercise_id:
                exercise_id = str(request.exercise_id)
                row = db.execute("SELECT * FROM exercises WHERE id=?", (exercise_id,)).fetchone()
                if row is None:
                    raise ManualStudyNotFound("Exercise not found in this workspace.")
                if row["revision"] != request.expected_revision:
                    raise ManualStudyConflict("The exercise changed. Reload it before saving.")
                if row["status"] != "active":
                    raise ManualStudyConflict("Restore this exercise to active before answering.")
                revision, count = row["revision"] + 1, row["attempt_count"] + 1
                links = self._links(row)
            else:
                exercise_id, revision, count = str(uuid4()), 1, 1
            explicit_links = {
                key: payload[key] for key in StudyLinks.model_fields if key in payload
            }
            if explicit_links:
                from .relations import validate_links

                validate_links(
                    {
                        key: value
                        for key, value in explicit_links.items()
                        if value != links.get(key, [])
                    },
                    store=self,
                )
            links = StudyLinks.model_validate({**links, **explicit_links}).model_dump(
                mode="json", exclude_none=True
            )
            created = time.time() if now is None else now
            attempt_id = str(uuid4())
            due = created + REVIEW_SECONDS[request.rating]
            exercise = {
                "id": exercise_id,
                "topic": request.topic,
                "question": request.question,
                "revision": revision,
                "due_at": due,
                "last_attempt_id": attempt_id,
                "attempt_count": count,
                "updated_at": created,
                "status": "active",
                **links,
            }
            db.execute(
                "INSERT INTO exercises(id,topic,question,revision,due_at,last_attempt_id,attempt_count,updated_at,status,metadata) VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET "
                "topic=excluded.topic,question=excluded.question,revision=excluded.revision,"
                "due_at=excluded.due_at,last_attempt_id=excluded.last_attempt_id,"
                "attempt_count=excluded.attempt_count,updated_at=excluded.updated_at,metadata=excluded.metadata",
                (
                    exercise_id,
                    request.topic,
                    request.question,
                    revision,
                    due,
                    attempt_id,
                    count,
                    created,
                    "active",
                    json.dumps(links, ensure_ascii=False),
                ),
            )
            attempt = {
                "id": attempt_id,
                "exercise_id": exercise_id,
                "revision": revision,
                "topic": request.topic,
                "question": request.question,
                "answer": request.answer,
                "reflection": request.reflection,
                "rating": request.rating,
                "created_at": created,
                "due_at": due,
                "source": "self_assessment",
                **links,
            }
            db.execute(
                "INSERT INTO attempts(id,request_id,payload_sha256,exercise_id,revision,topic,question,answer,reflection,rating,created_at,due_at,source,exercise_snapshot,metadata) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    attempt_id,
                    request_id,
                    fingerprint,
                    exercise_id,
                    revision,
                    request.topic,
                    request.question,
                    request.answer,
                    request.reflection,
                    request.rating,
                    created,
                    due,
                    "self_assessment",
                    json.dumps(exercise, ensure_ascii=False),
                    json.dumps(links, ensure_ascii=False),
                ),
            )
            return {"attempt": attempt, "exercise": exercise, "replayed": False}

    def exercise(self, exercise_id: str) -> dict:
        with self._read_connection() as db:
            row = (
                None
                if db is None
                else db.execute(
                    "SELECT * FROM exercises WHERE id=?", (str(exercise_id),)
                ).fetchone()
            )
        if row is None:
            raise ManualStudyNotFound("Exercise not found in this workspace.")
        return self._exercise(row)

    def patch(self, exercise_id: str, request: ExercisePatch, *, now: float | None = None) -> dict:
        request = ExercisePatch.model_validate(request)
        changes = request.model_dump(
            mode="json", exclude_unset=True, exclude={"expected_revision"}, exclude_none=True
        )
        if not changes:
            raise ValueError("Choose a status or relationship to change.")
        with study_data_lock(self.path.parent.parent), self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM exercises WHERE id=?", (str(exercise_id),)).fetchone()
            if row is None:
                raise ManualStudyNotFound("Exercise not found in this workspace.")
            if row["revision"] != request.expected_revision:
                raise ManualStudyConflict("The exercise changed. Reload it before saving.")
            from .relations import validate_links

            previous_links = self._links(row)
            validate_links(
                {
                    key: value
                    for key, value in changes.items()
                    if value != previous_links.get(key, [])
                },
                store=self,
            )
            links = {
                **self._links(row),
                **{key: value for key, value in changes.items() if key in StudyLinks.model_fields},
            }
            updated = time.time() if now is None else now
            db.execute(
                "UPDATE exercises SET status=?,metadata=?,revision=revision+1,updated_at=? WHERE id=?",
                (
                    changes.get("status", row["status"]),
                    json.dumps(links, ensure_ascii=False),
                    updated,
                    str(exercise_id),
                ),
            )
            result = db.execute(
                "SELECT * FROM exercises WHERE id=?", (str(exercise_id),)
            ).fetchone()
            return self._exercise(result)

    def exercises(
        self,
        *,
        q: str = "",
        topic: str = "",
        tags: list[str] | None = None,
        status: str = "all",
        include_archived: bool = False,
        limit: int = 20,
        offset: int = 0,
        now: float | None = None,
    ) -> dict:
        if status not in {"active", "due", "paused", "archived", "all"}:
            raise ValueError("Invalid exercise status.")
        if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
            raise ValueError("Invalid page bounds.")
        current = time.time() if now is None else now
        with self._read_connection() as db:
            if db is None:
                return {"items": [], "total": 0}
            rows = db.execute(
                "SELECT * FROM exercises ORDER BY "
                + ("due_at,id" if status == "due" else "updated_at DESC,id")
            ).fetchall()
        items = [self._exercise(row) for row in rows]
        items = [
            row
            for row in items
            if (
                (status == "all" and (include_archived or row["status"] != "archived"))
                or row["status"] == status
                or (status == "due" and row["status"] == "active" and row["due_at"] <= current)
            )
            and (not topic or row["topic"] == topic)
            and all(tag in row["tags"] for tag in (tags or []))
            and (
                not q
                or q.casefold()
                in (row["question"] + "\n" + row["topic"] + "\n" + " ".join(row["tags"])).casefold()
            )
        ]
        return {"items": items[offset : offset + limit], "total": len(items)}

    def attempt(self, attempt_id: str) -> dict:
        with self._read_connection() as db:
            row = (
                None
                if db is None
                else db.execute("SELECT * FROM attempts WHERE id=?", (str(attempt_id),)).fetchone()
            )
        if row is None:
            raise ManualStudyNotFound("Attempt not found in this workspace.")
        return self._attempt(row)

    def attempts(self, exercise_id: str | None = None, *, limit: int = 20, offset: int = 0) -> dict:
        if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
            raise ValueError("Invalid page bounds.")
        where, parameters = (
            (" WHERE exercise_id=?", [str(exercise_id)]) if exercise_id else ("", [])
        )
        with self._read_connection() as db:
            if db is None:
                return {"items": [], "total": 0}
            total = db.execute("SELECT COUNT(*) FROM attempts" + where, parameters).fetchone()[0]
            rows = db.execute(
                "SELECT * FROM attempts"
                + where
                + " ORDER BY created_at DESC,rowid DESC LIMIT ? OFFSET ?",
                [*parameters, limit, offset],
            ).fetchall()
        return {"items": [self._attempt(row) for row in rows], "total": total}

    def summary(self, timezone: str = "America/New_York", *, now: float | None = None) -> dict:
        current = time.time() if now is None else now
        start, end = day_bounds(current, timezone)
        attempts = exercises = today = due_count = 0
        due, recent = [], []
        with self._read_connection() as db:
            if db is not None:
                attempts = db.execute("SELECT COUNT(*) FROM attempts").fetchone()[0]
                exercises = db.execute("SELECT COUNT(*) FROM exercises").fetchone()[0]
                today = db.execute(
                    "SELECT COUNT(*) FROM attempts WHERE created_at>=? AND created_at<?",
                    (start, end),
                ).fetchone()[0]
                exercise_columns = {row[1] for row in db.execute("PRAGMA table_info(exercises)")}
                due_filter = "due_at<=?"
                if "status" in exercise_columns:
                    due_filter += " AND status='active'"
                due_count = db.execute(
                    "SELECT COUNT(*) FROM exercises WHERE " + due_filter, (current,)
                ).fetchone()[0]
                due = db.execute(
                    "SELECT * FROM exercises WHERE " + due_filter + " ORDER BY due_at,id LIMIT 20",
                    (current,),
                ).fetchall()
                attempt_columns = {row[1] for row in db.execute("PRAGMA table_info(attempts)")}
                fields = "id,exercise_id,revision,topic,question,rating,created_at,due_at,source"
                if "metadata" in attempt_columns:
                    fields += ",metadata"
                recent = db.execute(
                    "SELECT "
                    + fields
                    + " FROM attempts ORDER BY created_at DESC,rowid DESC LIMIT 10"
                ).fetchall()
        return {
            "stats": {
                "attempt_count": attempts,
                "exercise_count": exercises,
                "due_count": due_count,
                "notes_count": 0,
                "today_count": today,
            },
            "due": [self._exercise(row) for row in due],
            "recent_attempts": [
                {**{key: row[key] for key in row.keys() if key != "metadata"}, **self._links(row)}
                for row in recent
            ],
            "recent_notes": [],
        }


_instances: dict[str, ManualStudyStore] = {}
_instances_lock = threading.Lock()


def get_manual_study_store() -> ManualStudyStore:
    from deeptutor.services.path_service import get_path_service

    path = (
        get_path_service().get_workspace_dir() / "manual-study" / "manual-study.sqlite3"
    ).resolve()
    with _instances_lock:
        if str(path) not in _instances:
            _instances[str(path)] = ManualStudyStore(path)
        return _instances[str(path)]
