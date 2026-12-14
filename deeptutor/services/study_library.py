"""Study-desk library （资料库） identity and resolution — batch 1 of 学习台 v1.

A *library* is the stable identity that lets a course, a knowledge base or a
notebook be opened as one study container. This module only *resolves* views
from relations the product already stores:

- a course's default library is addressed as ``course:<course_id>`` and reads
  its source set from the course's explicit resource references plus the
  courseware inventory owned by that course (``CourseMaterial.course_id``);
- a knowledge base is addressed as ``kb:<qualified-ref>`` where the ref is one
  of the ids the knowledge catalog already assigns (``account:kb:<name>``,
  ``workspace:<ws>:kb:<name>``, ``admin:kb:<name>``, ``user:kb:<name>``);
- a notebook is addressed as ``notebook:<notebook_id>``.

Ownership is never inferred from names. A bare-name knowledge-base reference
only resolves when the catalog contains exactly one visible KB with that name;
two or more leave the entry explicitly ``ambiguous`` for the learner to
confirm, matching the plan's rule that a shared name cannot attribute a
source. Shared materials stay references: a KB attached to three courses is
the same ``kb_ref`` in all three views, never a copy.

Scope boundaries follow the subsystems being read. Courses, notebooks,
courseware and sessions resolve inside the caller's current content scope
(the account workspace by default, or the workspace selected through
``x-deeptutor-workspace`` / ``dt_workspace``). Knowledge bases use the
knowledge catalog's own permission rules — account library, registered
workspaces the account owns, and admin grants — so a ``workspace:`` ref from
another account or an unassigned ``admin:kb:`` ref is denied by the knowledge
layer itself, not re-judged here. Learning accounts are bounded the same way
``require_learning_surface`` bounds the routes: each owner kind maps to one
existing surface (course/kb → ``reading``, notebook → ``chat``), the detail
path is gated by it, and the aggregate list filters its rows with the
identical policy.

Source-entry conventions for the next batch's unified sources and QA:

- ``ref`` carries the stable qualified id (``kb_ref`` / ``notebook_id`` /
  ``book_id`` / ``material_id`` + ``version``) the QA scope addresses;
- ``qa_ready`` marks whether the source can answer today — resolved,
  readable and (for courseware) parsed enough under the grounding layer's
  own rule — with ``qa_reason`` naming why not when it cannot
  (``missing`` / ``ambiguous_name`` / ``denied`` / ``unreadable`` /
  ``parsing`` / ``unparsed`` / ``unavailable`` / ``retrieval_unavailable``);
- ``qa_scope`` is ``"default"`` for material that joins the question's
  scope on its own and ``"opt_in"`` for referenced notebooks, which are
  study output rather than material and only ground an answer once the
  account includes them on purpose;
- ``references`` records every stored row that resolved to the entry —
  a course's own resource reference or a membership-store link — so
  merged duplicates keep their old bindings traceable.

Batch 3 adds the desk's first writes, all of them explicit associations —
never copies and never edits to the original:

- ``POST /api/study-libraries`` opens a course's own library or creates a
  standalone *topic* library (``topic:<id>``) with a stable, re-openable
  identity;
- ``POST /{library_id}/sources`` selects an already-imported course
  material into another course or a writable standalone library. The
  binding is a membership row in every target, and the row's ``course_id``
  is part of the association's identity — the chosen owner, not just the
  material id — so two course stores holding the same id for different
  originals stay distinguishable on write, reopen, select and locate.
  A bare id that resolves under several owners is refused with the
  candidate ids; a stored bare reference in the same position lists as
  ``ambiguous`` rather than guessing by order or name;
- ``POST /{library_id}/links`` saves a web link into any library — taken
  off a canvas idea card (one link resolves itself; several ask the
  caller to pick, and a stale pick after an edit fails with the reason)
  or posted directly, deduped per library on the normalized URL, always
  ``pending`` until a real read gives it body text;
- ``POST /{library_id}/links/{link_id}/read`` is that read: an explicit
  request fetches the public page through the same ``web_fetch`` tool
  the chat uses, stores the extracted body plus a content digest as the
  row's ``version``, and the link joins the QA source scope — the same
  row answers every request, so retries and repeats never duplicate;
- ``DELETE`` removes only the chosen binding: a course's reference row or
  a membership row. What it pointed at is untouched.

Writes also respect two surfaces, not one: the target must be writable
*and* the source readable on its own surface — canvas cards are the chat
surface, course materials the reading surface. A grant revoked later
marks the stored binding ``denied``; the row stays for when the grant
returns.

Reads also must not mutate: material listing goes through
``list_materials_readonly`` so a cold view cannot trigger job recovery, and
notebook readability is probed with the manager's own read so damaged files
report ``unreadable`` in every view.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
from pathlib import Path
import re
from types import SimpleNamespace
from typing import Any
import uuid

from fastapi import HTTPException

logger = logging.getLogger(__name__)

#: Owner kinds that can be addressed as a study library. ``topic`` is the
#: standalone kind batch 3 introduces — a named container whose whole source
#: set is explicit associations held in the study-libraries membership store.
_LIBRARY_PREFIXES = ("course", "kb", "notebook", "topic")

#: Resource kinds that count as *sources* — material a study turn can ground
#: on. Other kinds stay visible as related links but are not QA scope.
SOURCE_RESOURCE_KINDS = ("knowledge_base", "book", "notebook", "course_material")

#: Resource kinds shown alongside a course library rather than as sources.
RELATED_RESOURCE_KINDS = ("mastery_path", "reading_workspace", "partner", "partner_group")


class LibraryError(Exception):
    pass


class LibraryIdError(LibraryError):
    """The library id string could not be parsed."""


class LibraryNotFoundError(LibraryError):
    """No library owner exists for the id in the caller's scope."""


class LibraryAccessError(LibraryError):
    """The named library is not permitted for the current account."""


class LibraryAmbiguousError(LibraryError):
    """A bare-name KB ref matched several visible bases.

    Distinct from "not found": the caller is expected to offer the candidate
    catalog ids back rather than report the library as absent."""

    def __init__(self, ref: str, candidates: list[str]) -> None:
        super().__init__(ref)
        self.ref = ref
        self.candidates = candidates


class LibraryUnsupportedError(LibraryError):
    """The named library kind has no direct original-import surface.

    Knowledge bases and notebooks import through their own subsystems; a
    library id pointing at either is answered honestly instead of the
    upload being filed under a guessed owner."""


def library_id_for_course(course_id: str) -> str:
    return f"course:{course_id}"


def library_id_for_kb(kb_ref: str) -> str:
    return f"kb:{kb_ref}"


def library_id_for_notebook(notebook_id: str) -> str:
    return f"notebook:{notebook_id}"


def library_id_for_topic(topic_id: str) -> str:
    return f"topic:{topic_id}"


def parse_library_id(value: str) -> tuple[str, str]:
    """Split ``<prefix>:<ref>``. Anything else is a caller error, not a miss."""
    text = str(value or "").strip()
    prefix, separator, ref = text.partition(":")
    if not separator or prefix not in _LIBRARY_PREFIXES or not ref:
        raise LibraryIdError(
            "Library ids look like 'course:<id>', 'kb:<qualified-ref>', "
            "'notebook:<id>' or 'topic:<id>'."
        )
    if ref != ref.strip() or "/" in ref or "\\" in ref or "\x00" in ref:
        raise LibraryIdError("Malformed library id.")
    return prefix, ref


def _catalog_row_key(ref: str) -> tuple[str | None, str]:
    """Normalise a KB ref or catalog id to a ``(scope, name)`` pair.

    ``("admin", name)`` covers every ``admin:kb:`` row — the knowledge layer
    uses that prefix both for the admin's own library and for grants — while
    ``("", name)`` covers the account library in either of its id forms
    (``account:kb:`` and ``user:kb:`` are the same collection). Bare names and
    refs that cannot be parsed return ``(None, text)`` so they only ever match
    by unique name.
    """
    from deeptutor.services.workspace.knowledge import canonical_kb_id, parse_kb_id

    text = str(ref or "").strip()
    try:
        text = canonical_kb_id(text)
    except Exception:  # pragma: no cover - damaged alias table must not 500
        logger.warning("kb alias resolution failed for %r", text, exc_info=True)
    if text.startswith("workspace:") or text.startswith("account:kb:"):
        try:
            parsed = parse_kb_id(text)
        except HTTPException:
            parsed = None
        if parsed is not None:
            return parsed
        return None, text
    for prefix, scope in (("admin:kb:", "admin"), ("user:kb:", "")):
        if text.startswith(prefix):
            return scope, text[len(prefix) :]
    return None, text


def _catalog_rows_named(catalog: list[dict[str, Any]], name: str) -> list[dict[str, Any]]:
    return [row for row in catalog if _catalog_row_key(str(row.get("id") or ""))[1] == name]


def _catalog_row_for(
    catalog: list[dict[str, Any]], key: tuple[str | None, str]
) -> dict[str, Any] | None:
    return next(
        (row for row in catalog if _catalog_row_key(str(row.get("id") or "")) == key),
        None,
    )


def _public_kb_row(row: dict[str, Any]) -> dict[str, Any]:
    """The public subset of a knowledge-catalog row."""
    return {
        key: row[key]
        for key in (
            "id",
            "name",
            "source",
            "assigned",
            "read_only",
            "provenance_label",
            "workspace_id",
            "available",
            "status",
            "metadata",
            "unreadable",
        )
        if key in row
    }


async def _kb_catalog() -> list[dict[str, Any]]:
    """Every KB the account can see, or an empty list when enumeration fails."""
    try:
        from deeptutor.services.workspace.knowledge import knowledge_catalog

        rows = await asyncio.to_thread(knowledge_catalog)
    except Exception:
        logger.warning("knowledge catalog enumeration failed", exc_info=True)
        return []
    return [row for row in rows if isinstance(row, dict) and str(row.get("id") or "").strip()]


async def _resolve_kb_ref(
    ref: str, catalog: list[dict[str, Any]]
) -> tuple[dict[str, Any] | None, str, list[str]]:
    """Resolve one KB reference to a catalog row.

    Returns ``(row_or_none, resolution, ambiguous_candidate_ids)`` where
    *resolution* is ``explicit``, ``unambiguous_name``, ``ambiguous_name``,
    ``missing`` or ``denied``. Permission failures stay visible as ``denied``:
    the knowledge layer's own 403/404 is the verdict and is never re-judged.
    A subsystem fault degrades the single entry, never the whole view.
    """
    from deeptutor.services.workspace.knowledge import resolve_qualified

    text = str(ref or "").strip()
    scope, name = _catalog_row_key(text)
    if not name:
        # An empty name is not an identity — the knowledge layer treats ""
        # as "the default base", so `account:kb:` would otherwise alias to
        # whatever base happens to be default rather than failing as absent.
        return None, "missing", []
    if scope is not None:
        # An id-bearing reference: resolve it on its own terms.
        try:
            resolved = await asyncio.to_thread(resolve_qualified, text)
        except HTTPException as exc:
            return None, ("denied" if exc.status_code == 403 else "missing"), []
        except Exception:
            logger.warning("kb resolution failed for %r", text, exc_info=True)
            return None, "missing", []
        if getattr(resolved, "name", name) != name:
            # The knowledge layer resolved an alias ("default", "current")
            # rather than this exact name. A qualified id promises a specific
            # base; the alias target is a different library identity.
            return None, "missing", []
        row = _catalog_row_for(catalog, (scope, name))
        if row is not None:
            return row, "explicit", []
        # Resolved but outside the current catalog listing (e.g. a granted
        # admin KB the picker hides). Keep the identity; detail stays thin.
        return {"id": text, "name": name, "source": scope or "user"}, "explicit", []

    matches = _catalog_rows_named(catalog, name)
    if len(matches) == 1:
        row = matches[0]
        try:
            await asyncio.to_thread(resolve_qualified, str(row["id"]))
        except HTTPException as exc:
            return None, ("denied" if exc.status_code == 403 else "missing"), []
        except Exception:
            logger.warning("kb resolution failed for %r", row["id"], exc_info=True)
            return None, "missing", []
        return row, "unambiguous_name", []
    if len(matches) > 1:
        return None, "ambiguous_name", [str(row["id"]) for row in matches]
    return None, "missing", []


def _material_entry(course_id: str, material: Any) -> dict[str, Any]:
    # The grounding layer's own usable-for-QA rule: a material answers only
    # once its pages parsed ready or partially (materials_searched filter).
    from deeptutor.services.course_materials.types import (
        MATERIAL_PARTIAL,
        MATERIAL_READY,
    )

    qa_ready = material.status in {MATERIAL_READY, MATERIAL_PARTIAL}
    if not qa_ready and material.has_retained_pages:
        from deeptutor.services.course_materials import CourseMaterialService

        index = CourseMaterialService(reconcile=False).search_index(course_id)
        qa_ready = bool(index.originals.get((material.id, material.version)))
    return {
        "key": f"course_material:{material.id}",
        "kind": "course_material",
        "ref_id": material.id,
        "label": material.filename,
        "membership": "owned",
        "resolution": "explicit",
        "available": True,
        "ambiguous": False,
        "qa_ready": qa_ready,
        "qa_scope": "default",
        "qa_reason": None
        if qa_ready
        else ("parsing" if material.status in {"queued", "parsing"} else "unparsed"),
        "ref": {
            "course_id": course_id,
            "material_id": material.id,
            "version": material.version,
        },
        "detail": {
            "filename": material.filename,
            "version": material.version,
            "status": material.status,
            "reason": material.reason,
            "counts": dict(material.counts),
            "page_kind": material.page_kind,
            "page_count": material.page_count,
            "size_bytes": material.size_bytes,
            "updated_at": material.updated_at,
            # The locator vocabulary a citation resolves against: real page /
            # slide numbers and the chapter map the importer recorded.
            "chapters": [
                {
                    "id": chapter.id,
                    "title": chapter.title,
                    "first": chapter.start_page,
                    "last": chapter.end_page,
                }
                for chapter in (material.chapters or [])
            ],
        },
    }


