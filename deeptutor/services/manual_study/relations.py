"""Current-workspace local search and explicit, reversible study links."""

from __future__ import annotations

import math
from pathlib import Path

from deeptutor.services.study_backup.locking import study_data_lock

from .models import NoteReference, SourceReference
from .sources import check_source, check_sources


def public_note(record: dict, notebook: dict, *, excerpt: bool = False) -> dict:
    result = {
        key: value
        for key, value in record.items()
        if not key.startswith("_") and key not in {"output", "user_query"}
    }
    result.update(notebook_id=notebook["id"], notebook_name=notebook.get("name", notebook["id"]))
    result["record_type"] = record.get("type", "")
    if excerpt:
        result["excerpt"] = str(record.get("output", ""))[:240]
    return result


def scan_notes(manager) -> tuple[list[dict], list[dict]]:
    """Read native JSONs independently, retaining readable books if one fails."""
    records, errors = [], []
    with study_data_lock(manager.base_dir.parent):
        for path in sorted(manager.base_dir.glob("*.json")):
            if path == manager.index_file:
                continue
            try:
                if path.is_symlink():
                    raise ValueError("Notebook symlinks are not supported.")
                notebook = manager.get_notebook(path.stem)
                if (
                    not isinstance(notebook, dict)
                    or not isinstance(notebook.get("records"), list)
                    or notebook.get("id") != path.stem
                ):
                    raise ValueError("Invalid notebook structure.")
                book_records = []
                for record in notebook["records"]:
                    if not isinstance(record, dict) or not record.get("id"):
                        raise ValueError("Invalid note structure.")
                    for field in ("created_at", "updated_at"):
                        if field in record and (
                            type(record[field]) not in {float, int}
                            or not math.isfinite(record[field])
                        ):
                            raise ValueError("Invalid note timestamp.")
                    meta = record.get("metadata") or {}
                    if (
                        not isinstance(meta, dict)
                        or not isinstance(meta.get("tags", []), list)
                        or any(not isinstance(tag, str) for tag in meta.get("tags", []))
                    ):
                        raise ValueError("Invalid note metadata.")
                    book_records.append({"record": record, "notebook": notebook})
                records.extend(book_records)
            except (OSError, ValueError, RuntimeError, AttributeError, TypeError):
                errors.append(
                    {
                        "kind": "notebook",
                        "id": path.stem,
                        "code": "unreadable",
                        "message": "This notebook could not be read. Other saved data remains available.",
                    }
                )
    return records, errors


def _manager_for(store):
    from deeptutor.services.notebook.service import NotebookManager

    return NotebookManager(str(store.path.parent.parent / "notebook"))


def validate_links(links: dict, *, store=None, manager=None):
    """New or explicitly changed links must name accessible saved records."""
    from .store import ManualStudyStore

    if not any(
        links.get(key)
        for key in ("related_exercises", "related_attempts", "related_notes", "sources")
    ):
        return
    if store is None:
        store = ManualStudyStore(
            Path(manager.base_dir).parent / "manual-study" / "manual-study.sqlite3"
        )
    if manager is None and links.get("related_notes"):
        manager = _manager_for(store)
    for exercise_id in links.get("related_exercises", []):
        store.exercise(str(exercise_id))
    for attempt_id in links.get("related_attempts", []):
        store.attempt(str(attempt_id))
    for value in links.get("related_notes", []):
        ref = NoteReference.model_validate(value)
        path = manager._get_notebook_file(ref.notebook_id)
        if path.is_symlink() or manager.get_record(ref.notebook_id, ref.record_id) is None:
            raise ValueError("A related note does not exist in this workspace.")
    for ref in links.get("sources", []):
        check_source(SourceReference.model_validate(ref))


def search(store, manager, *, q="", kind="all", tags=None, limit=20, offset=0):
    items, errors = [], []
    needle = q.casefold()
    tags = tags or []
    with study_data_lock(store.path.parent.parent):
        if kind in {"all", "exercise"}:
            page = 0
            while True:
                result = store.exercises(
                    q=q, tags=tags, status="all", include_archived=True, limit=100, offset=page
                )
                items.extend(
                    {
                        "kind": "exercise",
                        "id": row["id"],
                        "title": row["question"][:200],
                        "topic": row["topic"],
                        "tags": row["tags"],
                        "excerpt": row["question"][:240],
                        "updated_at": row["updated_at"],
                        "exercise": row,
                    }
                    for row in result["items"]
                )
                page += 100
                if page >= result["total"]:
                    break
        if kind in {"all", "note"}:
            rows, errors = scan_notes(manager)
            for row in rows:
                record, notebook = row["record"], row["notebook"]
                meta = record.get("metadata") or {}
                haystack = (
                    "\n".join(str(record.get(key, "")) for key in ("title", "summary", "output"))
                    + "\n"
                    + str(meta.get("topic", ""))
                    + "\n"
                    + " ".join(meta.get("tags", []))
                )
                if (needle and needle not in haystack.casefold()) or any(
                    tag not in meta.get("tags", []) for tag in tags
                ):
                    continue
                items.append(
                    {
                        "kind": "note",
                        "record_type": record.get("type", ""),
                        "id": record["id"],
                        "title": record.get("title", ""),
                        "topic": meta.get("topic", ""),
                        "tags": meta.get("tags", []),
                        "excerpt": str(record.get("output", ""))[:240],
                        "notebook_id": notebook["id"],
                        "notebook_name": notebook.get("name", ""),
                        "updated_at": record.get("updated_at", record.get("created_at", 0)),
                    }
                )
    items.sort(
        key=lambda row: (-row["updated_at"], row["kind"], row.get("notebook_id", ""), row["id"])
    )
    return {
        "items": items[offset : offset + limit],
        "total": len(items),
        "complete": not errors,
        "errors": errors,
    }


