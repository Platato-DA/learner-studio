"""Course material index ownership across workers sharing one study folder."""

from concurrent.futures import ThreadPoolExecutor
import multiprocessing
from threading import Event

import pytest

from deeptutor.services.course_materials import (
    CourseMaterialService,
    MaterialConflictError,
    MaterialNotFoundError,
)
from deeptutor.services.course_materials import service as material_store
from deeptutor.services.course_materials.extract import MaterialExtractionError

OLD = b"First lecture about the origin of stars and their initial chemical composition."
NEW = b"Second lecture about the expansion of the universe and its measurable effects."


def _upload_pairs(root, side, barrier, results):
    service = CourseMaterialService(root, reconcile=False)
    source = root.parent / f"upload-{side}.txt"
    for number in range(6):
        # Same name, different bytes. In the last round, different names, same bytes.
        name = f"notes-{side}.txt" if number == 5 else "notes.txt"
        source.write_bytes(OLD if number == 5 or side == 0 else NEW)
        course = f"course-{number}"
        barrier.wait(timeout=20)
        try:
            row = service.import_material_from_path(
                course, filename=name, source_path=source, background=False, confirm_replace=True
            )
            results.put((course, row.id, row.status))
        except MaterialNotFoundError:
            results.put((course, None, "missing"))
        barrier.wait(timeout=20)


def test_parallel_uploads_keep_each_receipt_index_original_and_job(tmp_path):
    root = tmp_path / "course-materials"
    ctx = multiprocessing.get_context("spawn")
    barrier, results = ctx.Barrier(2), ctx.Queue()
    workers = [
        ctx.Process(target=_upload_pairs, args=(root, side, barrier, results)) for side in (0, 1)
    ]
    for worker in workers:
        worker.start()
    try:
        receipts = [results.get(timeout=30) for _ in range(12)]
        for worker in workers:
            worker.join(timeout=20)
            assert worker.exitcode == 0
    finally:
        for worker in workers:
            if worker.is_alive():
                worker.terminate()
                worker.join(timeout=10)
        results.close()
        results.join_thread()
    service = CourseMaterialService(root, reconcile=False)
    for number in range(6):
        course = f"course-{number}"
        rows = service.list_materials(course)
        ids = {row.id for row in rows}
        assert len(ids) == (1 if number == 5 else 2)
        assert ids == {item for scope, item, _ in receipts if scope == course}
        assert ids == {file.parent.name for file in (root / course).glob("cm_*/original.txt")}
        if number != 5:
            assert all(status == "ready" for scope, _, status in receipts if scope == course)
        assert {service.read_original(course, r.id, version=r.version)[1] for r in rows} == (
            {OLD} if number == 5 else {OLD, NEW}
        )
        for row in rows:
            job = service.get_job(course, row.id)
            assert row.task_id == job.task_id
            assert row.status == job.state == "ready"


@pytest.fixture
def service(tmp_path):
    return CourseMaterialService(tmp_path / "course-materials")


def _check_replacement(service, replacement):
    reopened = CourseMaterialService(service.root)
    row, job = reopened.get_material_with_job("course", replacement.id)
    assert row.version == replacement.version
    assert row.task_id == job.task_id == replacement.task_id
    assert row.status == job.state == "ready"
    assert reopened.read_original("course", row.id, version=row.version) == ("new.txt", NEW)
    assert reopened.page_text("course", row.id, 1)["page"]["text"] == NEW.decode()


