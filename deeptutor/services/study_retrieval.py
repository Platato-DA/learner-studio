"""In-library retrieval for 学习台 — batch 2 of study-desk v1.

One scope contract for every library kind: the server resolves which sources
a question may draw on as the intersection of the account's current scope,
the library's resolved source list, and the caller's selection — the caller
can only narrow, never widen.

Selection semantics:

- omit ``select`` → the library's default set: every ``qa_ready`` source with
  ``qa_scope == "default"``. Referenced notebooks are ``"opt_in"`` — study
  output joins only when the account includes it on purpose;
- pass a list (possibly empty) → the scope is exactly the entries the list
  matches, intersected with what the account could open. An item matches a
  source by ``key``, ``ref_id``, any ``ref`` value, or a ``ref_id`` recorded
  in ``references`` — the same identifiers the source list hands out, so the
  front end never concatenates ids itself. A ``course_id`` riding along in
  the item or its ``ref`` pairs the handle with that owner's original —
  never a selector on its own — so a full copied ``ref`` names exactly the
  one source it came from even when two courses share a material id. A
  handle that names several saved sources — missing or not-yet-ready rows
  count, so a lost original never re-points the handle at another course's
  copy — is an ``ambiguous`` exclusion with the candidate keys, never a
  list-order pick. An object
  item ``{"key"|"ref_id"|"ref": ..., "version": "..."}`` may pin a version;
  a mismatch reports ``stale_version`` instead of silently answering from a
  replaced original;
- pass ``[]`` → nothing is in scope on purpose, and the result says so:
  ``insufficient`` with the ``no_sources_selected`` gap. Evidence is never
  filled in from another library, an older version, or the web.

Retrieval reuses what already exists: courseware goes through the grounding
layer's token-overlap ``search`` (read-only material listing — a question is
a read, not a job trigger), a notebook's records are scored with the same
tokenizer over their own text, and a knowledge base answers through its
bound index via :func:`resolve_for_rag` + ``RAGService`` — an index that is
unavailable is reported as a gap, not silently skipped. Materials linked
into the library from another course (batch 3) are searched through their
own course's inventory at the recorded version, so a citation always
re-opens the same original it cited.

A question in a different script than the materials is bridged in two
steps, cheapest first: the course glossary's verified term pairs (derived
bilingual pairings plus the student's own suggestions) widen the question,
and only when that still finds nothing does the runtime model get one
bounded call to nominate lines from the corpus's own stored vocabulary —
the same ``deeptutor.services.llm.complete`` seam the KB query-rewrite
layer uses. The call is made only when the gap is plausibly cross-language
(question and corpus carry different script families); a same-language
lexical miss reports ``no_evidence`` without spending a model request.
While the model call is in flight a concurrent replace/remove/revoke may
still land: the in-scope set is re-read and re-verified before its
post-wait data is searched, and a source that drifted is reported in
``skipped`` plus a ``source_changed`` gap — never silently cited at a
version the scope did not see. The model path is strictly fail-open: no
configured model, a timeout or an off-list answer leaves the question
unchanged, so without a runtime capability the honest ``no_evidence``
gap stands.

A citation re-opens through :func:`locate_source`, which re-checks the
current permission and version: courseware evidence through the service's
own ``read_evidence``, a notebook record by id + revision, a KB document
through the access-checked ``resolve_kb_document_path`` with its stored
content digest. Anything that no longer holds returns an understandable
status — ``stale`` / ``missing`` / ``denied`` — rather than pretending the
old locator still opens.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
from typing import Any

logger = logging.getLogger(__name__)

#: Reasons an entry is excluded from the scope (echoed to the caller).
EXCLUDED_REASONS = {
    "not_in_library",  # a select item matched no source entry
    "deselected",  # in the default set but not in the explicit list
    "opt_in",  # joins only on explicit inclusion (notebooks)
    "stale_version",  # a pinned version no longer matches the original
    "ambiguous",  # a bare handle names several usable sources
    "missing",
    "ambiguous_name",
    "denied",
    "unreadable",
    "parsing",
    "unparsed",
    "unavailable",
    "retrieval_unavailable",
}

#: Reasons a source in scope produced no citable evidence.
SKIPPED_INDEX_UNAVAILABLE = "index_unavailable"
KB_INDEX_NEEDS_REFRESH = "kb_index_needs_refresh"
SKIPPED_RETRIEVAL_UNSUPPORTED = "retrieval_unsupported"
SKIPPED_READ_FAILED = "read_failed"

#: Ref fields that identify a source — a select item may match on these.
#: ``course_id`` and ``version`` ride along in the same ``ref`` but are context
#: and validation, not identity: a copied ref must name one material, not its
#: whole course.
_REF_IDENTITY_KEYS = ("material_id", "notebook_id", "kb_ref", "book_id", "kb_id", "url")

#: The learning surface each source kind answers under — the same mapping the
#: route layer applies to the owner kind. A notebook attached to a course is
#: still conversation data: it joins the scope only when the account may use
#: the chat surface, exactly like its standalone library view.
_SOURCE_SURFACES = {
    "course_material": "reading",
    "knowledge_base": "reading",
    "book": "books",
    "notebook": "chat",
    "web_link": "reading",
}


def _source_allowed(entry: dict[str, Any]) -> bool:
    """Re-check the entry's own surface under the current account's policy."""
    from deeptutor.multi_user.learning_access import learning_surface_allowed

    surface = _SOURCE_SURFACES.get(str(entry.get("kind") or ""))
    return surface is None or learning_surface_allowed(surface)


def _scope_row(entry: dict[str, Any]) -> dict[str, Any]:
    """The verified identity of one in-scope source — the reusable input a
    later artifact step re-submits as its selection, versions included."""
    row = {
        "key": entry["key"],
        "kind": entry["kind"],
        "ref_id": entry["ref_id"],
        "label": entry["label"],
        "membership": entry["membership"],
        "ref": dict(entry.get("ref") or {}),
    }
    version = (entry.get("ref") or {}).get("version") or (entry.get("detail") or {}).get("version")
    if version:
        row["version"] = version
    return row


def _excluded_row(entry: dict[str, Any], reason: str, detail: Any = None) -> dict[str, Any]:
    row = {
        "key": entry["key"],
        "kind": entry["kind"],
        "ref_id": entry["ref_id"],
        "label": entry["label"],
        "reason": reason,
    }
    if detail:
        row["detail"] = detail
    return row


def _select_handles(entry: dict[str, Any]) -> set[str]:
    handles = {str(entry["key"]), str(entry["ref_id"])}
    ref = entry.get("ref") or {}
    handles.update(str(ref[field]) for field in _REF_IDENTITY_KEYS if ref.get(field))
    handles.update(
        str(reference.get("ref_id"))
        for reference in (entry.get("references") or [])
        if reference.get("ref_id")
    )
    return handles


def _select_match(item: Any) -> tuple[str, str | None, str | None] | None:
    """Normalise one select item to ``(handle, pinned_version, pinned_owner)``.

    Only identity fields produce a handle — a copied ``ref`` keeps naming the
    one source it came from because ``course_id`` and ``version`` are never
    read as selectors. ``version`` pins the same way whether it sits at the
    top level or nested inside ``ref``. ``course_id`` never widens the match
    on its own, but when it rides along with a material identity it dis-
    ambiguates which owner's original the selection means — two courses can
    hold originals that share one material id.
    """
    if isinstance(item, str):
        handle = item.strip()
        return (handle, None, None) if handle else None
    if isinstance(item, dict):
        handle = (
            item.get("key")
            or item.get("ref_id")
            or next(
                (item.get(field) for field in _REF_IDENTITY_KEYS if item.get(field)),
                None,
            )
        )
        ref = item.get("ref")
        ref_version: Any = None
        if handle is None and isinstance(ref, dict):
            handle = next(
                (ref.get(field) for field in _REF_IDENTITY_KEYS if ref.get(field)),
                None,
            )
        if isinstance(ref, dict):
            ref_version = ref.get("version")
        owner = item.get("course_id") or (ref.get("course_id") if isinstance(ref, dict) else None)
        handle = str(handle or "").strip()
        if not handle:
            return None
        pinned = item.get("version") or ref_version
        owner = str(owner or "").strip() or None
        return (handle, str(pinned) if pinned else None, owner)
    return None


def _entry_version(entry: dict[str, Any]) -> str | None:
    version = (entry.get("ref") or {}).get("version")
    return str(version) if version else None


async def resolve_scope(library_id: str, select: list[Any] | None) -> dict[str, Any]:
    """The sources a question may use, with an audit of what was left out.

    Returns ``{"view", "selection", "included", "excluded"}`` — ``view`` is
    the resolved library so callers keep owner context without re-resolving.
    """
    from deeptutor.services.study_library import resolve_library

    view = await resolve_library(library_id)
    sources = view.get("sources") or []
    included: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []

    if select is None:
        for entry in sources:
            if entry.get("qa_ready") and entry.get("qa_scope") == "default":
                if not _source_allowed(entry):
                    excluded.append(_excluded_row(entry, "denied"))
                    continue
                included.append(_scope_row(entry))
            else:
                reason = entry.get("qa_reason") or (
                    "opt_in" if entry.get("qa_scope") == "opt_in" else "unavailable"
                )
                excluded.append(_excluded_row(entry, reason))
        return {
            "view": view,
            "selection": "default",
            "included": included,
            "excluded": excluded,
        }

    matched_ids: set[int] = set()
    pinned: dict[int, str] = {}
    ambiguous: dict[int, list[str]] = {}
    unmatched: list[Any] = []
    for raw in select:
        match = _select_match(raw)
        if match is None:
            unmatched.append(raw)
            continue
        handle, version, owner = match
        hits = [
            index
            for index, entry in enumerate(sources)
            if handle in _select_handles(entry)
            and (owner is None or str((entry.get("ref") or {}).get("course_id") or "") == owner)
        ]
        if not hits:
            unmatched.append(raw)
            continue
        # A bare handle that names several saved sources stays a prompt,
        # never a list-order pick — the caller re-selects by key. Every
        # stored row sharing the handle counts toward ambiguity, including
        # missing or still-parsing ones: a lost original must not quietly
        # re-point the handle at another course's copy. Only the usable
        # candidates are marked — the rest already report their real state.
        if len(hits) > 1:
            candidates = sorted(str(sources[index]["key"]) for index in hits)
            for index in hits:
                if sources[index].get("qa_ready"):
                    ambiguous[index] = candidates
            continue
        for index in hits:
            if sources[index].get("qa_ready"):
                matched_ids.add(index)
                if version:
                    pinned[index] = version

    for index, entry in enumerate(sources):
        if index not in matched_ids:
            reason = entry.get("qa_reason") or (
                "opt_in" if entry.get("qa_scope") == "opt_in" else "deselected"
            )
            detail = None
            if index in ambiguous:
                reason = "ambiguous"
                detail = ambiguous[index]
            excluded.append(_excluded_row(entry, reason, detail))
            continue
        if not entry.get("qa_ready"):
            excluded.append(_excluded_row(entry, entry.get("qa_reason") or "unavailable"))
            continue
        if not _source_allowed(entry):
            excluded.append(_excluded_row(entry, "denied"))
            continue
        wanted = pinned.get(index)
        current = _entry_version(entry)
        if wanted and wanted != current:
            excluded.append(_excluded_row(entry, "stale_version", current))
            continue
        included.append(_scope_row(entry))

    for raw in unmatched:
        excluded.append({"requested": raw, "reason": "not_in_library"})

    return {
        "view": view,
        "selection": "explicit",
        "included": included,
        "excluded": excluded,
    }


# ---------------------------------------------------------------------------
# per-kind retrieval
# ---------------------------------------------------------------------------


def _notebook_passages(
    entry: dict[str, Any], notebook_row: dict[str, Any], question: str, limit: int
) -> list[dict[str, Any]]:
    """Score the notebook's own records with the same tokenizer the courseware
    grounding uses — a cited record carries its id and revision as locator."""
    from deeptutor.services.course_materials.analyze import token_set
    from deeptutor.services.course_materials.types import MAX_QUOTE_CHARS

    asked = token_set(question)
    if not asked:
        return []
    hits: list[tuple[float, dict[str, Any]]] = []
    for record in notebook_row.get("records") or []:
        if not isinstance(record, dict):
            continue
        title = str(record.get("title") or "")
        body = " ".join(
            part
            for part in (
                title,
                str(record.get("summary") or ""),
                str(record.get("output") or ""),
            )
            if part
        )
        if not body.strip():
            continue
        shared = asked & token_set(body)
        if not shared:
            continue
        title_hit = len(asked & token_set(title))
        score = (len(shared) + 0.5 * title_hit) / math.sqrt(len(asked))
        quote = (
            str(record.get("summary") or "").strip()
            or str(record.get("output") or "")[:MAX_QUOTE_CHARS]
        )
        hits.append(
            (
                score,
                {
                    "source_key": entry["key"],
                    "source_kind": "notebook",
                    "record_id": str(record.get("id") or ""),
                    "title": title,
                    "quote": quote[:MAX_QUOTE_CHARS],
                    "version": str(record.get("revision") or 1),
                    "score": round(score, 4),
                    "locator": {
                        "kind": "record",
                        "record_id": str(record.get("id") or ""),
                        "label": title or "Notebook record",
                    },
                },
            )
        )
    hits.sort(key=lambda item: (-item[0], item[1]["record_id"]))
    return [row for _score, row in hits[:limit]]


def _web_link_row(library_id: str, row: dict[str, Any]) -> Any:
    """The stored membership row behind a ``web_link:{id}`` scope key."""
    from deeptutor.services.study_membership import (
        LinkNotFoundError,
        get_membership_store,
    )

    key = str(row.get("key") or "")
    link_id = key.split(":", 1)[1] if ":" in key else ""
    if not link_id:
        return None
    try:
        link = get_membership_store().get_link(link_id)
    except LinkNotFoundError:
        return None
    if link.library_id != library_id or link.kind != "web_link":
        return None
    return link


def _body_chunks(body: str) -> list[str]:
    """Sentence-packed chunks of one saved page, each inside the quote cap.

    The citation's quote is ``chunk[:MAX_QUOTE_CHARS]`` — so a chunk may
    never exceed that cap, or the sentence that actually matched the
    question could sit past the cut while the citation shows only the
    lead-in. Packing by sentence boundary at the cap keeps every matched
    sentence fully inside its chunk: the scored passage, the returned
    quote and the locate re-open all name the same span.
    """
    from deeptutor.services.course_materials.types import MAX_QUOTE_CHARS

    chunks: list[str] = []
    pending = ""
    for sentence in re.split(r"(?<=[.!?。！？；;])\s+|\n+", body):
        sentence = sentence.strip()
        if not sentence:
            continue
        if pending and len(pending) + len(sentence) + 1 > MAX_QUOTE_CHARS:
            chunks.append(pending)
            pending = ""
        # A single sentence longer than the cap is split on the cap — its
        # own chunk still never exceeds the quote limit.
        while len(sentence) > MAX_QUOTE_CHARS:
            if pending:
                chunks.append(pending)
                pending = ""
            chunks.append(sentence[:MAX_QUOTE_CHARS])
            sentence = sentence[MAX_QUOTE_CHARS:].strip()
        pending = f"{pending} {sentence}" if pending else sentence
    if pending:
        chunks.append(pending)
    return chunks[:400]


def _web_passages(
    row: dict[str, Any], link: Any, question: str, limit: int
) -> list[dict[str, Any]]:
    """Score the stored page body with the same tokenizer as the other
    kinds — a web citation carries the row id and the content version it
    was scored from."""
    from deeptutor.services.course_materials.analyze import token_set
    from deeptutor.services.course_materials.types import MAX_QUOTE_CHARS

    asked = token_set(question)
    if not asked:
        return []
    url = str((row.get("ref") or {}).get("url") or link.url or link.ref_id)
    title = str(link.label or url)
    title_hit = len(asked & token_set(title))
    hits: list[tuple[float, int, dict[str, Any]]] = []
    for index, chunk in enumerate(_body_chunks(link.body)):
        shared = asked & token_set(chunk)
        if not shared:
            continue
        score = (len(shared) + 0.5 * title_hit) / math.sqrt(len(asked))
        hits.append(
            (
                score,
                index,
                {
                    "source_key": row["key"],
                    "source_kind": "web_link",
                    "point_id": f"c{index}",
                    "title": title,
                    "url": url,
                    "quote": chunk[:MAX_QUOTE_CHARS],
                    "version": link.version,
                    "score": round(score, 4),
                    "locator": {
                        "kind": "web",
                        "url": url,
                        "label": title,
                        "chunk": index,
                    },
                },
            )
        )
    hits.sort(key=lambda item: (-item[0], item[1]))
    return [passage for _score, _index, passage in hits[:limit]]


async def _web_supplement(question: str) -> dict[str, Any]:
    """One explicit web search to complement the library's evidence.

    The submitted question is the only query sent — visible verbatim to
    the caller. Results are one-shot pointers (link, title, snippet):
    nothing is written to the library, and any failure state — no
    provider, unreachable engine, empty page — is reported distinctly
    while the library's own evidence stays untouched.
    """
    from deeptutor.services import search as search_service

    try:
        payload = await asyncio.to_thread(search_service.web_search, question)
    except Exception as exc:
        logger.info("web supplement failed: %s", exc, exc_info=True)
        return {
            "status": "unavailable",
            "query": question,
            "results": [],
            "error": str(exc)[:200] or "search_failed",
        }
    if not isinstance(payload, dict):
        return {
            "status": "unavailable",
            "query": question,
            "results": [],
            "error": "unexpected_response",
        }
    results = [
        {
            "title": str(item.get("title") or ""),
            "url": str(item.get("url") or ""),
            "snippet": str(item.get("snippet") or ""),
            "source": str(item.get("source") or ""),
        }
        for item in payload.get("search_results") or []
        if isinstance(item, dict) and item.get("url")
    ]
    block: dict[str, Any] = {
        "status": "ok" if results else "empty",
        "query": question,
        "provider": str(payload.get("provider") or ""),
        "results": results,
    }
    error_code = payload.get("error_code") or payload.get("error")
    if error_code:
        block["error"] = str(error_code)[:200]
        if not results:
            block["status"] = "unavailable"
    return block


async def _retrieve_kb(
    entry: dict[str, Any], question: str, limit: int
) -> tuple[list[dict[str, Any]], str | None]:
    """Query the KB's bound index through the existing permission seam.

    Returns ``(passages, skip_reason)``. A denied ref or an index that cannot
    answer is reported, never retried silently.
    """
    from deeptutor.services.rag.service import RAGService

    kb_ref = str((entry.get("ref") or {}).get("kb_ref") or entry["ref_id"])
    try:
        from deeptutor.multi_user.knowledge_access import resolve_for_rag

        resource = await asyncio.to_thread(resolve_for_rag, kb_ref)
    except Exception:
        return [], "denied"
    if resource is None:
        return [], "denied"
    try:
        result = await asyncio.wait_for(
            RAGService(kb_base_dir=str(resource.base_dir)).search(
                query=question, kb_name=resource.name
            ),
            timeout=30.0,
        )
    except Exception:
        logger.info("kb retrieval failed for %r", kb_ref, exc_info=True)
        return [], SKIPPED_INDEX_UNAVAILABLE
    if not isinstance(result, dict) or result.get("error_type") or result.get("needs_reindex"):
        return [], SKIPPED_INDEX_UNAVAILABLE
    return await asyncio.to_thread(_verified_kb_passages, entry, result.get("sources") or [], limit)


def _verified_kb_passages(
    entry: dict[str, Any], sources: list[Any], limit: int
) -> tuple[list[dict[str, Any]], str | None]:
    """Filter each index hit before it can enter an answer or an artifact."""
    passages: list[dict[str, Any]] = []
    originals: dict[tuple[str, str], tuple[dict[str, Any], list[str] | None]] = {}
    skipped = None
    for source in sources:
        if not isinstance(source, dict):
            continue
        digest = str(source.get("source_digest") or "")
        filename = str(
            source.get("document_key")
            or source.get("file_path")
            or source.get("source")
            or source.get("filename")
            or source.get("file_name")
            or ""
        )
        quote = str(
            source.get("snippet") or source.get("text") or source.get("content") or ""
        ).strip()
        if not quote:
            continue
        identity = (filename, digest)
        if identity not in originals:
            originals[identity] = _verify_kb_original(entry, filename, digest)
        original, page_labels = originals[identity]
        page_index = source.get("page_index")
        page_label = source.get("page_label") or ""
        page = source.get("page") if not page_label else None
        if type(page_index) is int:
            page = page_index + 1
        located = _locate_kb_page(original, page_labels, page, page_label)
        if located["status"] != "ok":
            reason = located.get("reason")
            if reason in {KB_INDEX_NEEDS_REFRESH, "content_changed"}:
                skipped = KB_INDEX_NEEDS_REFRESH
            elif skipped is None:
                skipped = located["status"]
            continue
        passages.append(
            {
                "source_key": entry["key"],
                "source_kind": "knowledge_base",
                "title": str(
                    source.get("title")
                    or source.get("filename")
                    or source.get("file_name")
                    or entry["label"]
                ),
                "quote": quote,
                "score": source.get("score"),
                "version": digest,
                "locator": {
                    **located["locator"],
                    "page_label": page_label or None,
                    "chunk_id": source.get("chunk_id") or None,
                    "document_key": source.get("document_key") or None,
                    "label": str(source.get("title") or entry["label"]),
                },
            }
        )
        if len(passages) >= limit:
            break
    return passages, skipped


def _term_in_question(term: str, lowered_question: str) -> bool:
    """Whether the glossary term is actually used in the question — substring
    for scripts without word boundaries, a whole-word match for Latin."""
    import re as _re

    term = str(term or "").strip()
    if not term:
        return False
    if _re.search(r"[぀-ヿ가-힯一-鿿]", term):
        return term.casefold() in lowered_question
    return _re.search(rf"(?<!\w){_re.escape(term.casefold())}(?!\w)", lowered_question) is not None


#: Vocabulary lines handed to the expansion model — bounded so the prompt
#: stays a lookup table, not a document dump.
_MODEL_VOCAB_LINES = 120
#: The model may nominate at most this many vocabulary lines per question.
_MODEL_EXPAND_MAX_LINES = 6
#: Wall-clock bound for the expansion call — a question is a read, and a slow
#: model must degrade to the honest gap rather than stall the answer.
_MODEL_EXPAND_TIMEOUT = 8.0

_MODEL_EXPAND_PROMPT = (
    "You map a learner's question onto the vocabulary of the learner's own "
    "course materials for a keyword search engine. The question may be in a "
    "different language than the materials. From the vocabulary list — "
    "material names, section headings and recorded terms — output the lines "
    "most likely to contain the answer, verbatim, one per line. If nothing "
    "in the list is relevant, output nothing. No explanations."
)


def _scripts_of(text: Any) -> set[str]:
    """The script families a text carries — token-overlap scoring cannot
    cross from one to another, which is exactly the gap the model bridges."""
    import re as _re

    lowered = str(text or "")
    scripts: set[str] = set()
    if _re.search(r"[぀-ヿ가-힯一-鿿]", lowered):
        scripts.add("cjk")
    if _re.search(r"[A-Za-z]", lowered):
        scripts.add("latin")
    return scripts


def _corpus_vocabulary(materials: list[Any]) -> list[str]:
    """The stored words a question may legitimately be mapped onto: each
    material's name, chapter headings, point titles and recorded terms —
    all text the library view already shows, all from the current version."""
    lines: list[str] = []
    seen: set[str] = set()

    def _add(text: Any) -> None:
        clean = " ".join(str(text or "").split()).strip()
        if clean and clean not in seen:
            seen.add(clean)
            lines.append(clean)

    for material in materials:
        _add(getattr(material, "filename", ""))
        for chapter in getattr(material, "chapters", None) or []:
            _add(getattr(chapter, "title", ""))
        for point in getattr(material, "knowledge_points", None) or []:
            if getattr(point, "status", "") == "stale":
                continue
            _add(getattr(point, "title", ""))
            for term in getattr(point, "terms", None) or []:
                _add(term)
            if len(lines) >= _MODEL_VOCAB_LINES:
                return lines[:_MODEL_VOCAB_LINES]
    return lines[:_MODEL_VOCAB_LINES]


async def _model_expand_question(question: str, materials: list[Any]) -> str:
    """Map the question onto the course's own vocabulary via the runtime
    model — the same seam the KB query-rewrite layer uses, and the only
    local capability that bridges scripts the materials never paired.

    The model may only nominate lines from the corpus's stored vocabulary,
    so expansion can never invent evidence: a returned line is real text
    from the current version, and the same token-overlap scorer still does
    the matching. Every failure — no configured model, a timeout, an odd
    answer — leaves the question unchanged and the gap honest.
    """
    vocabulary = _corpus_vocabulary(materials)
    if not vocabulary:
        return question
    # The model is only asked when the gap is plausibly cross-language —
    # the question carries a script the corpus does not, or vice versa.
    # When both sides are already the same language the miss is lexical,
    # and the honest no_evidence gap answers without a model request.
    question_scripts = _scripts_of(question)
    corpus_scripts = _scripts_of(" ".join(vocabulary))
    if not question_scripts or question_scripts == corpus_scripts:
        return question
    prompt = f"Question: {question}\n\nCourse vocabulary:\n" + "\n".join(vocabulary)
    try:
        from deeptutor.services.llm import complete

        raw = await asyncio.wait_for(
            complete(prompt, system_prompt=_MODEL_EXPAND_PROMPT),
            timeout=_MODEL_EXPAND_TIMEOUT,
        )
    except Exception:
        logger.info("model question expansion unavailable", exc_info=True)
        return question
    by_lower = {line.casefold(): line for line in vocabulary}
    extras: list[str] = []
    for line in str(raw or "").splitlines():
        text = line.strip().strip("\"'“”‘’-•* ")
        if not text:
            continue
        matched = by_lower.get(text.casefold())
        if matched is None:
            # A paraphrase is still grounded when it names a substring of one
            # stored line — keep the stored line, not the model's wording.
            containing = [
                line for line in vocabulary if len(text) >= 3 and text.casefold() in line.casefold()
            ]
            matched = min(containing, key=len) if containing else None
        if matched and matched not in extras:
            extras.append(matched)
        if len(extras) >= _MODEL_EXPAND_MAX_LINES:
            break
    if not extras:
        return question
    return f"{question} {' '.join(extras)}"


def _expand_question(question: str, course_id: str | None, materials: list[Any]) -> str:
    """Widen the question with the course glossary's verified counterparts.

    The glossary is the one local capability that maps a term across scripts:
    derived bilingual pairs the files themselves made, plus the student's own
    suggestions — both checkable against the library view. A term the course
    never paired simply does not expand, which is the honest outcome rather
    than a guessed translation. The counterparts ride along in the question
    text, so the same token-overlap scorer sees them.
    """
    if not course_id:
        return question
    try:
        from deeptutor.services.course_glossary import get_course_glossary_service

        entries = get_course_glossary_service().glossary(course_id, materials).get("entries") or []
    except Exception:
        logger.info("glossary expansion unavailable", exc_info=True)
        return question
    lowered = question.casefold()
    extras: list[str] = []
    for entry in entries:
        term = str(entry.get("term") or "").strip()
        if not term or not _term_in_question(term, lowered):
            continue
        for translation in entry.get("translations") or []:
            text = str(translation.get("text") or "").strip()
            if text and text not in extras:
                extras.append(text)
    if not extras:
        return question
    return f"{question} {' '.join(extras)}"


async def retrieve(
    library_id: str,
    question: str,
    *,
    select: list[Any] | None = None,
    limit: int = 6,
    web: bool = False,
) -> dict[str, Any]:
    """Bounded, library-scoped passage retrieval for one question.

    ``web=True`` appends one explicit web supplement on top of the
    library's own evidence — same submitted question as the visible query,
    results returned as one-shot pointers, never stored.
    """
    from deeptutor.services.course_materials import CourseMaterialService, list_materials_readonly
    from deeptutor.services.course_materials.grounding import (
        MAX_PASSAGES,
        answer_contract,
        unit_label,
    )
    from deeptutor.services.notebook.service import get_notebook_manager

    scope = await resolve_scope(library_id, select)
    view = scope["view"]
    owner = (view.get("library") or {}).get("owner") or {}
    limit = min(max(1, int(limit or MAX_PASSAGES)), MAX_PASSAGES)
    gaps: list[str] = []
    if select is not None and not scope["included"]:
        gaps.append("no_sources_selected")
    elif not scope["included"]:
        gaps.append("no_sources_in_scope")

    passages: list[dict[str, Any]] = []
    searched: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    # A material's identity is the (owning course, material id) pair — two
    # courses can legitimately hold different originals under one id, and a
    # single-field key would collapse them into whichever listed last.
    material_rows = {
        (
            str((row.get("ref") or {}).get("course_id") or ""),
            str(row["ref"]["material_id"]),
        ): row
        for row in scope["included"]
        if row["kind"] == "course_material" and row["ref"].get("material_id")
    }
    is_course = owner.get("kind") == "course"
    owner_course_id = str(owner["id"]) if is_course else ""
    # Every course that owns an in-scope material contributes its inventory
    # — the library owner's own inventory plus the owning course of every
    # material explicitly linked in from elsewhere (batch 3). Linked rows
    # carry their owner in ``ref.course_id``; the search only ever cites
    # the materials the verified scope named.
    inventory_courses: set[str] = {owner_course_id} if is_course else set()
    for identity in material_rows:
        if identity[0]:
            inventory_courses.add(identity[0])
    materials: list[Any] = []
    inventory: dict[tuple[str, str], Any] = {}
    for cid in sorted(inventory_courses):
        for material in await asyncio.to_thread(list_materials_readonly, cid):
            materials.append(material)
            inventory[(cid, material.id)] = material
    expanded = _expand_question(question, owner_course_id, materials) if is_course else question
    if material_rows:
        # The scope recorded a version per source when it resolved; a source
        # whose original changed since is reported stale and left out — the
        # answer may not cite a version the selection never saw.
        current: dict[tuple[str, str], Any] = {}
        for identity, row in material_rows.items():
            material = inventory.get(identity)
            if material is None:
                skipped.append({"key": row["key"], "reason": "missing"})
                continue
            resolved = row.get("version")
            if resolved and material.version != resolved:
                skipped.append(
                    {
                        "key": row["key"],
                        "reason": "stale_version",
                        "detail": material.version,
                    }
                )
                continue
            current[identity] = material

        service = CourseMaterialService(reconcile=False)
        searchable: set[tuple[str, str]] = set()

        def _ranked(for_materials: dict[tuple[str, str], Any], query: str):
            """Search each verified original under its own key so a
            citation keeps the (owner, id, version) it actually came from —
            never re-derived from possibly-colliding fields after ranking.
            Identical bytes under one id still cite each owner's binding."""
            # Same ranking as a single scored list — score, material id,
            # page — with the source key only breaking exact ties across
            # owners and an append counter keeping intra-source order.
            ranked: list[tuple[float, str, int, str, int, Any]] = []
            bindings: dict[str, set[tuple[str, str]]] = {}
            for (course_id, material_id), material in for_materials.items():
                bindings.setdefault(course_id, set()).add((material_id, material.version))
            for course_id, selected in bindings.items():
                index = service.search_index(course_id)
                searchable.update(
                    (course_id, mid)
                    for mid, _, version in index.materials
                    if (mid, version) in selected
                )
                for passage in index.search(query, limit=limit, bindings=selected):
                    source_key = material_rows[(course_id, passage.material_id)]["key"]
                    ranked.append(
                        (
                            -passage.score,
                            passage.material_id,
                            passage.page,
                            source_key,
                            len(ranked),
                            passage,
                        )
                    )
            ranked.sort()
            return [
                (source_key, passage)
                for _score, _mid, _page, source_key, _seq, passage in ranked[:limit]
            ]

        hits = await asyncio.to_thread(_ranked, current, expanded)
        if not hits:
            # The glossary could not bridge the question to the corpus (a
            # freshly imported course has no verified pairs yet). Ask the
            # runtime model to pick the corpus's own vocabulary for it —
            # fail-open: without a model the honest no_evidence stands.
            usable = [material for key, material in current.items() if key in searchable]
            widened = await _model_expand_question(expanded, usable) if usable else expanded
            if widened != expanded:
                # The model wait gave replace/remove/revoke/detach a window
                # to act: re-resolve the whole selection so a binding that
                # left the library is dropped before any citation rides on
                # post-wait data, then re-read the originals themselves. A
                # source that drifted is named in ``skipped`` and reported
                # as a ``source_changed`` gap — a pinned or resolved version
                # is never silently swapped for the replacement. Sources
                # that did not change still take part.
                fresh_scope = await resolve_scope(library_id, select)
                fresh_included = {row["key"]: row for row in fresh_scope["included"]}
                fresh_excluded = {
                    row["key"]: row for row in fresh_scope["excluded"] if row.get("key")
                }
                fresh: dict[tuple[str, str], Any] = {}
                for cid in sorted(inventory_courses):
                    for material in await asyncio.to_thread(list_materials_readonly, cid):
                        fresh[(cid, material.id)] = material
                still: dict[tuple[str, str], Any] = {}
                drifted = False
                for identity, row in material_rows.items():
                    fresh_row = fresh_included.get(row["key"])
                    if fresh_row is None:
                        drop = fresh_excluded.get(row["key"]) or {}
                        skipped.append(
                            {
                                "key": row["key"],
                                "reason": drop.get("reason") or "missing",
                                **({"detail": drop["detail"]} if drop.get("detail") else {}),
                            }
                        )
                        drifted = True
                        continue
                    resolved = row.get("version")
                    if resolved and fresh_row.get("version") != resolved:
                        skipped.append(
                            {
                                "key": row["key"],
                                "reason": "stale_version",
                                "detail": fresh_row.get("version"),
                            }
                        )
                        drifted = True
                        continue
                    material = fresh.get(identity)
                    if material is None:
                        skipped.append({"key": row["key"], "reason": "missing"})
                        drifted = True
                        continue
                    # The last read is the citation's basis: the pinned
                    # version must still match the bytes scored, not just
                    # the version the scope saw before the re-read.
                    if resolved and material.version != resolved:
                        skipped.append(
                            {
                                "key": row["key"],
                                "reason": "stale_version",
                                "detail": material.version,
                            }
                        )
                        drifted = True
                        continue
                    still[identity] = material
                if drifted:
                    gaps.append("source_changed")
                hits = await asyncio.to_thread(_ranked, still, widened)
        for source_key, passage in hits:
            passages.append(
                {
                    **passage.to_dict(),
                    "source_key": source_key,
                    "source_kind": "course_material",
                    "locator": {
                        "kind": passage.page_kind or "page",
                        "page": passage.page,
                        "label": unit_label(passage.page_kind, passage.page),
                    },
                }
            )
        searched.extend(
            {"key": material_rows[identity]["key"], "kind": "course_material"}
            for identity in current
            if identity in searchable
        )
        skipped.extend(
            {"key": material_rows[identity]["key"], "reason": "unreadable"}
            for identity in current
            if identity not in searchable
        )

    for row in scope["included"]:
        if row["kind"] == "course_material":
            continue
        if row["kind"] == "notebook":
            notebook_id = str(row["ref"].get("notebook_id") or row["ref_id"])
            try:
                notebook = await asyncio.to_thread(get_notebook_manager().get_notebook, notebook_id)
            except Exception:
                skipped.append({"key": row["key"], "reason": SKIPPED_READ_FAILED})
                continue
            if not isinstance(notebook, dict):
                skipped.append({"key": row["key"], "reason": "missing"})
                continue
            rows = _notebook_passages(row, notebook, expanded, limit)
            passages.extend(rows)
            searched.append({"key": row["key"], "kind": "notebook"})
            continue
        if row["kind"] == "knowledge_base":
            rows, reason = await _retrieve_kb(row, question, limit)
            if reason:
                skipped.append({"key": row["key"], "reason": reason})
                if reason == KB_INDEX_NEEDS_REFRESH and reason not in gaps:
                    gaps.append(reason)
            passages.extend(rows)
            if rows or not reason:
                searched.append({"key": row["key"], "kind": "knowledge_base"})
            continue
        if row["kind"] == "web_link":
            link = await asyncio.to_thread(_web_link_row, library_id, row)
            if link is None or not link.body:
                # The saved pointer is gone or its body never landed —
                # report it like a withdrawn original, never a guess. A
                # row whose body file exists but cannot be read right now
                # reports itself as temporarily unreadable, not missing —
                # the reference, version and marker all survive.
                reason = SKIPPED_READ_FAILED if link is not None and link.body_file else "missing"
                skipped.append({"key": row["key"], "reason": reason})
                continue
            resolved = row.get("version")
            if resolved and link.version and link.version != resolved:
                # A refresh fetched different text than the selection saw —
                # same stale rule the course materials answer under.
                skipped.append(
                    {
                        "key": row["key"],
                        "reason": "stale_version",
                        "detail": link.version,
                    }
                )
                continue
            passages.extend(_web_passages(row, link, expanded, limit))
            searched.append({"key": row["key"], "kind": "web_link"})
            continue
        skipped.append({"key": row["key"], "reason": SKIPPED_RETRIEVAL_UNSUPPORTED})

    if scope["included"] and not passages and not gaps:
        gaps.append("no_evidence")

    result: dict[str, Any] = {
        "library_id": library_id,
        "question": question,
        "scope": {
            "selection": scope["selection"],
            "included": scope["included"],
            "excluded": scope["excluded"],
        },
        "searched": searched,
        "skipped": skipped,
        "passages": passages,
        "insufficient": not passages,
        "gaps": gaps,
        "contract": answer_contract(),
    }
    if web:
        result["web"] = await _web_supplement(question)
    return result


