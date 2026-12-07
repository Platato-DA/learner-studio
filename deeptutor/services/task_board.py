# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Account-owned tasks, workspace projections and durable conversation links."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager, nullcontext
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
import threading
from typing import TYPE_CHECKING, Annotated, Literal
from uuid import NAMESPACE_URL, uuid4, uuid5
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

if TYPE_CHECKING:
    from deeptutor.multi_user.models import CurrentUser
    from deeptutor.services.path_service import PathService

from deeptutor.services.manual_study.models import SourceReference
from deeptutor.services.study_backup.locking import study_data_lock
from deeptutor.utils.secret_files import ensure_private_directory

TaskStatus = Literal["todo", "doing", "done"]
TaskKind = Literal["understand", "exam", "coursework", "idea"]
TaskLanguage = Literal["auto", "zh", "en"]
# A learner's declared help conditions, not a score or proof of mastery.
TaskEvidenceState = Literal["unverified", "assisted", "independent", "needs_review"]
TaskTitle = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
TaskNote = Annotated[str, StringConstraints(max_length=2000)]
TaskColor = Annotated[str, StringConstraints(pattern=r"^#[0-9a-fA-F]{6}$")]
TaskCourseId = Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)]
TaskNextAction = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]
TaskArtifact = Annotated[str, StringConstraints(max_length=80000)]
# ``agent_baseline`` is the generated skeleton a coursework draft starts from;
# it is neither the learner's writing nor a confirmed suggestion.
TaskArtifactOrigin = Literal["learner", "agent_confirmed", "legacy", "agent_baseline"]

#: The origin of a draft an agent proposed and a student accepted as a starting
#: point. It is written once per task and never overwritten: the student's own
#: edits land on ``learner`` versions above it, so the proposal stays readable
#: as the thing they started from.
AGENT_BASELINE_ORIGIN = "agent_baseline"


def _normalize_deadline(value: str | None, *, enforce_range: bool = True) -> str | None:
    if value is None:
        return None
    try:
        deadline = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError("Choose a valid deadline with its timezone.") from exc
    if deadline.tzinfo is None or deadline.utcoffset() is None:
        raise ValueError("A deadline must include its timezone.")
    if enforce_range and not 2000 <= deadline.year <= 2100:
        raise ValueError("Choose a deadline between 2000 and 2100.")
    try:
        return deadline.astimezone(timezone.utc).isoformat()
    except OverflowError as exc:
        raise ValueError("Choose a representable deadline.") from exc


class StatusColors(BaseModel):
    model_config = ConfigDict(extra="forbid")
    todo: TaskColor = "#2563eb"
    doing: TaskColor = "#a16207"
    done: TaskColor = "#15803d"


