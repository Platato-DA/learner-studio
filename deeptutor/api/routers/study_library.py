"""Study-desk library （资料库） endpoints — 学习台 v1 batches 1 and 2.

Read paths:

- ``GET /api/study-libraries`` lists every library visible in the request's
  current content scope — one per course, one per catalog knowledge base, one
  per notebook.
- ``GET /api/study-libraries/{library_id}`` resolves one library view from
  explicit relations (course resource references, courseware inventory,
  knowledge catalog ids, notebook ids). Nothing is matched by name alone.

Retrieval paths (batch 2):

- ``POST /api/study-libraries/{library_id}/retrieve`` returns the bounded
  passages one question may cite. ``select`` narrows the library's default
  source set; the server intersects it with the account's scope — never
  widens — and echoes the verified ``scope.included`` (keys, refs, versions)
  the front end can re-submit as-is.
- ``GET /api/study-libraries/{library_id}/locate`` re-opens one citation
  under the current account and version: ``status`` is ``ok`` / ``stale`` /
  ``missing`` / ``denied`` with the resolved locator, so a replaced original
  or a revoked grant reads as an understandable state rather than a dead
  link.

Write paths (batch 3) — explicit associations, never copies:

- ``POST /api/study-libraries`` opens a course's own library
  (``{"course_id": "..."}``, ``created: false``) or creates a standalone
  topic library (``{"name": "..."}``, ``created: true``, ``topic:<id>``).
- ``POST /{library_id}/sources`` links an already-imported course material
  into a writable library by stable ``material_id`` — the same original
  and its live version; repeated submits return the same binding.
- ``DELETE /{library_id}/sources/{row_id}`` removes only that binding
  (a course's resource id, or a membership row's link id).
- ``POST /{library_id}/links`` saves a web link (``{"url": ...}`` or
  ``{"task_id": "..."}`` to take it off a canvas idea card — a card with
  several links asks the caller to submit the chosen ``url``), deduped per
  library on the normalized URL, always starting ``pending`` — saved
  pointers, not QA sources until a real read gives them body text.
- ``POST /{library_id}/links/{link_id}/read`` explicitly fetches the saved
  page and stores its body — the link then joins the QA source scope;
- ``DELETE /{library_id}/links/{link_id}`` removes one saved link.
- ``POST /{library_id}/imports`` uploads one original straight into the
  library: a course library delegates to the course's own import
  pipeline, a standalone topic keeps the file in its own ``topic_<id>``
  materials namespace and binds it with a membership row — dedupe,
  parse-job and citation rules unchanged. Knowledge bases and notebooks
  are refused: they import through their own surfaces.
- ``GET /{library_id}/materials/{material_id}`` reads one source the
  library actually sees — its record and live parse job — and the
  sibling ``/pages``/``/pages/{n}``/``/original?version=`` endpoints open
  the stored pages and the version-pinned original through the same
  binding resolution (the course-scoped URLs still serve real courses;
  a topic library's own namespace is not a course and gets these
  library-scoped equivalents). ``?source=<source-row key>`` names the
  exact binding when several visible owners hold the same material id —
  a bare id with several candidates answers 409 with the keys; a held
  ``version`` that is no longer current reports stale rather than
  serving newer text, and a detached source reads 404 even though the
  original stays stored.
- ``POST /{library_id}/materials/{material_id}/retry`` re-reads the
  stored original under the same material id — after a failed parse or
  an interrupted job — never a second upload of its name.
- ``GET /{library_id}/notes`` reads the notebook this library's saved
  answers land in — the durable binding the write path uses — so a fresh
  client discovers the stable notebook id and records from the library
  id alone. No binding yet reads an empty list; the read never creates
  one.
- ``POST /{library_id}/notes`` saves a published answer from a bound
  conversation into the library's notebook — the stored response plus
  its citation cards re-verified live. ``request_id`` pins the save:
  the first request fixes the selected turn and the target notebook, so
  a retry after a lost receipt — or after newer turns appended — reads
  the same record back. A different save reusing the id conflicts.

Errors: 400 for a malformed library id, invalid link or unmanaged binding;
403 when the account lacks the library's surface, the source's own surface
or the knowledge layer's write grant; 404 when the owner, material,
binding or card does not exist in the caller's scope; 409 with the
candidate ids when a bare-name ref or a material id is ambiguous — a
shared name is never resolved by guessing; and 503 when the
study-libraries index is damaged — the file is left untouched so it can
be restored instead of silently rebuilt.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
import uuid

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field

#: Library uploads cross the API boundary under exactly the same rules as
#: course-material uploads — the same 1 MiB spool chunks, the same 25 MiB
#: ceiling enforced mid-read, the same machine-readable rejection detail —
#: so the spool helpers are shared with the course-materials router rather
#: than copied. The helpers stay module-private there because no third
#: consumer exists; duplicating them would let the two boundaries drift.
from deeptutor.api.routers.course_materials import (
    _discard_spool,
    _rejection_detail,
    _spool_upload,
)
from deeptutor.api.utils.http_headers import file_headers
from deeptutor.services.study_library import (
    LibraryAccessError,
    LibraryAmbiguousError,
    LibraryIdError,
    LibraryNotFoundError,
    LibraryUnsupportedError,
    add_library_link,
    attach_library_source,
    create_library,
    detach_library_source,
    import_library_source,
    library_material_detail,
    library_material_pages,
    list_libraries,
    read_library_link,
    read_library_material_original,
    read_library_notes,
    remove_library_link,
    resolve_library,
    resolve_library_access,
    retry_library_material,
)
from deeptutor.services.study_retrieval import locate_source, retrieve

router = APIRouter()


class RetrieveRequest(BaseModel):
    """One in-library question. ``select`` omitted means the library's
    default source set; an empty list means deliberately none of them.
    ``web=True`` adds one explicit web supplement — the submitted
    question is the only query sent, results are one-shot pointers."""

    question: str = Field(min_length=1)
    select: list[Any] | None = None
    limit: int | None = Field(default=None, ge=1)
    web: bool = False


class CreateLibraryRequest(BaseModel):
    """The desk's one "new library" entry: ``course_id`` opens the course's
    own library; a bare ``name`` creates a standalone topic."""

    name: str = ""
    course_id: str = ""


class AttachSourceRequest(BaseModel):
    """Select an imported original into a writable library by its stable
    material id — the server resolves the real owner; ``course_id`` only
    disambiguates when two visible courses hold the same id."""

    material_id: str = Field(min_length=1, max_length=200)
    course_id: str = ""
    kind: str = "course_material"


class AddLinkRequest(BaseModel):
    """Save one web link — posted directly as ``url`` or taken off a canvas
    idea card via ``task_id``."""

    url: str = ""
    title: str = ""
    task_id: str = ""


class OpenConversationRequest(BaseModel):
    """Open a conversation bound to this library. The binding is the only
    field the client chooses — the server re-verifies library access on
    every turn inside it."""

    title: str = Field(default="", max_length=200)


class SaveNoteRequest(BaseModel):
    """Save one bound conversation's published answer into this library's
    notebook. ``request_id`` is the stable client identifier — the first
    request pins the selected turn and the notebook target; a retry of the
    same id reads that stored record back even after newer turns or source
    drift, and a different save reusing the id still conflicts. The answer
    is chosen by ``message_id`` or ``turn_id``, defaulting to the latest
    assistant answer."""

    session_id: str = Field(min_length=1, max_length=128)
    request_id: str = Field(min_length=1, max_length=64)
    message_id: int | None = None
    turn_id: str = Field(default="", max_length=128)
    title: str = Field(default="", max_length=200)
    summary: str = Field(default="", max_length=2000)


def _library_or_http(exc: Exception) -> HTTPException:
    if isinstance(exc, HTTPException):
        return exc
    from deeptutor.services.notebook.service import NotebookCorruptedError
    from deeptutor.services.study_membership import (
        InvalidLinkError,
        LinkLimitError,
        LinkNotFoundError,
        MembershipCorruptedError,
        TopicNameConflictError,
        TopicNotFoundError,
    )

    if isinstance(exc, MembershipCorruptedError | NotebookCorruptedError):
        return HTTPException(status_code=503, detail=str(exc))
    if isinstance(exc, LibraryIdError | InvalidLinkError | LibraryUnsupportedError | ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    if isinstance(exc, LibraryAmbiguousError):
        return HTTPException(
            status_code=409,
            detail={
                "message": "More than one match; name the exact id.",
                "candidates": exc.candidates,
            },
        )
    if isinstance(exc, TopicNameConflictError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, LinkLimitError):
        return HTTPException(status_code=409, detail=str(exc))
    if isinstance(exc, LibraryAccessError):
        return HTTPException(
            status_code=403, detail="This library is not assigned to your account."
        )
    if isinstance(exc, LibraryNotFoundError | TopicNotFoundError | LinkNotFoundError):
        return HTTPException(status_code=404, detail="Library or binding not found")
    return HTTPException(status_code=500, detail="Library resolution failed")


def _output_or_http(exc: Exception) -> HTTPException:
    """Quiz/mindmap failures — a failed generation reports its status in the
    body; a missing artifact, a malformed redo or an absent model is a real
    HTTP state."""
    from deeptutor.services.notebook.service import NotebookWriteConflict
    from deeptutor.services.study_outputs import StudyOutputError

    if isinstance(exc, NotebookWriteConflict):
        return HTTPException(409, detail={"reason_code": "note_conflict"})
    if isinstance(exc, StudyOutputError):
        codes = {
            "not_found": 404,
            "model_unavailable": 503,
            "model_timeout": 504,
            "model_error": 503,
            "unknown_item": 400,
            "invalid_verdict": 400,
            "empty_attempt": 400,
            "not_in_redo_set": 409,
            "nothing_to_redo": 409,
            "attempt_conflict": 409,
        }
        if exc.reason in {"model_error", "model_unavailable", "model_timeout"}:
            return HTTPException(status_code=codes[exc.reason], detail={"reason_code": exc.reason})
        return HTTPException(status_code=codes.get(exc.reason, 500), detail=str(exc))
    return _library_or_http(exc)


class GenerateQuizRequest(BaseModel):
    """Scope + difficulty for one generated quiz. ``select`` carries the
    same scope keys the retrieve/deselect contract echoes; a select row
    may also carry ``point_id`` to narrow generation to that knowledge
    point of the named source. ``count`` is a hard cap — fewer items may
    persist after invalid or unverifiable ones are filtered."""

    select: list[Any] | None = None
    count: int = Field(default=5, ge=1, le=10)
    difficulty: str = Field(default="", max_length=40)
    language: str = Field(default="", max_length=16)


class GenerateMapRequest(BaseModel):
    select: list[Any] | None = None
    language: str = Field(default="", max_length=16)


class CreateNoteRequest(BaseModel):
    request_id: uuid.UUID
    title: str = Field(default="", max_length=200)
    body: str = Field(min_length=1, max_length=80000)


class GenerateNoteRequest(GenerateMapRequest):
    request_id: uuid.UUID


@router.post("/{library_id}/outputs/notes")
async def create_note(library_id: str, payload: CreateNoteRequest) -> dict[str, Any]:
    from deeptutor.services.study_outputs import create_library_note

    if not payload.body.strip():
        raise HTTPException(422, detail={"reason_code": "empty_note"})
    try:
        return await create_library_note(
            library_id, request_id=str(payload.request_id), title=payload.title, body=payload.body
        )
    except Exception as exc:
        raise _output_or_http(exc) from exc


@router.post("/{library_id}/outputs/notes/generate")
async def generate_note(library_id: str, payload: GenerateNoteRequest) -> dict[str, Any]:
    from deeptutor.services.study_outputs import create_library_note

    try:
        return await create_library_note(
            library_id,
            request_id=str(payload.request_id),
            generate=True,
            select=payload.select,
            language=payload.language,
        )
    except Exception as exc:
        raise _output_or_http(exc) from exc


class SubmitAttemptRequest(BaseModel):
    """Answers by item id. ``attempt_id`` is the caller's stable identifier —
    the same id and content read back the recorded attempt, the same id
    over different content conflicts. ``redo_of`` names an earlier attempt
    and limits the set to the items it got wrong — the original attempt is
    never touched."""

    attempt_id: str | None = Field(default=None, max_length=128)
    answers: dict[str, str] = Field(default_factory=dict)
    redo_of: str | None = None


class ReviewAttemptRequest(BaseModel):
    item_id: str = Field(min_length=1)
    verdict: str = Field(min_length=1)


@router.post("/{library_id}/quizzes")
async def post_library_quiz(library_id: str, payload: GenerateQuizRequest) -> dict[str, object]:
    from deeptutor.services import study_outputs

    try:
        return await study_outputs.generate_quiz(
            library_id,
            select=payload.select,
            count=payload.count,
            difficulty=payload.difficulty,
            language=payload.language,
        )
    except Exception as exc:
        raise _output_or_http(exc) from exc


@router.get("/{library_id}/quizzes")
async def get_library_quizzes(library_id: str) -> dict[str, object]:
    from deeptutor.services import study_outputs

    try:
        return await study_outputs.list_quizzes(library_id)
    except Exception as exc:
        raise _output_or_http(exc) from exc


@router.get("/{library_id}/quizzes/{quiz_id}")
async def get_library_quiz(library_id: str, quiz_id: str) -> dict[str, object]:
    from deeptutor.services import study_outputs

    try:
        return await study_outputs.get_quiz(library_id, quiz_id)
    except Exception as exc:
        raise _output_or_http(exc) from exc


@router.post("/{library_id}/quizzes/{quiz_id}/attempts")
async def post_quiz_attempt(
    library_id: str, quiz_id: str, payload: SubmitAttemptRequest
) -> dict[str, object]:
    from deeptutor.services import study_outputs

    try:
        return await study_outputs.submit_attempt(
            library_id,
            quiz_id,
            answers=payload.answers,
            redo_of=payload.redo_of,
            attempt_id=payload.attempt_id,
        )
    except Exception as exc:
        raise _output_or_http(exc) from exc


@router.get("/{library_id}/quizzes/{quiz_id}/attempts")
async def get_quiz_attempts(library_id: str, quiz_id: str) -> dict[str, object]:
    from deeptutor.services import study_outputs

    try:
        return await study_outputs.list_attempts(library_id, quiz_id)
    except Exception as exc:
        raise _output_or_http(exc) from exc


@router.post("/{library_id}/quizzes/{quiz_id}/attempts/{attempt_id}/review")
async def post_attempt_review(
    library_id: str,
    quiz_id: str,
    attempt_id: str,
    payload: ReviewAttemptRequest,
) -> dict[str, object]:
    from deeptutor.services import study_outputs

    try:
        return await study_outputs.review_attempt(
            library_id,
            quiz_id,
            attempt_id,
            item_id=payload.item_id,
            verdict=payload.verdict,
        )
    except Exception as exc:
        raise _output_or_http(exc) from exc


@router.post("/{library_id}/mindmaps")
async def post_library_mindmap(library_id: str, payload: GenerateMapRequest) -> dict[str, object]:
    from deeptutor.services import study_outputs

    try:
        return await study_outputs.generate_mindmap(
            library_id, select=payload.select, language=payload.language
        )
    except Exception as exc:
        raise _output_or_http(exc) from exc


@router.get("/{library_id}/mindmaps")
async def get_library_mindmaps(library_id: str) -> dict[str, object]:
    from deeptutor.services import study_outputs

    try:
        return await study_outputs.list_mindmaps(library_id)
    except Exception as exc:
        raise _output_or_http(exc) from exc


@router.get("/{library_id}/mindmaps/{map_id}")
async def get_library_mindmap(library_id: str, map_id: str) -> dict[str, object]:
    from deeptutor.services import study_outputs

    try:
        return await study_outputs.get_mindmap(library_id, map_id)
    except Exception as exc:
        raise _output_or_http(exc) from exc


@router.get("")
async def get_libraries() -> dict[str, object]:
    try:
        return await list_libraries()
    except Exception as exc:
        raise _library_or_http(exc) from exc


@router.post("")
async def post_library(payload: CreateLibraryRequest) -> dict[str, object]:
    try:
        return await create_library(name=payload.name, course_id=payload.course_id)
    except Exception as exc:
        raise _library_or_http(exc) from exc


@router.post("/{library_id}/sources")
async def post_library_source(library_id: str, payload: AttachSourceRequest) -> dict[str, object]:
    try:
        return await attach_library_source(
            library_id,
            material_id=payload.material_id,
            course_id=payload.course_id,
            kind=payload.kind,
        )
    except Exception as exc:
        raise _library_or_http(exc) from exc


@router.delete("/{library_id}/sources/{row_id}")
async def delete_library_source(library_id: str, row_id: str) -> dict[str, object]:
    try:
        return await detach_library_source(library_id, row_id)
    except Exception as exc:
        raise _library_or_http(exc) from exc


@router.post("/{library_id}/imports")
async def post_library_import(library_id: str, file: UploadFile = File(...)) -> dict[str, object]:
    """Upload one original straight into this library and start reading it.

    Same accept-then-parse contract as the course upload: the record and
    its job return at once. A course library stores under the course's own
    ownership; a topic library under its bare ``topic_<id>`` namespace
    bound by a membership row, so the same bytes re-uploaded dedupe to the
    same original and the same binding (``created: false``).

    The body is spooled to disk in bounded chunks rather than read into
    memory: 25 MiB is small enough to be practical on a student machine
    but large enough that ``await file.read()`` would needlessly multiply
    the memory peak across concurrent uploads, and the oversize rejection
    is enforced the moment byte 26,214,401 arrives.
    """
    from deeptutor.services.course_materials import (
        CourseMaterialError,
        MaterialNotFoundError,
        MaterialRejectedError,
    )

    spool: Path | None = None
    try:
        spool = await _spool_upload(file)
        return await import_library_source(
            library_id, filename=file.filename or "", source_path=spool
        )
    except MaterialNotFoundError as exc:
        raise HTTPException(status_code=404, detail="Library or binding not found") from exc
    except MaterialRejectedError as exc:
        raise HTTPException(status_code=400, detail=_rejection_detail(exc)) from exc
    except CourseMaterialError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise _library_or_http(exc) from exc
    finally:
        if spool is not None:
            _discard_spool(spool)
        await file.close()


def _material_or_http(exc: Exception) -> HTTPException:
    """Material read/write failures under a library — same states the
    course-scoped surface returns, resolved through the library's own
    binding rules."""
    from deeptutor.services.course_materials import (
        MaterialConflictError,
        MaterialNotFoundError,
    )
    from deeptutor.services.course_materials.extract import MaterialExtractionError

    if isinstance(exc, MaterialNotFoundError):
        return HTTPException(status_code=404, detail="Material not found")

    if isinstance(exc, MaterialConflictError):
        return HTTPException(status_code=409, detail={"code": exc.code} if exc.code else str(exc))
    if isinstance(exc, MaterialExtractionError):
        return HTTPException(status_code=422, detail={"code": exc.reason})
    return _library_or_http(exc)


@router.get("/{library_id}/materials/{material_id}")
async def get_library_material(
    library_id: str,
    material_id: str,
    source: str | None = Query(None),
    version: str | None = Query(None),
) -> dict[str, object]:
    """One source this library sees — its record and live parse job.
    ``source`` names the source-row key exactly when several visible
    owners hold the same material id; a held ``version`` that is no
    longer current reports stale."""
    try:
        return await library_material_detail(
            library_id, material_id, source=source or "", version=version or ""
        )
    except Exception as exc:
        raise _material_or_http(exc) from exc


@router.get("/{library_id}/materials/{material_id}/pages")
async def get_library_material_pages(
    library_id: str,
    material_id: str,
    source: str | None = Query(None),
    version: str | None = Query(None),
) -> dict[str, object]:
    """Which pages were read, and why the others were not."""
    try:
        return await library_material_pages(
            library_id, material_id, source=source or "", version=version or ""
        )
    except Exception as exc:
        raise _material_or_http(exc) from exc


@router.get("/{library_id}/materials/{material_id}/pages/{page_number}")
async def get_library_material_page(
    library_id: str,
    material_id: str,
    page_number: int,
    source: str | None = Query(None),
    version: str | None = Query(None),
) -> dict[str, object]:
    """The stored text of one page — what a citation's page locator
    opens. A held ``version`` that is no longer current reports stale
    rather than silently serving newer text."""
    try:
        return await library_material_pages(
            library_id,
            material_id,
            page_number,
            source=source or "",
            version=version or "",
        )
    except Exception as exc:
        raise _material_or_http(exc) from exc


@router.get(
    "/{library_id}/materials/{material_id}/original",
    response_class=Response,
    responses={
        200: {
            "content": {
                "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
            }
        }
    },
)
async def get_library_material_original(
    library_id: str,
    material_id: str,
    version: str = Query(pattern=r"^[0-9a-f]{64}$"),
    source: str | None = Query(None),
) -> Response:
    """Download the stored original at the pinned version — the pin must
    still be the material's current version; ``source`` names the exact
    source-row key when several owners hold the same material id."""
    try:
        filename, data = await read_library_material_original(
            library_id, material_id, version=version, source=source or ""
        )
    except Exception as exc:
        raise _material_or_http(exc) from exc
    return Response(
        data,
        media_type="application/octet-stream",
        headers={
            **file_headers(filename, download=True),
            "Cache-Control": "no-store",
        },
    )


@router.post("/{library_id}/materials/{material_id}/retry")
async def post_library_material_retry(
    library_id: str,
    material_id: str,
    source: str | None = Query(None),
    use_vision: bool = False,
    vision_recipient: str | None = Query(None, pattern=r"^[0-9a-f]{64}$"),
    version: str | None = None,
) -> dict[str, object]:
    """Re-read the stored original under the same material id — works for
    a failed parse and for a job a restart left ``interrupted``.
    ``source`` names the exact source-row key when several owners hold
    the same material id."""
    try:
        return await retry_library_material(
            library_id,
            material_id,
            source=source or "",
            use_vision=use_vision,
            version=version,
            vision_recipient=vision_recipient,
        )
    except Exception as exc:
        raise _material_or_http(exc) from exc


@router.get("/{library_id}/notes")
async def get_library_notes(library_id: str) -> dict[str, object]:
    """Read the notebook this library's saved answers land in — the same
    durable binding the write path uses (own notebook, stamped
    ``library_id``, a course's single explicit resource), so a fresh
    client discovers the stable notebook id and records from the library
    id alone. A library with no binding yet reads an empty list and the
    lookup never creates one."""
    try:
        return await read_library_notes(library_id)
    except Exception as exc:
        raise _library_or_http(exc) from exc


@router.post("/{library_id}/notes")
async def post_library_note(library_id: str, payload: SaveNoteRequest) -> dict[str, object]:
    """Save a bound conversation's published answer into this library's
    notebook — stored response plus re-verified citations, idempotent on
    ``request_id``."""
    from deeptutor.services.notebook.service import (
        NotebookTargetNotFound,
        NotebookWriteConflict,
    )
    from deeptutor.services.study_library import save_library_note

    try:
        return await save_library_note(
            library_id,
            session_id=payload.session_id,
            request_id=payload.request_id,
            message_id=payload.message_id,
            turn_id=payload.turn_id,
            title=payload.title,
            summary=payload.summary,
        )
    except NotebookWriteConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except NotebookTargetNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise _library_or_http(exc) from exc


@router.post("/{library_id}/links")
async def post_library_link(library_id: str, payload: AddLinkRequest) -> dict[str, object]:
    try:
        return await add_library_link(
            library_id, url=payload.url, title=payload.title, task_id=payload.task_id
        )
    except Exception as exc:
        raise _library_or_http(exc) from exc


@router.post("/{library_id}/links/{link_id}/read")
async def post_library_link_read(library_id: str, link_id: str) -> dict[str, object]:
    try:
        return await read_library_link(library_id, link_id)
    except Exception as exc:
        raise _library_or_http(exc) from exc


@router.delete("/{library_id}/links/{link_id}")
async def delete_library_link(library_id: str, link_id: str) -> dict[str, object]:
    try:
        return await remove_library_link(library_id, link_id)
    except Exception as exc:
        raise _library_or_http(exc) from exc


@router.post("/{library_id}/conversations")
async def post_library_conversation(
    library_id: str, payload: OpenConversationRequest
) -> dict[str, object]:
    """Open a conversation that talks to this library alone.

    Returns the durable ``session_id``; turns inside it run the
    ``study_library`` capability over ``start_turn`` with the same
    ``study_library_id`` — or none at all, the binding is already stored.
    """
    from deeptutor.services.session import get_session_store

    try:
        view = await resolve_library_access(library_id)
    except Exception as exc:
        raise _library_or_http(exc) from exc
    store = get_session_store()
    session = await store.create_session(title=payload.title or "资料库对话")
    session_id = str(session.get("session_id") or session.get("id"))
    await store.update_session_preferences(session_id, {"study_library_id": library_id})
    return {
        "session_id": session_id,
        "library_id": library_id,
        "capability": "study_library",
        "library": view.get("library"),
        "created": True,
    }


@router.get("/{library_id}/conversations")
async def get_library_conversations(library_id: str) -> dict[str, object]:
    """This library's own conversation history — sessions bound through the
    ``study_library_id`` preference, plus the earlier course-bound sessions
    whose ``course_id`` already names this library's owner course. Both open
    and continue through the same ``/api/sessions/{id}`` and ``start_turn``
    entries; the ``binding`` field says which contract each row follows.
    """
    from deeptutor.multi_user.learning_access import current_learning_policy
    from deeptutor.services.session import get_session_store
    from deeptutor.services.session.organization import list_all_sessions_snapshot
    from deeptutor.services.session.replay_access import history_allowed

    try:
        view = await resolve_library_access(library_id)
    except Exception as exc:
        raise _library_or_http(exc) from exc
    owner = (view.get("library") or {}).get("owner") or {}
    owner_course_id = str(owner.get("id") or "") if str(owner.get("kind") or "") == "course" else ""
    policy = current_learning_policy()
    rows_by_id: dict[str, dict[str, object]] = {}
    for session in await list_all_sessions_snapshot(get_session_store()):
        preferences = session.get("preferences") or {}
        bound_library = str(preferences.get("study_library_id") or "")
        bound_course = str(preferences.get("course_id") or "")
        if bound_library == library_id:
            binding = "study_library"
        elif owner_course_id and bound_course == owner_course_id:
            binding = "course"
        else:
            continue
        if policy is not None and not history_allowed(policy, session):
            continue
        session_id = str(session.get("session_id") or session.get("id") or "")
        # A session carries at most one of the two bindings (they are
        # mutually exclusive), but keep the dedupe so the merged list can
        # never report the same row twice.
        rows_by_id.setdefault(
            session_id,
            {
                "session_id": session_id,
                "title": str(session.get("title") or ""),
                "created_at": session.get("created_at"),
                "updated_at": session.get("updated_at"),
                "binding": binding,
            },
        )
    rows = sorted(
        rows_by_id.values(),
        key=lambda row: float(row.get("updated_at") or 0),
        reverse=True,
    )
    return {"library_id": library_id, "conversations": rows}


@router.get("/{library_id}")
async def get_library(library_id: str) -> dict[str, object]:
    try:
        return await resolve_library(library_id)
    except Exception as exc:
        raise _library_or_http(exc) from exc


@router.post("/{library_id}/retrieve")
async def retrieve_in_library(library_id: str, payload: RetrieveRequest) -> dict[str, object]:
    try:
        return await retrieve(
            library_id,
            payload.question,
            select=payload.select,
            limit=payload.limit or 6,
            web=payload.web,
        )
    except Exception as exc:
        raise _library_or_http(exc) from exc


@router.get("/{library_id}/locate")
async def locate_in_library(
    library_id: str,
    source: str,
    point_id: str = "",
    material_id: str = "",
    version: str = "",
    record_id: str = "",
    revision: str = "",
    file: str = "",
    digest: str = "",
    page: int | None = None,
) -> dict[str, object]:
    citation = {
        "point_id": point_id,
        "material_id": material_id,
        "version": version,
        "record_id": record_id,
        "revision": revision,
        "file": file,
        "digest": digest,
        "page": page,
    }
    try:
        result = await locate_source(library_id, source, citation)
    except Exception as exc:
        raise _library_or_http(exc) from exc
    if result.get("status") == "denied":
        raise HTTPException(status_code=403, detail="This source is not assigned to your account.")
    return result