async def _course_materials(course_id: str) -> list[Any]:
    """Inventory listing that never triggers job recovery.

    ``get_course_material_service`` reconciles in-flight jobs on construction
    — a cold library read would otherwise rewrite ``queued`` materials to
    ``interrupted``. The read-only listing shares the same load rules while
    leaving the recovery path to the job flows that own it.
    """
    from deeptutor.services.course_materials import list_materials_readonly

    try:
        return await asyncio.to_thread(list_materials_readonly, course_id)
    except Exception:
        logger.warning("materials listing failed for course %s", course_id, exc_info=True)
        return []


async def _material_owners(
    material_id: str, *, courses: list[Any] | None = None
) -> list[tuple[Any, Any]]:
    """Every ``(course, material)`` pair in the caller's scope owning the id.

    Material ids are generated per import, so the list holds one row in
    practice — the callers that store a bare ``ref_id`` resolve the owner
    here, and the attach path reports the rare collision honestly instead
    of picking a course the caller never named.
    """
    from deeptutor.services.courses import get_course_service

    wanted = str(material_id or "").strip()
    if not wanted:
        return []
    if courses is None:
        courses = await asyncio.to_thread(get_course_service().list_courses)
    owners: list[tuple[Any, Any]] = []
    for course in sorted(courses, key=lambda item: item.id):
        for material in await _course_materials(course.id):
            if material.id == wanted:
                owners.append((course, material))
                break
    return owners


async def _foreign_owner(owner_id: str) -> Any | None:
    """A materials-store owner that is not a course.

    A standalone topic library keeps its own uploads under its bare topic
    id (``topic_<hex>`` — the ``TopicLibrary.id`` the membership store
    issued). The bare id sanitises losslessly into the store's directory
    name, so a restart reconcile reads the index the importer wrote; the
    library's business id ``topic:<id>`` never becomes a storage owner —
    its ``:`` would not survive the dirname round-trip. Bindings recorded
    under the earlier ``topic:<id>`` owner still resolve through the same
    topic id. Unknown namespaces resolve to ``None``; they are never
    guessed onto a course.
    """
    wanted = str(owner_id or "").strip()
    topic_id = wanted[len("topic:") :] if wanted.startswith("topic:") else wanted
    if not topic_id:
        return None
    from deeptutor.services.study_membership import get_membership_store

    try:
        topic = await asyncio.to_thread(get_membership_store().get_topic, topic_id)
    except Exception:
        return None
    return SimpleNamespace(id=wanted, name=topic.name)


async def _material_owners_list(
    material_ids: set[str],
    *,
    courses: list[Any] | None = None,
    extra_owner_ids: set[str] | None = None,
) -> list[tuple[Any, Any]]:
    """One inventory pass resolving a set of material ids — the bulk form
    of :func:`_material_owners` for views that resolve several bindings.
    ``extra_owner_ids`` names non-course stores a stored binding can point
    at (a topic library's own uploads); each is read directly under its
    recorded identity."""
    from deeptutor.services.courses import get_course_service

    wanted = {str(mid or "").strip() for mid in material_ids} - {""}
    if not wanted:
        return []
    if courses is None:
        courses = await asyncio.to_thread(get_course_service().list_courses)
    owners: list[tuple[Any, Any]] = []
    for course in sorted(courses, key=lambda item: item.id):
        for material in await _course_materials(course.id):
            if material.id in wanted:
                # Every owner is collected — a same-id collision across
                # course stores must stay visible so callers can mark it
                # ambiguous instead of silently resolving the first.
                owners.append((course, material))
    course_ids = {course.id for course in courses}
    for owner_id in sorted(extra_owner_ids or ()):
        if owner_id in course_ids:
            continue
        owner = await _foreign_owner(owner_id)
        if owner is None:
            continue
        for material in await _course_materials(owner_id):
            if material.id in wanted:
                owners.append((owner, material))
    return owners


async def _resolve_material(
    material_id: str, course_id: str = "", *, courses: list[Any] | None = None
) -> tuple[Any, Any] | None:
    """Locate one material — inside the named owner store when given, else
    the first course holding the id in course order. The material is
    always the owner's own record: same original, current version."""
    owners = await _material_owners(material_id, courses=courses)
    if course_id:
        pair = next((item for item in owners if item[0].id == course_id), None)
        if pair is None:
            owner = await _foreign_owner(course_id)
            if owner is not None:
                pair = next(
                    (
                        (owner, material)
                        for material in await _course_materials(course_id)
                        if material.id == material_id
                    ),
                    None,
                )
        return pair
    return owners[0] if owners else None


def _linked_material_key(owner_id: str, material_id: str) -> str:
    """The source key of a referenced material: ``owner:material`` so two
    same-id originals from different course stores can never collapse into
    one entry — the binding's provenance is part of its identity."""
    return f"course_material:{owner_id}:{material_id}"


def _merge_material_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """One source, one entry — by material-identity key.

    A material bound by both a legacy resource row and a membership row (or
    by several stored rows for the same owner+id, as restored v4 data can
    hold) resolves to the same key. Merge so the view shows a single source
    whose ``references`` still name every stored binding for traceability;
    other kinds keep their own merge rules.
    """
    merged: list[dict[str, Any]] = []
    by_key: dict[str, dict[str, Any]] = {}
    for row in entries:
        if row["kind"] != "course_material":
            merged.append(row)
            continue
        existing = by_key.get(row["key"])
        if existing is None:
            by_key[row["key"]] = row
            merged.append(row)
            continue
        existing.setdefault("references", []).extend(row.get("references") or [])
        if _RESOLUTION_RANK.get(row["resolution"], 9) < _RESOLUTION_RANK.get(
            existing["resolution"], 9
        ):
            existing["resolution"] = row["resolution"]
    return merged


def _linked_material_entry(
    material: Any, owner: Any, *, row_id: str, row_label: str, binding: str
) -> dict[str, Any]:
    """A material explicitly linked into a library that does not own it.

    Same original, live version — the entry reads exactly like the owner's
    own listing plus provenance (``detail.owner``) and the stored binding's
    traceability row. ``binding`` names which store holds the association:
    ``resource`` for a course's own reference set, ``link`` for a
    membership row, so a later detach can name the right id.
    """
    entry = _material_entry(owner.id, material)
    entry["key"] = _linked_material_key(owner.id, material.id)
    entry["label"] = row_label or material.filename
    entry["membership"] = "referenced"
    reference: dict[str, Any] = {
        "ref_id": material.id,
        "label": row_label,
        "resolution": "explicit",
    }
    reference[f"{binding}_id"] = row_id
    entry["references"] = [reference]
    entry["detail"]["owner"] = {"course_id": owner.id, "name": owner.name}
    return entry


def _missing_linked_material(
    material_id: str, *, row_id: str, row_label: str, binding: str, owner_id: str = ""
) -> dict[str, Any]:
    """The association is stored but the original no longer resolves —
    deleted or withdrawn. The binding stays listed, honestly marked."""
    reference: dict[str, Any] = {
        "ref_id": material_id,
        "label": row_label,
        "resolution": "missing",
    }
    reference[f"{binding}_id"] = row_id
    key = (
        _linked_material_key(owner_id, material_id)
        if owner_id
        else f"course_material:{material_id}"
    )
    return {
        "key": key,
        "kind": "course_material",
        "ref_id": material_id,
        "label": row_label or material_id,
        "membership": "referenced",
        "resolution": "missing",
        "available": False,
        "ambiguous": False,
        "qa_ready": False,
        "qa_scope": "default",
        "qa_reason": "missing",
        "ref": {"material_id": material_id},
        "references": [reference],
        "detail": {},
    }


def _ambiguous_material_ref(resource: Any, pairs: list[tuple[Any, Any]]) -> dict[str, Any]:
    """A stored bare ``course_material`` reference whose id resolves under
    more than one visible course — the binding is kept and marked rather
    than guessed by order or name."""
    return _ambiguous_material_binding(
        ref_id=resource.ref_id,
        label=resource.label,
        row_id=resource.id,
        binding="resource",
        candidates=[owner.id for owner, _material in pairs],
    )


def _ambiguous_material_binding(
    *, ref_id: str, label: str, row_id: str, binding: str, candidates: list[str]
) -> dict[str, Any]:
    """One stored association whose material id resolves under several
    owners and whose row records no pick — listed and marked, never
    resolved by course order."""
    reference: dict[str, Any] = {
        "ref_id": ref_id,
        "label": label,
        "resolution": "ambiguous",
    }
    reference[f"{binding}_id"] = row_id
    return {
        "key": f"course_material:{ref_id}",
        "kind": "course_material",
        "ref_id": ref_id,
        "label": label,
        "membership": "referenced",
        "resolution": "ambiguous",
        "available": False,
        "ambiguous": True,
        "candidates": sorted(candidates),
        "qa_ready": False,
        "qa_scope": "default",
        "qa_reason": "ambiguous",
        "ref": {"material_id": ref_id},
        "references": [reference],
        "detail": {},
    }


async def _linked_material_sources(library_id: str) -> list[dict[str, Any]]:
    """Membership rows of kind ``course_material`` resolved live.

    The stored ``course_id`` is the intended binding — resolution prefers
    that owner; the material still answers under its real version, and a
    withdrawn or deleted original reports ``missing`` rather than
    silently adopting a same-named file elsewhere. When the account's
    reading surface is revoked the binding stays stored but reads
    ``denied`` — the association outlives the grant and answers again
    when the grant returns.
    """
    from deeptutor.multi_user.learning_access import learning_surface_allowed
    from deeptutor.services.courses import get_course_service
    from deeptutor.services.study_membership import get_membership_store

    prefix, ref = parse_library_id(library_id)
    links = [
        link
        for link in await asyncio.to_thread(get_membership_store().links_for, library_id)
        if link.kind == "course_material"
    ]
    if not links:
        return []
    reading = learning_surface_allowed("reading")
    courses = await asyncio.to_thread(get_course_service().list_courses)
    owners_by_id = await _material_owners_list(
        {link.ref_id for link in links},
        courses=courses,
        extra_owner_ids={link.course_id for link in links if link.course_id},
    )
    by_material: dict[str, list[tuple[Any, Any]]] = {}
    for owner, material in owners_by_id:
        by_material.setdefault(material.id, []).append((owner, material))
    entries: list[dict[str, Any]] = []
    for link in links:
        pairs = by_material.get(link.ref_id, [])
        if link.course_id:
            # The stored owner is the identity: its original or nothing —
            # never a same-id file another course happens to hold.
            pair = next((item for item in pairs if item[0].id == link.course_id), None)
        else:
            # A row with no recorded owner resolves only when unambiguous.
            pair = pairs[0] if len(pairs) == 1 else None
        if pair is None and pairs and not link.course_id:
            entries.append(
                _ambiguous_material_binding(
                    ref_id=link.ref_id,
                    label=link.label,
                    row_id=link.id,
                    binding="link",
                    candidates=[owner.id for owner, _material in pairs],
                )
            )
            continue
        if pair is None:
            entries.append(
                _missing_linked_material(
                    link.ref_id,
                    row_id=link.id,
                    row_label=link.label,
                    binding="link",
                    owner_id=link.course_id,
                )
            )
            continue
        owner, material = pair
        entry = _linked_material_entry(
            material, owner, row_id=link.id, row_label=link.label, binding="link"
        )
        own_namespaces = {ref}
        if prefix == "topic":
            # Bindings recorded while the business id itself was the owner.
            own_namespaces.add(library_id)
        if prefix in ("course", "topic") and link.course_id in own_namespaces:
            # The library's own namespace — an upload the library owns;
            # the link row only records it as a source, so it reads like
            # the owner's own listing, not a borrow.
            entry["membership"] = "owned"
        if not reading:
            entry["qa_ready"] = False
            entry["qa_reason"] = "denied"
            entry["denied"] = True
        entries.append(entry)
    # Stored rows can repeat a key when legacy data carries the same
    # ownerless binding twice — one entry, every row traceable.
    return _merge_material_entries(entries)


async def _public_links(library_id: str) -> list[dict[str, Any]]:
    """The library's saved web links — bookmarks plus their read state.

    Each carries the URL verbatim, its lifecycle ``status``
    (``pending``/``ready``/``failed``) and the last read's version or
    error, so the client can show "to be read", open the original page,
    and retry a failure. Links whose read already stored body text also
    appear under ``sources`` via :func:`_web_link_sources` — this list
    always shows every saved pointer, read or not.
    """
    from deeptutor.services.study_membership import (
        MembershipCorruptedError,
        get_membership_store,
    )

    try:
        links = await asyncio.to_thread(get_membership_store().links_for, library_id)
    except MembershipCorruptedError:
        # A damaged index is a real failure state, not "no links" — let the
        # caller surface it instead of hiding the file.
        raise
    except Exception:
        logger.warning("link listing failed for %s", library_id, exc_info=True)
        return []
    return [_link_public(link) for link in links if link.kind == "web_link"]