# ---------------------------------------------------------------------------
# citation re-open
# ---------------------------------------------------------------------------


def _locate_material(
    owner_id: str, entry: dict[str, Any], citation: dict[str, Any]
) -> dict[str, Any]:
    from deeptutor.services.course_materials.service import (
        CourseMaterialService,
        MaterialNotFoundError,
    )

    point_id = str(citation.get("point_id") or "")
    version = str(citation.get("version") or "")
    if not point_id:
        return {"status": "missing", "reason": "point_id_required"}
    # The locate call names the source, the file and the point together — a
    # citation that belongs to a different material than the named source is
    # a mismatched combination, not a hit.
    bound = str((entry.get("ref") or {}).get("material_id") or entry["ref_id"])
    named = str(citation.get("material_id") or "")
    if named and named != bound:
        return {"status": "missing", "reason": "source_mismatch"}
    # Same rule as the listing: re-opening a citation is a read and must not
    # run job recovery on materials an import still owns.
    service = CourseMaterialService(reconcile=False)
    try:
        evidence = service.read_evidence(
            owner_id, point_id, material_id=bound, version=version or None
        )
    except MaterialNotFoundError:
        return {"status": "missing", "reason": "not_found"}
    status = "stale" if evidence.get("stale") else "ok"
    return {
        "status": status,
        "reason": evidence.get("reason"),
        "locator": {
            "kind": "point",
            "page": evidence.get("page"),
            "label": evidence.get("title"),
        },
        "citation": {
            "point_id": evidence.get("point_id"),
            "material_id": evidence.get("material_id"),
            "filename": evidence.get("filename"),
            "version": evidence.get("version"),
            "page": evidence.get("page"),
            "quote": evidence.get("quote"),
        },
    }


