"""Native manual notes retain idempotency receipts and protect edited copies."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from uuid import uuid4

import pytest

from deeptutor.services.notebook.service import (
    NotebookCorruptedError,
    NotebookManager,
    NotebookTargetNotFound,
    NotebookWriteConflict,
)


def values(notebook_id, **changes):
    return {
        "notebook_ids": [notebook_id],
        "client_request_id": str(uuid4()),
        "record_type": "manual",
        "title": "Human title",
        "user_query": "",
        "output": "An authored explanation.",
        "summary": "",
        "metadata": {"topic": "History", "contains_ai_content": False, "authorship": "ai"},
        **changes,
    }


def test_creation_receipt_survives_restart_and_edit_without_restoring_old_text(tmp_path):
    manager = NotebookManager(str(tmp_path))
    notebook = manager.create_notebook("Notebook")
    request = values(notebook["id"])
    first = manager.add_record(**request)
    record = first["record"]
    assert record["metadata"]["authorship"] == "human"
    assert record["metadata"]["contains_ai_content"] is False
    assert record["origin"] == "manual"
    updated = manager.update_record(
        notebook["id"],
        record["id"],
        output="Edited later.",
        expected_revision=1,
        metadata={"_manual_create_sha256": "poison", "authorship": "ai", "topic": "Updated topic"},
    )
    assert updated["revision"] == 2
    assert updated["metadata"] == {
        "topic": "Updated topic",
        "contains_ai_content": False,
        "authorship": "human",
    }
    restarted = NotebookManager(str(tmp_path))
    replayed = restarted.add_record(**request)
    assert replayed == {**first, "replayed": True}
    current = restarted.get_record(notebook["id"], record["id"])
    assert current["output"] == "Edited later."
    assert current["revision"] == 2
    assert current["created_at"] == record["created_at"]
    assert current["_manual_create_sha256"] == record["_manual_create_sha256"]
    assert current["_manual_create_receipt"] == record
    with pytest.raises(NotebookWriteConflict):
        restarted.add_record(**{**request, "output": "Changed creation payload"})
    assert len(restarted.get_records(notebook["id"])) == 1


def test_explicit_ai_content_is_mixed_and_remains_manual_origin(tmp_path):
    manager = NotebookManager(str(tmp_path))
    notebook = manager.create_notebook("Notebook")
    result = manager.add_record(
        **values(
            notebook["id"],
            metadata={"contains_ai_content": True, "authorship": "human"},
        )
    )
    record = result["record"]
    assert record["type"] == "manual"
    assert record["origin"] == "manual"
    assert record["metadata"]["authorship"] == "mixed"
    changed = manager.update_record(
        notebook["id"],
        record["id"],
        metadata={"contains_ai_content": False},
        expected_revision=1,
    )
    assert changed["metadata"]["authorship"] == "human"


def test_concurrent_identical_manual_creates_use_one_record(tmp_path):
    manager = NotebookManager(str(tmp_path))
    notebook = manager.create_notebook("Notebook")
    request = values(notebook["id"])
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: manager.add_record(**request), range(20)))
    assert len({row["record"]["id"] for row in results}) == 1
    assert sum(not row["replayed"] for row in results) == 1
    assert len(manager.get_records(notebook["id"])) == 1


@pytest.mark.parametrize("damage", ["missing", "{bad", "[]"])
def test_every_target_is_checked_before_any_manual_write(tmp_path, damage):
    manager = NotebookManager(str(tmp_path))
    a = manager.create_notebook("First")["id"]
    b = manager.create_notebook("Second")["id"]
    if damage == "missing":
        manager._get_notebook_file(b).unlink()
        error = NotebookTargetNotFound
    else:
        manager._get_notebook_file(b).write_text(damage)
        error = NotebookCorruptedError
    with pytest.raises(error):
        manager.add_record(**values(a, notebook_ids=[a, b]))
    assert manager.get_records(a) == []


def test_interrupted_index_write_replays_existing_saved_manual_without_duplicate(
    tmp_path, monkeypatch
):
    manager = NotebookManager(str(tmp_path))
    notebook = manager.create_notebook("Notebook")["id"]
    request = values(notebook)
    original_touch = manager._touch_index_entry
    monkeypatch.setattr(
        manager,
        "_touch_index_entry",
        lambda *_: (_ for _ in ()).throw(OSError("simulated index write failure")),
    )
    with pytest.raises(OSError):
        manager.add_record(**request)
    saved = deepcopy(manager.get_records(notebook))
    assert len(saved) == 1
    monkeypatch.setattr(manager, "_touch_index_entry", original_touch)
    replay = manager.add_record(**request)
    assert replay["replayed"] is True
    assert replay["record"] == saved[0]["_manual_create_receipt"]
    assert replay["added_to_notebooks"] == [notebook]
    assert manager.get_records(notebook) == saved


def test_only_edited_copy_changes_and_stale_editor_fails(tmp_path):
    manager = NotebookManager(str(tmp_path))
    a, b = [manager.create_notebook(name)["id"] for name in ("A", "B")]
    request = values(a, notebook_ids=[a, b])
    result = manager.add_record(**request)
    record_id = result["record"]["id"]
    manager.update_record(a, record_id, output="A only", expected_revision=1)
    assert manager.get_record(b, record_id)["output"] == request["output"]
    with pytest.raises(NotebookWriteConflict):
        manager.update_record(a, record_id, output="stale overwrite", expected_revision=1)
    assert manager.get_record(a, record_id)["output"] == "A only"


@pytest.mark.parametrize("overlap", [False, True])
def test_workspace_request_cannot_retarget_disjoint_or_overlapping_notebooks(tmp_path, overlap):
    manager = NotebookManager(str(tmp_path))
    a, b, c = [manager.create_notebook(name)["id"] for name in ("A", "B", "C")]
    original = [a, b] if overlap else [a]
    changed = [b, c] if overlap else [b]
    request = values(a, notebook_ids=original)
    saved = manager.add_record(**request)
    with pytest.raises(NotebookWriteConflict):
        NotebookManager(str(tmp_path)).add_record(**{**request, "notebook_ids": changed})
    assert all(len(manager.get_records(target)) == 1 for target in original)
    assert manager.get_records(c if overlap else b) == []
    assert manager.add_record(**request) == {**saved, "replayed": True}


@pytest.mark.parametrize("overlap", [False, True])
def test_concurrent_same_request_with_different_targets_has_one_scope_owner(tmp_path, overlap):
    managers = [NotebookManager(str(tmp_path)), NotebookManager(str(tmp_path))]
    a, b, c = [managers[0].create_notebook(name)["id"] for name in ("A", "B", "C")]
    targets = [[a, b], [b, c]] if overlap else [[a], [b]]
    request = values(a)

    def submit(index):
        try:
            result = managers[index % 2].add_record(
                **{**request, "notebook_ids": targets[index % 2]}
            )
            return targets[index % 2], result
        except NotebookWriteConflict:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(submit, range(20)))
    successes = [row for row in results if row is not None]
    owner = successes[0][0]
    assert all(row[0] == owner for row in successes)
    assert sum(not row[1]["replayed"] for row in successes) == 1
    assert sum(len(managers[0].get_records(target)) for target in (a, b, c)) == len(owner)


def test_multi_target_interruption_repairs_remaining_copy_with_original_timestamp(
    tmp_path, monkeypatch
):
    manager = NotebookManager(str(tmp_path))
    a, b = sorted(manager.create_notebook(name)["id"] for name in ("A", "B"))
    request = values(a, notebook_ids=[a, b])
    save = manager._save_notebook

    def fail_second(target, data):
        if target == b:
            raise OSError("Simulated second notebook write failure")
        save(target, data)

    monkeypatch.setattr(manager, "_save_notebook", fail_second)
    with pytest.raises(OSError):
        manager.add_record(**request)
    [first] = manager.get_records(a)
    assert manager.get_records(b) == []
    restarted = NotebookManager(str(tmp_path))
    result = restarted.add_record(**request)
    assert result["added_to_notebooks"] == [a, b]
    assert result["record"] == first["_manual_create_receipt"]
    assert restarted.get_records(b)[0]["created_at"] == first["created_at"]
    assert all(len(restarted.get_records(target)) == 1 for target in (a, b))
    assert restarted.add_record(**request)["replayed"] is True


def test_existing_receipt_without_scope_intent_is_adopted_not_evaded(tmp_path):
    manager = NotebookManager(str(tmp_path))
    a, b = [manager.create_notebook(name)["id"] for name in ("A", "B")]
    request = values(a)
    saved = manager.add_record(**request)
    # Simulate the already preserved 65-test version, which had embedded
    # creation receipts but no workspace-level intent.
    (tmp_path / ".manual-record-requests" / (request["client_request_id"] + ".json")).unlink()
    with pytest.raises(NotebookWriteConflict):
        manager.add_record(**{**request, "notebook_ids": [b]})
    assert manager.get_records(b) == []
    assert manager.add_record(**request) == {**saved, "replayed": True}


def test_workspace_intent_does_not_resurrect_deleted_note_and_is_scoped(tmp_path):
    a = NotebookManager(str(tmp_path / "workspace-A"))
    b = NotebookManager(str(tmp_path / "workspace-B"))
    aid, bid = a.create_notebook("A")["id"], b.create_notebook("B")["id"]
    request = values(aid)
    first = a.add_record(**request)
    assert b.add_record(**{**request, "notebook_ids": [bid]})["replayed"] is False
    assert a.remove_record(aid, first["record"]["id"])
    with pytest.raises(NotebookWriteConflict):
        a.add_record(**request)
    assert a.get_records(aid) == []