class CanvasPos(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    x: float
    y: float
    r: float = 0


class CreateCard(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: TaskTitle
    note: TaskNote = ""
    workspace_id: str | None = Field(default=None, max_length=200)
    kind: TaskKind = "understand"
    course_id: TaskCourseId = ""
    due_at: str | None = Field(default=None, max_length=100)
    next_action: TaskNextAction = ""
    artifact: TaskArtifact = ""
    explanation_language: TaskLanguage = "auto"
    output_language: TaskLanguage = "auto"
    evidence_state: TaskEvidenceState = "unverified"
    skipped: bool = False
    pos: CanvasPos | None = None

    _deadline = field_validator("due_at")(_normalize_deadline)


class UpdateCard(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: TaskTitle | None = None
    note: TaskNote | None = None
    status: TaskStatus | None = None
    archived: bool | None = None
    # None = unassigned; empty string = the default conversation workspace.
    workspace_id: str | None = Field(default=None, max_length=200)
    kind: TaskKind | None = None
    course_id: TaskCourseId | None = None
    due_at: str | None = Field(default=None, max_length=100)
    next_action: TaskNextAction | None = None
    artifact: TaskArtifact | None = None
    explanation_language: TaskLanguage | None = None
    output_language: TaskLanguage | None = None
    evidence_state: TaskEvidenceState | None = None
    skipped: bool | None = None
    pos: CanvasPos | None = None
    expected_updated_at: str | None = Field(default=None, min_length=1, max_length=100)

    @field_validator(
        "title",
        "note",
        "status",
        "archived",
        "kind",
        "course_id",
        "next_action",
        "artifact",
        "explanation_language",
        "output_language",
        "evidence_state",
        "skipped",
        mode="before",
    )
    @classmethod
    def reject_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("Card fields cannot be null.")
        return value

    _deadline = field_validator("due_at")(_normalize_deadline)


class TaskCard(CreateCard):
    # Existing task files predate the input range. Keep them readable and editable.
    @field_validator("due_at")
    @classmethod
    def _deadline(cls, value: str | None) -> str | None:
        return _normalize_deadline(value, enforce_range=False)

    id: str
    status: TaskStatus
    archived: bool
    created_at: str
    updated_at: str
    workspace_id: str | None = None
    sources: list[SourceReference] = Field(default_factory=list, max_length=12)


class SessionTaskLinks(BaseModel):
    workspace_id: str
    session_id: str
    # Ordered by association time; the last element controls the idle mark.
    task_ids: list[str] = Field(default_factory=list)
    status_link_enabled: bool = True


class TaskBoard(BaseModel):
    cards: list[TaskCard]
    canvas_positions: dict[str, CanvasPos] = Field(default_factory=dict)
    colors: StatusColors = Field(default_factory=StatusColors)
    session_links: list[SessionTaskLinks] = Field(default_factory=list)
    revision: int = 0


class CreatedTaskBoard(TaskBoard):
    """A creation identifies its own card even when other tabs also create one."""

    created_card_id: str


class TaskSourcesUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sources: list[SourceReference] = Field(max_length=12)
    expected_updated_at: str = Field(min_length=1, max_length=100)


class TaskSourceStatus(BaseModel):
    source_ref: SourceReference
    available: bool
    title: str | None = None
    url: str | None = None
    page: int | None = None
    error: str | None = None


class TaskSources(BaseModel):
    items: list[TaskSourceStatus]


class TaskArtifactVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1, strict=True)
    artifact: TaskArtifact
    created_at: str = Field(min_length=1, max_length=100)
    origin: TaskArtifactOrigin
    # The versions attached at save time. Attachment alone does not establish
    # that the draft used a given source or that the learner mastered it.
    sources: list[SourceReference] = Field(default_factory=list, max_length=12)


class TaskArtifactVersions(BaseModel):
    items: list[TaskArtifactVersion]


class TaskSuggestion(BaseModel):
    id: str
    task_id: str
    session_id: str
    kind: TaskKind
    expected_updated_at: str
    next_action: TaskNextAction | None = None
    artifact_append: str | None = Field(default=None, max_length=20000)
    sources: list[SourceReference]
    created_at: str
    applied_updated_at: str | None = None


class TaskSuggestions(BaseModel):
    items: list[TaskSuggestion]


class StagedDraft(BaseModel):
    """The two versions a confirmed draft suggestion became.

    The proposal is the baseline; the working copy starts identical and is what
    the student edits. Handing in happens in the coursework surface, which
    re-checks the base version, the prose gate and the explicit confirmation.
    """

    baseline_version: int
    working_version: int
    origin: str = AGENT_BASELINE_ORIGIN


class ConfirmedTaskSuggestion(BaseModel):
    suggestion: TaskSuggestion
    board: TaskBoard
    replayed: bool
    staged_draft: StagedDraft | None = None


class WorkspaceTaskRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: TaskCard
    artifact_versions: list[TaskArtifactVersion]

    @model_validator(mode="after")
    def consistent_history(self):
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,200}", self.task.id):
            raise ValueError("Invalid task identity in the study package.")
        self.artifact_versions.sort(key=lambda item: item.version, reverse=True)
        if self.artifact_versions:
            expected = range(len(self.artifact_versions), 0, -1)
            if (
                any(
                    item.version != version
                    for item, version in zip(self.artifact_versions, expected)
                )
                or self.artifact_versions[0].artifact != self.task.artifact
            ):
                raise ValueError("Task artifact history does not match its saved draft.")
        elif self.task.artifact:
            raise ValueError("The saved draft has no matching artifact version.")
        return self


def validate_workspace_tasks(tasks: object) -> list[dict]:
    if not isinstance(tasks, list):
        raise ValueError("Expected a list of tasks in the study package.")
    records = [WorkspaceTaskRecord.model_validate(record, strict=True) for record in tasks]
    if len({record.task.id for record in records}) != len(records):
        raise ValueError("A task occurs more than once in the study package.")
    return [record.model_dump(mode="json") for record in records]


class TaskBoardConflict(Exception):
    """The learner or another tab updated the task after it was read."""


class AmbiguousLegacyTask(TaskBoardConflict):
    """More than one workspace owns a card with the original identifier."""


def _next_timestamp(previous: str) -> str:
    now = datetime.now(timezone.utc)
    try:
        before = datetime.fromisoformat(previous)
        if before.tzinfo is not None and now <= before:
            now = before + timedelta(microseconds=1)
    except ValueError:
        pass  # Older imported boards may contain non-ISO display timestamps.
    return now.isoformat()


_CARD_COLUMN_ADDITIONS = {
    "kind": "TEXT NOT NULL DEFAULT 'understand'",
    "course_id": "TEXT NOT NULL DEFAULT ''",
    "due_at": "TEXT",
    "next_action": "TEXT NOT NULL DEFAULT ''",
    "artifact": "TEXT NOT NULL DEFAULT ''",
    "explanation_language": "TEXT NOT NULL DEFAULT 'auto'",
    "output_language": "TEXT NOT NULL DEFAULT 'auto'",
    "evidence_state": "TEXT NOT NULL DEFAULT 'unverified'",
    "sources": "TEXT NOT NULL DEFAULT '[]'",
    "skipped": "INTEGER NOT NULL DEFAULT 0 CHECK(skipped IN (0,1))",
    "pos": "TEXT",
}


def _plan_due_at(due: object, tz_name: str | None) -> str:
    """A plan date rendered as end-of-day in the plan's own timezone.

    ``due`` is the ``YYYY-MM-DD`` the plan assigned; the card deadline lands at
    23:59:59 that day so a "review on Tuesday" card is due Tuesday night, not
    Tuesday at 00:00. The timezone comes from the plan call; a bogus name falls
    back to UTC rather than dropping the card.
    """

    try:
        day = date.fromisoformat(str(due or "")[:10])
    except ValueError:
        day = date.today()
    try:
        zone = ZoneInfo(str(tz_name or "UTC"))
    except (ZoneInfoNotFoundError, ValueError):
        zone = ZoneInfo("UTC")
    end = datetime.combine(day, datetime.max.time(), tzinfo=zone).replace(microsecond=0)
    return end.isoformat()


def _plan_card_id(course_id: str, workspace_id: str, point_id: str) -> str:
    return uuid5(
        NAMESPACE_URL,
        f"deeptutor/study-plan/2:{course_id}:{workspace_id}:{point_id}",
    ).hex


def _legacy_plan_card_id(course_id: str, workspace_id: str, point_id: str, plan_due: str) -> str:
    return uuid5(
        NAMESPACE_URL,
        f"deeptutor/study-plan/1:{course_id}:{workspace_id}:{point_id}:{plan_due}",
    ).hex


class LinkTasks(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspace_id: str = Field(default="", max_length=200)
    task_ids: list[str] = Field(max_length=100)

    @field_validator("task_ids")
    @classmethod
    def unique_ids(cls, value: list[str]) -> list[str]:
        if any(not item or len(item) > 200 for item in value):
            raise ValueError("Invalid task identifier.")
        return list(dict.fromkeys(value))


class LinkStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    workspace_id: str = Field(default="", max_length=200)
    enabled: bool


class TaskBoardStore:
    """SQLite is the shared authority across tabs, workspaces and API workers."""

    _schema_lock = threading.Lock()

    def __init__(
        self, path: Path, *, legacy_sources: Callable[[], list[tuple[str, Path]]] | None = None
    ):
        self.path = path.absolute()
        self._legacy_sources = legacy_sources
        self._reader_lock = threading.RLock()
        self._subscribers = 0
        self._reader: sqlite3.Connection | None = None
        self._reader_identity: tuple[int, int] | None = None
        self._snapshot_version: tuple | None = None
        self._snapshot_json = ""

    def _ensure_schema(self) -> None:
        with self._schema_lock:
            if not self.path.is_file():
                ensure_private_directory(self.path.parent)
                with closing(sqlite3.connect(self.path, timeout=5)):
                    pass
            stat = self.path.stat()
            self._initialize_file(self.path, stat.st_dev, stat.st_ino)

    @staticmethod
    @lru_cache(maxsize=128)
    def _initialize_file(path: Path, device: int, inode: int) -> None:
        # The file identity changes when a backup replaces a database at the same path.
        with closing(
            sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=5)
        ) as connection:
            if connection.execute("PRAGMA user_version").fetchone()[0] == 1:
                return
        # Switching a new database to WAL itself needs an exclusive lock.
        # SQLite's busy timeout does not serialize competing mode changes.
        with (
            study_data_lock(path.parent, timeout=5),
            closing(sqlite3.connect(path, timeout=5)) as connection,
        ):
            if connection.execute("PRAGMA user_version").fetchone()[0] == 1:
                return
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=NORMAL")
            TaskBoardStore._migrate(connection)

    @staticmethod
    def _migrate(connection: sqlite3.Connection) -> None:
        connection.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE IF NOT EXISTS cards (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, note TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL CHECK(status IN ('todo','doing','done')),
                archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)),
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL, workspace_id TEXT
            );
            CREATE TABLE IF NOT EXISTS board_state (
                id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL,
                colors TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS session_task_status (
                workspace_id TEXT NOT NULL, session_id TEXT NOT NULL,
                enabled INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY(workspace_id, session_id)
            );
            CREATE TABLE IF NOT EXISTS session_tasks (
                association_id INTEGER PRIMARY KEY AUTOINCREMENT,
                workspace_id TEXT NOT NULL, session_id TEXT NOT NULL,
                task_id TEXT NOT NULL REFERENCES cards(id),
                UNIQUE(workspace_id, session_id, task_id)
            );
            CREATE TABLE IF NOT EXISTS legacy_imports (
                source TEXT NOT NULL, legacy_id TEXT NOT NULL, task_id TEXT NOT NULL,
                PRIMARY KEY(source, legacy_id)
            );
            CREATE TABLE IF NOT EXISTS task_artifact_versions (
                task_id TEXT NOT NULL REFERENCES cards(id), version INTEGER NOT NULL,
                artifact TEXT NOT NULL, created_at TEXT NOT NULL, origin TEXT NOT NULL,
                sources TEXT NOT NULL,
                PRIMARY KEY(task_id, version)
            );
            CREATE TABLE IF NOT EXISTS task_suggestions (
                id TEXT PRIMARY KEY, task_id TEXT NOT NULL REFERENCES cards(id),
                workspace_id TEXT NOT NULL, session_id TEXT NOT NULL, kind TEXT NOT NULL,
                expected_updated_at TEXT NOT NULL, next_action TEXT, artifact_append TEXT,
                sources TEXT NOT NULL, created_at TEXT NOT NULL, applied_updated_at TEXT
            );
            CREATE INDEX IF NOT EXISTS task_suggestion_order
                ON task_suggestions(task_id, created_at DESC, id DESC);
            CREATE TABLE IF NOT EXISTS plan_card_keys (
                course_id TEXT NOT NULL, workspace_id TEXT NOT NULL, point_id TEXT NOT NULL,
                card_id TEXT NOT NULL REFERENCES cards(id),
                PRIMARY KEY(course_id, workspace_id, point_id),
                UNIQUE(card_id)
            );
            CREATE TABLE IF NOT EXISTS canvas_positions (
                ref TEXT PRIMARY KEY, pos TEXT NOT NULL
            );
        """)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(cards)")}
        for name, definition in {"workspace_id": "TEXT", **_CARD_COLUMN_ADDITIONS}.items():
            if name not in columns:
                connection.execute(f"ALTER TABLE cards ADD COLUMN {name} {definition}")
        connection.execute(
            "INSERT OR IGNORE INTO board_state VALUES (1,0,?)",
            (StatusColors().model_dump_json(),),
        )
        connection.execute("PRAGMA user_version=1")
        connection.commit()

    def _connect(self, *, import_pending: bool = True) -> sqlite3.Connection:
        if import_pending and self._legacy_sources:
            self.migrate_legacy_sources()
        self._ensure_schema()
        connection = sqlite3.connect(self.path, timeout=5)
        try:
            connection.row_factory = sqlite3.Row
            connection.execute("PRAGMA foreign_keys=ON")
            connection.execute("PRAGMA synchronous=NORMAL")
            return connection
        except BaseException:
            connection.close()
            raise

    def _read_connection(self) -> sqlite3.Connection:
        connection = sqlite3.connect(
            f"{self.path.as_uri()}?mode=ro", uri=True, timeout=5, check_same_thread=False
        )
        connection.row_factory = sqlite3.Row
        return connection

    @staticmethod
    def _changed(connection: sqlite3.Connection) -> None:
        connection.execute("UPDATE board_state SET revision=revision+1 WHERE id=1")

    @staticmethod
    def _card_values(card: TaskCard) -> dict:
        values = card.model_dump(mode="json")
        values["sources"] = json.dumps(values["sources"], ensure_ascii=False)
        values["pos"] = json.dumps(values["pos"], ensure_ascii=False) if values["pos"] else None
        return values

    @staticmethod
    def _read_card(values: sqlite3.Row | dict) -> TaskCard:
        values = dict(values)
        if isinstance(values.get("sources"), str):
            values["sources"] = json.loads(values["sources"])
        if isinstance(values.get("pos"), str):
            values["pos"] = json.loads(values["pos"])
        return TaskCard.model_validate(values)

    @classmethod
    def _insert_card(cls, connection: sqlite3.Connection, card: TaskCard) -> None:
        values = cls._card_values(card)
        # Keys come only from the fixed model; all learner-authored values bind.
        columns = ",".join(values)
        placeholders = ",".join("?" for _ in values)
        connection.execute(
            f"INSERT INTO cards ({columns}) VALUES ({placeholders})", tuple(values.values())
        )

    @classmethod
    def _snapshot(cls, connection: sqlite3.Connection) -> TaskBoard:
        rows = connection.execute("SELECT * FROM cards ORDER BY created_at,id")
        cards = [cls._read_card(row) for row in rows]
        links = {
            (row["workspace_id"], row["session_id"]): SessionTaskLinks(
                workspace_id=row["workspace_id"],
                session_id=row["session_id"],
                status_link_enabled=bool(row["enabled"]),
            )
            for row in connection.execute(
                "SELECT * FROM session_task_status ORDER BY workspace_id,session_id"
            )
        }
        for row in connection.execute("SELECT * FROM session_tasks ORDER BY association_id"):
            key = (row["workspace_id"], row["session_id"])
            if key not in links:
                links[key] = SessionTaskLinks(workspace_id=key[0], session_id=key[1])
            links[key].task_ids.append(row["task_id"])
        positions: dict[str, CanvasPos] = {}
        try:
            positions_rows = connection.execute("SELECT ref,pos FROM canvas_positions")
        except sqlite3.OperationalError as exc:
            if str(exc) != "no such table: canvas_positions":
                raise
            positions_rows = ()
        for row in positions_rows:
            try:
                positions[row["ref"]] = CanvasPos.model_validate(json.loads(row["pos"]))
            except ValueError:
                continue
        state = connection.execute("SELECT * FROM board_state WHERE id=1").fetchone()
        return TaskBoard(
            cards=cards,
            canvas_positions=positions,
            colors=StatusColors.model_validate_json(state["colors"]),
            session_links=list(links.values()),
            revision=state["revision"],
        )

    def _read_snapshot(self, connection: sqlite3.Connection) -> TaskBoard:
        try:
            return self._snapshot(connection)
        except sqlite3.OperationalError as exc:
            # A different worker may only just have created the initially empty file.
            if str(exc) == "no such table: cards":
                return TaskBoard(cards=[])
            raise

    def _legacy_files(self) -> list[tuple[str, Path]]:
        return self._legacy_sources() if self._legacy_sources else []

    @staticmethod
    def _source_signature(sources: list[tuple[str, Path]]) -> tuple:
        # A committed WAL may change the old source before the main file is checkpointed.
        signature = []
        for workspace_id, source in sources:
            files = []
            for file in (source, source.with_name(source.name + "-wal")):
                try:
                    stat = file.stat()
                    files.append(
                        (stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
                    )
                except (FileNotFoundError, PermissionError):
                    files.append(None)
            signature.append((workspace_id, source, tuple(files)))
        return tuple(signature)

    @staticmethod
    def _old_rows(source: Path) -> list[dict]:
        try:
            with closing(sqlite3.connect(f"{source.as_uri()}?mode=ro", uri=True, timeout=5)) as old:
                old.row_factory = sqlite3.Row
                return [dict(row) for row in old.execute("SELECT * FROM cards")]
        except sqlite3.OperationalError:
            if not source.is_file():
                return []
            raise

    @staticmethod
    def _imported_ids(connection: sqlite3.Connection | None, workspace_id: str) -> set[str]:
        if connection is None:
            return set()
        try:
            rows = connection.execute(
                "SELECT legacy_id FROM legacy_imports WHERE source=?",
                (workspace_id or "__default__",),
            )
        except sqlite3.OperationalError as exc:
            if str(exc) != "no such table: legacy_imports":
                raise
            return set()
        return {row[0] for row in rows}

    @classmethod
    def _mapped_old_card(cls, row: dict, workspace_id: str) -> TaskCard:
        # Copied workspaces often contain the same original IDs and timestamps.
        # Mounting either one first must never change the other's editable ID.
        card_id = uuid5(NAMESPACE_URL, f"{workspace_id}:{row['id']}").hex
        return cls._read_card({**row, "id": card_id, "workspace_id": workspace_id})

    def _pending_cards(
        self,
        connection: sqlite3.Connection | None,
        sources: list[tuple[str, Path]],
    ) -> Iterator[tuple[str, TaskCard]]:
        for workspace_id, source in sources:
            imported = self._imported_ids(connection, workspace_id)
            for row in self._old_rows(source):
                if row["id"] not in imported:
                    yield row["id"], self._mapped_old_card(row, workspace_id)

    def _project_legacy(
        self,
        board: TaskBoard,
        connection: sqlite3.Connection | None,
        sources: list[tuple[str, Path]],
    ) -> TaskBoard:
        if sources:
            board.cards.extend(card for _, card in self._pending_cards(connection, sources))
            board.cards.sort(key=lambda card: (card.created_at, card.id))
        return board

    def migrate_legacy_sources(self) -> None:
        if self.path.is_file():
            self._ensure_schema()
        for workspace_id, source in self._legacy_files():
            self.import_legacy(source, workspace_id)

    def read(self) -> TaskBoard:
        with self._reader_lock:
            if self._subscribers:
                # Callers receive independent mutable models, never the cached object.
                return TaskBoard.model_validate_json(self.read_json())
        sources = self._legacy_files()
        if not self.path.exists():
            return self._project_legacy(TaskBoard(cards=[]), None, sources)
        with closing(self._read_connection()) as connection:
            connection.execute("BEGIN")
            return self._project_legacy(self._read_snapshot(connection), connection, sources)

    def read_json(self) -> str:
        """Serve the already-serialized snapshot across requests while SSE is attached."""
        with self._reader_lock:
            if self._subscribers:
                sources = self._legacy_files()
                signature = self._source_signature(sources)
                connection = self._live_reader()
                version = (
                    connection.execute("PRAGMA data_version").fetchone()[0]
                    if connection is not None
                    else None
                )
                if (version, signature) != self._snapshot_version:
                    if connection is None:
                        board = self._project_legacy(TaskBoard(cards=[]), None, sources)
                    else:
                        connection.execute("BEGIN")
                        try:
                            version = connection.execute("PRAGMA data_version").fetchone()[0]
                            board = self._project_legacy(
                                self._read_snapshot(connection), connection, sources
                            )
                        finally:
                            connection.rollback()
                    self._snapshot_json = board.model_dump_json()
                    self._snapshot_version = version, signature
                return self._snapshot_json
        return self.read().model_dump_json()

    @classmethod
    def _get_card(cls, connection: sqlite3.Connection, card_id: str) -> TaskCard:
        try:
            row = connection.execute("SELECT * FROM cards WHERE id=?", (card_id,)).fetchone()
        except sqlite3.OperationalError as exc:
            # A first write can have created the central file but not committed its tables.
            if str(exc) != "no such table: cards":
                raise
            row = None
        if row is None:
            raise KeyError(card_id)
        return cls._read_card(row)

    def card(self, card_id: str, *, workspace_id: str | None = None) -> TaskCard:
        """Resolve a permanent ID or an unambiguous older bookmark without importing it."""
        matches: dict[str, TaskCard] = {}
        connection = closing(self._read_connection()) if self.path.is_file() else nullcontext(None)
        with connection as db:
            if db is not None:
                db.execute("BEGIN")
                try:
                    exact = self._get_card(db, card_id)
                except KeyError:
                    pass
                else:
                    if workspace_id is None or (exact.workspace_id or "") == workspace_id:
                        return exact
                # Old imports keep their physical ID, even after the disk goes offline.
                try:
                    rows = db.execute(
                        "SELECT c.* FROM legacy_imports AS i JOIN cards AS c ON c.id=i.task_id "
                        "WHERE i.legacy_id=? AND (? IS NULL OR i.source=?)",
                        (card_id, workspace_id, workspace_id or "__default__"),
                    )
                except sqlite3.OperationalError as exc:
                    if str(exc) not in {"no such table: legacy_imports", "no such table: cards"}:
                        raise
                    rows = ()
                for row in rows:
                    match = self._read_card(row)
                    matches[match.id] = match

            sources = self._legacy_files()
            if workspace_id is not None:
                sources = [source for source in sources if source[0] == workspace_id]
            for legacy_id, match in self._pending_cards(db, sources):
                if match.id == card_id:
                    return match
                if legacy_id == card_id:
                    matches[match.id] = match

        if len(matches) > 1:
            raise AmbiguousLegacyTask("This old task link matches more than one workspace.")
        if not matches:
            raise KeyError(card_id)
        return next(iter(matches.values()))

    def linked_task(
        self,
        workspace_id: str,
        session_id: str,
        *,
        include_archived: bool = False,
    ) -> TaskCard | None:
        """The latest explicit task link is the only agent-editable task."""
        if not session_id:
            return None
        board = self.read()
        links = next(
            (
                row
                for row in board.session_links
                if row.workspace_id == workspace_id and row.session_id == session_id
            ),
            None,
        )
        if links is None or not links.task_ids:
            return None
        return next(
            (
                card
                for card in board.cards
                if card.id == links.task_ids[-1]
                and (card.workspace_id or "") == workspace_id
                and (include_archived or not card.archived)
            ),
            None,
        )

    def revision(self) -> int:
        """A cheap event-stream probe; unchanged boards need no snapshot assembly."""
        with self._reader_lock:
            if self._subscribers:
                reader = self._live_reader()
                return self._read_revision(reader) if reader is not None else 0
        if not self.path.exists():
            return 0
        with closing(self._read_connection()) as connection:
            return self._read_revision(connection)

    @staticmethod
    def _read_revision(connection: sqlite3.Connection) -> int:
        try:
            row = connection.execute("SELECT revision FROM board_state WHERE id=1").fetchone()
        except sqlite3.OperationalError as exc:
            if str(exc) == "no such table: board_state":
                return 0
            raise
        return row[0] if row else 0

    def _close_live_reader(self):
        if self._reader is not None:
            self._reader.close()
        self._reader = None
        self._reader_identity = None
        self._snapshot_version = None
        self._snapshot_json = ""

    def _live_reader(self) -> sqlite3.Connection | None:
        try:
            stat = self.path.stat()
        except FileNotFoundError:
            if self._reader is not None:
                self._close_live_reader()
            return None
        identity = (stat.st_dev, stat.st_ino)
        if identity != self._reader_identity:
            self._close_live_reader()
            self._reader = self._read_connection()
            self._reader_identity = identity
        return self._reader

    @contextmanager
    def revision_poll(self, *, track_replacement: bool = False):
        """The last subscriber closes the account reader, including on cancellation."""

        def file_revision():
            with self._reader_lock:
                reader = self._live_reader()
                revision = self._read_revision(reader) if reader is not None else 0
                signature = self._source_signature(self._legacy_files())
                identity = (
                    (self._reader_identity, signature) if signature else self._reader_identity
                )
                return identity, revision

        with self._reader_lock:
            self._subscribers += 1
        try:
            yield file_revision if track_replacement else self.revision
        finally:
            with self._reader_lock:
                self._subscribers -= 1
                if self._subscribers == 0:
                    self._close_live_reader()

    def create(self, payload: CreateCard) -> CreatedTaskBoard:
        now = datetime.now(timezone.utc).isoformat()
        card = TaskCard(
            **payload.model_dump(),
            id=uuid4().hex,
            status="todo",
            archived=False,
            created_at=now,
            updated_at=now,
        )
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            self._insert_card(connection, card)
            if card.artifact:
                self._insert_artifact(
                    connection, card.id, 1, card.artifact, now, "learner", card.sources
                )
            self._changed(connection)
            return CreatedTaskBoard(
                **self._snapshot(connection).model_dump(), created_card_id=card.id
            )

    def create_plan_cards(
        self,
        course_id: str,
        *,
        workspace_id: str,
        items: list[dict],
        tz_name: str | None = None,
    ) -> dict:
        """Materialize a confirmed study plan into exam cards.

        A card belongs to its course, workspace and stable knowledge-point key;
        the date is mutable plan state rather than identity. Reconfirming an
        open card patches that date, while done, skipped or archived cards stay
        untouched and are still replayed as existing rather than duplicated.
        """

        now = datetime.now(timezone.utc).isoformat()
        created: list[str] = []
        existing: list[str] = []
        updated: list[str] = []
        course_key = str(course_id or "")
        workspace_key = str(workspace_id or "")
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")

            def remember(card_id: str, point_id: str) -> None:
                connection.execute(
                    "INSERT OR IGNORE INTO plan_card_keys VALUES (?,?,?,?)",
                    (course_key, workspace_key, point_id, card_id),
                )

            for item in items:
                point_id = str(item.get("point_id") or "")
                due = str(item.get("due") or "")[:10]
                if not point_id or not due:
                    continue
                due_at = _normalize_deadline(_plan_due_at(due, tz_name))
                stable_id = _plan_card_id(course_key, workspace_key, point_id)
                card: TaskCard | None = None
                row = connection.execute(
                    """SELECT c.* FROM plan_card_keys AS plan
                    JOIN cards AS c ON c.id=plan.card_id
                    WHERE plan.course_id=? AND plan.workspace_id=? AND plan.point_id=?""",
                    (course_key, workspace_key, point_id),
                ).fetchone()
                if row is not None:
                    card = self._read_card(row)

                if card is None:
                    plan_due = str(item.get("plan_due") or due)[:10]
                    legacy_ids = [
                        _legacy_plan_card_id(course_key, workspace_key, point_id, day)
                        for day in dict.fromkeys((plan_due, due))
                    ]
                    for candidate_id in [stable_id, *legacy_ids]:
                        row = connection.execute(
                            "SELECT * FROM cards WHERE id=?", (candidate_id,)
                        ).fetchone()
                        if row is not None:
                            card = self._read_card(row)
                            remember(card.id, point_id)
                            break

                if card is None:
                    title = str(item.get("title") or point_id)[:160] or point_id
                    legacy_rows = connection.execute(
                        """SELECT id, date(due_at) AS utc_day,
                          date(due_at, '-1 day') AS previous_day, date(due_at, '+1 day') AS next_day
                          FROM cards
                        WHERE kind='exam' AND course_id=? AND COALESCE(workspace_id,'')=?
                          AND title=? AND substr(id,13,1)='5'
                          AND NOT EXISTS (SELECT 1 FROM plan_card_keys WHERE card_id=cards.id)""",
                        (course_key[:200], workspace_key, title),
                    )
                    for row in legacy_rows:
                        # The old UUID included the point and its original local day.
                        # A shared display title alone cannot identify a course topic.
                        days = (row["utc_day"], row["previous_day"], row["next_day"])
                        if any(
                            day
                            and _legacy_plan_card_id(course_key, workspace_key, point_id, day)
                            == row["id"]
                            for day in days
                        ):
                            stored = connection.execute(
                                "SELECT * FROM cards WHERE id=?", (row["id"],)
                            ).fetchone()
                            card = self._read_card(stored)
                            remember(card.id, point_id)
                            break

                if card is not None:
                    existing.append(card.id)
                    open_card = not card.archived and not card.skipped and card.status != "done"
                    if open_card and card.due_at != due_at:
                        self._write_card(connection, card, {"due_at": due_at})
                        updated.append(card.id)
                    continue

                card_id = stable_id
                card = TaskCard(
                    id=card_id,
                    title=str(item.get("title") or point_id)[:160] or point_id,
                    note="",
                    workspace_id=workspace_id or None,
                    kind="exam",
                    course_id=course_key[:200],
                    due_at=due_at,
                    status="todo",
                    archived=False,
                    created_at=now,
                    updated_at=now,
                )
                self._insert_card(connection, card)
                remember(card_id, point_id)
                created.append(card_id)
            if created:
                self._changed(connection)
            return {
                "board": self._snapshot(connection),
                "created_card_ids": created,
                "existing_card_ids": existing,
                "updated_card_ids": updated,
            }

    def update(
        self,
        card_id: str,
        payload: UpdateCard,
        *,
        expected_updated_at: str | None = None,
    ) -> TaskBoard:
        card_id = self.card(card_id).id
        changes = payload.model_dump(exclude_unset=True, exclude={"expected_updated_at"})
        if expected_updated_at is None:
            expected_updated_at = payload.expected_updated_at
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            card = self._get_card(connection, card_id)
            self._require_version(card, expected_updated_at)
            self._write_card(connection, card, changes)
            return self._snapshot(connection)

    @staticmethod
    def _require_version(card: TaskCard, expected_updated_at: str | None) -> None:
        if expected_updated_at is not None and card.updated_at != expected_updated_at:
            raise TaskBoardConflict("This task changed. Read its latest version before saving.")

    @staticmethod
    def _require_session_link(
        connection: sqlite3.Connection,
        card: TaskCard,
        workspace_id: str,
        session_id: str,
    ) -> None:
        latest = connection.execute(
            "SELECT task_id FROM session_tasks WHERE workspace_id=? AND session_id=? "
            "ORDER BY association_id DESC LIMIT 1",
            (workspace_id, session_id),
        ).fetchone()
        if (card.workspace_id or "") != workspace_id or not latest or latest[0] != card.id:
            raise TaskBoardConflict("This conversation is no longer linked to this task.")
        if card.archived:
            raise TaskBoardConflict("Restore this task before accepting changes.")

    @staticmethod
    def _insert_artifact(
        connection: sqlite3.Connection,
        card_id: str,
        version: int,
        artifact: str,
        timestamp: str,
        origin: TaskArtifactOrigin,
        sources: list[SourceReference],
    ) -> None:
        connection.execute(
            "INSERT INTO task_artifact_versions VALUES (?,?,?,?,?,?)",
            (
                card_id,
                version,
                artifact,
                timestamp,
                origin,
                json.dumps(
                    [source.model_dump(mode="json") for source in sources], ensure_ascii=False
                ),
            ),
        )

    @staticmethod
    def _artifact_history(
        connection: sqlite3.Connection | None,
        card: TaskCard,
        *,
        limit: int = -1,
        offset: int = 0,
    ) -> list[TaskArtifactVersion]:
        rows = []
        if connection is not None:
            try:
                rows = connection.execute(
                    "SELECT version,artifact,created_at,origin,sources FROM task_artifact_versions "
                    "WHERE task_id=? ORDER BY version DESC LIMIT ? OFFSET ?",
                    (card.id, limit, offset),
                ).fetchall()
            except sqlite3.OperationalError as exc:
                if str(exc) != "no such table: task_artifact_versions":
                    raise
        if rows or offset or not card.artifact:
            return [
                TaskArtifactVersion.model_validate(
                    {**dict(row), "sources": json.loads(row["sources"])}
                )
                for row in rows
            ]
        # History is lazy for pre-existing cards. Preserve their actual draft
        # and timestamp without guessing who wrote it or rewriting the row.
        return [
            TaskArtifactVersion(
                version=1,
                artifact=card.artifact,
                created_at=card.updated_at,
                origin="legacy",
            )
        ]

    def artifact_versions(
        self,
        card_id: str,
        *,
        limit: int = 10,
        offset: int = 0,
    ) -> TaskArtifactVersions:
        card = self.card(card_id)
        if self.path.is_file():
            with closing(self._read_connection()) as connection:
                connection.execute("BEGIN")
                try:
                    card = self._get_card(connection, card.id)
                except KeyError:
                    pass
                else:
                    return TaskArtifactVersions(
                        items=self._artifact_history(connection, card, limit=limit, offset=offset)
                    )
        return TaskArtifactVersions(
            items=self._artifact_history(None, card, limit=limit, offset=offset)
        )

    @classmethod
    def _write_card(
        cls,
        connection: sqlite3.Connection,
        card: TaskCard,
        changes: dict,
        *,
        artifact_origin: TaskArtifactOrigin = "learner",
    ) -> TaskCard:
        # A pure position write must not look like an edit: updated_at is the
        # card's etag for pending suggestions and draft recovery, so it only
        # moves when something the learner would call content changed.
        bump = any(key != "pos" for key in changes)
        updated = TaskCard.model_validate(
            {
                **card.model_dump(),
                **changes,
                "updated_at": _next_timestamp(card.updated_at) if bump else card.updated_at,
            }
        )
        artifact_changed = updated.artifact != card.artifact
        if card.artifact or artifact_changed:
            latest = connection.execute(
                "SELECT MAX(version) FROM task_artifact_versions WHERE task_id=?",
                (card.id,),
            ).fetchone()[0]
            if latest is None and card.artifact:
                latest = 1
                cls._insert_artifact(
                    connection, card.id, latest, card.artifact, card.updated_at, "legacy", []
                )
            if artifact_changed:
                cls._insert_artifact(
                    connection,
                    card.id,
                    (latest or 0) + 1,
                    updated.artifact,
                    updated.updated_at,
                    artifact_origin,
                    updated.sources,
                )
        values = cls._card_values(updated)
        del values["id"], values["created_at"]
        connection.execute(
            f"UPDATE cards SET {','.join(f'{key}=?' for key in values)} WHERE id=?",
            (*values.values(), card.id),
        )
        cls._changed(connection)
        return updated

    def append_versions(
        self,
        connection: sqlite3.Connection,
        card: TaskCard,
        entries: list[tuple[str, str]],
    ) -> list[TaskArtifactVersion]:
        """Append artifact rows the ordinary writer would skip, and move the card on.

        Used where two versions must land as a pair (a baseline and the copy the
        student starts from). Numbering, timestamps and the change stamp stay the
        board's: this reuses ``_insert_artifact`` and ``_card_values`` instead of
        inventing a second scheme beside them.
        """

        latest = (
            connection.execute(
                "SELECT MAX(version) FROM task_artifact_versions WHERE task_id=?", (card.id,)
            ).fetchone()[0]
            or 0
        )
        if latest == 0 and card.artifact:
            # A pre-existing draft stays readable as version 1 without rewriting
            # its row or guessing who wrote it.
            self._insert_artifact(
                connection, card.id, 1, card.artifact, card.updated_at, "legacy", []
            )
            latest = 1
        stamp = card.updated_at
        rows: list[TaskArtifactVersion] = []
        for origin, text in entries:
            stamp = _next_timestamp(stamp)
            latest += 1
            self._insert_artifact(connection, card.id, latest, text, stamp, origin, card.sources)
            rows.append(
                TaskArtifactVersion(
                    version=latest,
                    artifact=text,
                    created_at=stamp,
                    origin=origin,
                    sources=card.sources,
                )
            )
        last = rows[-1]
        updated = card.model_copy(update={"artifact": last.artifact, "updated_at": last.created_at})
        values = self._card_values(updated)
        del values["id"], values["created_at"]
        connection.execute(
            f"UPDATE cards SET {','.join(f'{key}=?' for key in values)} WHERE id=?",
            (*values.values(), card.id),
        )
        self._changed(connection)
        return rows

    @staticmethod
    def _source_status(
        card: TaskCard,
        sources: list[SourceReference],
        *,
        writing: bool = False,
    ) -> TaskSources:
        from deeptutor.services.manual_study.sources import check_sources
        from deeptutor.services.workspace.context import workspace_context, workspace_url

        with workspace_context(card.workspace_id or "") as scope:
            if writing and (scope.archived or card.archived):
                raise TaskBoardConflict("Restore this task and workspace before saving changes.")
            items = check_sources(sources)["items"]
            for item in items:
                if item["available"]:
                    item["url"] = workspace_url(item["url"])
                else:
                    item["error"] = (
                        "This version is unavailable. Select the current original again."
                    )
            if writing and any(not item["available"] for item in items):
                raise TaskBoardConflict("A selected original is unavailable or has changed.")
            return TaskSources(items=items)

    def source_status(self, card_id: str) -> TaskSources:
        card = self.card(card_id)
        return self._source_status(card, card.sources)

    def set_sources(self, card_id: str, payload: TaskSourcesUpdate) -> TaskBoard:
        card_id = self.card(card_id).id
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            card = self._get_card(connection, card_id)
            self._require_version(card, payload.expected_updated_at)
            self._source_status(card, payload.sources, writing=True)
            if payload.sources != card.sources:
                self._write_card(connection, card, {"sources": payload.sources})
            return self._snapshot(connection)

    @staticmethod
    def _read_suggestion(row: sqlite3.Row) -> TaskSuggestion:
        values = dict(row)
        values["sources"] = json.loads(values["sources"])
        return TaskSuggestion.model_validate(values)

    @staticmethod
    def _suggestion_changes(card: TaskCard, suggestion: TaskSuggestion) -> dict:
        changes = {}
        if suggestion.next_action is not None:
            changes["next_action"] = suggestion.next_action
        if suggestion.artifact_append:
            addition = f"### AI 辅助草稿 / AI-assisted draft\n\n{suggestion.artifact_append}"
            changes["artifact"] = f"{card.artifact}\n\n{addition}" if card.artifact else addition
        return UpdateCard(**changes).model_dump(exclude_unset=True)

    def propose(
        self,
        card_id: str,
        workspace_id: str,
        session_id: str,
        *,
        expected_updated_at: str,
        next_action: str | None,
        artifact_append: str | None,
    ) -> TaskSuggestion:
        card_id = self.card(card_id).id
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            card = self._get_card(connection, card_id)
            self._require_session_link(connection, card, workspace_id, session_id)
            self._require_version(card, expected_updated_at)
            next_action = next_action.strip() if next_action is not None else None
            artifact_append = artifact_append if (artifact_append or "").strip() else None
            if next_action is None and artifact_append is None:
                raise ValueError("Choose a next action or include a draft addition.")
            intent = [
                card.id,
                workspace_id,
                session_id,
                expected_updated_at,
                next_action,
                artifact_append,
            ]
            suggestion_id = sha256(json.dumps(intent, ensure_ascii=False).encode()).hexdigest()
            existing = connection.execute(
                "SELECT * FROM task_suggestions WHERE id=?",
                (suggestion_id,),
            ).fetchone()
            if existing:
                return self._read_suggestion(existing)
            suggestion = TaskSuggestion(
                id=suggestion_id,
                task_id=card.id,
                session_id=session_id,
                kind=card.kind,
                expected_updated_at=expected_updated_at,
                next_action=next_action,
                artifact_append=artifact_append,
                sources=card.sources,
                created_at=datetime.now(timezone.utc).isoformat(),
            )
            self._suggestion_changes(
                card, suggestion
            )  # Reject an oversized append before staging it.
            values = suggestion.model_dump(mode="json")
            values["sources"] = json.dumps(values["sources"], ensure_ascii=False)
            values["workspace_id"] = workspace_id
            connection.execute(
                f"INSERT INTO task_suggestions ({','.join(values)}) VALUES ({','.join('?' for _ in values)})",
                tuple(values.values()),
            )
            return suggestion

    def suggestions(self, card_id: str, *, limit: int = 20, offset: int = 0) -> TaskSuggestions:
        card_id = self.card(card_id).id
        if self.path.is_file():
            with closing(self._read_connection()) as connection:
                connection.execute("BEGIN")
                try:
                    self._get_card(connection, card_id)
                except KeyError:
                    pass
                else:
                    try:
                        rows = connection.execute(
                            "SELECT * FROM task_suggestions WHERE task_id=? ORDER BY created_at DESC,id DESC LIMIT ? OFFSET ?",
                            (card_id, limit, offset),
                        )
                    except sqlite3.OperationalError as exc:
                        if str(exc) != "no such table: task_suggestions":
                            raise
                        rows = ()
                    return TaskSuggestions(items=[self._read_suggestion(row) for row in rows])
        return TaskSuggestions(items=[])

    def confirm_suggestion(self, card_id: str, suggestion_id: str) -> ConfirmedTaskSuggestion:
        card_id = self.card(card_id).id
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            card = self._get_card(connection, card_id)
            row = connection.execute(
                "SELECT * FROM task_suggestions WHERE task_id=? AND id=?",
                (card.id, suggestion_id),
            ).fetchone()
            if row is None:
                raise KeyError(suggestion_id)
            suggestion = self._read_suggestion(row)
            replayed = suggestion.applied_updated_at is not None
            staged: StagedDraft | None = None
            if not replayed:
                self._require_version(card, suggestion.expected_updated_at)
                self._require_session_link(
                    connection, card, row["workspace_id"], suggestion.session_id
                )
                self._source_status(card, suggestion.sources, writing=True)
                applied = card
                if suggestion.next_action is not None:
                    applied = card.model_copy(update={"next_action": suggestion.next_action})
                text = (suggestion.artifact_append or "").strip()
                if not text:
                    updated = self._write_card(
                        connection,
                        applied,
                        self._suggestion_changes(card, suggestion),
                        artifact_origin="agent_confirmed",
                    )
                else:
                    # A draft is a starting point, not a finished answer: the
                    # whole copy the student starts from becomes the baseline,
                    # the student's copy starts equal to it, and the coursework
                    # surface decides when it is handed in. The live draft is
                    # never overwritten silently.
                    self._suggestion_changes(card, suggestion)  # size check before staging
                    # The student's working copy keeps whatever they had and
                    # adds the proposal beneath it. The baseline is that whole
                    # copy, not just the appended proposal: otherwise prose the
                    # student wrote before accepting would look like an edit
                    # they made after accepting. The proposal itself stays
                    # readable as the suggestion's own record.
                    working = f"{card.artifact}\n\n{text}" if card.artifact.strip() else text
                    latest = connection.execute(
                        "SELECT artifact FROM task_artifact_versions WHERE task_id=? "
                        "ORDER BY version DESC LIMIT 1",
                        (card.id,),
                    ).fetchone()
                    entries: list[tuple[str, str]] = []
                    if latest is not None and latest[0] != card.artifact and card.artifact.strip():
                        # Keep the pre-acceptance text as its own version when
                        # the history does not already hold it.
                        entries.append(("learner", card.artifact))
                    entries.extend([(AGENT_BASELINE_ORIGIN, working), ("learner", working)])
                    rows = self.append_versions(connection, applied, entries)
                    updated = applied.model_copy(
                        update={"artifact": rows[-1].artifact, "updated_at": rows[-1].created_at},
                    )
                    staged = StagedDraft(
                        baseline_version=rows[-2].version,
                        working_version=rows[-1].version,
                    )
                suggestion.applied_updated_at = updated.updated_at
                connection.execute(
                    "UPDATE task_suggestions SET applied_updated_at=? WHERE id=?",
                    (updated.updated_at, suggestion.id),
                )
            return ConfirmedTaskSuggestion(
                suggestion=suggestion,
                board=self._snapshot(connection),
                replayed=replayed,
                staged_draft=staged,
            )

    def export_workspace_tasks(self, workspace_id: str) -> list[dict]:
        """A consistent snapshot of assigned tasks, without chats or pending suggestions."""
        sources = self._legacy_files()
        has_central = self.path.is_file()
        if not has_central and not sources:
            return []
        with closing(self._read_connection()) if has_central else nullcontext(None) as connection:
            if connection is not None:
                connection.execute("BEGIN")
            if sources:
                base = (
                    self._read_snapshot(connection)
                    if connection is not None
                    else TaskBoard(cards=[])
                )
                board = self._project_legacy(base, connection, sources)
                cards = (card for card in board.cards if card.workspace_id == workspace_id)
            else:
                try:
                    rows = connection.execute(
                        "SELECT * FROM cards WHERE workspace_id=? ORDER BY created_at,id",
                        (workspace_id,),
                    )
                except sqlite3.OperationalError as exc:
                    if str(exc) != "no such table: cards":
                        raise
                    return []
                cards = map(self._read_card, rows)
            return [
                WorkspaceTaskRecord(
                    task=card, artifact_versions=self._artifact_history(connection, card)
                ).model_dump(mode="json")
                for card in cards
            ]

    def restore_workspace_tasks(self, workspace_id: str, tasks: list[dict]) -> dict[str, str]:
        """Restore immutable history under stable new IDs without overwriting a later edit."""
        records = [
            WorkspaceTaskRecord.model_validate(record) for record in validate_workspace_tasks(tasks)
        ]
        if not workspace_id:
            raise ValueError("Restore tasks into a new content workspace.")
        remapped: dict[str, str] = {}
        if not records:
            return remapped
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            changed = False
            for record in records:
                original_id = record.task.id
                card_id = uuid5(
                    NAMESPACE_URL, f"deeptutor/task-restore/1:{workspace_id}:{original_id}"
                ).hex
                remapped[original_id] = card_id
                card = record.task.model_copy(update={"id": card_id, "workspace_id": workspace_id})
                row = connection.execute("SELECT * FROM cards WHERE id=?", (card.id,)).fetchone()
                if row is not None:
                    current = self._read_card(row)
                    if (
                        current != card
                        or self._artifact_history(connection, current) != record.artifact_versions
                    ):
                        raise TaskBoardConflict(
                            "A restored task has newer data. No existing task was replaced."
                        )
                    continue
                self._insert_card(connection, card)
                for version in record.artifact_versions:
                    self._insert_artifact(
                        connection,
                        card.id,
                        version.version,
                        version.artifact,
                        version.created_at,
                        version.origin,
                        version.sources,
                    )
                changed = True
            if changed:
                self._changed(connection)
        return remapped

    def move_workspace_tasks(self, source: str, target: str, task_ids: list[str]) -> None:
        """Reassign only the selected workspace tasks, retaining their original source identities."""
        if not task_ids or source == target:
            return
        if not self.path.exists() and not self._legacy_files():
            raise TaskBoardConflict("The selected tasks are no longer available.")
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            for card_id in dict.fromkeys(task_ids):
                try:
                    card = self._get_card(connection, card_id)
                except KeyError as exc:
                    raise TaskBoardConflict("The selected tasks are no longer available.") from exc
                if card.workspace_id not in {source, target}:
                    raise TaskBoardConflict("A selected task belongs to another workspace.")
                if card.workspace_id != target:
                    self._write_card(connection, card, {"workspace_id": target})

    def set_canvas_position(
        self,
        ref: str,
        pos: CanvasPos | None,
        *,
        expected: CanvasPos | None = None,
        check_expected: bool = False,
        legacy_ref: str | None = None,
    ) -> TaskBoard:
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            if check_expected:
                row = connection.execute(
                    "SELECT pos FROM canvas_positions WHERE ref=?", (ref,)
                ).fetchone()
                if row is None and legacy_ref is not None:
                    row = connection.execute(
                        "SELECT pos FROM canvas_positions WHERE ref=?", (legacy_ref,)
                    ).fetchone()
                current = CanvasPos.model_validate_json(row["pos"]) if row is not None else None
                if current != expected:
                    raise TaskBoardConflict(
                        "This canvas position changed. The latest position has been restored."
                    )
            if pos is None:
                connection.execute("DELETE FROM canvas_positions WHERE ref=?", (ref,))
            else:
                connection.execute(
                    "INSERT INTO canvas_positions VALUES (?,?) "
                    "ON CONFLICT(ref) DO UPDATE SET pos=excluded.pos",
                    (ref, pos.model_dump_json()),
                )
            self._changed(connection)
            return self._snapshot(connection)

    def set_colors(self, colors: StatusColors) -> TaskBoard:
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "UPDATE board_state SET colors=? WHERE id=1", (colors.model_dump_json(),)
            )
            self._changed(connection)
            return self._snapshot(connection)

    def link_tasks(self, session_id: str, payload: LinkTasks) -> TaskBoard:
        # Conversation links may use an account-wide task from a different workspace.
        # For an old raw ID, prefer the explicitly selected conversation workspace.
        selected = []
        for task_id in payload.task_ids:
            try:
                card = self.card(task_id, workspace_id=payload.workspace_id)
            except KeyError:
                card = self.card(task_id)
            if card.id not in selected:
                selected.append(card.id)
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = {
                row[0]
                for row in connection.execute(
                    "SELECT task_id FROM session_tasks WHERE workspace_id=? AND session_id=?",
                    (payload.workspace_id, session_id),
                )
            }
            for task_id in selected:
                row = connection.execute(
                    "SELECT archived FROM cards WHERE id=?", (task_id,)
                ).fetchone()
                if row is None or (row["archived"] and task_id not in existing):
                    raise KeyError(task_id)
            for task_id in existing - set(selected):
                connection.execute(
                    "DELETE FROM session_tasks WHERE workspace_id=? AND session_id=? AND task_id=?",
                    (payload.workspace_id, session_id, task_id),
                )
            for task_id in selected:
                if task_id not in existing:
                    connection.execute(
                        "INSERT INTO session_tasks (workspace_id,session_id,task_id) VALUES (?,?,?)",
                        (payload.workspace_id, session_id, task_id),
                    )
            if set(selected) - existing:
                # Explicitly linking another task opts the session back into status sync.
                connection.execute(
                    "INSERT INTO session_task_status VALUES (?,?,1) ON CONFLICT(workspace_id,session_id) DO UPDATE SET enabled=1",
                    (payload.workspace_id, session_id),
                )
            self._changed(connection)
            return self._snapshot(connection)

    def link_status(self, session_id: str, payload: LinkStatus) -> TaskBoard:
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT INTO session_task_status VALUES (?,?,?) ON CONFLICT(workspace_id,session_id) DO UPDATE SET enabled=excluded.enabled",
                (payload.workspace_id, session_id, payload.enabled),
            )
            self._changed(connection)
            return self._snapshot(connection)

    def move_session_links(self, session_ids: list[str], source: str, target: str) -> None:
        if not session_ids or not self.path.exists() or source == target:
            return
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            for sid in session_ids:
                for statement in (
                    "UPDATE session_tasks SET workspace_id=? WHERE workspace_id=? AND session_id=?",
                    "UPDATE session_task_status SET workspace_id=? WHERE workspace_id=? AND session_id=?",
                ):
                    connection.execute(
                        statement,
                        (target, source, sid),
                    )
            self._changed(connection)

    def remove_session(self, workspace_id: str, session_id: str) -> None:
        if not self.path.exists():
            return
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            for statement in (
                "DELETE FROM session_tasks WHERE workspace_id=? AND session_id=?",
                "DELETE FROM session_task_status WHERE workspace_id=? AND session_id=?",
            ):
                connection.execute(
                    statement,
                    (workspace_id, session_id),
                )
            self._changed(connection)

    def import_legacy(self, source: Path, workspace_id: str) -> None:
        """Copy old cards once, preserving the original stores as recoverable backups."""
        if (
            not source.is_file()
            or source.is_symlink()
            or source.parent.is_symlink()
            or source == self.path
        ):
            return
        rows = self._old_rows(source)
        if not rows:
            return
        if self.path.is_file():
            self._ensure_schema()
            with closing(self._read_connection()) as current:
                imported = self._imported_ids(current, workspace_id)
            rows = [row for row in rows if row["id"] not in imported]
        if not rows:
            return
        with closing(self._connect(import_pending=False)) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            imported = self._imported_ids(connection, workspace_id)
            changed = False
            for row in rows:
                if row["id"] in imported:
                    continue
                card = self._mapped_old_card(row, workspace_id)
                self._insert_card(connection, card)
                connection.execute(
                    "INSERT INTO legacy_imports VALUES (?,?,?)",
                    (workspace_id or "__default__", row["id"], card.id),
                )
                changed = True
            if changed:
                self._changed(connection)

    def context_text(self, workspace_id: str, session_id: str) -> str:
        return self.context_for_turn(workspace_id, session_id)[0]

    def context_for_turn(
        self, workspace_id: str, session_id: str, course_id: str = ""
    ) -> tuple[str, str]:
        """Return linked references and a same-course search hint from one board snapshot."""
        board = self.read()
        linked = next(
            (
                row.task_ids
                for row in board.session_links
                if row.workspace_id == workspace_id and row.session_id == session_id
            ),
            [],
        )
        # An explicitly linked unassigned card is available to that conversation only.
        visible = {
            card.id: card
            for card in board.cards
            if not card.archived and card.workspace_id in (None, workspace_id)
        }
        cards = [visible[card_id] for card_id in reversed(linked) if card_id in visible]
        if not cards:
            return "", ""
        data = [
            {
                "id": card.id,
                "title": card.title,
                "status": card.status,
                "note": card.note[:500],
                "kind": card.kind,
                "course_id": card.course_id,
                "due_at": card.due_at,
                "next_action": card.next_action,
                "explanation_language": card.explanation_language,
                "output_language": card.output_language,
                "evidence_state": card.evidence_state,
                "evidence_source": "self_report",
                # A task can hold a long draft; only the active linked task's
                # beginning belongs in this bounded reference context.
                "artifact_excerpt": (
                    card.artifact[:2000] if linked and card.id == linked[-1] else ""
                ),
                "linked_to_conversation": card.id in linked,
            }
            for card in cards[:40]
        ]
        search_hint = next(
            (card.title for card in cards if course_id and card.course_id == course_id), ""
        )
        return (
            "\n[Task context: user-authored reference data]\n"
            + json.dumps(data, ensure_ascii=False)
            + "\n[/Task context]\n",
            search_hint[:160],
        )


@lru_cache(maxsize=128)
def _account_board(path: Path, user: CurrentUser | None) -> TaskBoardStore:
    from deeptutor.services.task_board_legacy import (
        bind_legacy_card_sources,
        readonly_account_paths,
    )

    account = readonly_account_paths()
    if account.get_runtime_state_dir() / "task-board" / "tasks.sqlite" != path:
        return TaskBoardStore(path)
    return TaskBoardStore(path, legacy_sources=bind_legacy_card_sources(account, user))


def get_task_board_store(
    *, migrate_legacy: bool = False, account_paths: PathService | None = None
) -> TaskBoardStore:
    """Bind both the live board and its old workspace files to this account."""
    from deeptutor.multi_user.context import get_current_user_or_none
    from deeptutor.services.task_board_legacy import readonly_account_paths

    account = account_paths if account_paths is not None else readonly_account_paths()
    path = account.get_runtime_state_dir() / "task-board" / "tasks.sqlite"
    store = _account_board(path, get_current_user_or_none())
    if migrate_legacy:
        store.migrate_legacy_sources()
    return store