def _locate_notebook_record(notebook_id: str, citation: dict[str, Any]) -> dict[str, Any]:
    from deeptutor.services.notebook.service import (
        NotebookCorruptedError,
        get_notebook_manager,
    )

    record_id = str(citation.get("record_id") or citation.get("point_id") or "")
    if not record_id:
        return {"status": "missing", "reason": "record_id_required"}
    try:
        notebook = get_notebook_manager().get_notebook(notebook_id)
    except NotebookCorruptedError:
        return {"status": "stale", "reason": "unreadable"}
    if not isinstance(notebook, dict):
        return {"status": "missing", "reason": "not_found"}
    record = next(
        (
            row
            for row in notebook.get("records") or []
            if isinstance(row, dict) and str(row.get("id") or "") == record_id
        ),
        None,
    )
    if record is None:
        return {"status": "missing", "reason": "not_found"}
    wanted = citation.get("version") or citation.get("revision")
    current = str(record.get("revision") or 1)
    if wanted and str(wanted) != current:
        return {
            "status": "stale",
            "reason": "revision_changed",
            "locator": {"kind": "record", "record_id": record_id},
            "citation": {
                "record_id": record_id,
                "title": str(record.get("title") or ""),
                "version": current,
            },
        }
    return {
        "status": "ok",
        "locator": {
            "kind": "record",
            "record_id": record_id,
            "label": str(record.get("title") or ""),
        },
        "citation": {
            "record_id": record_id,
            "title": str(record.get("title") or ""),
            "version": current,
            "quote": str(record.get("summary") or record.get("output") or "")[:400],
        },
    }