def relations(store, manager, *, kind: str, entity_id: str, notebook_id: str = ""):
    """Resolve direct and reverse edges; missing targets remain explicit errors."""
    from .store import ManualStudyNotFound

    with study_data_lock(store.path.parent.parent):
        rows, errors = scan_notes(manager)
        notes = {(row["notebook"]["id"], str(row["record"]["id"])): row for row in rows}
        if kind == "note":
            target = notes.get((notebook_id, entity_id))
            if target is None:
                raise ManualStudyNotFound("Note not found in this workspace.")
            links = target["record"].get("metadata") or {}
        elif kind == "exercise":
            links = store.exercise(entity_id)
        else:
            links = store.attempt(entity_id)
        note_ids = {
            (ref["notebook_id"], ref["record_id"]) for ref in links.get("related_notes", [])
        }
        exercise_ids = set(links.get("related_exercises", []))
        attempt_ids = set(links.get("related_attempts", []))
        if kind == "attempt":
            exercise_ids.add(links["exercise_id"])
        # Discover reverse edges without mutating either endpoint or evidence.
        for key, row in notes.items():
            meta = row["record"].get("metadata") or {}
            if (
                (kind == "exercise" and entity_id in meta.get("related_exercises", []))
                or (kind == "attempt" and entity_id in meta.get("related_attempts", []))
                or (
                    kind == "note"
                    and {"notebook_id": notebook_id, "record_id": entity_id}
                    in meta.get("related_notes", [])
                )
            ):
                note_ids.add(key)
        offset = 0
        while True:
            result = store.exercises(status="all", include_archived=True, limit=100, offset=offset)
            for row in result["items"]:
                if (
                    kind == "note"
                    and {"notebook_id": notebook_id, "record_id": entity_id} in row["related_notes"]
                ) or (kind == "attempt" and entity_id in row["related_attempts"]):
                    exercise_ids.add(row["id"])
            offset += 100
            if offset >= result["total"]:
                break
        offset = 0
        while True:
            result = store.attempts(limit=100, offset=offset)
            for row in result["items"]:
                if (
                    (kind == "exercise" and row["exercise_id"] == entity_id)
                    or (
                        kind == "note"
                        and {"notebook_id": notebook_id, "record_id": entity_id}
                        in row["related_notes"]
                    )
                    or (kind == "attempt" and entity_id in row["related_attempts"])
                ):
                    attempt_ids.add(row["id"])
            offset += 100
            if offset >= result["total"]:
                break
        output = {
            "notes": [],
            "exercises": [],
            "attempts": [],
            "sources": check_sources(links.get("sources", []))["items"],
        }
        for key in sorted(note_ids):
            if key in notes:
                output["notes"].append(public_note(notes[key]["record"], notes[key]["notebook"]))
            else:
                errors.append(
                    {
                        "kind": "note",
                        "notebook_id": key[0],
                        "id": key[1],
                        "code": "missing",
                        "message": "The saved note link is unavailable.",
                    }
                )
        for table, ids, read in (
            ("exercises", exercise_ids, store.exercise),
            ("attempts", attempt_ids, store.attempt),
        ):
            for target_id in sorted(ids):
                try:
                    value = read(target_id)
                    if table == "attempts":
                        value = {
                            key: val
                            for key, val in value.items()
                            if key not in {"answer", "reflection"}
                        }
                    output[table].append(value)
                except ManualStudyNotFound:
                    errors.append(
                        {
                            "kind": table[:-1],
                            "id": target_id,
                            "code": "missing",
                            "message": "The saved study link is unavailable.",
                        }
                    )
        errors.extend(
            {
                "kind": "source",
                "code": "unavailable",
                "source_ref": row["source_ref"],
                "message": row["error"],
            }
            for row in output["sources"]
            if not row["available"]
        )
        return {**output, "complete": not errors, "errors": errors}
