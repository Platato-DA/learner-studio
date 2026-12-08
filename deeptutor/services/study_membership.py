"""Standalone topic libraries and cross-library membership rows — batch 3
of 学习台 v1.

A *topic* is a standalone study container with no course behind it: it owns
nothing itself and exists only to hold explicit associations. Membership is
a reference set, not ownership — the same rule ``CourseService.resources``
applies inside a course. Two link kinds live in this store:

- ``course_material`` — a material imported into one course explicitly
  selected into a library that does not own it (another course, or a
  topic, knowledge base or notebook). The row's ``course_id`` records the
  owning course at attach time and is part of the binding's identity —
  two course stores holding the same material id for different originals
  are two different associations. The material's real version and locator
  are always resolved live from the recorded owner, so a replaced
  original reads stale rather than silently new, and a withdrawn source
  reports missing instead of pointing at nothing.
- ``web_link`` — a URL taken off a canvas idea card (or posted directly)
  into any library, including a course library. Deduped per
  ``(library_id, normalized url)``. Every link starts ``pending``: it is a
  saved pointer with an explicit not-yet-read state, never a QA source —
  only a later batch's real read flow can give it body text and let it into
  retrieval.

Topics themselves are rows here too, so a standalone library's whole
identity and binding set lives in one durable file under the account's
content workspace: ``study-libraries/libraries.json`` — inside the same
workspace snapshot boundary and study package as the rest of the desk's
saved relations. The store mirrors ``CourseService``: reference rows are
appended and dropped, never rewritten in place, and a repeated attach
returns the existing row rather than forking a duplicate.

The index is guarded, not self-healing: a missing file is an empty store,
but a file that exists and is not the shape this store writes —
truncated JSON or a structurally wrong row — raises
``MembershipCorruptedError``. Every mutation loads before it saves, so
the failure always surfaces with the bytes preserved for restore;
nothing ever rewrites or truncates a damaged file on a normal read or
retry.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from typing import Any
from urllib.parse import urlsplit, urlunsplit
import uuid

from deeptutor.services.file_io import atomic_write_json
from deeptutor.services.path_service import get_path_service
from deeptutor.services.study_backup.locking import study_data_lock

#: What one membership row may point at. ``course_material`` binds a real
#: imported original (live version, owner course recorded); ``web_link`` is
#: a saved URL — it starts ``pending`` and joins the QA source set only
#: after an explicit read stored body text on the same row.
LINK_KINDS: tuple[str, ...] = ("course_material", "web_link")

#: Web-link lifecycle: ``pending`` (saved, unread), ``ready`` (body text
#: stored, in QA scope), ``failed`` (a read was attempted and failed — the
#: bookmark and any earlier body stay for retry and citation checks).
LINK_STATUS_PENDING = "pending"
LINK_STATUS_READY = "ready"
LINK_STATUS_FAILED = "failed"

_MAX_LINKS_PER_LIBRARY = 200
_MAX_TOPICS = 200
_NAME_LIMIT = 60
_LABEL_LIMIT = 120
_URL_LIMIT = 2000
_BODY_LIMIT = 200_000
_ERROR_LIMIT = 400


class MembershipError(Exception):
    pass


class TopicNotFoundError(MembershipError):
    pass


class TopicNameConflictError(MembershipError):
    pass


class LinkNotFoundError(MembershipError):
    pass


class LinkLimitError(MembershipError):
    pass


class InvalidLinkError(MembershipError):
    pass


class MembershipCorruptedError(MembershipError):
    """The index exists but is not the file this store writes.

    Raised on damaged JSON or a structurally wrong row — never on a missing
    file. Every write loads before it saves, so the error always surfaces
    before any byte is rewritten: the damaged file is preserved byte for
    byte and can be restored from a study package, after which the same ids
    open again. Reads degrade honestly: a corrupted index reports its state
    instead of masquerading as an empty store."""


@dataclass(slots=True)
class TopicLibrary:
    """A standalone study library: a name plus a stable id, nothing more.

    It deliberately carries no material of its own — every source it shows
    is an explicit association pointing at an original another system owns.
    """

    id: str
    name: str
    created_at: float
    updated_at: float

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(slots=True)
class LibraryLink:
    """One explicit association from a library to something it does not own.

    ``ref_id`` is the stable identity the row dedupes on: a material id for
    ``course_material`` rows, the normalized URL for ``web_link`` rows.
    ``course_id`` records which course owned the material when it was
    linked — the provenance that keeps "same original, same version"
    auditable across libraries.
    """

    id: str
    library_id: str
    kind: str
    ref_id: str
    course_id: str = ""
    label: str = ""
    status: str = ""
    url: str = ""
    task_id: str = ""
    added_at: float = 0.0
    body: str = ""
    version: str = ""
    fetched_at: float = 0.0
    error: str = ""
    #: Whether the index claims a body is parked under ``bodies/`` — the
    #: marker survives whatever state the file is in, so a temporarily
    #: absent or unreadable body never erases the association's own
    #: record of which version it points at.
    body_file: bool = False
    #: Runtime state of the parked body — ``"ok"`` when the committed
    #: bytes were verified against ``version``, else ``"missing"``,
    #: ``"unreadable"`` or ``"mismatch"``. Never serialized: it is a
    #: report about right now, not a claim the index makes.
    body_state: str = ""

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def normalize_link_url(value: object) -> tuple[str, str]:
    """Validate one web URL and return ``(display_url, normalized_key)``.

    Only ordinary web pages are accepted — http/https with a real host. The
    normalized key drops the fragment and case-folds scheme+host so the same
    page typed two ways dedupes to one stored link.
    """
    raw = str(value or "").strip()
    if not raw or len(raw) > _URL_LIMIT:
        raise InvalidLinkError("Choose an http or https link.")
    try:
        parts = urlsplit(raw)
        port = parts.port
    except ValueError as exc:
        raise InvalidLinkError("Choose an http or https link.") from exc
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    if scheme not in {"http", "https"} or not host or parts.username or parts.password:
        raise InvalidLinkError("Choose an http or https link.")
    normalized = urlunsplit(
        (scheme, f"{host}{f':{port}' if port else ''}", parts.path or "/", parts.query, "")
    )
    return raw, normalized


_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(path: Path) -> threading.RLock:
    key = str(path)
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[key] = lock
        return lock


def _clean_name(value: object) -> str:
    name = " ".join(str(value or "").split()).strip()
    if not name:
        raise ValueError("A library name is required.")
    return name[:_NAME_LIMIT]


def _as_float(value: object) -> float:
    try:
        number = float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0
    return number if number == number and abs(number) < 1e15 else 0.0


class StudyMembershipStore:
    """Durable topic registry and per-library association rows."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or (get_path_service().get_workspace_dir() / "study-libraries")
        self.index_file = self.root / "libraries.json"
        self._lock = _lock_for(self.index_file)

    # -- persistence ------------------------------------------------------

    def _body_candidates(self, link_id: str, version: str) -> list[Path]:
        """The file(s) a ``body_file`` row may point at, newest first.

        Bodies are written per version — ``{id}-{version}.md`` — so the
        index's ``version`` field is the commit pointer: a failed index
        save can only leave an unreferenced file, never a row that reads
        the wrong edition. ``{id}.md`` is the name the first sidecar
        layout used; rows written then keep reading through the fallback.
        """
        ordered: list[Path] = []
        if version:
            ordered.append(self.root / "bodies" / f"{link_id}-{version}.md")
        ordered.append(self.root / "bodies" / f"{link_id}.md")
        return ordered

    @staticmethod
    def _body_bytes(data: bytes) -> bytes:
        """Canonical stored form: the previous layout wrote bodies in
        text mode, so a Windows disk kept CRLF while ``version`` digests
        the UTF-8 text with ``\\n``. Normalizing line ends before the
        digest keeps those files verifiable — and only line ends, so a
        wrong edition still fails."""
        return data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")

    def _read_body(self, link_id: str, version: str) -> tuple[str, str]:
        """``(body, state)`` for one marked row.

        The stored ``version`` is the digest of the committed bytes, so a
        file only answers when its own content — after newline
        normalization — hashes to the version the row claims: a stale or
        foreign file under a body name can never pass as the cited
        edition. States — ``"ok"`` verified; ``"missing"`` no file
        present; ``"unreadable"`` present but not readable;
        ``"mismatch"`` present but not the committed version. The marker
        survives all of them.
        """
        for path in self._body_candidates(link_id, version):
            try:
                data = path.read_bytes()
            except FileNotFoundError:
                continue
            except OSError:
                return "", "unreadable"
            normalized = self._body_bytes(data)
            if version and sha256(normalized).hexdigest()[:16] != version:
                return "", "mismatch"
            try:
                return normalized.decode("utf-8")[:_BODY_LIMIT], "ok"
            except UnicodeDecodeError:
                return "", "unreadable"
        return "", "missing"

    @staticmethod
    def _atomic_write_bytes(path: Path, data: bytes) -> None:
        """Publish *data* via a same-directory temp + replace — binary
        mode, so the committed bytes are exactly what ``version``
        digests on every platform (text-mode writers translate ``\\n``
        to the OS newline and silently change the digest)."""
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile("wb", dir=str(path.parent), delete=False)
        staged = Path(handle.name)
        try:
            handle.write(data)
            handle.flush()
            try:
                os.fsync(handle.fileno())
            except OSError:
                pass
            handle.close()
            staged.replace(path)
        finally:
            handle.close()
            staged.unlink(missing_ok=True)

    def _load(self) -> dict[str, Any]:  # noqa: ANN401 - json rows
        """Parse the index strictly enough that a later ``_save`` cannot
        silently drop rows.

        Three states, three behaviors: a missing file is an empty store; a
        file that is not the shape ``_save`` writes — truncated JSON, a
        non-dict root, a malformed row — is :class:`MembershipCorruptedError`
        so callers fail with the bytes preserved; any other read error
        propagates as-is (a transient failure is not "empty"). Tolerance is
        kept only where nothing is lost: extra fields and short values are
        cleaned, but a row missing its identity is damage, not noise.
        """
        try:
            raw = json.loads(self.index_file.read_text(encoding="utf-8"))
        except FileNotFoundError:
            raw = {"topics": [], "links": []}
        except json.JSONDecodeError as exc:
            raise MembershipCorruptedError(
                "The study-libraries index is damaged; restore it from a backup."
            ) from exc
        if (
            not isinstance(raw, dict)
            or not isinstance(raw.get("topics"), list)
            or not isinstance(raw.get("links"), list)
        ):
            raise MembershipCorruptedError(
                "The study-libraries index is damaged; restore it from a backup."
            )
        topics = []
        for row in raw["topics"]:
            topic_id = str(row.get("id") or "").strip() if isinstance(row, dict) else ""
            name = str(row.get("name") or "").strip() if isinstance(row, dict) else ""
            if not topic_id or not name:
                raise MembershipCorruptedError(
                    "The study-libraries index is damaged; restore it from a backup."
                )
            topics.append(
                TopicLibrary(
                    id=topic_id,
                    name=name[:_NAME_LIMIT],
                    created_at=_as_float(row.get("created_at")),
                    updated_at=_as_float(row.get("updated_at")),
                )
            )
        links = []
        for row in raw["links"]:
            link_id = str(row.get("id") or "").strip() if isinstance(row, dict) else ""
            library_id = str(row.get("library_id") or "").strip() if isinstance(row, dict) else ""
            kind = str(row.get("kind") or "").strip() if isinstance(row, dict) else ""
            ref_id = str(row.get("ref_id") or "").strip() if isinstance(row, dict) else ""
            if not link_id or not library_id or kind not in LINK_KINDS or not ref_id:
                raise MembershipCorruptedError(
                    "The study-libraries index is damaged; restore it from a backup."
                )
            version = str(row.get("version") or "").strip()[:64]
            inline = str(row.get("body") or "")[:_BODY_LIMIT]
            if inline:
                # Older v5 rows carried the body inline — keep reading it;
                # the next save moves it into its version's sidecar.
                body, body_file, body_state = inline, False, "ok"
            elif row.get("body_file") is True:
                # The marker claims a parked body and survives every
                # state the file can be in — absent, unreadable or holding
                # bytes that are not the committed version. Only an
                # explicit detach or a new committed read changes it.
                body, body_state = self._read_body(link_id, version)
                body_file = True
            else:
                body, body_file, body_state = "", False, ""
            links.append(
                LibraryLink(
                    id=link_id,
                    library_id=library_id,
                    kind=kind,
                    ref_id=ref_id,
                    course_id=str(row.get("course_id") or "").strip(),
                    label=str(row.get("label") or "")[:_LABEL_LIMIT],
                    status=str(row.get("status") or "").strip()[:24],
                    url=str(row.get("url") or "")[:_URL_LIMIT],
                    task_id=str(row.get("task_id") or "").strip()[:64],
                    added_at=_as_float(row.get("added_at")),
                    body=body,
                    body_file=body_file,
                    body_state=body_state,
                    version=version,
                    fetched_at=_as_float(row.get("fetched_at")),
                    error=str(row.get("error") or "")[:_ERROR_LIMIT],
                )
            )
        return {"topics": topics, "links": links}

    def _save(self, topics: list[TopicLibrary], links: list[LibraryLink]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        rows = []
        for link in links:
            row = link.to_dict()
            row["body"] = ""
            row.pop("body_state", None)
            if link.body:
                # Stage the body under its own version's name *before* the
                # index commits — a failed index write leaves an
                # unreferenced file, never a row pointing at the wrong
                # edition. The committed ``version`` is the pointer, and a
                # committed file is never rewritten: same version means
                # same bytes, so only a *new* version ever touches the
                # directory, and it lands through the atomic helper — an
                # interrupted write can stage a partial temp file but can
                # never truncate committed content.
                staged = self._body_candidates(link.id, link.version)[0]
                committed = False
                if link.version and staged.exists():
                    try:
                        committed = (
                            sha256(self._body_bytes(staged.read_bytes())).hexdigest()[:16]
                            == link.version
                        )
                    except OSError:
                        # Cannot inspect it — never blind-rewrite a file a
                        # row may already be committed to.
                        committed = True
                if not committed:
                    self._atomic_write_bytes(staged, link.body[:_BODY_LIMIT].encode("utf-8"))
                row["body_file"] = True
            else:
                # A marked row whose body is unavailable right now keeps
                # its marker — no file is written for it here.
                row["body_file"] = bool(link.body_file)
            rows.append(row)
        atomic_write_json(
            self.index_file,
            {
                "version": 1,
                "topics": [topic.to_dict() for topic in topics],
                "links": rows,
            },
        )
        # Commit done — only the members this index still names may stay.
        # Orphans (an interrupted earlier save, a removed link, an edition
        # superseded by a refresh) are unreferenced data, not associations.
        keep: set[Path] = set()
        for link in links:
            if not (link.body or link.body_file):
                continue
            # Keep every file a marked row could still resolve — including
            # one whose bytes fail the version check: the reader reports
            # the mismatch, but the bytes are evidence, not waste. Only
            # names no row can ever point at are swept.
            for candidate in self._body_candidates(link.id, link.version):
                if candidate.exists():
                    keep.add(candidate)
        try:
            for stray in (self.root / "bodies").glob("*.md"):
                if stray not in keep:
                    stray.unlink(missing_ok=True)
        except OSError:
            # Sweeping is best-effort: a missed orphan is dead weight, not
            # a consistency risk — exports only collect what rows name.
            pass

    # -- topics -----------------------------------------------------------

    def list_topics(self) -> list[TopicLibrary]:
        with self._lock:
            return sorted(
                self._load()["topics"],
                key=lambda topic: (topic.created_at, topic.name.casefold()),
            )

    def get_topic(self, topic_id: str) -> TopicLibrary:
        target = str(topic_id or "").strip()
        with self._lock:
            for topic in self._load()["topics"]:
                if topic.id == target:
                    return topic
        raise TopicNotFoundError(target)

    def create_topic(self, *, name: str) -> TopicLibrary:
        clean_name = _clean_name(name)
        with study_data_lock(self.root.parent), self._lock:
            data = self._load()
            topics: list[TopicLibrary] = data["topics"]
            if len(topics) >= _MAX_TOPICS:
                raise LinkLimitError("The library limit is reached.")
            if any(topic.name.casefold() == clean_name.casefold() for topic in topics):
                raise TopicNameConflictError(f"A library named {clean_name!r} already exists.")
            now = time.time()
            topic = TopicLibrary(
                id=f"topic_{uuid.uuid4().hex[:12]}",
                name=clean_name,
                created_at=now,
                updated_at=now,
            )
            topics.append(topic)
            self._save(topics, data["links"])
            return topic

    # -- links ------------------------------------------------------------

    def links_for(self, library_id: str) -> list[LibraryLink]:
        wanted = str(library_id or "").strip()
        with self._lock:
            return [link for link in self._load()["links"] if link.library_id == wanted]

    def get_link(self, link_id: str) -> LibraryLink:
        wanted = str(link_id or "").strip()
        with self._lock:
            for link in self._load()["links"]:
                if link.id == wanted:
                    return link
        raise LinkNotFoundError(wanted)

    def add_link(
        self,
        *,
        library_id: str,
        kind: str,
        ref_id: str,
        course_id: str = "",
        label: str = "",
        status: str = "",
        url: str = "",
        task_id: str = "",
    ) -> tuple[LibraryLink, bool]:
        """Record one association, or return the row already holding it.

        Dedupes on ``(library_id, kind, ref_id, course_id)``: the same
        material *from the same owning course* — or the same normalized
        URL — selected into one library twice still names one binding, so
        repeated submits and retries keep a single association. ``ref_id``
        alone is not the identity: two course stores can carry the same
        material id for different originals, and the row that proves which
        one was chosen is the one this keeps.
        """
        clean_library = str(library_id or "").strip()
        clean_kind = str(kind or "").strip()
        clean_ref = str(ref_id or "").strip()
        clean_owner = str(course_id or "").strip()[:64]
        if not clean_library or clean_kind not in LINK_KINDS or not clean_ref:
            raise InvalidLinkError("A library source or link is required.")
        with study_data_lock(self.root.parent), self._lock:
            data = self._load()
            links: list[LibraryLink] = data["links"]
            for link in links:
                if (
                    link.library_id == clean_library
                    and link.kind == clean_kind
                    and link.ref_id == clean_ref
                    and link.course_id == clean_owner
                ):
                    return link, False
            if (
                sum(1 for link in links if link.library_id == clean_library)
                >= _MAX_LINKS_PER_LIBRARY
            ):
                raise LinkLimitError("The library source limit is reached.")
            link = LibraryLink(
                id=f"lnk_{uuid.uuid4().hex[:12]}",
                library_id=clean_library,
                kind=clean_kind,
                ref_id=clean_ref,
                course_id=clean_owner,
                label=str(label or "").strip()[:_LABEL_LIMIT],
                status=str(status or "").strip()[:24],
                url=str(url or "")[:_URL_LIMIT],
                task_id=str(task_id or "").strip()[:64],
                added_at=time.time(),
            )
            links.append(link)
            self._save(data["topics"], links)
            return link, True

    def remove_link(self, library_id: str, link_id: str) -> LibraryLink:
        """Drop one binding. What it pointed at is left untouched — a
        material keeps its course, a web page keeps its existence; only this
        library's association is gone."""
        clean_library = str(library_id or "").strip()
        wanted = str(link_id or "").strip()
        with study_data_lock(self.root.parent), self._lock:
            data = self._load()
            links: list[LibraryLink] = data["links"]
            kept = [
                link
                for link in links
                if not (link.id == wanted and link.library_id == clean_library)
            ]
            if len(kept) == len(links):
                raise LinkNotFoundError(wanted)
            removed = next(
                link for link in links if link.id == wanted and link.library_id == clean_library
            )
            # The sweep inside _save drops the removed row's body member —
            # nothing outside the committed index may keep it.
            self._save(data["topics"], kept)
            return removed

    def update_link_reading(
        self,
        link_id: str,
        *,
        status: str,
        label: str | None = None,
        body: str | None = None,
        version: str | None = None,
        error: str | None = None,
        expected_version: str | None = None,
    ) -> tuple[LibraryLink, bool]:
        """Persist the outcome of one read on the *same* row.

        Repeated clicks, failed retries and refreshes all land on the
        original association — the row's id is the stable citation handle,
        so a read never spawns a second record. ``body``/``version`` left
        as ``None`` keep the last good text: a failed refresh reports its
        error without throwing the already-cited version away.

        ``expected_version`` is the optimistic-concurrency guard for
        overlapping reads: the fetch happens outside the lock, so by the
        time the result lands another request may already have published a
        newer body. When the stored version moved on, this write is
        superseded — it returns ``(link, False)`` and the newer read wins;
        an older outcome can never roll the row back.
        """
        wanted = str(link_id or "").strip()
        with study_data_lock(self.root.parent), self._lock:
            data = self._load()
            links: list[LibraryLink] = data["links"]
            link = next((item for item in links if item.id == wanted), None)
            if link is None:
                raise LinkNotFoundError(wanted)
            if expected_version is not None and link.version != expected_version:
                return link, False
            link.status = str(status or "").strip()[:24] or LINK_STATUS_PENDING
            if label is not None:
                clean = str(label or "").strip()
                link.label = clean[:_LABEL_LIMIT] or link.label
            if body is not None:
                # Store the canonical text so ``version`` digests the
                # bytes actually on disk — the same normalization the
                # reader applies before verifying.
                link.body = str(body).replace("\r\n", "\n").replace("\r", "\n")[:_BODY_LIMIT]
                link.body_file = True
                link.body_state = "ok"
            if version is not None:
                link.version = str(version or "").strip()[:64]
            link.error = str(error or "")[:_ERROR_LIMIT]
            link.fetched_at = time.time()
            self._save(data["topics"], links)
            return link, True

    # -- offline rollback preparation -------------------------------------

    def prepare_legacy_bodies(self) -> dict[str, Any]:
        """Emit the legacy ``bodies/{id}.md`` name for every committed
        body whose bytes verify against the index's ``version`` — the
        file the previous sidecar layout's reader opens.

        Run against a point-at-anywhere store
        (``StudyMembershipStore(<copy>/study-libraries)``) on an isolated
        copy before swapping to the older build: take a snapshot first,
        then run this so the old reader sees verified content and its
        next save keeps the association. Never touches the index — it
        only adds files the old layout can read.
        """
        prepared: list[dict[str, str]] = []
        skipped: list[dict[str, str]] = []
        for link in self._load()["links"]:
            if not link.body_file:
                continue
            target = self.root / "bodies" / f"{link.id}.md"
            resolved = next(
                (p for p in self._body_candidates(link.id, link.version) if p.exists()),
                None,
            )
            if link.body_state != "ok" or not link.version or resolved is None:
                # The committed bytes cannot be verified — name the link
                # in the receipt instead of preparing a copy that could
                # carry the wrong edition.
                skipped.append({"id": link.id, "reason": link.body_state or "unverified"})
                continue
            if resolved == target:
                skipped.append({"id": link.id, "reason": "already_legacy"})
                continue
            if target.exists():
                # A legacy copy from an earlier round is reusable only if
                # its bytes still hash to the *committed* version — after a
                # refresh the stale copy must be updated, never served as
                # the new edition.
                try:
                    legacy_ok = (
                        sha256(self._body_bytes(target.read_bytes())).hexdigest()[:16]
                        == link.version
                    )
                except OSError:
                    legacy_ok = False
                if legacy_ok:
                    skipped.append({"id": link.id, "reason": "already_current"})
                    continue
                action = "updated"
            else:
                action = "created"
            # Copy the verified file bytes — the in-memory body may have
            # been truncated for indexing, the committed file is complete.
            self._atomic_write_bytes(target, self._body_bytes(resolved.read_bytes()))
            prepared.append(
                {
                    "id": link.id,
                    "version": link.version,
                    "file": target.name,
                    "action": action,
                }
            )
        return {"prepared": prepared, "skipped": skipped}


def get_membership_store() -> StudyMembershipStore:
    return StudyMembershipStore()


__all__ = [
    "LINK_KINDS",
    "LINK_STATUS_FAILED",
    "LINK_STATUS_PENDING",
    "LINK_STATUS_READY",
    "InvalidLinkError",
    "LibraryLink",
    "LinkLimitError",
    "LinkNotFoundError",
    "MembershipCorruptedError",
    "MembershipError",
    "StudyMembershipStore",
    "TopicLibrary",
    "TopicNameConflictError",
    "TopicNotFoundError",
    "get_membership_store",
    "normalize_link_url",
]