def _verify_kb_original(
    entry: dict[str, Any], filename: str, digest: str
) -> tuple[dict[str, Any], list[str] | None]:
    """Read the authorized original pinned by the index or by a saved citation."""
    from fastapi import HTTPException

    from deeptutor.knowledge.manifest import document_root
    from deeptutor.knowledge.selected_source_library import (
        SourceVersionChanged,
        read_versioned_original,
    )
    from deeptutor.multi_user.knowledge_access import (
        manager_for_resource,
        resolve_kb,
        resolve_kb_document_path,
    )

    kb_ref = str((entry.get("ref") or {}).get("kb_ref") or entry["ref_id"])
    if not filename:
        return {"status": "missing", "reason": "file_required"}, None
    # Probe access first: ``resolve_kb_document_path`` swallows the denial
    # into ``None``, which could not be told apart from a deleted file.
    try:
        resource = resolve_kb(kb_ref, require_write=False)
    except HTTPException as exc:
        status = "denied" if exc.status_code == 403 else "missing"
        return {"status": status, "reason": "denied" if status == "denied" else "not_found"}, None
    except Exception:
        logger.info("kb locate failed for %r", kb_ref, exc_info=True)
        return {"status": "missing", "reason": "lookup_failed"}, None
    try:
        path = resolve_kb_document_path(kb_ref, filename)
        config = manager_for_resource(resource).get_kb_entry(resource.name) or {}
        root = document_root(resource.base_dir / resource.name, config)
    except Exception:
        logger.info("kb locate failed for %r", kb_ref, exc_info=True)
        return {"status": "missing", "reason": "lookup_failed"}, None
    if path is None or root is None or not path.is_relative_to(root.resolve()):
        return {"status": "missing", "reason": "not_found"}, None
    # A path, printed page label and old excerpt do not identify the edition
    # that the index read. Do not assign a digest from today's file to that hit.
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        return {"status": "missing", "reason": KB_INDEX_NEEDS_REFRESH}, None

    locator = {"kind": "document", "file": path.relative_to(root.resolve()).as_posix()}
    try:
        data = read_versioned_original(path, digest)
    except SourceVersionChanged:
        return {"status": "stale", "reason": "content_changed", "locator": locator}, None
    except (OSError, ValueError):
        return {"status": "missing", "reason": "original_unavailable"}, None
    page_labels = None
    if path.suffix.lower() == ".pdf":
        import pymupdf

        try:
            with pymupdf.open(stream=data, filetype="pdf") as pdf:
                if not pdf.needs_pass:
                    page_labels = (
                        [sheet.get_label() for sheet in pdf]
                        if pdf.get_page_labels()
                        else [str(number) for number in range(1, pdf.page_count + 1)]
                    )
        except (RuntimeError, ValueError):
            pass
        if page_labels is None:
            return {"status": "missing", "reason": "original_unavailable"}, None
    return {"status": "ok", "locator": {**locator, "digest": digest}}, page_labels