def test_retry_losing_its_snapshot_rejects_the_stale_request(service, monkeypatch):
    old = service.import_material("course", filename="old.txt", data=OLD, background=False)
    other = CourseMaterialService(service.root, reconcile=False)
    read = other.get_material
    snapshot, release = Event(), Event()

    def paused_read(*args):
        row = read(*args)
        if not snapshot.is_set():
            snapshot.set()
            assert release.wait(10)
        return row

    monkeypatch.setattr(other, "get_material", paused_read)
    with ThreadPoolExecutor(max_workers=1) as pool:
        retry = pool.submit(other.retry, "course", old.id, version=old.version, background=False)
        try:
            assert snapshot.wait(10)
            new = service.replace_original(
                "course",
                old.id,
                filename="new.txt",
                data=NEW,
                expected_version=old.version,
                background=False,
            )
        finally:
            release.set()
        with pytest.raises(MaterialConflictError):
            retry.result(10)
    _check_replacement(service, new)


@pytest.mark.parametrize("failure", [False, True])
def test_synchronous_reread_reports_conflict_when_ownership_changes(service, monkeypatch, failure):
    old = service.import_material("course", filename="old.txt", data=OLD, background=False)
    reader = CourseMaterialService(service.root, reconcile=False)
    extract = material_store.extract_original
    snapshot, release = Event(), Event()

    def paused_extract(*args, **kwargs):
        result = extract(*args, **kwargs)
        snapshot.set()
        assert release.wait(10)
        if failure:
            raise MaterialExtractionError("time_budget")
        return result

    with monkeypatch.context() as patch, ThreadPoolExecutor(max_workers=1) as pool:
        patch.setattr(material_store, "extract_original", paused_extract)
        patch.setattr(service, "_spawn", lambda *args, **kwargs: None)
        retry = pool.submit(reader.retry, "course", old.id, version=old.version, background=False)
        try:
            assert snapshot.wait(10)
            new = service.replace_original("course", old.id, filename="new.txt", data=NEW)
        finally:
            release.set()
        with pytest.raises(MaterialConflictError):
            retry.result(10)
    assert service.get_job("course", old.id).task_id == new.task_id
    service.process("course", old.id)
    _check_replacement(service, new)


def test_unpublished_upload_leaves_no_orphan_original(service, monkeypatch):
    def fail_save(_material):
        raise OSError("Index write failed")

    monkeypatch.setattr(service, "_save", fail_save)
    with pytest.raises(OSError, match="Index write failed"):
        service.import_material("course", filename="old.txt", data=OLD, background=False)
    assert not service.list_materials("course")
    assert not list((service.root / "course").glob("cm_*"))


def test_realign_cannot_replace_a_newer_original_with_previous_analysis(service, monkeypatch):
    old = service.import_material("course", filename="old.txt", data=OLD, background=False)
    derive = material_store.derive_knowledge_points
    writer = CourseMaterialService(service.root, reconcile=False)
    replacements = []

    def replace_during_analysis(*args, **kwargs):
        result = derive(*args, **kwargs)
        replacements.append(
            writer.replace_original(
                "course", old.id, filename="new.txt", data=NEW, background=False
            )
        )
        return result

    monkeypatch.setattr(material_store, "derive_knowledge_points", replace_during_analysis)
    with pytest.raises(MaterialConflictError):
        service.realign("course", old.id, [])
    _check_replacement(service, replacements[0])


def test_delayed_parser_cannot_claim_the_task_that_replaced_it(service, monkeypatch):
    old = service.import_material("course", filename="old.txt", data=OLD, background=False)
    delayed = []
    with monkeypatch.context() as patch:
        patch.setattr(
            material_store.threading.Thread, "start", lambda thread: delayed.append(thread)
        )
        service.retry("course", old.id, version=old.version)
    new = service.replace_original("course", old.id, filename="new.txt", data=NEW, background=False)
    delayed[0].run()
    _check_replacement(service, new)


def test_index_publication_acknowledgement_failure_does_not_remove_live_original(
    service, monkeypatch
):
    save = service._save

    def fail_after_save(material):
        save(material)
        raise OSError("Index acknowledgement failed")

    monkeypatch.setattr(service, "_save", fail_after_save)
    with pytest.raises(OSError, match="Index acknowledgement failed"):
        service.import_material("course", filename="old.txt", data=OLD, background=False)
    [row] = service.list_materials("course")
    assert service.read_original("course", row.id, version=row.version) == ("old.txt", OLD)


