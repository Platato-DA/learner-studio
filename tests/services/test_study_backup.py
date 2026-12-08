"""Real isolated SQLite, notebook JSON, native workspaces and package recovery."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
import hashlib
import io
import json
import multiprocessing
from pathlib import Path
import sqlite3
import threading
import time
from uuid import uuid4
import zipfile

import pytest

from deeptutor.services.learner_doubts import DOUBTS_PATH, DoubtStore
from deeptutor.services.manual_study.models import AttemptRequest
from deeptutor.services.manual_study.store import get_manual_study_store
from deeptutor.services.notebook import get_notebook_manager
from deeptutor.services.path_service import get_path_service
from deeptutor.services.study_backup.locking import study_data_lock
from deeptutor.services.study_backup.service import (
    COURSE_TASK_COUNT_KEYS,
    COURSE_TASK_COVERAGE,
    COURSE_TASK_SCHEMA_VERSION,
    COURSES_PATH,
    COVERAGE,
    LEARNING_SPACE_SCHEMA_VERSION,
    LEGACY_COUNT_KEYS,
    LEGACY_COVERAGE,
    LEGACY_SCHEMA_VERSION,
    SCHEMA_VERSION,
    TASKS_PATH,
    StudyBackupError,
    StudyBackupExpired,
    StudyBackupForbidden,
    get_study_backup_service,
)
from deeptutor.services.workspace import ContentWorkspaceService
from deeptutor.services.workspace.context import current_workspace_id, workspace_context
from tests.multi_user import conftest as multi_user_fixtures

as_user = multi_user_fixtures.as_user
make_user = multi_user_fixtures.make_user
mu_isolated_root = multi_user_fixtures.mu_isolated_root


def request(**changes):
    return AttemptRequest(
        request_id=uuid4(),
        topic="Free topic",
        question="Original question?",
        answer="A human answer.",
        rating="good",
        **changes,
    )


def rewrite(raw, mutate):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    mutate(entries)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, value in entries.items():
            archive.writestr(name, value)
    return out.getvalue()


def test_portable_backup_file_io_is_binary_without_posix_only_options(monkeypatch, tmp_path):
    from deeptutor.services.study_backup import service

    monkeypatch.delattr(service.os, "fchmod", raising=False)
    monkeypatch.delattr(service.os, "O_NONBLOCK", raising=False)
    payload = b'{"saved": true}\r\n'
    service._write(tmp_path / DOUBTS_PATH, payload)

    assert service._read_source(tmp_path, DOUBTS_PATH) == payload


@pytest.fixture
def study(as_user):
    with as_user("study-backup-owner", role="admin"):
        workspaces = ContentWorkspaceService()
        row = workspaces.create_workspace("Synthetic source")
        with workspace_context(row["workspace_id"]):
            store = get_manual_study_store()
            attempt_request = request()
            saved = store.submit(attempt_request, now=1000)
            notebook = get_notebook_manager().create_notebook("Original notes")
            note_request = str(uuid4())
            note = get_notebook_manager().add_record(
                [notebook["id"]],
                "manual",
                "My note",
                "",
                "My unchanged text.",
                client_request_id=note_request,
            )
            directory = get_path_service().get_workspace_dir()
            # A saved relation is local content, preserved exactly without
            # pretending that its source original has been packaged.
            path = directory / "notebook" / (notebook["id"] + ".json")
            data = json.loads(path.read_text())
            data["records"][0].setdefault("metadata", {})["related_exercises"] = [
                saved["exercise"]["id"]
            ]
            path.write_text(json.dumps(data, ensure_ascii=False))
            service = get_study_backup_service()
            yield (
                service,
                directory,
                saved,
                attempt_request,
                notebook,
                note_request,
                note,
                workspaces,
            )


def test_export_restore_real_native_workspace_and_continue(study):
    service, directory, saved, original_request, notebook, note_request, _, workspaces = study
    before = {str(p.relative_to(directory)): p.read_bytes() for p in directory.rglob("*.json")}
    raw = service.export()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        names = archive.namelist()
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["coverage"] == COVERAGE
    assert manifest["counts"] == {
        "exercises": 1,
        "attempts": 1,
        "notebooks": 1,
        "records": 1,
        "manual_notes": 1,
        "request_intents": 1,
        "relations": 1,
        "courses": 0,
        "tasks": 0,
        "artifact_versions": 0,
        "task_sources": 0,
        "learner_doubts": 0,
        "study_libraries": 0,
        "library_links": 0,
    }
    assert all("settings" not in name and "credential" not in name for name in names)
    assert any(".manual-record-requests/" in name for name in names)
    assert "manual-study/manual-study.sqlite3" in names
    preview = service.preview(raw)
    assert preview["counts"] == manifest["counts"]
    result = service.restore(
        preview["preview_token"], confirmed=True, workspace_name="Recovered copy"
    )
    assert result["workspace_id"] != current_workspace_id()
    assert result["source_unchanged"] and not result["replayed"]
    assert result["counts"] == manifest["counts"]
    assert any(
        row["workspace_id"] == result["workspace_id"] for row in workspaces.list_workspaces()
    )
    with workspace_context(result["workspace_id"]):
        recovered = get_manual_study_store()
        assert recovered.path.parent.parent != directory
        assert recovered.exercise(saved["exercise"]["id"]) == saved["exercise"]
        assert recovered.attempts()["items"][0] == saved["attempt"]
        assert recovered.submit(original_request)["replayed"] is True
        manager = get_notebook_manager()
        restored = manager.get_notebook(notebook["id"])
        assert restored["records"][0]["output"] == "My unchanged text."
        assert restored["records"][0]["metadata"]["related_exercises"] == [saved["exercise"]["id"]]
        # Original UUID intents, creation hashes and receipts remain replayable.
        assert manager.add_record(
            [notebook["id"]],
            "manual",
            "My note",
            "",
            "My unchanged text.",
            client_request_id=note_request,
        )["replayed"]
        edited = manager.update_record(
            notebook["id"],
            restored["records"][0]["id"],
            output="Continued human editing.",
            expected_revision=1,
        )
        assert edited["output"] == "Continued human editing."
        recovered.submit(request())
        assert recovered.attempts()["total"] == 2
    again = service.restore(preview["preview_token"], confirmed=True)
    assert again["replayed"] and again["workspace_id"] == result["workspace_id"]
    second_preview = service.preview(raw)
    assert (
        service.restore(second_preview["preview_token"], confirmed=True)["workspace_id"]
        == result["workspace_id"]
    )
    with workspace_context(result["workspace_id"]):
        assert get_manual_study_store().attempts()["total"] == 2
    assert before == {
        str(p.relative_to(directory)): p.read_bytes() for p in directory.rglob("*.json")
    }
    assert get_manual_study_store().attempts()["total"] == 1


def test_scope_and_confirmation(study):
    service, _, _, _, _, _, _, workspaces = study
    raw = service.export()
    token = service.preview(raw)["preview_token"]
    with pytest.raises(StudyBackupError, match="Confirm"):
        service.restore(token, confirmed=False)
    other = workspaces.create_workspace("Other scope")
    with workspace_context(other["workspace_id"]), pytest.raises(StudyBackupForbidden):
        get_study_backup_service().restore(token, confirmed=True)


def test_expired_preview(study):
    service, *_ = study
    token = service.preview(service.export())["preview_token"]
    path = service.root / "previews" / token / "preview.json"
    value = json.loads(path.read_text())
    value["expires_at"] = 0
    path.write_text(json.dumps(value))
    with pytest.raises(StudyBackupExpired):
        service.restore(token, confirmed=True)


@pytest.mark.parametrize(
    "attack", ["traversal", "absolute", "settings", "hash", "counts", "version", "garbage"]
)
def test_bad_packages_rejected_before_creating_a_workspace(study, attack):
    service, *_rest, workspaces = study
    raw = service.export()
    before = {row["workspace_id"] for row in workspaces.list_workspaces()}

    def mutate(entries):
        if attack in {"traversal", "absolute", "settings"}:
            entries[
                {
                    "traversal": "../outside.json",
                    "absolute": "/outside.json",
                    "settings": "settings/models.json",
                }[attack]
            ] = b"{}"
        elif attack == "hash":
            name = next(
                name for name in entries if name.startswith("notebook/") and name.endswith(".json")
            )
            entries[name] += b" "
        else:
            data = json.loads(entries["manifest.json"])
            if attack == "counts":
                data["counts"]["attempts"] += 1
            if attack == "version":
                data["schema_version"] = "unsupported/999"
            entries["manifest.json"] = json.dumps(data).encode()

    bad = b"not a zip" if attack == "garbage" else rewrite(raw, mutate)
    with pytest.raises(StudyBackupError):
        service.preview(bad)
    assert before == {row["workspace_id"] for row in workspaces.list_workspaces()}


def test_duplicate_symlink_and_oversize(study, monkeypatch):
    service, *_ = study
    raw = service.export()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        rows = [(info, archive.read(info)) for info in archive.infolist()]
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for info, value in rows:
            archive.writestr(info, value)
        archive.writestr("manifest.json", rows[0][1])
    with pytest.raises(StudyBackupError, match="duplicate"):
        service.preview(stream.getvalue())
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        for info, value in rows:
            if info.filename != "manifest.json":
                info.external_attr = 0o120777 << 16
            archive.writestr(info, value)
    with pytest.raises(StudyBackupError, match="unsafe"):
        service.preview(stream.getvalue())
    monkeypatch.setattr("deeptutor.services.study_backup.service.MAX_PACKAGE_BYTES", len(raw) - 1)
    with pytest.raises(StudyBackupError, match="50 MiB"):
        service.preview(raw)


def test_source_symlink_refused(study, tmp_path):
    service, directory, _, _, notebook, *_ = study
    path = directory / "notebook" / (notebook["id"] + ".json")
    outside = tmp_path / "outside.json"
    outside.write_bytes(path.read_bytes())
    path.unlink()
    path.symlink_to(outside)
    with pytest.raises(StudyBackupError, match="symbolic"):
        service.export()


@pytest.mark.parametrize("attack", ["utf16_notebook", "boolean_counts"])
def test_hash_valid_encoding_and_counts_contract_is_enforced(study, attack):
    import hashlib

    service, *_ = study

    def mutate(entries):
        manifest = json.loads(entries["manifest.json"])
        if attack == "boolean_counts":
            manifest["counts"]["attempts"] = True
        else:
            name = next(
                item["path"]
                for item in manifest["files"]
                if item["path"].startswith("notebook/") and "/.manual" not in item["path"]
            )
            entries[name] = entries[name].decode("utf-8").encode("utf-16")
            for item in manifest["files"]:
                if item["path"] == name:
                    item.update(
                        bytes=len(entries[name]), sha256=hashlib.sha256(entries[name]).hexdigest()
                    )
        entries["manifest.json"] = json.dumps(manifest).encode()

    with pytest.raises(StudyBackupError):
        service.preview(rewrite(service.export(), mutate))


def test_supported_old_v1_database_can_restore_and_continue(study, tmp_path):
    import hashlib

    service, _, _, original_request, *_ = study

    def mutate(entries):
        name = "manual-study/manual-study.sqlite3"
        copied = tmp_path / "old-v1.sqlite3"
        copied.write_bytes(entries[name])
        with closing(sqlite3.connect(copied)) as db:
            for row in db.execute(
                "SELECT name FROM sqlite_schema WHERE type='index' AND sql IS NOT NULL"
            ).fetchall():
                db.execute('DROP INDEX "' + row[0].replace('"', '""') + '"')
            for table in ("exercises", "attempts"):
                columns = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
                for column in ("status", "metadata"):
                    if column in columns:
                        db.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
            db.commit()
        entries[name] = copied.read_bytes()
        manifest = json.loads(entries["manifest.json"])
        manifest["schema_version"] = LEGACY_SCHEMA_VERSION
        manifest["coverage"] = LEGACY_COVERAGE
        manifest["counts"] = {key: manifest["counts"][key] for key in LEGACY_COUNT_KEYS}
        for item in manifest["files"]:
            if item["path"] == name:
                item.update(
                    bytes=len(entries[name]), sha256=hashlib.sha256(entries[name]).hexdigest()
                )
        entries["manifest.json"] = json.dumps(manifest).encode()

    raw = rewrite(service.export(), mutate)
    preview = service.preview(raw)
    assert preview["schema_version"] == LEGACY_SCHEMA_VERSION
    result = service.restore(preview["preview_token"], confirmed=True)
    with workspace_context(result["workspace_id"]):
        store = get_manual_study_store()
        assert store.submit(original_request)["replayed"]
        store.submit(request())
        assert store.attempts()["total"] == 2


@pytest.mark.parametrize(
    "version", [COURSE_TASK_SCHEMA_VERSION, LEARNING_SPACE_SCHEMA_VERSION, SCHEMA_VERSION]
)
def test_study_package_preserves_learning_space_and_accepts_old_course_rows(study, version):
    from deeptutor.services.courses import CourseService

    service, *_ = study
    registry = CourseService()
    created = registry.create(
        name="Probability goal",
        kind="goal",
        subject_family="stem",
        goal={"description": "Work through probability exercises", "weekly_minutes": 180},
    )
    original = registry.confirm_goal_roadmap(
        created.id,
        [{"title": "Conditional probability", "topics": ["Check Bayes' rule"]}],
        revision=created.updated_at,
    )

    def legacy_package(entries):
        manifest = json.loads(entries["manifest.json"])
        manifest["schema_version"] = version
        manifest["coverage"] = COURSE_TASK_COVERAGE
        manifest["counts"] = {key: manifest["counts"][key] for key in COURSE_TASK_COUNT_KEYS}
        if version == COURSE_TASK_SCHEMA_VERSION:
            course_index = json.loads(entries[COURSES_PATH])
            row = course_index["courses"][0]
            for key in ("kind", "subject_family", "goal"):
                row.pop(key)
            row["syllabus"][0]["source"] = "manual"
            course_bytes = json.dumps(course_index).encode()
            entries[COURSES_PATH] = course_bytes
            for entry in manifest["files"]:
                if entry["path"] == COURSES_PATH:
                    entry.update(
                        bytes=len(course_bytes), sha256=hashlib.sha256(course_bytes).hexdigest()
                    )
        entries["manifest.json"] = json.dumps(manifest).encode()

    raw = service.export()
    if version != SCHEMA_VERSION:
        raw = rewrite(raw, legacy_package)
    preview = service.preview(raw)
    assert preview["schema_version"] == version
    assert preview["counts"]["courses"] == 1
    operation = service.restore(preview["preview_token"], confirmed=True)
    with workspace_context(operation["workspace_id"]):
        restored = CourseService().get(created.id)
        if version == COURSE_TASK_SCHEMA_VERSION:
            assert (restored.kind, restored.subject_family, restored.goal) == (
                "course",
                "general",
                None,
            )
            assert restored.syllabus[0].source == "manual"
            assert restored.syllabus[0].id == original.syllabus[0].id
        else:
            assert restored.to_dict() == original.to_dict()


def test_package_carries_study_libraries_and_link_bindings(study):
    """The batch-3 relation store rides the existing package: topics and
    their explicit associations export under ``study-libraries/`` and
    restore verbatim into the new workspace — references, not rewrites."""
    from deeptutor.services.study_membership import StudyMembershipStore

    service, *_rest, workspaces = study
    store = StudyMembershipStore()
    topic = store.create_topic(name="交叉复习")
    link, created = store.add_link(
        library_id=f"topic:{topic.id}",
        kind="course_material",
        ref_id="cm_foreign0001",
        course_id="course_source01",
        label="借用原件",
    )
    web, _ = store.add_link(
        library_id=f"topic:{topic.id}",
        kind="web_link",
        ref_id="https://example.org/read",
        status="pending",
        url="https://example.org/read",
        task_id="card_x1",
    )

    raw = service.export()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        assert archive.read("study-libraries/libraries.json")
        manifest = json.loads(archive.read("manifest.json"))
    assert manifest["counts"]["study_libraries"] == 1
    assert manifest["counts"]["library_links"] == 2
    assert manifest["coverage"]["study_libraries"] == "included"
    assert manifest["coverage"]["library_links"] == "included_as_saved_references"

    result = service.restore(service.preview(raw)["preview_token"], confirmed=True)
    with workspace_context(result["workspace_id"]):
        restored = StudyMembershipStore()
        assert restored.get_topic(topic.id).name == "交叉复习"
        rows = {row.id: row for row in restored.links_for(f"topic:{topic.id}")}
        assert rows[link.id].ref_id == "cm_foreign0001"
        assert rows[link.id].course_id == "course_source01"
        assert rows[web.id].status == "pending"
        assert rows[web.id].task_id == "card_x1"
    # The source workspace kept its own copy untouched.
    assert store.get_topic(topic.id).name == "交叉复习"


def test_package_restores_saved_questions_into_its_new_workspace(study):
    from deeptutor.services.courses import CourseService

    service, directory, *_rest, workspaces = study
    course = CourseService().create(name="Decision theory")
    store = DoubtStore()
    saved = store.create(course_id=course.id, text="何时用条件期望？")
    saved = store.set_resolved(saved.id, resolved=True, revision=saved.revision)
    original = store.path.read_bytes()
    (directory / "study-pages").mkdir()
    (directory / "study-pages" / "sp_private.json").write_text('{"private": true}')
    outside = workspaces.create_workspace("Separate questions")
    with workspace_context(outside["workspace_id"]):
        other_course = CourseService().create(name="Separate course")
        other = DoubtStore().create(course_id=other_course.id, text="Private separate scope")

    raw = service.export()
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        assert archive.read(DOUBTS_PATH) == original
        assert not any(path.startswith("study-pages/") for path in archive.namelist())
        assert other.id not in archive.read(DOUBTS_PATH).decode()
    preview = service.preview(raw)
    assert preview["counts"]["learner_doubts"] == 1
    assert preview["coverage"]["study_pages"] == "excluded"
    assert preview["coverage"]["study_methods"] == "separate_export"

    result = service.restore(preview["preview_token"], confirmed=True)
    assert result["workspace_id"] != service.scope.workspace_id
    with workspace_context(result["workspace_id"]):
        restored = DoubtStore()
        assert restored.list() == [saved]
        edited = restored.set_resolved(saved.id, resolved=False, revision=saved.revision)
    replay = service.restore(preview["preview_token"], confirmed=True)
    assert replay["replayed"] and replay["workspace_id"] == result["workspace_id"]
    with workspace_context(result["workspace_id"]):
        assert DoubtStore().get(saved.id) == edited
    assert store.get(saved.id) == saved
    assert store.path.read_bytes() == original


@pytest.mark.parametrize("variant", ["duplicate", "invalid_timestamp", "scope_field", "v3"])
def test_package_rejects_hash_valid_incompatible_saved_questions(study, variant):
    from deeptutor.services.courses import CourseService

    service, *_ = study
    course = CourseService().create(name="Real learning space")
    DoubtStore().create(course_id=course.id, text="How does the definition apply here?")

    def mutate(entries):
        data = json.loads(entries[DOUBTS_PATH])
        row = data["items"][0]
        manifest = json.loads(entries["manifest.json"])
        if variant == "duplicate":
            data["items"].append(row)
            manifest["counts"]["learner_doubts"] = 2
        elif variant == "invalid_timestamp":
            row["updated_at"] = True
        elif variant == "scope_field":
            row["workspace_id"] = "someone-else"
        else:
            manifest["schema_version"] = LEARNING_SPACE_SCHEMA_VERSION
            manifest["coverage"] = COURSE_TASK_COVERAGE
            manifest["counts"].pop("learner_doubts")
        payload = json.dumps(data).encode()
        entries[DOUBTS_PATH] = payload
        for item in manifest["files"]:
            if item["path"] == DOUBTS_PATH:
                item.update(bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())
        entries["manifest.json"] = json.dumps(manifest).encode()

    raw = rewrite(service.export(), mutate)
    with pytest.raises(StudyBackupError, match="saved question"):
        service.preview(raw)


def test_package_restores_scoped_task_course_history_and_source_provenance(study):
    from deeptutor.services.courses import CourseService
    from deeptutor.services.task_board import CreateCard, UpdateCard, get_task_board_store

    service, *_rest, workspaces = study
    source_id = service.scope.workspace_id
    course = CourseService().create(name="Synthetic economics")
    board = get_task_board_store()
    created = board.create(
        CreateCard(
            title="Draft an outline",
            workspace_id=source_id,
            course_id=course.id,
            artifact="First draft",
        )
    )
    task_id = created.created_card_id
    board.update(task_id, UpdateCard(artifact="Revised draft"))
    records = board.export_workspace_tasks(source_id)
    source = {
        "kb_ref": f"workspace:{source_id}:kb:synthetic",
        "document_key": "chapter.md",
        "source_digest": "f" * 64,
    }
    # Import only a reference, deliberately without the original file. It
    # must remain unavailable, and must not resolve against another scope.
    records[0]["task"]["sources"] = [source]
    intermediate = workspaces.create_workspace("Synthetic reference owner")["workspace_id"]
    remapped = board.restore_workspace_tasks(intermediate, records)
    other = workspaces.create_workspace("Unrelated private workspace")["workspace_id"]
    board.create(CreateCard(title="Do not export this", workspace_id=other))
    board.create(CreateCard(title="Unassigned task"))
    original_course = (service.scope.workspace_dir / "courses" / "courses.json").read_bytes()
    with workspace_context(intermediate):
        path = get_path_service().get_workspace_dir() / "courses" / "courses.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(original_course)
        copied_service = get_study_backup_service()
        raw = copied_service.export()
        preview = copied_service.preview(raw)
        assert preview["counts"]["courses"] == 1
        assert preview["counts"]["tasks"] == 1
        assert preview["counts"]["artifact_versions"] == 2
        assert preview["counts"]["task_sources"] == 1
        assert preview["coverage"]["source_originals"] == "reference_only"
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            assert json.loads(archive.read(TASKS_PATH))[0]["task"]["id"] == remapped[task_id]
            assert set(archive.namelist()) == {"manifest.json", "courses/courses.json", TASKS_PATH}
        result = copied_service.restore(preview["preview_token"], confirmed=True)
    target = result["workspace_id"]
    restored = board.export_workspace_tasks(target)
    assert len(restored) == 1
    assert restored[0]["task"]["id"] not in {task_id, remapped[task_id]}
    assert restored[0]["task"]["workspace_id"] == target
    assert restored[0]["task"]["course_id"] == course.id
    assert restored[0]["task"]["sources"][0]["kb_ref"] == source["kb_ref"]
    assert restored[0]["task"]["sources"][0]["source_digest"] == source["source_digest"]
    assert restored[0]["artifact_versions"] == records[0]["artifact_versions"]
    with workspace_context(target):
        assert CourseService().get(course.id).name == course.name
        checked = board.source_status(restored[0]["task"]["id"]).items[0]
        assert checked.available is False
        board.update(restored[0]["task"]["id"], UpdateCard(artifact="New target edit"))
    replay = copied_service.restore(preview["preview_token"], confirmed=True)
    assert replay["replayed"] and replay["workspace_id"] == target
    assert board.export_workspace_tasks(target)[0]["task"]["artifact"] == "New target edit"
    assert board.export_workspace_tasks(source_id)[0]["task"]["artifact"] == "Revised draft"


def test_hash_valid_package_with_unreadable_course_data_cannot_be_previewed(study):
    import hashlib

    from deeptutor.services.courses import CourseService
    from deeptutor.services.study_backup.service import COURSES_PATH

    service, *_rest, workspaces = study
    CourseService().create(name="Synthetic course")

    def mutate(entries):
        index = json.loads(entries[COURSES_PATH])
        index["courses"][0]["syllabus"] = [{"title": "Lesson", "position": {"invalid": True}}]
        entries[COURSES_PATH] = json.dumps(index).encode()
        manifest = json.loads(entries["manifest.json"])
        for item in manifest["files"]:
            if item["path"] == COURSES_PATH:
                payload = entries[COURSES_PATH]
                item.update(bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest())
        entries["manifest.json"] = json.dumps(manifest).encode()

    before = workspaces.list_workspaces()
    with pytest.raises(StudyBackupError, match="course resource or syllabus"):
        service.preview(rewrite(service.export(), mutate))
    assert workspaces.list_workspaces() == before


def test_interrupted_restore_reuses_target_without_duplicate_data(study, monkeypatch):
    from deeptutor.services.study_backup import service as backup_module

    service, *_rest, workspaces = study
    token = service.preview(service.export())["preview_token"]
    before = {row["workspace_id"] for row in workspaces.list_workspaces()}
    original_write = backup_module._write

    def interrupted(path, raw):
        if path.name == "notebooks_index.json":
            raise OSError("Synthetic interrupted target write")
        return original_write(path, raw)

    monkeypatch.setattr(backup_module, "_write", interrupted)
    with pytest.raises(OSError, match="Synthetic interrupted"):
        service.restore(token, confirmed=True)
    partial = {row["workspace_id"] for row in workspaces.list_workspaces()} - before
    assert len(partial) == 1
    monkeypatch.setattr(backup_module, "_write", original_write)
    result = service.restore(token, confirmed=True)
    assert result["workspace_id"] in partial
    assert {row["workspace_id"] for row in workspaces.list_workspaces()} - before == partial
    with workspace_context(result["workspace_id"]):
        assert get_manual_study_store().attempts()["total"] == 1
        assert len(get_notebook_manager().list_notebooks()) == 1


def test_composite_primary_key_is_not_a_supported_manual_schema(study, tmp_path):
    import hashlib
    import re

    service, *_ = study

    def mutate(entries):
        name = "manual-study/manual-study.sqlite3"
        copied = tmp_path / "composite.sqlite3"
        copied.write_bytes(entries[name])
        with closing(sqlite3.connect(copied)) as db:
            sql = db.execute("SELECT sql FROM sqlite_schema WHERE name='attempts'").fetchone()[0]
            for row in db.execute(
                "SELECT name FROM sqlite_schema WHERE type='index' AND sql IS NOT NULL"
            ).fetchall():
                db.execute('DROP INDEX "' + row[0].replace('"', '""') + '"')
            changed = re.sub(r"\bid TEXT PRIMARY KEY", "id TEXT", sql, count=1)
            assert changed != sql
            changed = changed.rstrip().removesuffix(")") + ", PRIMARY KEY(id,exercise_id))"
            db.execute("ALTER TABLE attempts RENAME TO old_attempts")
            db.execute(changed)
            db.execute("INSERT INTO attempts SELECT * FROM old_attempts")
            db.execute("DROP TABLE old_attempts")
            db.commit()
        entries[name] = copied.read_bytes()
        manifest = json.loads(entries["manifest.json"])
        for item in manifest["files"]:
            if item["path"] == name:
                item.update(
                    bytes=len(entries[name]), sha256=hashlib.sha256(entries[name]).hexdigest()
                )
        entries["manifest.json"] = json.dumps(manifest).encode()

    with pytest.raises(StudyBackupError, match="primary keys"):
        service.preview(rewrite(service.export(), mutate))


@pytest.mark.parametrize(
    "attack",
    [
        "snapshot_json",
        "snapshot_list",
        "metadata_list",
        "exercise_identity",
        "attempt_identity",
        "revision_identity",
    ],
)
def test_hash_valid_but_unreplayable_json_or_receipt_binding_is_rejected(study, tmp_path, attack):
    import hashlib

    service, *_ = study

    def mutate(entries):
        name = "manual-study/manual-study.sqlite3"
        copied = tmp_path / "bad-value.sqlite3"
        copied.write_bytes(entries[name])
        with closing(sqlite3.connect(copied)) as db:
            if attack == "metadata_list":
                columns = {row[1] for row in db.execute("PRAGMA table_info(attempts)")}
                if "metadata" not in columns:
                    db.execute("ALTER TABLE attempts ADD COLUMN metadata TEXT DEFAULT '{}'")
                db.execute("UPDATE attempts SET metadata='[]'")
            else:
                saved = json.loads(
                    db.execute("SELECT exercise_snapshot FROM attempts").fetchone()[0]
                )
                if attack == "snapshot_json":
                    value = "{"
                elif attack == "snapshot_list":
                    value = "[]"
                else:
                    if attack == "exercise_identity":
                        saved["id"] = str(uuid4())
                    if attack == "attempt_identity":
                        saved["last_attempt_id"] = str(uuid4())
                    if attack == "revision_identity":
                        saved["revision"] += 1
                    value = json.dumps(saved)
                db.execute("UPDATE attempts SET exercise_snapshot=?", (value,))
            db.commit()
        entries[name] = copied.read_bytes()
        manifest = json.loads(entries["manifest.json"])
        for item in manifest["files"]:
            if item["path"] == name:
                item.update(
                    bytes=len(entries[name]), sha256=hashlib.sha256(entries[name]).hexdigest()
                )
        entries["manifest.json"] = json.dumps(manifest).encode()

    with pytest.raises(StudyBackupError):
        service.preview(rewrite(service.export(), mutate))


@pytest.mark.parametrize("column", ["attempt_count", "updated_at", "created_at"])
def test_hash_valid_but_missing_native_required_column_is_rejected(study, tmp_path, column):
    import hashlib

    service, *_ = study
    raw = service.export()

    def mutate(entries):
        name = "manual-study/manual-study.sqlite3"
        copied = tmp_path / "missing-column.sqlite3"
        copied.write_bytes(entries[name])
        with closing(sqlite3.connect(copied)) as db:
            for row in db.execute(
                "SELECT name FROM sqlite_schema WHERE type='index' AND sql IS NOT NULL"
            ).fetchall():
                db.execute('DROP INDEX "' + row[0].replace('"', '""') + '"')
            table = "attempts" if column == "created_at" else "exercises"
            db.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
            db.commit()
        entries[name] = copied.read_bytes()
        manifest = json.loads(entries["manifest.json"])
        for item in manifest["files"]:
            if item["path"] == name:
                item.update(
                    bytes=len(entries[name]), sha256=hashlib.sha256(entries[name]).hexdigest()
                )
        entries["manifest.json"] = json.dumps(manifest).encode()

    with pytest.raises(StudyBackupError, match="columns"):
        service.preview(rewrite(raw, mutate))


def _child_lock(root, queue):
    try:
        with study_data_lock(Path(root), timeout=0.2):
            queue.put("unexpected_acquisition")
    except TimeoutError:
        queue.put("blocked_by_parent")


def test_shared_lock_reentrant_thread_and_cross_process(tmp_path):
    root = tmp_path / "scope"
    with study_data_lock(root), study_data_lock(root):

        def blocked():
            with pytest.raises(TimeoutError), study_data_lock(root, timeout=0.1):
                pass

        with ThreadPoolExecutor(max_workers=1) as pool:
            pool.submit(blocked).result(timeout=2)
        context = multiprocessing.get_context("fork")
        queue = context.Queue()
        process = context.Process(target=_child_lock, args=(str(root), queue))
        process.start()
        try:
            assert queue.get(timeout=2) == "blocked_by_parent"
        finally:
            process.join(timeout=2)
            if process.is_alive():
                process.terminate()
                process.join(timeout=2)
            queue.close()
        assert process.exitcode == 0
    with study_data_lock(root, timeout=0.2):
        pass


def test_snapshot_waits_for_complete_cooperative_cross_store_write(study):
    service, directory, *_ = study
    started = threading.Event()
    release = threading.Event()

    def writer():
        with study_data_lock(directory):
            database = directory / "manual-study/manual-study.sqlite3"
            with closing(sqlite3.connect(database)) as db:
                db.execute("UPDATE exercises SET topic='same-transaction-marker'")
                db.commit()
            started.set()
            assert release.wait(timeout=3)
            path = directory / "notebook/notebooks_index.json"
            value = json.loads(path.read_text())
            value["snapshot_marker"] = "same-transaction-marker"
            path.write_text(json.dumps(value))

    with ThreadPoolExecutor(max_workers=2) as pool:
        writing = pool.submit(writer)
        assert started.wait(timeout=2)
        exporting = pool.submit(service.export)
        time.sleep(0.05)
        assert not exporting.done()
        release.set()
        writing.result(timeout=3)
        raw = exporting.result(timeout=3)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        assert (
            json.loads(archive.read("notebook/notebooks_index.json"))["snapshot_marker"]
            == "same-transaction-marker"
        )
        copied = service.root / "test-marker.sqlite3"
        copied.write_bytes(archive.read("manual-study/manual-study.sqlite3"))
    with closing(sqlite3.connect(copied)) as db:
        assert db.execute("SELECT topic FROM exercises").fetchone()[0] == "same-transaction-marker"