def _locate_kb_page(
    original: dict[str, Any], page_labels: list[str] | None, page: Any, label: str
) -> dict[str, Any]:
    if original["status"] != "ok":
        return original
    if isinstance(page, str) and re.fullmatch(r"[0-9]{1,9}", page):
        page = int(page)
    if page_labels is not None:
        if page is None and label:
            matches = [number for number, printed in enumerate(page_labels, 1) if printed == label]
            page = matches[0] if len(matches) == 1 else None
        if type(page) is not int or not 1 <= page <= len(page_labels):
            return {"status": "missing", "reason": KB_INDEX_NEEDS_REFRESH}
    elif type(page) is not int or page < 1:
        page = None
    return {**original, "locator": {**original["locator"], "page": page}}


def _locate_kb_document(entry: dict[str, Any], citation: dict[str, Any]) -> dict[str, Any]:
    stored = citation.get("locator") or {}
    filename = str(citation.get("file") or citation.get("source_path") or stored.get("file") or "")
    digest = str(
        citation.get("digest") or citation.get("source_hash") or stored.get("digest") or ""
    )
    original, page_labels = _verify_kb_original(entry, filename, digest)
    return _locate_kb_page(
        original, page_labels, citation.get("page"), str(citation.get("page_label") or "")
    )


def _locate_web_link(
    library_id: str, entry: dict[str, Any], citation: dict[str, Any]
) -> dict[str, Any]:
    """Re-open a saved-page citation against its stored body.

    The citation's ``version`` is the digest of the bytes that were
    scored: a refresh that fetched different text reports ``stale`` with
    the version now stored, so an old card degrades visibly instead of
    quoting silently-replaced content.
    """
    link = _web_link_row(library_id, entry)
    if link is None or not link.body:
        # A committed body that is unavailable right now keeps its
        # reference and version — explainable, recoverable state rather
        # than "gone": absent file, unreadable file, or bytes that are
        # not the committed version each report their own reason.
        if link is not None and link.body_file:
            return {
                "status": "missing",
                "reason": f"body_{link.body_state or 'unavailable'}",
            }
        return {"status": "missing", "reason": "not_found"}
    url = str(link.url or link.ref_id)
    title = str(link.label or url)
    wanted = str(citation.get("version") or "")
    if wanted and wanted != link.version:
        return {
            "status": "stale",
            "reason": "content_changed",
            "locator": {"kind": "web", "url": url, "label": title},
            "citation": {"url": url, "title": title, "version": link.version},
        }
    point_id = str(citation.get("point_id") or "")
    quote = ""
    if point_id:
        try:
            index = int(point_id.lstrip("c"))
        except ValueError:
            index = -1
        chunks = _body_chunks(link.body)
        if not 0 <= index < len(chunks):
            return {"status": "missing", "reason": "point_not_found"}
        from deeptutor.services.course_materials.types import MAX_QUOTE_CHARS

        quote = chunks[index][:MAX_QUOTE_CHARS]
    return {
        "status": "ok",
        "locator": {"kind": "web", "url": url, "label": title, "chunk": point_id},
        "citation": {
            "url": url,
            "title": title,
            "version": link.version,
            "point_id": point_id or None,
            "quote": quote,
        },
    }