def _link_public(link: Any) -> dict[str, Any]:
    """The saved-link view row: bookmark identity plus read state — a
    client can open the original URL, show pending/failed reasons, and
    know whether body text already joined the source scope."""
    return {
        "id": link.id,
        "kind": "web_link",
        "url": link.url or link.ref_id,
        "label": link.label,
        "status": link.status or "pending",
        "task_id": link.task_id,
        "added_at": link.added_at,
        "version": link.version,
        "fetched_at": link.fetched_at,
        "error": link.error,
        "readable": bool(link.body),
        "unreadable": bool(link.body_file and not link.body),
        "body_state": link.body_state if link.body_file else "",
    }


async def _web_link_sources(library_id: str) -> list[dict[str, Any]]:
    """Membership ``web_link`` rows that already carry body text.

    A saved URL joins the QA source set only after an explicit read stored
    text on its row — until then it lives under ``links`` as a pointer the
    user can open or retry. The stored ``version`` is the digest of the
    bytes that were scored, so a refresh that fetched different text gives
    earlier citations a decidable stale state.
    """
    from deeptutor.services.study_membership import get_membership_store

    links = await asyncio.to_thread(get_membership_store().links_for, library_id)
    entries: list[dict[str, Any]] = []
    for link in links:
        if link.kind != "web_link":
            continue
        if not link.body:
            # A marked row whose body file cannot be read right now keeps
            # its reference, version and state — distinct from a link that
            # simply has no body yet, and from confirmed-missing storage.
            if link.body_file:
                entries.append(
                    {
                        "key": f"web_link:{link.id}",
                        "kind": "web_link",
                        "ref_id": link.ref_id,
                        "label": link.label or link.url or link.ref_id,
                        "membership": "referenced",
                        "resolution": "explicit",
                        "available": False,
                        "ambiguous": False,
                        "qa_ready": False,
                        "qa_scope": "default",
                        "qa_reason": "unreadable",
                        "ref": {
                            "url": link.url or link.ref_id,
                            "version": link.version,
                        },
                        "references": [
                            {
                                "ref_id": link.ref_id,
                                "label": link.label,
                                "resolution": "explicit",
                                "link_id": link.id,
                            }
                        ],
                        "detail": {
                            "url": link.url or link.ref_id,
                            "title": link.label,
                            "status": link.status,
                            "version": link.version,
                            "fetched_at": link.fetched_at,
                            "unreadable": True,
                            "body_state": link.body_state,
                        },
                    }
                )
            continue
        entries.append(
            {
                "key": f"web_link:{link.id}",
                "kind": "web_link",
                "ref_id": link.ref_id,
                "label": link.label or link.url or link.ref_id,
                "membership": "referenced",
                "resolution": "explicit",
                "available": True,
                "ambiguous": False,
                "qa_ready": True,
                "qa_scope": "default",
                "qa_reason": None,
                "ref": {"url": link.url or link.ref_id, "version": link.version},
                "references": [
                    {
                        "ref_id": link.ref_id,
                        "label": link.label,
                        "resolution": "explicit",
                        "link_id": link.id,
                    }
                ],
                "detail": {
                    "url": link.url or link.ref_id,
                    "title": link.label,
                    "status": link.status,
                    "version": link.version,
                    "fetched_at": link.fetched_at,
                },
            }
        )
    return entries


async def _linked_sources(library_id: str) -> list[dict[str, Any]]:
    """Every membership-backed source — linked materials plus web links
    that already carry body text."""
    materials, web = await asyncio.gather(
        _linked_material_sources(library_id), _web_link_sources(library_id)
    )
    return [*materials, *web]


def _kb_count_key(resource: Any, catalog: list[dict[str, Any]]) -> tuple[Any, ...]:
    """The identity a KB ref counts as in ``_source_count``.

    Mirrors the merge rule in ``_course_sources``: an id-bearing ref counts
    under its canonical target; a bare name counts under it only when it is
    the catalog's single match; anything unresolved counts per resource row.
    """
    scope, name = _catalog_row_key(resource.ref_id)
    if scope is not None and name:
        return (scope, name)
    if name:
        matches = _catalog_rows_named(catalog, name)
        if len(matches) == 1:
            return _catalog_row_key(str(matches[0].get("id") or ""))
    return ("resource", resource.id)


def _source_count(course: Any, materials: list[Any], catalog: list[dict[str, Any]]) -> int:
    """Source entries a course view would list: owned courseware plus
    non-material references — deduplicated by resolved target the way the
    view merges. ``course_material`` bindings count separately through
    :func:`_material_binding_count`, which needs the owner-aware key."""
    keys: set[tuple[Any, ...]] = set()
    for resource in course.resources:
        if resource.kind not in SOURCE_RESOURCE_KINDS:
            continue
        if resource.kind == "course_material":
            continue
        if resource.kind == "knowledge_base":
            keys.add(("knowledge_base", _kb_count_key(resource, catalog)))
        else:
            keys.add((resource.kind, resource.ref_id))
    return len(materials) + len(keys)


def _material_binding_count(
    course: Any,
    materials: list[Any],
    links: list[Any],
    pairs_by_mid: dict[str, list[str]],
) -> int:
    """Distinct course-material binding entries the view would list —
    resource rows and membership links merged on the same (owner, id)
    key the view entries carry, so a source bound by both stores counts
    once. ``pairs_by_mid`` maps a material id to its owning course ids."""
    owned_ids = {material.id for material in materials}

    def _key(ref_id: str, stored_owner: str = "") -> tuple[str, str]:
        pairs = pairs_by_mid.get(ref_id, [])
        owner = stored_owner or (pairs[0] if len(pairs) == 1 else "")
        return (owner, ref_id)

    keys: set[tuple[str, str]] = set()
    for resource in course.resources:
        # An owned material's resource row only marks the owned entry —
        # it is not a source of its own.
        if resource.kind == "course_material" and resource.ref_id not in owned_ids:
            keys.add(_key(resource.ref_id))
    for link in links:
        if link.kind == "course_material":
            keys.add(_key(link.ref_id, str(link.course_id or "")))
    return len(keys)


async def _notebook_availability(ref_id: str) -> str:
    """The manager's own read verdict: ``ok`` / ``unreadable`` / ``missing``.

    The listing index trusts its rows until a real read fails, so the source
    view must open the notebook itself to tell "damaged" from "fine" — the
    same read the direct notebook library performs.
    """
    from deeptutor.services.notebook.service import (
        NotebookCorruptedError,
        get_notebook_manager,
    )

    try:
        row = await asyncio.to_thread(get_notebook_manager().get_notebook, ref_id)
    except NotebookCorruptedError:
        return "unreadable"
    except Exception:
        logger.warning("notebook probe failed for %r", ref_id, exc_info=True)
        return "missing"
    return "ok" if isinstance(row, dict) else "missing"


#: Binding strength of a resolution — a merged source reports the weakest
#: link, because a name-based contributor is what could re-resolve elsewhere.
_RESOLUTION_RANK = {"unambiguous_name": 1, "explicit": 2}


def _reference_row(resource: Any, resolution: str) -> dict[str, Any]:
    """Traceability for one stored reference: which resource row pointed here
    and how its ref resolved — the audit trail of an old binding."""
    return {
        "resource_id": resource.id,
        "ref_id": resource.ref_id,
        "label": resource.label,
        "resolution": resolution,
    }


def _unresolved_kb_entry(resource: Any, resolution: str, candidates: list[str]) -> dict[str, Any]:
    entry = {
        "key": f"knowledge_base:{resource.ref_id}",
        "kind": "knowledge_base",
        "ref_id": resource.ref_id,
        "label": resource.label,
        "membership": "referenced",
        "resolution": resolution,
        "available": False,
        "ambiguous": resolution == "ambiguous_name",
        "qa_ready": False,
        "qa_scope": "default",
        "qa_reason": resolution,
        "ref": {},
        "references": [_reference_row(resource, resolution)],
        "detail": {},
    }
    if candidates:
        entry["candidates"] = candidates
    return entry


def _attached_source_reason(kind: str, *, available: bool, unreadable: bool) -> str | None:
    """Why a referenced source cannot ground an answer right now.

    Books are honest "not yet": the desk lists them, but this batch's
    retriever reads courseware, knowledge indexes and notebook records —
    there is no book passage index to cite from, so the entry reports the
    reason instead of pretending to be answerable.
    """
    if kind == "book":
        return "retrieval_unavailable"
    if not available:
        return "unreadable" if unreadable else "missing"
    return None


def _merged_kb_entry(
    canonical: str, row: dict[str, Any], resource: Any, resolution: str
) -> dict[str, Any]:
    available = bool(row.get("available", True))
    return {
        "key": f"knowledge_base:{canonical}",
        "kind": "knowledge_base",
        "ref_id": canonical,
        "label": resource.label,
        "membership": "referenced",
        "resolution": resolution,
        "available": available,
        "ambiguous": False,
        "qa_ready": available,
        "qa_scope": "default",
        "qa_reason": None
        if available
        else ("unreadable" if row.get("unreadable") else "unavailable"),
        "ref": {"kb_ref": canonical},
        "references": [_reference_row(resource, resolution)],
        "detail": _public_kb_row(row),
    }


