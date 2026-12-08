"""Local v2 queues, immutable history, links and original-byte references."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import sqlite3
import threading
from types import SimpleNamespace
from uuid import uuid4

from pydantic import ValidationError
import pytest

from deeptutor.services.manual_study.models import (
    AttemptRequest,
    ExercisePatch,
    SourceResolveRequest,
)
from deeptutor.services.manual_study.relations import relations, search
from deeptutor.services.manual_study.sources import check_source, check_sources, resolve_source
from deeptutor.services.manual_study.store import ManualStudyConflict, ManualStudyStore
from deeptutor.services.notebook.service import NotebookManager
from deeptutor.services.study_backup.locking import study_data_lock


def request(**changes):
    return AttemptRequest(
        request_id=uuid4(),
        topic="自由主题",
        question="Explain 为什么",
        answer="My own thought",
        rating="good",
        **changes,
    )


def test_due_pagination_over_twenty_filters_and_status_recovery(tmp_path):
    store = ManualStudyStore(tmp_path / "manual-study/manual-study.sqlite3")
    ids = []
    for number in range(47):
        saved = store.submit(
            request(tags=[" shared ", "shared", "odd" if number % 2 else "even"]), now=number
        )
        ids.append(saved["exercise"]["id"])
    pages = [
        store.exercises(status="due", limit=20, offset=offset, now=1e6) for offset in (0, 20, 40)
    ]
    assert [page["total"] for page in pages] == [47, 47, 47]
    assert [row["id"] for page in pages for row in page["items"]] == ids
    assert (
        store.exercises(q="为什么", topic="自由主题", tags=["shared", "even"], status="all")[
            "total"
        ]
        == 24
    )
    exercise = pages[0]["items"][0]
    before_history = store.attempts(exercise["id"])
    paused = store.patch(
        exercise["id"], ExercisePatch(expected_revision=1, status="paused"), now=100
    )
    assert paused["revision"] == 2 and paused["due_at"] == exercise["due_at"]
    assert store.exercises(status="due", now=1e6)["total"] == 46
    assert store.summary(now=1e6)["stats"]["due_count"] == 46
    with pytest.raises(ManualStudyConflict):
        store.submit(request(exercise_id=exercise["id"], expected_revision=2))
    with pytest.raises(ManualStudyConflict):
        store.patch(exercise["id"], ExercisePatch(expected_revision=1, status="active"))
    archived = store.patch(exercise["id"], ExercisePatch(expected_revision=2, status="archived"))
    assert archived["revision"] == 3
    restored = store.patch(exercise["id"], ExercisePatch(expected_revision=3, status="active"))
    assert restored["due_at"] == exercise["due_at"]
    assert store.summary(now=1e6)["stats"]["due_count"] == 47
    assert store.attempts(exercise["id"]) == before_history


def test_links_are_snapshots_and_request_replay_precedes_status(tmp_path):
    store = ManualStudyStore(tmp_path / "manual-study/manual-study.sqlite3")
    original = request(tags=["one"])
    first = store.submit(original, now=100)
    patched = store.patch(
        first["exercise"]["id"], ExercisePatch(expected_revision=1, tags=["two"], status="paused")
    )
    assert patched["tags"] == ["two"]
    assert store.attempt(first["attempt"]["id"])["tags"] == ["one"]
    assert store.submit(original) == {**first, "replayed": True}


def test_real_v1_schema_hash_and_snapshot_survive_additive_upgrade(tmp_path):
    path = tmp_path / "manual-study/manual-study.sqlite3"
    path.parent.mkdir()
    fixture = json.loads(
        (Path(__file__).parents[1] / "fixtures/manual-study-v1-client-retry.json").read_text()
    )
    original = AttemptRequest.model_validate(fixture["attempt"])
    payload = {
        "exercise_id": None,
        "expected_revision": None,
        "topic": original.topic,
        "question": original.question,
        "answer": original.answer,
        "reflection": "",
        "rating": "good",
    }
    digest = hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    exercise_id, attempt_id = str(uuid4()), str(uuid4())
    snapshot = {
        "id": exercise_id,
        "topic": original.topic,
        "question": original.question,
        "revision": 1,
        "due_at": 259300,
        "last_attempt_id": attempt_id,
        "attempt_count": 1,
        "updated_at": 100,
    }
    raw_snapshot = json.dumps(snapshot, ensure_ascii=False)
    with sqlite3.connect(path) as db:
        db.executescript(
            "CREATE TABLE exercises(id TEXT PRIMARY KEY,topic TEXT,question TEXT,revision INTEGER,due_at REAL,last_attempt_id TEXT,attempt_count INTEGER,updated_at REAL); CREATE TABLE attempts(id TEXT PRIMARY KEY,request_id TEXT UNIQUE,payload_sha256 TEXT,exercise_id TEXT,revision INTEGER,topic TEXT,question TEXT,answer TEXT,reflection TEXT,rating TEXT,created_at REAL,due_at REAL,source TEXT,exercise_snapshot TEXT);"
        )
        db.execute("INSERT INTO exercises VALUES(?,?,?,?,?,?,?,?)", tuple(snapshot.values()))
        db.execute(
            "INSERT INTO attempts VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                attempt_id,
                str(original.request_id),
                digest,
                exercise_id,
                1,
                original.topic,
                original.question,
                original.answer,
                "",
                "good",
                100,
                259300,
                "self_assessment",
                raw_snapshot,
            ),
        )
    store = ManualStudyStore(path)
    replay = store.submit(original, now=999)
    assert replay["replayed"] and replay["exercise"] == snapshot
    assert replay["attempt"]["id"] == attempt_id and replay["attempt"]["created_at"] == 100
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT payload_sha256,exercise_snapshot FROM attempts").fetchone() == (
            digest,
            raw_snapshot,
        )
    assert store.exercise(exercise_id)["status"] == "active"


@pytest.fixture
def originals(tmp_path, monkeypatch):
    root = tmp_path / "libraries"
    raw = root / "allowed/raw"
    raw.mkdir(parents=True)
    (raw / "规则.md").write_text("# 原文\nFull original text.\n", encoding="utf-8")

    def resolve(identity):
        if identity not in {"allowed", "account:kb:allowed"}:
            raise PermissionError("unavailable")
        return SimpleNamespace(id="user:kb:allowed", name="allowed", source="user", base_dir=root)

    monkeypatch.setattr("deeptutor.multi_user.knowledge_access.resolve_for_rag", resolve)
    monkeypatch.setattr(
        "deeptutor.services.workspace.knowledge.canonical_kb_id", lambda value: value
    )
    return raw


def test_original_identity_same_bytes_changed_deleted_and_saved_refs_retained(tmp_path, originals):
    identity = resolve_source(SourceResolveRequest(kb_ref="allowed", document_key="规则.md"))
    ref = identity["source_ref"]
    assert ref["kind"] == "local_original" and ref["kb_ref"] == "account:kb:allowed"
    assert "page_index" not in ref and "page" not in identity and "#page" not in identity["url"]
    assert "source_digest=" + ref["source_digest"] in identity["url"]
    from deeptutor.knowledge.selected_source_library import read_versioned_original

    assert (
        read_versioned_original(originals / "规则.md", ref["source_digest"])
        == (originals / "规则.md").read_bytes()
    )
    store = ManualStudyStore(tmp_path / "manual-study/manual-study.sqlite3")
    saved = store.submit(request(sources=[ref]))
    (originals / "规则.md").write_text("new original", encoding="utf-8")
    result = check_sources([ref])["items"][0]
    assert not result["available"] and "url" not in result
    assert store.exercise(saved["exercise"]["id"])["sources"] == [ref]
    # An unchanged historical link is retained when answering again.
    second = store.submit(
        request(exercise_id=saved["exercise"]["id"], expected_revision=1, sources=[ref])
    )
    assert second["attempt"]["sources"] == [ref]
    (originals / "规则.md").unlink()
    assert not check_sources([ref])["items"][0]["available"]


def test_pdf_physical_page_and_no_text_anchor_fabrication(originals):
    import pymupdf

    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((30, 30), "first")
        pdf.new_page().insert_text((30, 30), "second")
        pdf.save(originals / "two.pdf")
    file = resolve_source(SourceResolveRequest(kb_ref="allowed", document_key="two.pdf"))
    assert "page_index" not in file["source_ref"]
    page = resolve_source(
        SourceResolveRequest(kb_ref="allowed", document_key="two.pdf", page_index=1)
    )
    assert page["page"] == 2 and page["url"].endswith("#page=2")
    assert check_source(page["source_ref"])["available"]
    with pytest.raises(ValueError):
        resolve_source(SourceResolveRequest(kb_ref="allowed", document_key="two.pdf", page_index=2))
    with pytest.raises(ValueError):
        resolve_source(SourceResolveRequest(kb_ref="allowed", document_key="规则.md", page_index=0))


@pytest.mark.parametrize("key", ["../规则.md", "/规则.md", "foo\\规则.md", "unknown.docx"])
def test_source_path_is_not_a_capability(originals, key):
    with pytest.raises(ValueError):
        resolve_source(SourceResolveRequest(kb_ref="allowed", document_key=key))


def test_original_symlink_rejected(originals):
    (originals / "link.md").symlink_to(originals / "规则.md")
    with pytest.raises(ValueError):
        resolve_source(SourceResolveRequest(kb_ref="allowed", document_key="link.md"))


def test_source_move_alias_cannot_bypass_workspace_boundary(originals, monkeypatch):
    reference = resolve_source(SourceResolveRequest(kb_ref="allowed", document_key="规则.md"))[
        "source_ref"
    ]
    monkeypatch.setattr(
        "deeptutor.services.workspace.knowledge.canonical_kb_id",
        lambda value: "workspace:another:kb:allowed",
    )
    checked = check_sources([reference])["items"][0]
    assert not checked["available"] and "url" not in checked


def test_origin_missing_or_other_home_fails_before_library_access(originals, monkeypatch, tmp_path):
    from deeptutor.multi_user.models import CurrentUser, UserScope
    from deeptutor.services.path_service import PathService

    reference = resolve_source(SourceResolveRequest(kb_ref="allowed", document_key="规则.md"))[
        "source_ref"
    ]

    def forbidden(*args):
        raise AssertionError("Origin mismatch must not resolve any KB")

    monkeypatch.setattr("deeptutor.multi_user.knowledge_access.resolve_for_rag", forbidden)
    old = {key: value for key, value in reference.items() if key != "origin_account"}
    assert not check_sources([old])["items"][0]["available"]
    # Built-in local admin uses the same ID in separate installations/homes.
    admin = CurrentUser(
        id="local-admin",
        username="local",
        role="admin",
        scope=UserScope(kind="admin", user_id="local-admin", root=tmp_path / "another-home"),
    )
    monkeypatch.setattr("deeptutor.multi_user.context.get_current_user", lambda: admin)
    monkeypatch.setattr(
        "deeptutor.multi_user.paths.get_account_path_service",
        lambda: PathService(tmp_path / "another-home"),
    )
    checked = check_sources([reference])["items"][0]
    assert not checked["available"] and "url" not in checked


def test_search_and_bidirectional_links_across_native_notebooks(tmp_path):
    store = ManualStudyStore(tmp_path / "manual-study/manual-study.sqlite3")
    manager = NotebookManager(str(tmp_path / "notebook"))
    book_a, book_b = manager.create_notebook("A"), manager.create_notebook("B")
    note = manager.add_record(
        [book_a["id"]],
        "manual",
        "Long note",
        "",
        "A unique BODY needle",
        metadata={"tags": ["shared"]},
        client_request_id=str(uuid4()),
    )["record"]
    locator = {"notebook_id": book_a["id"], "record_id": note["id"]}
    saved = store.submit(request(tags=["shared"], related_notes=[locator]))
    manager.add_record(
        [book_b["id"]],
        "manual",
        "Second needle",
        "",
        "another",
        metadata={
            "related_exercises": [saved["exercise"]["id"]],
            "related_attempts": [saved["attempt"]["id"]],
        },
        client_request_id=str(uuid4()),
    )
    found = search(store, manager, q="needle", kind="note")
    assert found["total"] == 2 and found["complete"]
    assert all("output" not in row for row in found["items"])
    assert search(store, manager, tags=["shared"])["total"] == 2
    graph = relations(store, manager, kind="note", entity_id=note["id"], notebook_id=book_a["id"])
    assert graph["exercises"][0]["id"] == saved["exercise"]["id"]
    assert graph["attempts"][0]["id"] == saved["attempt"]["id"]
    reverse = relations(store, manager, kind="exercise", entity_id=saved["exercise"]["id"])
    assert len(reverse["notes"]) == 2 and len(reverse["attempts"]) == 1
    manager.remove_record(book_a["id"], note["id"])
    missing = relations(store, manager, kind="exercise", entity_id=saved["exercise"]["id"])
    assert not missing["complete"] and any(
        error["code"] == "missing" for error in missing["errors"]
    )
    assert store.exercise(saved["exercise"]["id"])["related_notes"] == [locator]


@pytest.mark.parametrize("record_type", ["chat", "research"])
def test_search_and_relations_keep_native_nonmanual_record_type(tmp_path, record_type):
    store = ManualStudyStore(tmp_path / "manual-study/manual-study.sqlite3")
    manager = NotebookManager(str(tmp_path / "notebook"))
    book = manager.create_notebook("Native notes")
    note = manager.add_record(
        [book["id"]], record_type, "Native target", "", "Searchable native body"
    )["record"]
    locator = {"notebook_id": book["id"], "record_id": note["id"]}
    exercise = store.submit(request(related_notes=[locator]))["exercise"]
    found = search(store, manager, q="Searchable", kind="note")["items"][0]
    assert found["record_type"] == record_type and found["notebook_id"] == book["id"]
    linked = relations(store, manager, kind="exercise", entity_id=exercise["id"])["notes"][0]
    assert linked["type"] == record_type and linked["record_type"] == record_type


def test_native_summary_cache_skips_bodies_and_invalidates_on_change(tmp_path, monkeypatch):
    manager = NotebookManager(str(tmp_path / "notebook"))
    book = manager.create_notebook("Cached summaries")
    note = manager.add_record(
        [book["id"]], "manual", "Cached", "", "Private full body", client_request_id=str(uuid4())
    )["record"]
    notes, errors = manager.manual_record_summaries()
    assert not errors and notes[0]["id"] == note["id"]
    assert "output" not in notes[0] and "_manual_create_receipt" not in notes[0]
    original_loader = manager._load_notebook

    def forbidden(*args):
        raise AssertionError("An unchanged summary must not parse a full note body")

    monkeypatch.setattr(manager, "_load_notebook", forbidden)
    assert manager.manual_record_summaries() == (notes, [])
    monkeypatch.setattr(manager, "_load_notebook", original_loader)
    manager._get_notebook_file(book["id"]).write_text("{damaged", encoding="utf-8")
    assert manager.manual_record_summaries()[0] == []
    assert manager.manual_record_summaries()[1][0]["id"] == book["id"]


def test_shared_workspace_snapshot_lock_blocks_native_and_sqlite_writes(tmp_path):
    store = ManualStudyStore(tmp_path / "manual-study/manual-study.sqlite3")
    manager = NotebookManager(str(tmp_path / "notebook"))
    started = threading.Event()

    def write():
        started.set()
        store.submit(request())
        manager.create_notebook("After snapshot")

    with ThreadPoolExecutor(max_workers=1) as pool:
        with study_data_lock(tmp_path):
            future = pool.submit(write)
            assert started.wait(1)
            assert not future.done()
            assert store.attempts()["total"] == 0
            assert manager.list_notebooks() == []
        future.result(5)
    assert store.attempts()["total"] == 1 and len(manager.list_notebooks()) == 1


@pytest.mark.parametrize("tags", [[""], ["x" * 61], ["a"] * 31])
def test_free_tags_are_bounded(tags):
    with pytest.raises(ValidationError):
        request(tags=tags)