async def locate_source(library_id: str, source: str, citation: dict[str, Any]) -> dict[str, Any]:
    """Re-open one citation under the current account, workspace and version.

    ``status`` is ``ok`` | ``stale`` | ``missing`` | ``denied`` |
    ``ambiguous`` — the payload always explains itself, so a stale card can
    show an understandable state instead of a dead link, and a bare handle
    that names several originals comes back as a prompt with the candidate
    keys rather than opening whichever lists first.
    """
    from deeptutor.services.study_library import resolve_library

    view = await resolve_library(library_id)
    hits = [item for item in (view.get("sources") or []) if source in _select_handles(item)]
    if len(hits) > 1:
        # A bare handle can name several saved sources that share an id —
        # missing and not-yet-ready rows count too, so a lost original
        # never re-points the handle at another course's copy. Re-opening
        # asks which key the caller meant, never guesses by list order.
        return {
            "library_id": library_id,
            "status": "ambiguous",
            "reason": "ambiguous",
            "candidates": sorted(str(item["key"]) for item in hits),
        }
    entry = hits[0] if hits else None
    if entry is None:
        return {"status": "missing", "reason": "not_in_library"}
    if entry.get("qa_reason") == "denied" or not _source_allowed(entry):
        return {"status": "denied", "reason": "denied"}
    owner = (view.get("library") or {}).get("owner") or {}
    kind = entry["kind"]

    if kind == "course_material":
        # The citation re-opens against the course that owns the original —
        # the library owner when the material is its own, the recorded
        # owner course when it was linked in from another library.
        material_owner = str(entry["ref"].get("course_id") or "")
        if owner.get("kind") == "course" and not material_owner:
            material_owner = str(owner["id"])
        if not material_owner:
            return {"status": "missing", "reason": "not_in_library"}
        result = await asyncio.to_thread(_locate_material, material_owner, entry, citation)
    elif kind == "notebook":
        notebook_id = str(entry["ref"].get("notebook_id") or entry["ref_id"])
        result = _locate_notebook_record(notebook_id, citation)
    elif kind == "knowledge_base":
        result = await asyncio.to_thread(_locate_kb_document, entry, citation)
    elif kind == "web_link":
        result = _locate_web_link(library_id, entry, citation)
    else:
        result = {"status": "missing", "reason": "unsupported_source"}

    return {
        "library_id": library_id,
        "source_key": entry["key"],
        "kind": kind,
        **result,
    }