async def _course_sources(
    course: Any, state: dict[str, Any], catalog: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The course library's source list.

    Owned courseware comes first (inventory order), then the stored resource
    references in their saved order. Two folds keep the list honest:

    - a ``course_material`` reference pointing at the same course's inventory
      folds into the owned entry instead of listing twice;
    - KB references that resolve to the *same canonical catalog row* (an old
      bare name plus a new qualified id, say) merge into one entry keyed by
      the canonical id — never merged by name similarity. ``references``
      records every stored row that pointed there, so the old binding stays
      traceable; unresolved or ambiguous references never merge and keep
      their own rows.
    """
    materials = await _course_materials(course.id)
    entries: dict[str, dict[str, Any]] = {
        material.id: _material_entry(course.id, material) for material in materials
    }
    sources: list[dict[str, Any] | None] = list(entries.values())
    kb_slots: list[tuple[int, Any, dict[str, Any] | None, str, list[str]]] = []
    state_rows = {
        str(row.get("id") or ""): row
        for row in state.get("resources") or []
        if isinstance(row, dict)
    }
    # Cross-library bindings: a ``course_material`` reference naming a file
    # another course owns resolves to that original — linked only when the
    # stored ref cannot be folded into the course's own inventory.
    foreign_ids = {
        resource.ref_id
        for resource in course.resources
        if resource.kind == "course_material" and resource.ref_id not in entries
    }
    linked: dict[str, list[tuple[Any, Any]]] = {}
    if foreign_ids:
        for owner, material in await _material_owners_list(foreign_ids):
            # A bare ref stores no owner — keep every candidate so a
            # same-id collision reads as ambiguity, never as the first
            # course in sort order.
            linked.setdefault(material.id, []).append((owner, material))
    for resource in course.resources:
        if resource.kind not in SOURCE_RESOURCE_KINDS:
            continue
        if resource.kind == "course_material":
            owned = entries.get(resource.ref_id)
            if owned is not None:
                owned["referenced"] = True
                owned["resource_id"] = resource.id
                owned.setdefault("references", []).append(_reference_row(resource, "explicit"))
                continue
            pairs = linked.get(resource.ref_id, [])
            if len(pairs) > 1:
                sources.append(_ambiguous_material_ref(resource, pairs))
                continue
            if len(pairs) == 1:
                owner, material = pairs[0]
                sources.append(
                    _linked_material_entry(
                        material,
                        owner,
                        row_id=resource.id,
                        row_label=resource.label,
                        binding="resource",
                    )
                )
                continue
            sources.append(
                {
                    "key": f"course_material:{resource.ref_id}",
                    "kind": "course_material",
                    "ref_id": resource.ref_id,
                    "label": resource.label,
                    "membership": "referenced",
                    "resolution": "missing",
                    "available": False,
                    "ambiguous": False,
                    "qa_ready": False,
                    "qa_scope": "default",
                    "qa_reason": "missing",
                    "ref": {"material_id": resource.ref_id},
                    "references": [_reference_row(resource, "missing")],
                    "detail": {},
                }
            )
            continue
        if resource.kind == "knowledge_base":
            # Resolve now, emit after the loop so canonical duplicates merge
            # into their first contributor's position.
            row, resolution, candidates = await _resolve_kb_ref(resource.ref_id, catalog)
            kb_slots.append((len(sources), resource, row, resolution, candidates))
            sources.append(None)
            continue
        # book / notebook: the state aggregate already resolved these ids
        # through their owning subsystems.
        state_row = state_rows.get(resource.id) or {}
        detail = dict(state_row.get("detail") or {})
        available = bool(state_row.get("available"))
        unreadable = False
        ref: dict[str, str] = {}
        if resource.kind == "notebook" and available:
            # The index trusts its own rows — open the file so a damaged
            # notebook reports unreadable here exactly like its direct view.
            probe = await _notebook_availability(resource.ref_id)
            if probe == "unreadable":
                available = False
                unreadable = True
                detail["unreadable"] = True
                detail["error"] = "This notebook could not be read."
            elif probe == "missing":
                available = False
        if available:
            if resource.kind == "notebook":
                ref = {"notebook_id": resource.ref_id}
            elif resource.kind == "book":
                ref = {"book_id": resource.ref_id}
        elif resource.kind == "notebook" and unreadable:
            # Damaged is not deleted: keep the locating id so the entry can be
            # found and repaired rather than mistaken for a broken reference.
            ref = {"notebook_id": resource.ref_id}
        entry = {
            "key": f"{resource.kind}:{resource.ref_id}",
            "kind": resource.kind,
            "ref_id": resource.ref_id,
            "label": resource.label,
            "membership": "referenced",
            "resolution": "explicit" if available or unreadable else "missing",
            "available": available,
            "ambiguous": False,
            # A notebook's records are study output, not course material: it
            # stays visible in the library and only joins the QA scope when
            # the account includes it on purpose.
            "qa_ready": available and resource.kind == "notebook",
            "qa_scope": "opt_in" if resource.kind == "notebook" else "default",
            "qa_reason": _attached_source_reason(
                resource.kind, available=available, unreadable=unreadable
            ),
            "ref": ref,
            "references": [
                _reference_row(resource, "explicit" if available or unreadable else "missing")
            ],
            "detail": detail,
        }
        if unreadable:
            entry["unreadable"] = True
        sources.append(entry)

    merged: dict[str, dict[str, Any]] = {}
    for position, resource, row, resolution, candidates in kb_slots:
        if row is None:
            sources[position] = _unresolved_kb_entry(resource, resolution, candidates)
            continue
        canonical = str(row["id"])
        existing = merged.get(canonical)
        if existing is None:
            merged[canonical] = _merged_kb_entry(canonical, row, resource, resolution)
            sources[position] = merged[canonical]
            continue
        existing["references"].append(_reference_row(resource, resolution))
        if _RESOLUTION_RANK[resolution] < _RESOLUTION_RANK[existing["resolution"]]:
            existing["resolution"] = resolution
        sources[position] = existing

    final: list[dict[str, Any]] = []
    seen_entries: set[int] = set()
    for row in sources:
        if row is None or id(row) in seen_entries:
            continue
        seen_entries.add(id(row))
        final.append(row)
    # Cross-library bindings written through the library endpoints live in
    # the membership store, where the chosen owner is part of the row.
    final.extend(await _linked_sources(library_id_for_course(course.id)))
    return _merge_material_entries(final)


def _course_summary(course: Any, *, sessions: int, sources: int) -> dict[str, Any]:
    return {
        "id": library_id_for_course(course.id),
        "owner": {"kind": "course", "id": course.id},
        "title": course.name,
        "kind": course.kind,
        "status": course.status,
        "color": course.color,
        "attached_course_ids": [],
        "standalone": False,
        "counts": {"sources": sources, "sessions": sessions},
    }


async def _course_library(course: Any) -> dict[str, Any]:
    from deeptutor.services.courses_state import build_course_state

    state = await build_course_state(course.id)
    catalog = await _kb_catalog()
    return {
        "library": {
            "id": library_id_for_course(course.id),
            "owner": {"kind": "course", "id": course.id},
            "title": course.name,
            "kind": course.kind,
            "status": course.status,
            "color": course.color,
        },
        "course": state["course"],
        "sources": await _with_saved_note_source(
            library_id_for_course(course.id),
            await _course_sources(course, state, catalog),
        ),
        "related": [
            row for row in state.get("resources") or [] if row.get("kind") in RELATED_RESOURCE_KINDS
        ],
        "links": await _public_links(library_id_for_course(course.id)),
        "history": state["sessions"],
        "progress": {
            "syllabus": state["syllabus"],
            "question_bank": state["question_bank"],
        },
    }


async def _attached_courses_for_kb(
    row_id: str, catalog: list[dict[str, Any]], courses: list[Any]
) -> list[dict[str, Any]]:
    """Courses whose KB reference resolves to this catalog row.

    The same rule the source list uses: an id-bearing ref matches its exact
    target; a bare name attaches only when it is unambiguous in the catalog.
    Back-links are built from the visible course scope only, so an account
    whose reading surface is gone sees no course it could no longer open.
    """
    wanted = _catalog_row_key(row_id)
    attached: list[dict[str, Any]] = []
    if not _surface_visible("course"):
        return attached
    for course in courses:
        hit = False
        for resource in course.resources:
            if resource.kind != "knowledge_base":
                continue
            scope, name = _catalog_row_key(resource.ref_id)
            if scope is not None:
                hit = (scope, name) == wanted
            else:
                matches = _catalog_rows_named(catalog, name)
                hit = (
                    len(matches) == 1
                    and _catalog_row_key(str(matches[0].get("id") or "")) == wanted
                )
            if hit:
                attached.append(_attached_course_entry(course))
                break
    return attached


def _attached_course_entry(course: Any) -> dict[str, Any]:
    return {
        "id": course.id,
        "name": course.name,
        "kind": course.kind,
        "status": course.status,
        "library_id": library_id_for_course(course.id),
    }


def _attached_courses_for_notebook(notebook_id: str, courses: list[Any]) -> list[dict[str, Any]]:
    """Back-links under the same visible course scope as the list rows —
    a revoked reading surface hides the link, it does not delete it."""
    if not _surface_visible("course"):
        return []
    return [
        _attached_course_entry(course)
        for course in courses
        if any(
            resource.kind == "notebook" and resource.ref_id == notebook_id
            for resource in course.resources
        )
    ]


async def _kb_library(ref: str) -> dict[str, Any]:
    from deeptutor.services.courses import get_course_service

    catalog = await _kb_catalog()
    row, resolution, candidates = await _resolve_kb_ref(ref, catalog)
    if row is None:
        if resolution == "denied":
            raise LibraryAccessError(ref)
        if resolution == "ambiguous_name":
            raise LibraryAmbiguousError(ref, candidates)
        raise LibraryNotFoundError(ref)
    available = bool(row.get("available", True))
    courses = await asyncio.to_thread(get_course_service().list_courses)
    attached = await _attached_courses_for_kb(str(row["id"]), catalog, courses)
    library = {
        "id": library_id_for_kb(str(row["id"])),
        "owner": {"kind": "knowledge_base", "id": str(row["id"])},
        "title": str(row.get("name") or row["id"]),
        "kind": "knowledge_base",
        "status": "active" if available else "unavailable",
        "available": available,
        "provenance": str(row.get("provenance_label") or ""),
        "workspace_id": str(row.get("workspace_id") or ""),
    }
    if row.get("unreadable"):
        library["unreadable"] = True
    library_id = library_id_for_kb(str(row["id"]))
    linked_sources = await _linked_sources(library_id)
    return {
        "library": library,
        "sources": await _with_saved_note_source(
            library_id,
            [
                {
                    "key": f"knowledge_base:{row['id']}",
                    "kind": "knowledge_base",
                    "ref_id": str(row["id"]),
                    "label": str(row.get("name") or row["id"]),
                    "membership": "self",
                    "resolution": "explicit",
                    "available": available,
                    "ambiguous": False,
                    "qa_ready": available,
                    "qa_scope": "default",
                    "qa_reason": None
                    if available
                    else ("unreadable" if row.get("unreadable") else "unavailable"),
                    "ref": {"kb_ref": str(row["id"])},
                    "detail": _public_kb_row(row),
                },
                *linked_sources,
            ],
        ),
        "related": [],
        "links": await _public_links(library_id),
        "attached_courses": attached,
        "history": None,
        "progress": None,
    }


async def _notebook_library(notebook_id: str) -> dict[str, Any]:
    from deeptutor.services.courses import get_course_service
    from deeptutor.services.notebook.service import (
        NotebookCorruptedError,
        get_notebook_manager,
    )

    try:
        row = await asyncio.to_thread(get_notebook_manager().get_notebook, notebook_id)
    except NotebookCorruptedError:
        row = {"id": notebook_id, "unreadable": True}
    if not isinstance(row, dict) or str(row.get("id") or "") != notebook_id:
        raise LibraryNotFoundError(notebook_id)
    unreadable = bool(row.get("unreadable"))
    records = row.get("records") or []
    detail = {
        "id": notebook_id,
        "name": str(row.get("name") or notebook_id),
        "description": str(row.get("description") or ""),
        "record_count": len(records) if isinstance(records, list) else 0,
        "created_at": row.get("created_at"),
        "updated_at": row.get("updated_at"),
        "color": row.get("color"),
        "icon": row.get("icon"),
    }
    if unreadable:
        detail["unreadable"] = True
        detail["error"] = "This notebook could not be read."
    courses = await asyncio.to_thread(get_course_service().list_courses)
    library_id = library_id_for_notebook(notebook_id)
    linked_sources = await _linked_sources(library_id)
    return {
        "library": {
            "id": library_id,
            "owner": {"kind": "notebook", "id": notebook_id},
            "title": detail["name"],
            "kind": "notebook",
            "status": "unavailable" if unreadable else "active",
            "available": not unreadable,
        },
        "sources": await _with_saved_note_source(
            library_id,
            [
                {
                    "key": f"notebook:{notebook_id}",
                    "kind": "notebook",
                    "ref_id": notebook_id,
                    "label": detail["name"],
                    "membership": "self",
                    "resolution": "explicit" if not unreadable else "missing",
                    "available": not unreadable,
                    "ambiguous": False,
                    "qa_ready": not unreadable,
                    "qa_scope": "default",
                    "qa_reason": "unreadable" if unreadable else None,
                    "unreadable": unreadable,
                    "ref": {"notebook_id": notebook_id},
                    "detail": detail,
                },
                *linked_sources,
            ],
        ),
        "related": [],
        "links": await _public_links(library_id),
        "attached_courses": _attached_courses_for_notebook(notebook_id, courses),
        "history": None,
        "progress": None,
    }


async def _topic_library(topic_id: str) -> dict[str, Any]:
    """The standalone library — every source is an explicit association."""
    from deeptutor.services.study_membership import (
        TopicNotFoundError,
        get_membership_store,
    )

    try:
        topic = await asyncio.to_thread(get_membership_store().get_topic, topic_id)
    except TopicNotFoundError as exc:
        raise LibraryNotFoundError(topic_id) from exc
    library_id = library_id_for_topic(topic.id)
    return {
        "library": {
            "id": library_id,
            "owner": {"kind": "topic", "id": topic.id},
            "title": topic.name,
            "kind": "topic",
            "status": "active",
            "available": True,
            "standalone": True,
        },
        "sources": await _with_saved_note_source(library_id, await _linked_sources(library_id)),
        "related": [],
        "links": await _public_links(library_id),
        "attached_courses": [],
        "history": None,
        "progress": None,
    }


async def resolve_library(library_id: str) -> dict[str, Any]:
    """One library view, resolved from explicit relations only."""
    from deeptutor.services.courses import CourseNotFoundError, get_course_service

    prefix, ref = parse_library_id(library_id)
    if prefix == "course":
        try:
            course = await asyncio.to_thread(get_course_service().get, ref)
        except CourseNotFoundError as exc:
            raise LibraryNotFoundError(ref) from exc
        return await _course_library(course)
    if prefix == "kb":
        return await _kb_library(ref)
    if prefix == "notebook":
        return await _notebook_library(ref)
    if prefix == "topic":
        return await _topic_library(ref)
    raise LibraryIdError(library_id)  # pragma: no cover - parse guards this


async def resolve_library_access(library_id: str) -> dict[str, Any]:
    """The library view plus the account's surface gate — the check a
    conversation binds to. ``resolve_library`` alone resolves identity;
    read entries that stand alone (turn admission, conversation listing)
    apply the same owner-kind surface rule the route edge does."""
    view = await resolve_library(library_id)
    owner_kind = str((view.get("library") or {}).get("owner", {}).get("kind") or "")
    if not _surface_visible(owner_kind):
        raise LibraryAccessError(library_id)
    return view


async def _sessions_by_course() -> dict[str, list[dict[str, Any]]]:
    """One session snapshot bucketed by course id."""
    try:
        from deeptutor.services.session import get_session_store
        from deeptutor.services.session.organization import list_all_sessions_snapshot

        sessions = await list_all_sessions_snapshot(get_session_store())
    except Exception:
        logger.warning("session snapshot failed for library list", exc_info=True)
        return {}
    by_course: dict[str, list[dict[str, Any]]] = {}
    for session in sessions:
        if not isinstance(session, dict):
            continue
        course_id = str((session.get("preferences") or {}).get("course_id") or "").strip()
        if course_id:
            by_course.setdefault(course_id, []).append(session)
    return by_course


def _list_notebook_rows() -> list[dict[str, Any]]:
    from deeptutor.services.notebook.service import get_notebook_manager

    try:
        rows = get_notebook_manager().list_notebooks()
    except Exception:
        logger.warning("notebook listing failed", exc_info=True)
        return []
    return [row for row in rows if isinstance(row, dict)]


#: Which learning-account surface can open each library owner kind — the same
#: mapping ``_learning_surface_for_path`` applies at the route edge. The
#: aggregate list filters its rows with the identical policy so a learner
#: granted only part of the desk sees exactly what they could open.
_LIBRARY_KIND_SURFACES = {
    "course": "reading",
    "knowledge_base": "reading",
    "topic": "reading",
    "notebook": "chat",
}


def _surface_visible(owner_kind: str) -> bool:
    """``learning_surface_allowed`` already answers True when the account has
    no learning policy (admins, standard users) — the filter is a no-op there."""
    from deeptutor.multi_user.learning_access import learning_surface_allowed

    return learning_surface_allowed(_LIBRARY_KIND_SURFACES.get(owner_kind, ""))


async def list_libraries() -> dict[str, Any]:
    """Every library visible in the caller's current scope.

    Courses and notebooks come from the scope's own stores; knowledge bases
    come from the account-wide knowledge catalog (its own permission layer);
    topics are the standalone libraries the desk created itself. The
    response echoes the scope it enumerated so callers can label it.
    Learning accounts see only the rows their granted surfaces could open —
    the same policy the route guard applies to each detail path.
    """
    from deeptutor.services.courses import get_course_service
    from deeptutor.services.study_membership import get_membership_store
    from deeptutor.services.workspace.context import current_workspace_id

    courses = await asyncio.to_thread(get_course_service().list_courses)
    catalog, notebook_rows, sessions_by_course, topics = await asyncio.gather(
        _kb_catalog(),
        asyncio.to_thread(_list_notebook_rows),
        _sessions_by_course(),
        asyncio.to_thread(get_membership_store().list_topics),
    )
    counts = {"courses": 0, "knowledge_bases": 0, "notebooks": 0, "topics": 0}
    libraries: list[dict[str, Any]] = []
    if _surface_visible("course"):
        counts["courses"] = len(courses)
        materials_by_course = await asyncio.gather(
            *(_course_materials(course.id) for course in courses)
        )
        store = get_membership_store()
        membership_by_course = await asyncio.gather(
            *(
                asyncio.to_thread(store.links_for, library_id_for_course(course.id))
                for course in courses
            )
        )
        # The view merges a resource row and a link that bind the same
        # (owner, material) into one source, so the count resolves the
        # same owner-aware identity — from the inventories already listed.
        foreign_ids = {
            row.ref_id
            for course, links in zip(courses, membership_by_course, strict=True)
            for row in (*course.resources, *links)
            if row.kind == "course_material"
        }
        pairs_by_mid: dict[str, list[str]] = {}
        for course, materials in zip(courses, materials_by_course, strict=True):
            for material in materials:
                if material.id in foreign_ids:
                    pairs_by_mid.setdefault(material.id, []).append(course.id)
        for course, materials, membership_rows in zip(
            courses, materials_by_course, membership_by_course, strict=True
        ):
            sessions = sessions_by_course.get(course.id, [])
            active = sum(
                1 for row in sessions if not (row.get("preferences") or {}).get("archived")
            )
            # The view lists membership bindings as sources, so the count
            # must number the same set — resource refs plus stored links,
            # merged on the material identity the view keys by.
            libraries.append(
                _course_summary(
                    course,
                    sessions=active,
                    sources=_source_count(course, materials, catalog)
                    + _material_binding_count(course, materials, membership_rows, pairs_by_mid)
                    + sum(1 for row in membership_rows if row.kind == "web_link" and row.body),
                )
            )
    if _surface_visible("knowledge_base"):
        counts["knowledge_bases"] = len(catalog)
        for row in catalog:
            attached = await _attached_courses_for_kb(str(row["id"]), catalog, courses)
            available = bool(row.get("available", True))
            entry = {
                "id": library_id_for_kb(str(row["id"])),
                "owner": {"kind": "knowledge_base", "id": str(row["id"])},
                "title": str(row.get("name") or row["id"]),
                "kind": "knowledge_base",
                "status": "active" if available else "unavailable",
                "provenance": str(row.get("provenance_label") or ""),
                "workspace_id": str(row.get("workspace_id") or ""),
                "available": available,
                "attached_course_ids": [item["id"] for item in attached],
                "standalone": not attached,
                "counts": {},
            }
            if row.get("unreadable"):
                entry["unreadable"] = True
            libraries.append(entry)
    if _surface_visible("notebook"):
        for row in notebook_rows:
            notebook_id = str(row.get("id") or "")
            if not notebook_id:
                continue
            counts["notebooks"] += 1
            attached = _attached_courses_for_notebook(notebook_id, courses)
            libraries.append(
                {
                    "id": library_id_for_notebook(notebook_id),
                    "owner": {"kind": "notebook", "id": notebook_id},
                    "title": str(row.get("name") or notebook_id),
                    "kind": "notebook",
                    "status": "active",
                    "available": not bool(row.get("unreadable")),
                    "attached_course_ids": [item["id"] for item in attached],
                    "standalone": not attached,
                    "counts": {"records": int(row.get("record_count") or 0)},
                }
            )
    if _surface_visible("topic"):
        counts["topics"] = len(topics)
        for topic in topics:
            library_id = library_id_for_topic(topic.id)
            linked, saved_links = await asyncio.gather(
                _linked_sources(library_id), _public_links(library_id)
            )
            libraries.append(
                {
                    "id": library_id,
                    "owner": {"kind": "topic", "id": topic.id},
                    "title": topic.name,
                    "kind": "topic",
                    "status": "active",
                    "attached_course_ids": [],
                    "standalone": True,
                    "counts": {
                        "sources": len(linked),
                        "links": len(saved_links),
                    },
                }
            )
    return {
        "libraries": libraries,
        "scope": {"workspace_id": current_workspace_id()},
        "counts": counts,
    }


# ---------------------------------------------------------------------------
# writes — explicit associations only, never copies or edits to the original
# ---------------------------------------------------------------------------


async def _writable_target(library_id: str) -> str:
    """Resolve the library the caller wants to change and assert write
    permission. Every check is the owning subsystem's own rule:

    - ``course`` — the course exists in this scope and the account may use
      the reading surface (the same gate the course's own edit APIs apply);
    - ``topic`` — the topic exists and the same reading surface holds;
    - ``kb`` — the knowledge layer's own write grant
      (``resolve_qualified(require_write=True)``): a base the account can
      only read rejects with 403 rather than accepting a binding it cannot
      honor;
    - ``notebook`` — the notebook exists and the chat surface holds, like
      the notebook's own write routes.
    """
    prefix, ref = parse_library_id(library_id)
    if prefix == "course":
        from deeptutor.services.courses import (
            CourseNotFoundError,
            get_course_service,
        )

        try:
            await asyncio.to_thread(get_course_service().get, ref)
        except CourseNotFoundError as exc:
            raise LibraryNotFoundError(ref) from exc
        if not _surface_visible("course"):
            raise LibraryAccessError(library_id)
        return prefix
    if prefix == "topic":
        from deeptutor.services.study_membership import (
            TopicNotFoundError,
            get_membership_store,
        )

        if not _surface_visible("topic"):
            raise LibraryAccessError(library_id)
        try:
            await asyncio.to_thread(get_membership_store().get_topic, ref)
        except TopicNotFoundError as exc:
            raise LibraryNotFoundError(ref) from exc
        return prefix
    if prefix == "kb":
        from deeptutor.services.workspace.knowledge import resolve_qualified

        if not _surface_visible("knowledge_base"):
            raise LibraryAccessError(library_id)
        try:
            await asyncio.to_thread(resolve_qualified, ref, require_write=True)
        except HTTPException as exc:
            if exc.status_code == 403:
                raise LibraryAccessError(library_id) from exc
            raise LibraryNotFoundError(ref) from exc
        except Exception:
            logger.warning("kb write check failed for %r", ref, exc_info=True)
            raise LibraryNotFoundError(ref) from None
        return prefix
    if prefix == "notebook":
        if not _surface_visible("notebook"):
            raise LibraryAccessError(library_id)
        if await _notebook_availability(ref) != "ok":
            raise LibraryNotFoundError(ref)
        return prefix
    raise LibraryIdError(library_id)  # pragma: no cover - parse guards this


async def create_library(*, name: str = "", course_id: str = "") -> dict[str, Any]:
    """One entry for the desk's "new library" action.

    A ``course_id`` opens that course's own library — it already exists, so
    the call is idempotent and ``created`` is false. A bare ``name`` creates
    a standalone topic library with a stable ``topic:<id>`` identity the
    desk can close and re-open. Existing knowledge bases and notebooks keep
    their own entries; they are never created through here.
    """
    from deeptutor.services.courses import (
        CourseNotFoundError,
        get_course_service,
    )
    from deeptutor.services.study_membership import get_membership_store

    if str(course_id or "").strip():
        if str(name or "").strip():
            raise ValueError("Choose a course or a new name, not both.")
        wanted = str(course_id).strip()
        try:
            course = await asyncio.to_thread(get_course_service().get, wanted)
        except CourseNotFoundError as exc:
            raise LibraryNotFoundError(wanted) from exc
        if not _surface_visible("course"):
            raise LibraryAccessError(library_id_for_course(wanted))
        return {
            "library_id": library_id_for_course(course.id),
            "created": False,
            "view": await _course_library(course),
        }
    if not _surface_visible("topic"):
        raise LibraryAccessError("topic")
    topic = await asyncio.to_thread(get_membership_store().create_topic, name=name)
    return {
        "library_id": library_id_for_topic(topic.id),
        "created": True,
        "view": await _topic_library(topic.id),
    }


async def attach_library_source(
    library_id: str,
    *,
    material_id: str,
    course_id: str = "",
    kind: str = "course_material",
) -> dict[str, Any]:
    """Select an already-imported original into a writable library.

    The caller submits the stable material identity plus the owning course
    when a hint is needed; the server resolves the real owner and binds the
    *same* material — never a copy — so the association always reads the
    original's live version and page locators. The binding is a membership
    row in every writable library, and the row's ``course_id`` is part of
    the association's identity: two courses carrying the same material id
    for different originals are two different bindings, and a repeat submit
    of the same choice returns the same stored row. A course library that
    already carries the association as a legacy resource row answers with
    that stored relation instead of writing a duplicate — provided the bare
    row can only mean this owner.
    """
    if str(kind or "").strip() != "course_material":
        raise ValueError("Only imported course materials can be linked this way.")
    wanted = str(material_id or "").strip()
    if not wanted:
        raise ValueError("A material id is required.")
    prefix, ref = parse_library_id(library_id)
    await _writable_target(library_id)
    # The source is course material: reading it needs the reading surface,
    # the same gate the material's own surfaces apply.
    if not _surface_visible("course"):
        raise LibraryAccessError(library_id)

    from deeptutor.services.study_membership import get_membership_store

    store = get_membership_store()

    # The source must be one the caller can actually read: a material in
    # the current scope, resolved live so a deleted original is a miss,
    # not a pointer into nothing.
    hint = str(course_id or "").strip()
    if hint:
        pair = await _resolve_material(wanted, hint)
        if pair is None:
            raise LibraryNotFoundError(wanted)
        owner, material = pair
    else:
        owners = await _material_owners(wanted)
        if not owners:
            raise LibraryNotFoundError(wanted)
        if len(owners) > 1:
            # The id alone cannot pick between two course stores — unless
            # exactly one stored binding already answered that question
            # (a retry of an earlier explicit choice).
            stored = [
                link
                for link in await asyncio.to_thread(store.links_for, library_id)
                if link.kind == "course_material" and link.ref_id == wanted
            ]
            pair = (
                await _resolve_material(wanted, stored[0].course_id)
                if len(stored) == 1 and stored[0].course_id
                else None
            )
            if pair is None:
                raise LibraryAmbiguousError(wanted, [course.id for course, _material in owners])
            owner, material = pair
        else:
            owner, material = owners[0]

    if prefix == "course" and owner.id == ref:
        # Already part of this course's own inventory — the binding exists
        # by ownership; there is nothing extra to store.
        return {
            "library_id": library_id,
            "binding": {
                "kind": "course_material",
                "ref_id": material.id,
                "course_id": owner.id,
                "version": material.version,
            },
            "created": False,
        }

    if prefix == "course":
        # A legacy resource row may already carry this association (v4
        # restores and every write made before the membership store). Reuse
        # it as the existing relation — but only when the bare row can
        # only mean this owner: an id that resolves under several courses
        # leaves the old row ambiguous, and the explicit membership row is
        # the answer instead.
        from deeptutor.services.courses import get_course_service

        course = await asyncio.to_thread(get_course_service().get, ref)
        legacy = [
            row
            for row in course.resources
            if row.kind == "course_material" and row.ref_id == material.id
        ]
        if legacy and len(await _material_owners(material.id)) == 1:
            return {
                "library_id": library_id,
                "binding": {
                    "resource_id": legacy[0].id,
                    "kind": "course_material",
                    "ref_id": material.id,
                    "course_id": owner.id,
                    "version": material.version,
                },
                "created": False,
            }

    link, created = await asyncio.to_thread(
        store.add_link,
        library_id=library_id,
        kind="course_material",
        ref_id=material.id,
        course_id=owner.id,
        label=material.filename,
    )
    return {
        "library_id": library_id,
        "binding": {
            "link_id": link.id,
            "kind": "course_material",
            "ref_id": material.id,
            "course_id": link.course_id,
            "version": material.version,
        },
        "created": created,
    }


async def detach_library_source(library_id: str, row_id: str) -> dict[str, Any]:
    """Withdraw one association — only this library's binding.

    The original, its owner course, every other library's binding and the
    rest of the record stay exactly as they were; the row this call names
    is the only thing removed.
    """
    prefix, ref = parse_library_id(library_id)
    await _writable_target(library_id)
    wanted = str(row_id or "").strip()
    if not wanted:
        raise ValueError("A binding id is required.")

    if prefix == "course":
        from deeptutor.services.courses import (
            CourseResourceNotFoundError,
            get_course_service,
        )

        service = get_course_service()
        course = await asyncio.to_thread(service.get, ref)
        resource = next((item for item in course.resources if item.id == wanted), None)
        if resource is not None:
            # A binding stored through the course's own reference set (the
            # older mechanism) — detach removes exactly that row.
            if resource.kind != "course_material":
                raise ValueError(
                    "This binding belongs to another kind; manage it from its own surface."
                )
            try:
                await asyncio.to_thread(service.detach_resource, ref, wanted)
            except CourseResourceNotFoundError as exc:
                raise LibraryNotFoundError(wanted) from exc
            return {
                "library_id": library_id,
                "detached": True,
                "binding": {
                    "resource_id": resource.id,
                    "kind": resource.kind,
                    "ref_id": resource.ref_id,
                },
            }
        # No resource row carries it: fall through to the membership row,
        # which is where this endpoint's own writes live.

    from deeptutor.services.study_membership import (
        LinkNotFoundError,
        get_membership_store,
    )

    store = get_membership_store()
    try:
        link = await asyncio.to_thread(store.get_link, wanted)
    except LinkNotFoundError as exc:
        raise LibraryNotFoundError(wanted) from exc
    if link.library_id != library_id:
        raise LibraryNotFoundError(wanted)
    if link.kind != "course_material":
        raise ValueError("Use the links endpoints for a saved web link.")
    await asyncio.to_thread(store.remove_link, library_id, wanted)
    return {
        "library_id": library_id,
        "detached": True,
        "binding": {"link_id": link.id, "kind": link.kind, "ref_id": link.ref_id},
    }


async def import_library_source(
    library_id: str,
    *,
    filename: str,
    data: bytes | None = None,
    source_path: str | Path | None = None,
) -> dict[str, Any]:
    """Store one original under a library's own surface and parse it.

    ``course:<id>`` delegates to the course's own import pipeline — the
    material is owned by the course and joins the view by ownership, the
    same record ``POST /api/courses/{id}/materials`` writes. ``topic:<id>``
    keeps the original in the library's own materials namespace — the bare
    topic id ``topic_<hex>`` is the owner, so the storage dirname round-
    trips losslessly and a restart reconcile re-reads the same index —
    and records one membership row. Dedupe, version, the background parse
    job and citation locate all follow the course-material rules
    untouched, and the same bytes never mint a second original. Knowledge
    bases and notebooks have their own import surfaces; this entry
    refuses them rather than filing the file under a guessed owner.

    The original reaches the store exactly one way: ``source_path`` names
    a file already spooled on disk (the production upload route, copied
    in bounded chunks so a 25 MiB file never becomes one in-memory
    bytes object), while ``data`` keeps the in-memory compatibility
    entry existing callers use.
    """
    if (source_path is None) == (data is None):
        raise ValueError("import_library_source needs exactly one of data or source_path")
    prefix, ref = parse_library_id(library_id)
    await _writable_target(library_id)
    if prefix not in ("course", "topic"):
        raise LibraryUnsupportedError(library_id)

    from deeptutor.services.course_materials import get_course_material_service
    from deeptutor.services.courses import get_course_service

    if prefix == "course":
        owner_id = ref
        course = await asyncio.to_thread(get_course_service().get, ref)
        units = [unit.to_dict() for unit in course.syllabus]
    else:
        owner_id = ref
        units = []

    service = get_course_material_service()
    if source_path is not None:
        material = await asyncio.to_thread(
            service.import_material_from_path,
            owner_id,
            filename=filename,
            source_path=source_path,
            units=units,
        )
    else:
        material = await asyncio.to_thread(
            service.import_material,
            owner_id,
            filename=filename,
            data=data if data is not None else b"",
            units=units,
        )
    job = await asyncio.to_thread(service.get_job, owner_id, material.id)
    receipt: dict[str, Any] = {
        "library_id": library_id,
        "material": material.to_dict(),
        "job": job.to_dict() if job is not None else None,
        "binding": {
            "kind": "course_material",
            "ref_id": material.id,
            "course_id": owner_id,
            "version": material.version,
        },
    }
    if prefix == "topic":
        from deeptutor.services.study_membership import get_membership_store

        link, created = await asyncio.to_thread(
            get_membership_store().add_link,
            library_id=library_id,
            kind="course_material",
            ref_id=material.id,
            course_id=owner_id,
            label=material.filename,
        )
        receipt["binding"]["link_id"] = link.id
        receipt["created"] = created
    return receipt


async def _library_material_owner(
    library_id: str, material_id: str, *, source: str = ""
) -> tuple[str, Any] | None:
    """The materials-store owner under which *this* library sees the id.

    Visibility follows the library's actual source set: a course library
    reaches its own inventory; every library reaches bound owners through
    the stored link rows. A standalone library's own store is reachable
    only while its binding stands — detaching the row withdraws the
    library's read while the original stays kept for backup and re-
    association. ``source`` names one source-row key
    (``course_material:<owner>:<id>``) exactly, so two same-id originals
    from different owners never collapse; a bare id with several visible
    owners reports the candidate keys instead of picking the first.
    """
    from deeptutor.services.course_materials import (
        MaterialNotFoundError,
        get_course_material_service,
    )
    from deeptutor.services.study_membership import get_membership_store

    prefix, ref = parse_library_id(library_id)
    links = await asyncio.to_thread(get_membership_store().links_for, library_id)
    bound = [
        link for link in links if link.kind == "course_material" and link.ref_id == material_id
    ]
    candidates: list[str] = []
    if prefix == "course":
        candidates.append(ref)
    candidates.extend(str(link.course_id) for link in bound if link.course_id)
    service = get_course_material_service()
    found: list[tuple[str, Any]] = []
    for owner_id in dict.fromkeys(candidates):
        try:
            material = await asyncio.to_thread(service.get_material, owner_id, material_id)
        except MaterialNotFoundError:
            continue
        found.append((owner_id, material))
    if any(not link.course_id for link in bound):
        for owner, material in await _material_owners(material_id):
            if all(owner_id != str(owner.id) for owner_id, _ in found):
                found.append((str(owner.id), material))
    if source:
        parts = str(source).split(":")
        if parts[0] != "course_material" or len(parts) < 2 or not parts[-1]:
            raise LibraryIdError(f"Invalid material source key: {source}")
        id_wanted = parts[-1]
        if len(parts) == 2:
            # The own-listing key carries no owner — it means the
            # library's own namespace exactly.
            own = {ref}
            if prefix == "topic":
                own.add(library_id)
            matches = [pair for pair in found if pair[0] in own]
        else:
            # The bound identity may itself carry a namespace colon —
            # a legacy ``topic:<id>`` owner records
            # ``course_material:topic:<id>:<material>``. Everything
            # between the kind and the material id is the owner,
            # matched exactly as the listing row emitted it.
            owner_wanted = ":".join(parts[1:-1])
            matches = [pair for pair in found if pair[0] == owner_wanted]
        if id_wanted != material_id or not matches:
            raise MaterialNotFoundError(material_id)
        return matches[0]
    # Ambiguity is judged on every stored source identity for this id —
    # bound rows count even when their original is currently missing —
    # never on which owners happen to resolve today.
    identities = {str(link.course_id) for link in bound if link.course_id}
    identities.update(owner_id for owner_id, _ in found)
    if len(identities) > 1:
        raise LibraryAmbiguousError(
            material_id,
            [_linked_material_key(owner_id, material_id) for owner_id in sorted(identities)],
        )
    return found[0] if found else None


async def _library_material(
    library_id: str, material_id: str, *, source: str = ""
) -> tuple[str, Any]:
    """Access check plus owner resolution — 404 hides an out-of-scope id."""
    await resolve_library_access(library_id)
    found = await _library_material_owner(library_id, material_id, source=source)
    if found is None:
        from deeptutor.services.course_materials import MaterialNotFoundError

        raise MaterialNotFoundError(material_id)
    return found


def _pinned_material_version(material: Any, version: str) -> None:
    """The version a reader pinned must still be the current one — a
    source re-versioned since the citation or source row was stored
    reports stale rather than silently serving newer text."""
    from deeptutor.services.course_materials import MaterialConflictError

    held = str(version or "").strip()
    if held and held != str(material.version):
        raise MaterialConflictError(
            f"Material version {held} is stale; the current version is {material.version}."
        )


async def _pinned_material_version_read(owner_id: str, material_id: str, version: str) -> None:
    """The version the read actually served must equal the pin.

    A replacement landing between the request's pre-check and the page
    or byte read must not ship newer text under the old pin — re-read
    the owner record after the payload read and report stale.
    """
    held = str(version or "").strip()
    if not held:
        return
    from deeptutor.services.course_materials import get_course_material_service

    material = await asyncio.to_thread(
        get_course_material_service().get_material, owner_id, material_id
    )
    _pinned_material_version(material, held)


async def library_material_detail(
    library_id: str, material_id: str, *, source: str = "", version: str = ""
) -> dict[str, Any]:
    """One visible source's record and live parse job — the progress view."""
    from deeptutor.services.course_materials import get_course_material_service

    owner_id, material = await _library_material(library_id, material_id, source=source)
    _pinned_material_version(material, version)
    job = await asyncio.to_thread(get_course_material_service().get_job, owner_id, material_id)
    await _pinned_material_version_read(owner_id, material_id, version)
    return {
        "library_id": library_id,
        "material": material.to_dict(),
        "job": job.to_dict() if job is not None else None,
    }


async def library_material_pages(
    library_id: str,
    material_id: str,
    page_number: int | None = None,
    *,
    source: str = "",
    version: str = "",
) -> dict[str, Any]:
    """Per-page read state, or the stored text of one page — the original
    page the citation locator names, readable under this library. A
    pinned ``version`` must still be the current one; a source
    re-versioned since reports stale rather than serving newer text."""
    from deeptutor.services.course_materials import get_course_material_service

    owner_id, material = await _library_material(library_id, material_id, source=source)
    _pinned_material_version(material, version)
    service = get_course_material_service()
    if page_number is None:
        result = await asyncio.to_thread(service.page_summaries, owner_id, material_id)
    else:
        result = await asyncio.to_thread(service.page_text, owner_id, material_id, page_number)
    await _pinned_material_version_read(owner_id, material_id, version)
    return result


async def read_library_material_original(
    library_id: str, material_id: str, *, version: str, source: str = ""
) -> tuple[str, bytes]:
    """The stored original at exactly the pinned version — the download a
    source card can still open after other libraries churned. The pin
    must be the material's current version: a re-versioned source
    reports stale rather than serving bytes the reference no longer
    names."""
    from deeptutor.services.course_materials import get_course_material_service

    owner_id, material = await _library_material(library_id, material_id, source=source)
    _pinned_material_version(material, version)
    original = await asyncio.to_thread(
        get_course_material_service().read_original,
        owner_id,
        material_id,
        version=version,
    )
    await _pinned_material_version_read(owner_id, material_id, version)
    return original


async def retry_library_material(
    library_id: str,
    material_id: str,
    *,
    source: str = "",
    use_vision: bool = False,
    vision_recipient: str | None = None,
    version: str | None = None,
) -> dict[str, Any]:
    """Re-read the stored original — never a second upload of its name.

    The stored bytes are the version under test, so a refresh, a restart
    or a failed parse resumes under the same material id; alignment uses
    the owner course's syllabus when the owner is a real course.
    """
    from deeptutor.services.course_materials import get_course_material_service
    from deeptutor.services.courses import CourseNotFoundError, get_course_service

    await _writable_target(library_id)
    found = await _library_material_owner(library_id, material_id, source=source)
    if found is None:
        from deeptutor.services.course_materials import MaterialNotFoundError

        raise MaterialNotFoundError(material_id)
    owner_id, _material = found
    try:
        course = await asyncio.to_thread(get_course_service().get, owner_id)
        units = [unit.to_dict() for unit in course.syllabus]
    except CourseNotFoundError:
        units = []
    service = get_course_material_service()
    material = await asyncio.to_thread(
        service.retry,
        owner_id,
        material_id,
        units=units,
        use_vision=use_vision,
        version=version,
        vision_recipient=vision_recipient,
    )
    job = await asyncio.to_thread(service.get_job, owner_id, material_id)
    return {
        "library_id": library_id,
        "material": material.to_dict(),
        "job": job.to_dict() if job is not None else None,
    }


def _saved_notes_target(
    manager: Any, library_id: str, prefix: str, ref: str
) -> tuple[dict[str, Any] | None, str]:
    """The notebook this library saves into — the same order the write
    path resolves, read-only so a library lookup never creates one.

    Order: the library's own notebook when it *is* one; a notebook
    already stamped ``library_id`` — the stable binding this route writes
    and reads back, never a name match; a course library's single
    explicit notebook resource. Returns ``(notebook, binding)`` or
    ``(None, "")`` when nothing is bound yet. Existing bindings are used
    as recorded — the resolution never re-points them.
    """
    from deeptutor.services.notebook.service import NotebookCorruptedError

    if prefix == "notebook":
        try:
            notebook = manager.get_notebook(ref)
        except NotebookCorruptedError:
            return {"id": ref, "unreadable": True}, "self"
        if notebook is not None:
            return notebook, "self"
    # Read-only candidate enumeration — ``list_notebooks`` reconciles
    # missing rows by rewriting ``notebooks_index.json``, and a binding
    # lookup must preserve the stored index byte for byte. Index rows
    # still name their stamped library; files the index never recorded
    # (legacy stock) are only opened when no claimed row resolves.
    candidates: list[tuple[str, str]] = []
    try:
        index = json.loads(manager.index_file.read_text(encoding="utf-8"))
        for row in index.get("notebooks") or []:
            if row.get("id"):
                candidates.append((str(row["id"]), str(row.get("library_id") or "")))
    except (OSError, ValueError):
        pass
    try:
        indexed = {notebook_id for notebook_id, _claim in candidates}
        for path in sorted(manager.base_dir.glob("*.json")):
            if path != manager.index_file and path.stem not in indexed:
                candidates.append((path.stem, ""))
    except OSError:
        pass
    unverified: list[str] = []
    for notebook_id, claimed in candidates:
        if claimed != library_id:
            unverified.append(notebook_id)
            continue
        try:
            candidate = manager.get_notebook(notebook_id)
        except NotebookCorruptedError:
            # The stored index still names this file the library's bound
            # notebook — bound but unreadable, never unbound.
            return {"id": notebook_id, "unreadable": True}, "library_binding"
        except Exception:
            continue
        if candidate and str(candidate.get("library_id") or "") == library_id:
            return candidate, "library_binding"
    for notebook_id in unverified:
        try:
            candidate = manager.get_notebook(notebook_id)
        except Exception:
            # A damaged notebook cannot be verified as bound — skip it
            # the way the index's own unreadable mark does, never let it
            # break every library's source view or save path.
            continue
        if candidate and str(candidate.get("library_id") or "") == library_id:
            return candidate, "library_binding"
    if prefix == "course":
        from deeptutor.services.courses import get_course_service

        bound = [row for row in get_course_service().get(ref).resources if row.kind == "notebook"]
        if len(bound) == 1:
            notebook = manager.get_notebook(bound[0].ref_id)
            if notebook is not None:
                return notebook, "course_resource"
    return None, ""


async def _saved_notebook_source(library_id: str) -> list[dict[str, Any]]:
    """The library's bound notes notebook as one opt-in source row.

    The same binding the save/read path resolves is listed once the
    notebook actually holds a record — saved study output the caller
    may include by key, never joined by default and never created by a
    read. The row reads like an explicitly associated notebook; a
    notebook already exposed through a stored resource or membership
    row is not repeated (``_with_saved_note_source`` dedupes on key).
    """
    from deeptutor.services.notebook.service import get_notebook_manager

    prefix, ref = parse_library_id(library_id)
    manager = get_notebook_manager()
    try:
        notebook, binding = await asyncio.to_thread(
            _saved_notes_target, manager, library_id, prefix, ref
        )
    except Exception:
        # A corrupted bound notebook is reported unreadable by the
        # library view itself; the source listing must never fail on it.
        return []
    if not isinstance(notebook, dict):
        return []
    records = notebook.get("records") or []
    notebook_id = str(notebook.get("id") or "")
    if not notebook_id or not records:
        return []
    unreadable = bool(notebook.get("unreadable"))
    name = str(notebook.get("name") or notebook_id)
    return [
        {
            "key": f"notebook:{notebook_id}",
            "kind": "notebook",
            "ref_id": notebook_id,
            "label": name,
            "membership": (
                "self"
                if binding == "self"
                else "owned"
                if binding == "library_binding"
                else "referenced"
            ),
            "resolution": "explicit" if not unreadable else "missing",
            "available": not unreadable,
            "ambiguous": False,
            "qa_ready": not unreadable,
            "qa_scope": "opt_in",
            "qa_reason": "unreadable" if unreadable else None,
            "ref": {"notebook_id": notebook_id},
            "references": [
                {
                    "ref_id": notebook_id,
                    "label": name,
                    "resolution": "explicit",
                    "binding": binding,
                }
            ],
            "detail": {
                "id": notebook_id,
                "name": name,
                "record_count": len(records),
                "binding": binding,
            },
        }
    ]


async def _with_saved_note_source(
    library_id: str, sources: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Append the bound notes notebook source unless the view already
    lists the same notebook through an explicit association."""
    extra = await _saved_notebook_source(library_id)
    if not extra:
        return sources
    present = {entry.get("key") for entry in sources}
    return [*sources, *(row for row in extra if row["key"] not in present)]


def _saved_notes_write(
    library_id: str,
    prefix: str,
    ref: str,
    title_hint: str,
    *,
    build_kwargs: Any,
) -> dict[str, Any]:
    """Resolve the save-target notebook and write the manual record, all
    under the shared workspace mutation lock — first-save resolution and
    record creation are one atomic step.

    ``build_kwargs`` is invoked with the resolved ``(notebook, binding)``
    inside the lock, so the record's stored pin can carry the target the
    same atomic step chose. Resolution follows ``_saved_notes_target``;
    only when nothing is bound does this step mint a dedicated notebook
    stamped at creation.
    """
    from deeptutor.services.notebook.service import get_notebook_manager
    from deeptutor.services.study_backup.locking import study_data_lock

    manager = get_notebook_manager()
    with study_data_lock(manager.base_dir.parent):
        notebook, binding = _saved_notes_target(manager, library_id, prefix, ref)
        if notebook is None:
            notebook = manager.create_notebook(
                name=f"{title_hint} · 笔记" if title_hint else "资料库笔记",
                description=f"由 {library_id} 保存的回答",
                library_id=library_id,
            )
            binding = "dedicated"
        elif notebook.get("unreadable"):
            # The stored binding still stands but its file cannot be
            # read — re-raise the real corrupted error so the save fails
            # diagnosably instead of minting a replacement notebook that
            # would orphan the original records.
            notebook = manager.get_notebook(str(notebook["id"]))
            if notebook is None:
                raise LibraryNotFoundError(library_id)
        added = manager.add_record([notebook["id"]], **build_kwargs(notebook, binding))
    return {"notebook": notebook, "binding": binding, "added": added}


def _library_note_replay(
    request_id: str, library_id: str, session_id: str
) -> dict[str, Any] | None:
    """Read back the record a completed save wrote — the durable pin.

    The manual-note intent (``.manual-record-requests/<uuid>.json``) is
    the save's write-ahead record: once ``completed``, the record id it
    names is authoritative. A retry that re-derived the save would mint
    a different digest — newer turns appended, a citation status that
    drifted — and turn a lost receipt into a false conflict. Instead the
    stored record is read back, provided its own ``library_save`` pin
    names this library and session; anything else falls through to the
    normal path, whose digest check still conflicts honestly.
    """
    from deeptutor.services.notebook.service import get_notebook_manager

    manager = get_notebook_manager()
    try:
        canonical = str(uuid.UUID(str(request_id)))
    except (ValueError, TypeError, AttributeError):
        return None
    intent_path = manager.base_dir / ".manual-record-requests" / (canonical + ".json")
    try:
        intent = json.loads(intent_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    targets = intent.get("targets")
    if (
        intent.get("schema") != 1
        or intent.get("request_id") != canonical
        or intent.get("completed") is not True
        or not intent.get("record_id")
        or not isinstance(targets, list)
        or not targets
    ):
        return None
    notebook_id = str(targets[0])
    record = manager.get_record(notebook_id, str(intent["record_id"]))
    if not isinstance(record, dict):
        return None
    pin = (record.get("metadata") or {}).get("library_save") or {}
    if (
        str(pin.get("library_id") or "") != library_id
        or str(pin.get("session_id") or "") != session_id
    ):
        return None
    return {"notebook_id": notebook_id, "record": record, "pin": pin}


async def _verify_saved_citations(library_id: str, cards: Any) -> list[dict[str, Any]]:
    """Re-open each citation card through ``locate_source`` — the live
    status is the receipt's report, never part of the idempotency
    fingerprint: a source withdrawn or re-versioned since the save reads
    with its real status without rewriting what was stored."""
    from deeptutor.services.study_retrieval import locate_source

    citations: list[dict[str, Any]] = []
    for card in cards or []:
        if not isinstance(card, dict):
            continue
        saved = dict(card)
        if saved.get("scope") == "web":
            saved["status"] = "ok"
        else:
            located = await locate_source(
                library_id, str(saved.get("source_key") or ""), dict(saved)
            )
            saved["status"] = str(located.get("status") or "missing")
            if located.get("reason"):
                saved["status_reason"] = located["reason"]
        citations.append(saved)
        if len(citations) >= 30:
            break
    return citations


def _notebook_in_scope(view: dict[str, Any], notebook_id: str) -> bool:
    return any(
        row.get("kind") == "notebook"
        and str((row.get("ref") or {}).get("notebook_id") or row.get("ref_id") or "") == notebook_id
        for row in view.get("sources") or []
    )


def _saved_note_row(record: dict[str, Any]) -> dict[str, Any]:
    """The note's public row — the stored answer plus its save-time
    citation snapshot, without the write-path internals."""
    metadata = record.get("metadata") or {}
    row = {
        key: record[key]
        for key in ("id", "type", "title", "summary", "user_query", "output", "created_at")
        if key in record
    }
    row["request_id"] = record.get("client_request_id")
    row["citations"] = metadata.get("library_citations") or []
    row["revision"] = record.get("revision") or 1
    legacy_sources = {
        key: metadata[key]
        for key in (
            "course_citations",
            "original_answer_course_citations",
            "edited_answer",
            "answer_segments",
        )
        if key in metadata
    }
    if legacy_sources:
        row["metadata"] = legacy_sources
    return row


async def read_library_notes(library_id: str) -> dict[str, Any]:
    """Read the notebook this library's saved answers land in.

    A fresh client starts from the library id — no POST receipt needed:
    the target is resolved by the same durable bindings the write path
    uses (own notebook, stamped ``library_id``, a course's single
    explicit resource), never by name. A library with no binding yet
    reads an empty list; the lookup never creates a notebook.
    """
    view = await resolve_library_access(library_id)
    prefix, ref = parse_library_id(library_id)

    from deeptutor.services.notebook.service import get_notebook_manager
    from deeptutor.services.study_backup.locking import study_data_lock

    manager = get_notebook_manager()

    def _read() -> tuple[dict[str, Any] | None, str, list[dict[str, Any]]]:
        with study_data_lock(manager.base_dir.parent):
            notebook, binding = _saved_notes_target(manager, library_id, prefix, ref)
            if notebook is None or notebook.get("unreadable"):
                return notebook, binding, []
            return notebook, binding, manager.get_records(str(notebook["id"]))

    notebook, binding, records = await asyncio.to_thread(_read)
    if notebook is None:
        return {
            "library_id": library_id,
            "notebook_id": None,
            "notebook_name": "",
            "binding": "",
            "records": [],
            "in_scope": False,
        }
    notebook_id = str(notebook["id"])
    result = {
        "library_id": library_id,
        "notebook_id": notebook_id,
        "notebook_name": str(notebook.get("name") or ""),
        "binding": binding,
        "records": [_saved_note_row(record) for record in records],
        "in_scope": _notebook_in_scope(view, notebook_id),
    }
    if notebook.get("unreadable"):
        # The binding stands but the file cannot be read — say so
        # instead of presenting an empty notebook.
        result["unreadable"] = True
    return result


def _result_event(message: dict[str, Any]) -> dict[str, Any] | None:
    for event in message.get("events") or []:
        if event.get("type") == "result" and isinstance(event.get("metadata"), dict):
            return event["metadata"]
    return None


async def save_library_note(
    library_id: str,
    *,
    session_id: str,
    request_id: str,
    message_id: int | None = None,
    turn_id: str = "",
    title: str = "",
    summary: str = "",
) -> dict[str, Any]:
    """Save one bound-conversation answer into the library's notebook.

    The saved text and citation cards come from the *stored* turn result —
    never from client-supplied prose — and every citation is re-opened
    through ``locate_source`` at save time so a source withdrawn or
    re-versioned since the answer reads with its real status. The first
    request under ``request_id`` pins the selected turn and the resolved
    notebook into the record's ``library_save`` mark; a retry reads that
    stored pin back verbatim even after newer turns appended or a source
    drifted, while a different save reusing the id still conflicts on the
    shared intent's digest.
    """
    prefix, ref = parse_library_id(library_id)
    await _writable_target(library_id)

    replayed = await asyncio.to_thread(_library_note_replay, request_id, library_id, session_id)
    if replayed is not None:
        record = replayed["record"]
        pin = replayed["pin"]
        notebook_id = replayed["notebook_id"]
        # The pin replays only the *same* save: the request the first call
        # took is stored normalized, and a resend must match it field for
        # field — a reused id carrying another turn, title or summary is a
        # different intent and conflicts.
        normalized = {
            "message_id": message_id,
            "turn_id": str(turn_id or ""),
            "title": str(title or ""),
            "summary": str(summary or ""),
        }
        stored_request = pin.get("request")
        if isinstance(stored_request, dict):
            pinned_request = {
                "message_id": stored_request.get("message_id"),
                "turn_id": str(stored_request.get("turn_id") or ""),
                "title": str(stored_request.get("title") or ""),
                "summary": str(stored_request.get("summary") or ""),
            }
            differs = pinned_request != normalized
        else:
            # Pins written before the request snapshot: the given fields
            # are checked against what the save resolved and stored.
            differs = (
                (message_id is not None and message_id != pin.get("message_id"))
                or bool(
                    normalized["turn_id"] and normalized["turn_id"] != str(pin.get("turn_id") or "")
                )
                or bool(
                    normalized["title"] and normalized["title"] != str(record.get("title") or "")
                )
                or bool(
                    normalized["summary"]
                    and normalized["summary"] != str(record.get("summary") or "")
                )
            )
        if differs:
            from deeptutor.services.notebook.service import NotebookWriteConflict

            raise NotebookWriteConflict("This note request ID is bound to a different save.")
        view = await resolve_library(library_id)
        from deeptutor.services.notebook.service import get_notebook_manager

        notebook = await asyncio.to_thread(get_notebook_manager().get_notebook, notebook_id) or {}
        citations = await _verify_saved_citations(
            library_id,
            (record.get("metadata") or {}).get("library_citations") or [],
        )
        return {
            "library_id": library_id,
            "record_id": str(record.get("id") or ""),
            "notebook_id": notebook_id,
            "notebook_name": str(notebook.get("name") or ""),
            "binding": str(pin.get("binding") or ""),
            "session_id": session_id,
            "message_id": pin.get("message_id"),
            "turn_id": pin.get("turn_id"),
            "citations": citations,
            "replayed": True,
            "in_scope": _notebook_in_scope(view, notebook_id),
        }

    from deeptutor.services.session import get_session_store

    stored = await get_session_store().get_session_with_messages(session_id)
    if stored is None:
        raise LibraryNotFoundError(session_id)
    preferences = stored.get("preferences") or {}
    if str(preferences.get("study_library_id") or "") != library_id:
        raise ValueError("This conversation is not bound to this library.")

    candidates = [
        message
        for message in stored.get("messages") or []
        if message.get("role") == "assistant" and _result_event(message)
    ]
    target = None
    if message_id is not None:
        target = next((m for m in candidates if m.get("id") == int(message_id)), None)
    elif turn_id:
        target = next(
            (m for m in candidates if str((m.get("trace") or {}).get("turn_id") or "") == turn_id),
            None,
        )
    elif candidates:
        target = candidates[-1]
    if target is None:
        raise LibraryNotFoundError("No saved answer matches this selector.")

    result = _result_event(target) or {}
    if result.get("status") != "ok" or not str(result.get("response") or "").strip():
        raise ValueError("Only a published answer can be saved.")
    if str(result.get("library_id") or "") != library_id:
        raise ValueError("This answer belongs to a different library.")

    question = ""
    past_target = False
    for message in reversed(stored.get("messages") or []):
        if message.get("id") == target.get("id"):
            past_target = True
            continue
        if past_target and message.get("role") == "user":
            question = str(message.get("content") or "")
            break
    question = question.strip()

    citations = await _verify_saved_citations(library_id, result.get("citations") or [])

    view = await resolve_library(library_id)
    note_title = (
        str(title or "").strip()
        or question[:60].strip()
        or str(result.get("response") or "").splitlines()[0][:60].strip()
    )

    def build_kwargs(notebook: dict[str, Any], binding: str) -> dict[str, Any]:
        # Called inside the write lock with the resolved target — the pin
        # records the same turn and notebook this atomic step chose, so a
        # later retry reads them back instead of resolving afresh.
        return {
            "record_type": "manual",
            "title": note_title,
            "user_query": question,
            "output": str(result["response"]),
            "summary": str(summary or ""),
            "metadata": {
                "contains_ai_content": True,
                "topic": question[:200],
                "library_citations": citations,
                "answer_segments": result.get("answer_segments") or [],
                "library_save": {
                    "library_id": library_id,
                    "session_id": session_id,
                    "message_id": target.get("id"),
                    "turn_id": (target.get("trace") or {}).get("turn_id"),
                    "binding": binding,
                    "notebook_id": str(notebook["id"]),
                    # The request exactly as the first call took it — a
                    # resend must reproduce it; a reused id with another
                    # selector, title or summary conflicts.
                    "request": {
                        "message_id": message_id,
                        "turn_id": str(turn_id or ""),
                        "title": str(title or ""),
                        "summary": str(summary or ""),
                    },
                },
            },
            "client_request_id": request_id,
        }

    written = await asyncio.to_thread(
        _saved_notes_write,
        library_id,
        prefix,
        ref,
        str((view.get("library") or {}).get("title") or "").strip(),
        build_kwargs=build_kwargs,
    )
    notebook = written["notebook"]
    added = written["added"]
    notebook_id = str(notebook["id"])
    in_scope = _notebook_in_scope(view, notebook_id)
    record = added.get("record") or {}
    return {
        "library_id": library_id,
        "record_id": str(record.get("id") or ""),
        "notebook_id": notebook_id,
        "notebook_name": str(notebook.get("name") or ""),
        "binding": written["binding"],
        "session_id": session_id,
        "message_id": target.get("id"),
        "turn_id": (target.get("trace") or {}).get("turn_id"),
        "citations": citations,
        "replayed": bool(added.get("replayed")),
        "in_scope": in_scope,
    }


_URL_IN_TEXT = re.compile(r"https?://[^\s\"'<>）】》]+", re.IGNORECASE)


async def _card_links(task_id: str) -> tuple[Any, list[str]]:
    """Every distinct normal web URL on one canvas card — read-only.

    The card itself is never modified: it stays on the board exactly as the
    learner saved it; the link is what travels into the library.
    """
    from deeptutor.services.task_board import get_task_board_store
    from deeptutor.services.workspace.context import current_workspace_id

    try:
        card = await asyncio.to_thread(get_task_board_store().card, str(task_id))
    except KeyError as exc:
        raise LibraryNotFoundError(task_id) from exc
    if str(getattr(card, "workspace_id", "") or "") != current_workspace_id():
        raise LibraryNotFoundError(task_id)
    urls: list[str] = []
    for match in _URL_IN_TEXT.finditer(f"{card.title}\n{card.note}"):
        found = match.group(0).rstrip(").,;:!?'\"]}")
        if found not in urls:
            urls.append(found)
    return card, urls


async def add_library_link(
    library_id: str,
    *,
    url: str = "",
    title: str = "",
    task_id: str = "",
) -> dict[str, Any]:
    """Save one web link into a writable library.

    ``url`` may be posted directly or taken off a canvas idea card via
    ``task_id``. A card carrying exactly one link determines it; a card
    carrying several asks the caller to choose, and the submitted ``url``
    must match the card's current text — a stale pick after an edit fails
    with the reason instead of saving the wrong page. The stored row
    dedupes per ``(library, normalized url)`` — the same link into the
    same library keeps one row, while another library holds its own
    independent copy. Every row starts ``pending``: a saved pointer with
    an explicit not-yet-read state that only :func:`read_library_link`
    moves into the QA source scope, on the user's explicit request.
    """
    from deeptutor.services.study_membership import (
        LINK_STATUS_PENDING,
        InvalidLinkError,
        get_membership_store,
        normalize_link_url,
    )

    await _writable_target(library_id)
    card = None
    if str(task_id or "").strip():
        # Canvas lives on the chat surface: reading a card to save from it
        # needs the same grant the notebook routes apply.
        from deeptutor.multi_user.learning_access import learning_surface_allowed

        if not learning_surface_allowed("chat"):
            raise LibraryAccessError(library_id)
        card, card_urls = await _card_links(task_id.strip())
        given = str(url or "").strip()
        if given:
            wanted = normalize_link_url(given)[1]
            chosen = next(
                (
                    candidate
                    for candidate in card_urls
                    if normalize_link_url(candidate)[1] == wanted
                ),
                None,
            )
            if chosen is None:
                raise InvalidLinkError(
                    "The card no longer carries that link — it may have been "
                    "edited; pick one of its current links."
                )
            url = chosen
        elif len(card_urls) > 1:
            raise LibraryAmbiguousError(task_id, card_urls)
        elif len(card_urls) == 1:
            url = card_urls[0]
        else:
            raise InvalidLinkError("That card carries no web link to save.")
    display, normalized = normalize_link_url(url)
    label = str(title or "").strip() or str(getattr(card, "title", "") or "").strip()
    link, created = await asyncio.to_thread(
        get_membership_store().add_link,
        library_id=library_id,
        kind="web_link",
        ref_id=normalized,
        label=label[:120],
        status=LINK_STATUS_PENDING,
        url=display,
        task_id=str(task_id or "").strip()[:64],
    )
    return {
        "library_id": library_id,
        "link": _link_public(link),
        "created": created,
    }


async def _fetch_page(url: str) -> Any:
    """The one real-network call of the link-read flow.

    Named as a seam so tests substitute it without bypassing the store or
    the status bookkeeping — production behaviour is exactly the shared
    ``web_fetch`` tool's limits.
    """
    from deeptutor.tools.web_fetch import fetch_url_as_markdown

    return await fetch_url_as_markdown(url)


def _body_version(body: str) -> str:
    """The content identity a citation pins — digest of the scored bytes."""
    return hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]


async def read_library_link(library_id: str, link_id: str) -> dict[str, Any]:
    """Fetch the public page behind one saved link and store its body.

    Reading is explicit-only: a saved link stays a pointer until the user
    asks for its content, and every request — first read, repeated click,
    retry after failure — lands on the same stored row, whose id is the
    stable citation handle. Success stores the extracted text plus its
    digest as ``version`` and the link joins the source scope; failure
    keeps the bookmark (and any earlier body, so a refresh that errors
    never throws the cited version away) with an explainable reason.
    Overlapping reads converge on the newest published version: a slower
    fetch that lands after a newer one was stored reports
    ``read.superseded`` instead of rolling the row back, and the receipt
    names which outcome was adopted.
    """
    from deeptutor.services.study_membership import (
        _BODY_LIMIT,
        LINK_STATUS_FAILED,
        LINK_STATUS_READY,
        LinkNotFoundError,
        get_membership_store,
    )

    await _writable_target(library_id)
    store = get_membership_store()
    wanted = str(link_id or "").strip()
    try:
        link = await asyncio.to_thread(store.get_link, wanted)
    except LinkNotFoundError as exc:
        raise LibraryNotFoundError(wanted) from exc
    if link.library_id != library_id or link.kind != "web_link":
        raise LibraryNotFoundError(wanted)
    outcome = await _fetch_page(link.url or link.ref_id)
    # Canonicalize the stored text first — ``version`` must digest the
    # same bytes the file will hold, and the store normalizes line ends
    # before writing.
    body = (
        str(outcome.markdown or "").replace("\r\n", "\n").replace("\r", "\n").strip()
        if outcome.ok
        else ""
    )
    try:
        if body:
            # The version pins the exact bytes that will be parked — the
            # same digest the store verifies when it reads them back.
            version = _body_version(body[:_BODY_LIMIT])
            previous = link.version
            # The fetch ran outside the store lock: if a second read already
            # published a different version, this older outcome must not roll
            # it back — the conditional write keeps the newer receipt and
            # reports which one was adopted.
            link, applied = await asyncio.to_thread(
                store.update_link_reading,
                link.id,
                status=LINK_STATUS_READY,
                label=str(outcome.title or "") or None,
                body=body,
                version=version,
                error="",
                expected_version=previous,
            )
            changed = applied and bool(previous) and version != previous
        else:
            reason = (
                str(outcome.error or "").strip()
                if not outcome.ok
                else "The page returned no readable text."
            ) or "The page could not be read."
            changed = False
            link, applied = await asyncio.to_thread(
                store.update_link_reading,
                link.id,
                status=LINK_STATUS_FAILED,
                error=reason,
                expected_version=link.version,
            )
    except LinkNotFoundError as exc:
        # Detached while the page was in flight — the withdraw wins and the
        # fetched bytes simply have no row to land on.
        raise LibraryNotFoundError(wanted) from exc
    return {
        "library_id": library_id,
        "link": _link_public(link),
        "read": {
            "ok": bool(body),
            "applied": applied,
            "superseded": not applied,
            "version": link.version,
            "changed": changed,
            "truncated": bool(getattr(outcome, "truncated", False)),
            "error": link.error or None,
        },
    }


async def remove_library_link(library_id: str, link_id: str) -> dict[str, Any]:
    """Remove one saved web link — the row only; the card and the page it
    names are untouched."""
    from deeptutor.services.study_membership import (
        LinkNotFoundError,
        get_membership_store,
    )

    await _writable_target(library_id)
    wanted = str(link_id or "").strip()
    store = get_membership_store()
    try:
        link = await asyncio.to_thread(store.get_link, wanted)
    except LinkNotFoundError as exc:
        raise LibraryNotFoundError(wanted) from exc
    if link.library_id != library_id:
        raise LibraryNotFoundError(wanted)
    if link.kind != "web_link":
        raise ValueError("Use the source bindings endpoints for a linked material.")
    await asyncio.to_thread(store.remove_link, library_id, wanted)
    return {
        "library_id": library_id,
        "detached": True,
        "binding": {"link_id": link.id, "kind": link.kind, "ref_id": link.ref_id},
    }


__all__ = [
    "RELATED_RESOURCE_KINDS",
    "SOURCE_RESOURCE_KINDS",
    "LibraryAccessError",
    "LibraryAmbiguousError",
    "LibraryError",
    "LibraryIdError",
    "LibraryNotFoundError",
    "add_library_link",
    "attach_library_source",
    "create_library",
    "detach_library_source",
    "library_id_for_course",
    "library_id_for_kb",
    "library_id_for_notebook",
    "library_id_for_topic",
    "list_libraries",
    "parse_library_id",
    "read_library_link",
    "remove_library_link",
    "resolve_library",
    "resolve_library_access",
]