@pytest.mark.parametrize("replace", [False, True])
def test_spooled_upload_copy_does_not_block_workspace_writes(
    service, tmp_path, monkeypatch, replace
):
    from deeptutor.services.study_backup.locking import study_data_lock

    old = service.import_material("course", filename="old.txt", data=OLD, background=False)
    path = tmp_path / "new.txt"
    path.write_bytes(NEW)
    copy = material_store._copy_file_streaming
    started, release = Event(), Event()

    def paused_copy(*args):
        started.set()
        assert release.wait(10)
        copy(*args)

    monkeypatch.setattr(material_store, "_copy_file_streaming", paused_copy)
    with ThreadPoolExecutor(max_workers=1) as pool:
        upload = (
            service.replace_original_from_path if replace else service.import_material_from_path
        )
        args = ("course", old.id) if replace else ("course",)
        pending = pool.submit(upload, *args, filename="new.txt", source_path=path, background=False)
        try:
            assert started.wait(10)
            with study_data_lock(service.root.parent, timeout=1):
                assert service.read_original("course", old.id, version=old.version)[1] == OLD
        finally:
            release.set()
        assert pending.result(10).status == "ready"


def test_retry_index_failure_leaves_the_previous_job_and_original(service, monkeypatch):
    old = service.import_material("course", filename="old.txt", data=OLD, background=False)
    job = service.get_job("course", old.id)

    def fail_save(_material):
        raise OSError("Index write failed")

    monkeypatch.setattr(service, "_save", fail_save)
    with pytest.raises(OSError, match="Index write failed"):
        service.retry("course", old.id, version=old.version, background=False)
    # The polling API can reconstruct an absent job. Check the actual file as well.
    assert service._read_job("course", old.id) == job
    assert service.get_material("course", old.id).task_id == job.task_id
    assert service.read_original("course", old.id, version=old.version)[1] == OLD


def test_starting_a_queued_parse_keeps_its_attempt_number(service):
    old = service.import_material("course", filename="old.txt", data=OLD, background=False)
    assert service.get_job("course", old.id).attempt == 1
    service.retry("course", old.id, version=old.version, background=False)
    assert service.get_job("course", old.id).attempt == 2
    service.replace_original("course", old.id, filename="new.txt", data=NEW, background=False)
    assert service.get_job("course", old.id).attempt == 3


@pytest.mark.parametrize("operation", ["realign", "confirm_point"])
def test_edits_to_retained_pages_do_not_strand_a_background_reread(service, monkeypatch, operation):
    old = service.import_material("course", filename="old.txt", data=OLD, background=False)
    argument = [] if operation == "realign" else old.knowledge_points[0].id
    edit = getattr(service, operation)
    extract = material_store.extract_original
    entered, release = Event(), Event()

    def paused_extract(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return extract(*args, **kwargs)

    monkeypatch.setattr(material_store, "extract_original", paused_extract)
    delayed = []
    with monkeypatch.context() as patch:
        patch.setattr(
            material_store.threading.Thread, "start", lambda thread: delayed.append(thread)
        )
        queued = service.retry("course", old.id, version=old.version)

    def edit_rejected():
        try:
            edit("course", old.id, argument)
        except MaterialConflictError:
            return True
        return False

    [worker] = delayed
    assert queued.status == "queued"
    queued_conflict = edit_rejected()
    worker.start()
    try:
        assert entered.wait(10)
        assert service.get_material("course", old.id).status == "parsing"
        parsing_conflict = edit_rejected()
    finally:
        release.set()
        worker.join(timeout=10)
    assert not worker.is_alive()
    current, job = service.get_material_with_job("course", old.id)
    assert current.task_id == job.task_id == queued.task_id
    assert current.status == job.state == "ready"
    assert queued_conflict and parsing_conflict
    edit("course", old.id, argument)
