"""Library-scoped quiz and mind-map artifacts on the same evidence contract.

A quiz or a mind map is generated *from the resolved scope* — the same
``resolve_scope`` selection, version pinning and permission rules the
dialogue turns use — so the model only ever sees evidence this account may
currently read. Every citation the model names is re-opened server-side
through ``locate_source`` before it is persisted, and re-opened again when
the artifact is read back: a withdrawn, re-versioned or revoked source
reports its real state instead of silently pointing at the new edition.

Artifacts and attempts live as individual JSON documents under
``study-libraries/outputs/`` in the account's own workspace — the folder
the study backup already exports — written atomically so a half-finished
generation never leaves a partial record, and a retry writes a new
document rather than overwriting the one that exists.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import secrets
from typing import Any

from deeptutor.services.course_materials import list_materials_readonly
from deeptutor.services.course_materials.types import MAX_QUOTE_CHARS
from deeptutor.services.file_io import atomic_write_json, read_text
from deeptutor.services.goal_roadmap import _selection_for_request
from deeptutor.services.llm import complete, get_token_limit_kwargs
from deeptutor.services.math_check import grade_numeric_answer
from deeptutor.services.model_selection.runtime import (
    activate_llm_selection,
    reset_llm_selection,
)
from deeptutor.services.path_service import get_path_service
from deeptutor.services.study_backup import study_data_lock
from deeptutor.utils.json_parser import parse_json_response

FORMAT = 1
QUIZ_ID = re.compile(r"lq_[a-f0-9]{12}\Z")
ATTEMPT_ID = re.compile(r"lqa_[a-f0-9]{12}\Z")
MINDMAP_ID = re.compile(r"lm_[a-f0-9]{12}\Z")
MAX_EVIDENCE = 14
MAX_PER_SOURCE = 5
MAX_QUIZ_ITEMS = 10
MAX_NODE_DEPTH = 4
AUTO_GRADED_KINDS = frozenset({"choice", "truefalse", "numeric", "short"})
QUIZ_KINDS = AUTO_GRADED_KINDS | {"free"}
MODEL_TIMEOUT = 120


class StudyOutputError(Exception):
    """A caller-visible failure carrying a stable reason code."""

    def __init__(self, reason: str, detail: str = "") -> None:
        super().__init__(detail or reason)
        self.reason = reason


def _workspace() -> Path:
    return get_path_service().get_workspace_dir()


def _folder(workspace: Path) -> Path:
    folder = workspace / "study-libraries" / "outputs"
    if folder.is_symlink():
        raise StudyOutputError("outputs_folder_symlink")
    return folder


def _new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(6)}"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _read_doc(path: Path) -> dict[str, Any] | None:
    if path.is_symlink() or not path.is_file():
        return None
    try:
        raw = json.loads(read_text(path))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(raw, dict) or raw.get("format") != FORMAT or raw.get("id") != path.stem:
        return None
    return raw


def _docs(workspace: Path, pattern: re.Pattern[str]) -> list[dict[str, Any]]:
    folder = _folder(workspace)
    if not folder.exists():
        return []
    rows = []
    for path in sorted(folder.glob("*.json")):
        if not pattern.fullmatch(path.stem):
            continue
        doc = _read_doc(path)
        if doc is not None:
            rows.append(doc)
    return rows


def _get_doc(workspace: Path, doc_id: str, pattern: re.Pattern[str]) -> dict[str, Any]:
    if not pattern.fullmatch(doc_id):
        raise StudyOutputError("not_found")
    doc = _read_doc(_folder(workspace) / f"{doc_id}.json")
    if doc is None:
        raise StudyOutputError("not_found")
    return doc


def _write_doc(workspace: Path, doc: dict[str, Any]) -> None:
    folder = _folder(workspace)
    folder.mkdir(parents=True, exist_ok=True)
    atomic_write_json(folder / f"{doc['id']}.json", doc)


# ---------------------------------------------------------------------------
# evidence collection — same scope contract as the dialogue, coverage-shaped
# ---------------------------------------------------------------------------


def _scope_echo(scope: dict[str, Any]) -> dict[str, Any]:
    return {
        "selection": scope.get("selection"),
        "included": [
            {
                key: row.get(key)
                for key in ("key", "kind", "ref_id", "label", "version", "ref")
                if row.get(key) is not None
            }
            for row in scope.get("included") or []
            if isinstance(row, dict)
        ],
        "excluded": [
            {
                key: row.get(key)
                for key in ("key", "kind", "ref_id", "label", "requested", "reason", "detail")
                if row.get(key) is not None
            }
            for row in scope.get("excluded") or []
            if isinstance(row, dict)
        ],
    }


def _point_requests(
    select: list[Any] | None, included: list[dict[str, Any]]
) -> tuple[dict[str, set[str]], list[dict[str, Any]]]:
    """``point_id`` narrowing riding inside ``select`` rows — a selection
    may name individual knowledge points of a source instead of the whole
    original. Each point resolves against the included rows with the same
    handle *and* owner rules ``resolve_scope`` applied: two courses can hold
    originals that share one material id, and a point picked on one course's
    copy must not land on the other's. A point naming zero or several rows
    is reported, never silently spread across every match."""
    from deeptutor.services.study_retrieval import _select_handles, _select_match

    wanted: dict[str, set[str]] = {}
    dropped: list[dict[str, Any]] = []
    for raw in select or []:
        if not isinstance(raw, dict):
            continue
        point_id = str(raw.get("point_id") or "").strip()
        if not point_id:
            continue
        match = _select_match(raw)
        if match is None:
            dropped.append({"reason": "point_unmatched", "detail": point_id})
            continue
        handle, _version, owner = match
        rows = [
            row
            for row in included
            if handle in _select_handles(row)
            and (owner is None or str((row.get("ref") or {}).get("course_id") or "") == owner)
        ]
        if len(rows) != 1:
            dropped.append(
                {
                    "key": rows[0]["key"] if rows else handle,
                    "reason": "point_ambiguous" if rows else "point_unmatched",
                    "detail": point_id,
                }
            )
            continue
        wanted.setdefault(rows[0]["key"], set()).add(point_id)
    return wanted, dropped


async def _collect_evidence(library_id: str, select: list[Any] | None) -> dict[str, Any]:
    """Every usable knowledge point across the resolved selection, numbered
    ``ev1..evN`` — coverage for generation where the dialogue ranks by one
    question. A source whose version moved since the selection resolved is
    named ``stale_version`` in ``skipped`` and contributes nothing; a source
    the outputs format cannot cite yet is named too, never dropped
    silently."""
    from deeptutor.services.course_materials import CourseMaterialService
    from deeptutor.services.study_retrieval import (
        _body_chunks,
        _web_link_row,
        resolve_scope,
    )

    materials_service = CourseMaterialService(reconcile=False)
    scope = await resolve_scope(library_id, select)
    owner = (scope["view"].get("library") or {}).get("owner") or {}
    owner_course_id = str(owner["id"]) if owner.get("kind") == "course" else ""

    entries: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = list(scope.get("excluded") or [])
    point_filter, dropped_points = _point_requests(select, scope["included"])
    skipped.extend(dropped_points)

    def _add(entry: dict[str, Any], per_source: int) -> int:
        entry["id"] = f"ev{len(entries) + 1}"
        entries.append(entry)
        return per_source + 1

    # ── course materials: knowledge points with their stored evidence ────
    material_rows = [row for row in scope["included"] if row["kind"] == "course_material"]
    inventory: dict[tuple[str, str], Any] = {}
    courses = {
        str((row.get("ref") or {}).get("course_id") or owner_course_id) for row in material_rows
    } - {""}
    for cid in sorted(courses):
        for material in await asyncio.to_thread(list_materials_readonly, cid):
            inventory[(cid, material.id)] = material

    for row in scope["included"]:
        kind = row["kind"]
        if kind == "course_material":
            ref = row.get("ref") or {}
            cid = str(ref.get("course_id") or owner_course_id)
            material = inventory.get((cid, str(ref.get("material_id") or "")))
            if material is None:
                skipped.append({"key": row["key"], "reason": "missing"})
                continue
            resolved = str(row.get("version") or "")
            if resolved and material.version != resolved:
                skipped.append(
                    {
                        "key": row["key"],
                        "reason": "stale_version",
                        "detail": material.version,
                    }
                )
                continue
            wanted = point_filter.get(row["key"])
            points = material.knowledge_points or []
            if (
                wanted is not None and any(point_id.startswith("pg_") for point_id in wanted)
            ) or not any(point.status != "stale" and point.evidence for point in points):
                index = await asyncio.to_thread(materials_service.search_index, cid)
                points = [*points, *index.originals.get((material.id, material.version), [])]
            if wanted is not None:
                known = {point.id: point for point in points}
                for point_id in sorted(wanted):
                    point = known.get(point_id)
                    if point is None:
                        skipped.append(
                            {
                                "key": row["key"],
                                "reason": "point_not_found",
                                "detail": point_id,
                            }
                        )
                    elif point.status == "stale" or not point.evidence:
                        skipped.append(
                            {
                                "key": row["key"],
                                "reason": "point_unusable",
                                "detail": point_id,
                            }
                        )
            per_source = 0
            for point in points:
                if per_source >= MAX_PER_SOURCE or len(entries) >= MAX_EVIDENCE:
                    break
                if point.status == "stale" or not point.evidence:
                    continue
                if wanted is not None and point.id not in wanted:
                    continue
                evidence = point.evidence[0]
                per_source = _add(
                    {
                        "scope": "library",
                        "kind": "course_material",
                        "source_key": row["key"],
                        "title": str(point.title or material.filename),
                        "filename": material.filename,
                        "quote": str(evidence.quote or point.summary or "")[:MAX_QUOTE_CHARS],
                        "version": material.version,
                        "locator": {
                            "kind": "point",
                            "page": evidence.page or point.page,
                            "label": point.title,
                        },
                        "citation": {
                            "point_id": point.id,
                            "material_id": material.id,
                            "version": material.version,
                        },
                    },
                    per_source,
                )
            continue
        if kind == "web_link":
            link = await asyncio.to_thread(_web_link_row, library_id, row)
            if link is None or not link.body:
                reason = "read_failed" if link is not None and link.body_file else "missing"
                skipped.append({"key": row["key"], "reason": reason})
                continue
            resolved = str(row.get("version") or "")
            if resolved and link.version and link.version != resolved:
                skipped.append(
                    {
                        "key": row["key"],
                        "reason": "stale_version",
                        "detail": link.version,
                    }
                )
                continue
            url = str((row.get("ref") or {}).get("url") or link.url or link.ref_id)
            title = str(link.label or url)
            per_source = 0
            for index, chunk in enumerate(_body_chunks(link.body)):
                if per_source >= MAX_PER_SOURCE or len(entries) >= MAX_EVIDENCE:
                    break
                per_source = _add(
                    {
                        "scope": "library",
                        "kind": "web_link",
                        "source_key": row["key"],
                        "title": title,
                        "filename": "",
                        "quote": chunk,
                        "version": link.version,
                        "locator": {
                            "kind": "web",
                            "url": url,
                            "label": title,
                            "chunk": index,
                        },
                        "citation": {
                            "point_id": f"c{index}",
                            "version": link.version,
                        },
                    },
                    per_source,
                )
            continue
        if kind == "notebook":
            notebook_id = str((row.get("ref") or {}).get("notebook_id") or row["ref_id"])
            try:
                from deeptutor.services.notebook.service import (
                    get_notebook_manager,
                )

                notebook = await asyncio.to_thread(get_notebook_manager().get_notebook, notebook_id)
            except Exception:
                skipped.append({"key": row["key"], "reason": "read_failed"})
                continue
            if not isinstance(notebook, dict):
                skipped.append({"key": row["key"], "reason": "missing"})
                continue
            per_source = 0
            for record in notebook.get("records") or []:
                if per_source >= MAX_PER_SOURCE or len(entries) >= MAX_EVIDENCE:
                    break
                record_id = str(record.get("id") or "")
                revision = str(record.get("revision") or 1)
                quote = str(record.get("summary") or record.get("output") or "")[:MAX_QUOTE_CHARS]
                if not record_id or not quote:
                    continue
                title = str(record.get("title") or notebook.get("name") or record_id)
                per_source = _add(
                    {
                        "scope": "library",
                        "kind": "notebook",
                        "source_key": row["key"],
                        "title": title,
                        "filename": "",
                        "quote": quote,
                        "version": revision,
                        "locator": {
                            "kind": "record",
                            "record_id": record_id,
                            "label": title,
                        },
                        "citation": {
                            "record_id": record_id,
                            "point_id": record_id,
                            "version": revision,
                        },
                    },
                    per_source,
                )
            continue
        skipped.append({"key": row["key"], "reason": "not_supported_for_outputs"})

    return {"scope": _scope_echo(scope), "entries": entries, "skipped": skipped}


def _evidence_block(entries: list[dict[str, Any]]) -> str:
    lines = []
    for entry in entries:
        locator = entry.get("locator") or {}
        where = locator.get("label") or ""
        page = locator.get("page")
        lines.append(
            f"[{entry['id']}] ({entry['kind']}) {entry['title']}"
            + (f" — {where}" if where else "")
            + (f" · p{page}" if page else "")
            + f"\n    {entry['quote']}"
        )
    return "\n".join(lines)


def _citation_card(entry: dict[str, Any], locate: dict[str, Any]) -> dict[str, Any]:
    """The same provenance card a dialogue citation carries — everything the
    ``locate`` endpoint needs to re-open it later, in whichever identity
    shape the source kind uses (material point, web chunk, notebook
    record)."""
    verified = locate.get("citation") or {}
    card = {
        key: value
        for key, value in {**(entry.get("citation") or {}), **verified}.items()
        if value not in (None, "")
    }
    card["source_key"] = entry["source_key"]
    card["kind"] = entry["kind"]
    locator = locate.get("locator") or entry.get("locator") or {}
    if locator:
        card["locator"] = locator
    card.setdefault("title", entry.get("title") or "")
    card.setdefault("quote", entry.get("quote") or "")
    if entry.get("filename"):
        card["filename"] = entry["filename"]
    return {key: value for key, value in card.items() if value not in (None, "")}


async def _complete_json(prompt: str, system_prompt: str) -> dict[str, Any] | None:
    """One model call through the account's runtime selection — the same
    seam the study-page generator uses, doubled end-to-end in tests and by
    the loopback provider in acceptance."""
    token = None
    try:
        try:
            model_config, token = activate_llm_selection(_selection_for_request())
        except Exception as exc:
            raise StudyOutputError("model_unavailable") from exc
        response = await asyncio.wait_for(
            complete(
                prompt=prompt,
                system_prompt=system_prompt,
                max_retries=0,
                reasoning_effort="",
                **get_token_limit_kwargs(model_config.model, 2000),
            ),
            timeout=MODEL_TIMEOUT,
        )
    except StudyOutputError:
        raise
    except TimeoutError as exc:
        raise StudyOutputError("model_timeout") from exc
    except Exception as exc:
        raise StudyOutputError("model_error") from exc
    finally:
        reset_llm_selection(token)
    parsed = parse_json_response(response, fallback=None)
    return parsed if isinstance(parsed, dict) else None


async def create_library_note(
    library_id: str,
    *,
    request_id: str,
    title: str = "",
    body: str = "",
    generate: bool = False,
    select: list[Any] | None = None,
    language: str = "",
) -> dict[str, Any]:
    from deeptutor.services.notebook.service import NotebookWriteConflict
    from deeptutor.services.study_library import (
        _library_note_replay,
        _saved_notes_write,
        _writable_target,
        parse_library_id,
        resolve_library_access,
    )

    await _writable_target(library_id)
    view = await resolve_library_access(library_id)
    mode = "generated_note" if generate else "manual_note"
    # A generation retry must replay the original rather than spend another
    # model call. Pin the input separately from nondeterministic generated text.
    identity = hashlib.sha256(
        json.dumps([title, body, select, language], ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()

    def replay():
        saved = _library_note_replay(request_id, library_id, mode)
        if saved is None:
            return None
        if saved["pin"].get("input_digest") != identity:
            raise NotebookWriteConflict("This note request already has different content.")
        return {
            "status": "ready",
            "record_id": saved["record"]["id"],
            "notebook_id": saved["notebook_id"],
        }

    prior = await asyncio.to_thread(replay)
    if prior is not None:
        return prior
    cards = []
    if generate:
        collected = await _collect_evidence(library_id, select)
        entries = collected["entries"]
        if not entries:
            return {"status": "no_evidence", "reason_code": "no_evidence"}
        chinese = not language or language.startswith("zh")
        instruction = (
            "根据这些原文证据写一份精简中文复习笔记。每条只总结其 ev 对应的内容。"
            if chinese
            else "Write concise English revision notes. Ground each item in the evidence it selects."
        )
        raw = await _complete_json(
            _evidence_block(entries),
            instruction + ' Return JSON {"title":"...","items":[{"text":"...", "ev":"ev1"}]}.',
        )
        if not raw or not isinstance(raw.get("items"), list):
            return {"status": "generation_failed", "reason_code": "invalid_model_response"}
        by_id = {entry["id"]: entry for entry in entries}
        blocks = []
        for item in raw["items"][:20]:
            if (
                not isinstance(item, dict)
                or not isinstance(item.get("text"), str)
                or not item["text"].strip()
            ):
                continue
            citation = await _verify_item_citation(library_id, by_id, item.get("ev"))
            if citation is None:
                continue
            from deeptutor.services.course_materials.grounding import (
                numeric_claims_supported,
                source_wording,
            )

            if not numeric_claims_supported(item["text"], [str(citation.get("quote") or "")]):
                continue
            text, basis = source_wording(item["text"].strip(), [str(citation.get("quote") or "")])
            if text:
                citation["basis"] = basis
                cards.append(citation)
                if basis == "model_interpretation":
                    label = "模型讲解" if chinese else "Model explanation"
                    text = f"**{label}**\n\n{text}"
                blocks.append(f"{text} [{len(cards)}]")
        if not blocks:
            return {"status": "unverified_output", "reason_code": "unverified_answer"}
        body = "\n\n".join(blocks)
        if any(card.get("basis") == "model_interpretation" for card in cards):
            body += (
                "\n\n"
                + ("原文" if chinese else "Sources")
                + "\n\n"
                + "\n\n".join(f"[{index}] {card['quote']}" for index, card in enumerate(cards, 1))
            )
        title = str(raw.get("title") or ("复习笔记" if chinese else "Study notes"))[:200]

    def fields(notebook, binding):
        return {
            "record_type": "manual",
            "user_query": "",
            "title": title or body.strip().splitlines()[0][:80],
            "output": body,
            "client_request_id": request_id,
            "metadata": {
                "contains_ai_content": generate,
                "library_citations": cards,
                "library_save": {
                    "library_id": library_id,
                    "session_id": mode,
                    "binding": binding,
                    "notebook_id": notebook["id"],
                    "input_digest": identity,
                },
            },
        }

    prefix, ref = parse_library_id(library_id)
    try:
        written = await asyncio.to_thread(
            _saved_notes_write,
            library_id,
            prefix,
            ref,
            str((view.get("library") or {}).get("title") or ""),
            build_kwargs=fields,
        )
    except NotebookWriteConflict:
        prior = await asyncio.to_thread(replay)
        if prior is not None:
            return prior
        raise
    return {
        "status": "ready",
        "record_id": written["added"]["record"]["id"],
        "notebook_id": written["notebook"]["id"],
    }


# ---------------------------------------------------------------------------
# quiz
# ---------------------------------------------------------------------------

_QUIZ_SYSTEM_ZH = (
    "你是学习台资料库的出题助手。只依据列出的证据出题：每道题的题干、答案与解析"
    "都必须由某一条证据支撑，并在 ev 字段填该证据编号。不要凭常识编造题目或出处。"
    "返回一个 JSON 对象，不要 Markdown 围栏。"
)
_QUIZ_SYSTEM_EN = (
    "You write short quizzes for a study library. Every question, answer and "
    "explanation must be supported by one listed evidence entry — put its "
    "number in the item's ev field. Never invent items or sources. Return one "
    "JSON object, no Markdown fences."
)


def _quiz_prompt(entries: list[dict[str, Any]], count: int, difficulty: str, chinese: bool) -> str:
    kinds = (
        "choice（含 options 数组与正确选项文本 answer）、truefalse（answer 为 "
        "true/false）、short（answer 为短文本）、numeric（answer 为数值）、"
        "free（开放式，需人工复核）"
        if chinese
        else "choice (options array + correct option text as answer), "
        "truefalse (answer true/false), short (short text answer), "
        "numeric (numeric answer), free (open answer, needs human review)"
    )
    return (
        ("本轮证据：\n" if chinese else "Evidence:\n")
        + _evidence_block(entries)
        + (
            f"\n\n请生成 {count} 道小题，题型限 {kinds}。"
            "每题字段：kind、prompt、options（仅 choice）、answer、explanation、ev。"
            f'难度：{difficulty or "标准"}。返回 {{"items":[...]}}。'
            if chinese
            else f"\n\nGenerate {count} items using only these kinds: {kinds}. "
            "Each item: kind, prompt, options (choice only), answer, "
            f"explanation, ev. Difficulty: {difficulty or 'standard'}. "
            'Return {"items":[...]}.'
        )
    )


def _quiz_item(raw: Any, index: int) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    kind = str(raw.get("kind") or "").strip()
    if kind not in QUIZ_KINDS:
        return None
    prompt = raw.get("prompt")
    raw_answer = raw.get("answer")
    if not isinstance(prompt, str) or not isinstance(raw_answer, (str, bool, int, float)):
        return None
    prompt = prompt.strip()
    answer = str(raw_answer).strip()
    if not prompt or not answer:
        return None
    item = {
        "item_id": f"it_{index}",
        "kind": kind,
        "prompt": prompt[:1200],
        "answer": answer[:600],
        "explanation": str(raw.get("explanation") or "")[:1200],
    }
    if kind == "choice":
        raw_options = raw.get("options")
        if not isinstance(raw_options, list):
            return None
        options = [
            option.strip()[:200]
            for option in raw_options[:8]
            if isinstance(option, str) and option.strip()
        ]
        if len(set(options)) < 2 or item["answer"] not in options:
            return None
        item["options"] = options
    if kind == "truefalse" and item["answer"].lower() not in {"true", "false"}:
        return None
    return item


async def _verify_item_citation(
    library_id: str, by_id: dict[str, dict[str, Any]], ev: Any
) -> dict[str, Any] | None:
    """The model's ev number must name evidence this call actually issued —
    and that source must still re-open under the current version."""
    number = str(ev or "").strip().lstrip("evEV:")
    entry = by_id.get(f"ev{number}")
    if entry is None:
        return None
    from deeptutor.services.study_retrieval import locate_source

    locate = await locate_source(library_id, entry["source_key"], dict(entry["citation"]))
    if locate.get("status") != "ok":
        return None
    return _citation_card(entry, locate)


def _public_quiz(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": doc["id"],
        "kind": "quiz",
        "library_id": doc["library_id"],
        "created_at": doc["created_at"],
        "status": doc["status"],
        "model": doc.get("model") or "",
        "scope": doc.get("scope") or {},
        "items": doc.get("items") or [],
        "dropped": doc.get("dropped") or 0,
    }


async def generate_quiz(
    library_id: str,
    *,
    select: list[Any] | None = None,
    count: int = 5,
    difficulty: str = "",
    language: str = "",
) -> dict[str, Any]:
    """Generate a short quiz over the resolved scope. A generation that
    cannot cite one verified evidence entry persists nothing — the caller
    retries rather than finding a broken artifact later."""
    from deeptutor.services.study_library import resolve_library_access

    await resolve_library_access(library_id)
    collected = await _collect_evidence(library_id, select)
    entries = collected["entries"]
    base = {
        "library_id": library_id,
        "scope": collected["scope"],
        "skipped": collected["skipped"],
    }
    if not entries:
        return {**base, "status": "no_evidence", "reason_code": "no_evidence", "items": []}

    chinese = language.startswith("zh") or not language
    count = max(1, min(int(count or 5), MAX_QUIZ_ITEMS))
    raw = await _complete_json(
        _quiz_prompt(entries, count, difficulty, chinese),
        _QUIZ_SYSTEM_ZH if chinese else _QUIZ_SYSTEM_EN,
    )
    if raw is None:
        return {
            **base,
            "status": "generation_failed",
            "reason_code": "invalid_model_response",
            "items": [],
        }

    by_id = {entry["id"]: entry for entry in entries}
    raw_items = raw.get("items")
    if not isinstance(raw_items, list):
        return {
            **base,
            "status": "generation_failed",
            "reason_code": "invalid_model_response",
            "items": [],
        }
    items: list[dict[str, Any]] = []
    dropped = 0
    for index, raw_item in enumerate(raw_items, start=1):
        if len(items) >= count:
            # The requested size is a hard cap — extra model items count as
            # dropped so the stored quiz never exceeds what was asked.
            dropped += len(raw_items) - index + 1
            break
        item = _quiz_item(raw_item, index)
        if item is None:
            dropped += 1
            continue
        citation = await _verify_item_citation(library_id, by_id, raw_item.get("ev"))
        if citation is None:
            dropped += 1
            continue
        item["citation"] = citation
        items.append(item)
    if not items:
        return {
            **base,
            "status": "unverified_output",
            "reason_code": "unverified_answer",
            "items": [],
            "dropped": dropped,
        }

    doc = {
        "format": FORMAT,
        "id": _new_id("lq"),
        "kind": "quiz",
        "library_id": library_id,
        "created_at": _now(),
        "status": "ready",
        "model": "",
        "scope": collected["scope"],
        "items": items,
        "dropped": dropped,
    }
    workspace = _workspace()
    with study_data_lock(workspace):
        _write_doc(workspace, doc)
    return _public_quiz(doc)


async def _item_states(library_id: str, items: list[dict[str, Any]]) -> dict[str, str]:
    """Each stored citation re-opened under the account right now — a
    replaced or withdrawn source reports its real state, never the old one."""
    from deeptutor.services.study_retrieval import locate_source

    states: dict[str, str] = {}
    for item in items:
        citation = item.get("citation") or {}
        source_key = str(citation.get("source_key") or "")
        if not source_key:
            states[item["item_id"]] = "missing"
            continue
        locate = await locate_source(
            library_id,
            source_key,
            {
                "point_id": citation.get("point_id"),
                "material_id": citation.get("material_id"),
                "version": citation.get("version"),
            },
        )
        states[item["item_id"]] = str(locate.get("status") or "missing")
    return states


async def get_quiz(library_id: str, quiz_id: str) -> dict[str, Any]:
    from deeptutor.services.study_library import resolve_library_access

    await resolve_library_access(library_id)
    doc = _get_doc(_workspace(), quiz_id, QUIZ_ID)
    if doc["library_id"] != library_id:
        raise StudyOutputError("not_found")
    states = await _item_states(library_id, doc["items"])
    public = _public_quiz(doc)
    for item in public["items"]:
        item["citation_status"] = states.get(item["item_id"], "missing")
    return public


async def list_quizzes(library_id: str) -> dict[str, Any]:
    from deeptutor.services.study_library import resolve_library_access

    await resolve_library_access(library_id)
    rows = [
        {
            "id": doc["id"],
            "kind": "quiz",
            "library_id": doc["library_id"],
            "created_at": doc["created_at"],
            "status": doc["status"],
            "items": len(doc.get("items") or []),
        }
        for doc in _docs(_workspace(), QUIZ_ID)
        if doc.get("library_id") == library_id
    ]
    rows.sort(key=lambda row: row["created_at"], reverse=True)
    return {"quizzes": rows}


def _verdict(item: dict[str, Any], response: str) -> str:
    """Server-side grading for the kinds a string comparison can judge —
    anything else is honestly ``needs_review``, never auto-approved."""
    kind = item["kind"]
    response = response.strip()
    if not response:
        return "needs_review"
    if kind == "choice":
        answer = str(item["answer"])
        if response == answer:
            return "correct"
        # A bare option letter or index also names the choice.
        options = item.get("options") or []
        for label, option in zip("ABCDEFGH", options):
            if response.upper() == label and option == answer:
                return "correct"
        return "incorrect"
    if kind == "truefalse":
        wanted = str(item["answer"]).lower()
        if response.lower() in {"true", "false", "对", "错", "是", "否"}:
            truthy = response.lower() in {"true", "对", "是"}
            return "correct" if truthy == (wanted == "true") else "incorrect"
        return "needs_review"
    if kind == "numeric":
        try:
            graded = grade_numeric_answer(response, str(item["answer"]))
        except Exception:
            return "needs_review"
        return "correct" if getattr(graded, "status", "") == "verified" else "incorrect"
    if kind == "short":
        norm = lambda s: re.sub(r"\s+", "", s).lower()  # noqa: E731
        return "correct" if norm(response) == norm(str(item["answer"])) else "incorrect"
    return "needs_review"


def _effective_verdict(row: dict[str, Any]) -> str:
    """What the answer currently counts as — a human review supersedes the
    recorded auto-verdict without erasing it."""
    return str((row.get("review") or {}).get("verdict") or row.get("verdict") or "")


def _public_attempt(doc: dict[str, Any]) -> dict[str, Any]:
    answers = doc.get("answers") or []
    states: dict[str, int] = {"correct": 0, "incorrect": 0, "needs_review": 0}
    for row in answers:
        effective = _effective_verdict(row)
        states[effective] = states.get(effective, 0) + 1
    return {
        "id": doc["id"],
        "kind": "quiz_attempt",
        "quiz_id": doc["quiz_id"],
        "library_id": doc["library_id"],
        "submitted_at": doc["submitted_at"],
        "redo_of": doc.get("redo_of"),
        "client_attempt_id": doc.get("client_attempt_id"),
        "items": doc.get("items") or [],
        "answers": answers,
        "summary": doc.get("summary") or {},
        # Effective per-state counts and the exact item set a redo would
        # accept — only what is actually wrong right now.
        "states": states,
        "redo_items": [row["item_id"] for row in answers if _effective_verdict(row) == "incorrect"],
    }


def _attempt_fingerprint(answers: dict[str, str], redo_of: str | None) -> str:
    payload = {"answers": answers or {}, "redo_of": redo_of}
    return hashlib.sha256(
        json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


async def submit_attempt(
    library_id: str,
    quiz_id: str,
    *,
    answers: dict[str, str],
    redo_of: str | None = None,
    attempt_id: str | None = None,
) -> dict[str, Any]:
    """One append-only attempt. ``attempt_id`` is the stable client
    identifier the course-practice submit path already uses: a retry of
    the same id and the same content reads back the recorded attempt
    (``replayed``), the same id over different content is a conflict, and
    a different id submits a real new attempt. A redo only accepts items
    the parent attempt actually got wrong — unreviewed and confirmed
    answers stay in the original record."""
    from deeptutor.services.study_library import resolve_library_access

    await resolve_library_access(library_id)
    workspace = _workspace()
    # Recheck, grade and persist under the shared study-data lock: two
    # clients retrying one ``attempt_id`` — across threads or processes —
    # see each other's write, so a lost receipt never double-records and a
    # review never overwrites a concurrent one.
    with study_data_lock(workspace):
        quiz = _get_doc(workspace, quiz_id, QUIZ_ID)
        if quiz["library_id"] != library_id:
            raise StudyOutputError("not_found")
        by_id = {item["item_id"]: item for item in quiz["items"]}

        client_attempt_id = str(attempt_id or "").strip()
        fingerprint = _attempt_fingerprint(answers, redo_of)
        if client_attempt_id:
            for doc in _docs(workspace, ATTEMPT_ID):
                if doc.get("quiz_id") != quiz_id:
                    continue
                if str(doc.get("client_attempt_id") or "") != client_attempt_id:
                    continue
                if doc.get("payload_sha256") != fingerprint:
                    raise StudyOutputError(
                        "attempt_conflict",
                        "This attempt id belongs to different content.",
                    )
                return {**_public_attempt(doc), "replayed": True}

        allowed: set[str] | None = None
        if redo_of is not None:
            parent = _get_doc(workspace, redo_of, ATTEMPT_ID)
            if parent.get("quiz_id") != quiz_id:
                raise StudyOutputError("not_found")
            allowed = {
                row["item_id"]
                for row in parent.get("answers") or []
                if _effective_verdict(row) == "incorrect"
            }
            if not allowed:
                raise StudyOutputError("nothing_to_redo")

        rows: list[dict[str, Any]] = []
        summary = {"correct": 0, "incorrect": 0, "needs_review": 0, "total": 0}
        for item_id, response in (answers or {}).items():
            item = by_id.get(str(item_id))
            if item is None:
                raise StudyOutputError("unknown_item", str(item_id))
            if allowed is not None and item["item_id"] not in allowed:
                raise StudyOutputError("not_in_redo_set", item["item_id"])
            verdict = _verdict(item, str(response or "")[:1000])
            rows.append(
                {
                    "item_id": item["item_id"],
                    "response": str(response or "")[:1000],
                    "verdict": verdict,
                }
            )
            summary[verdict] += 1
            summary["total"] += 1
        if not rows:
            raise StudyOutputError("empty_attempt")

        doc = {
            "format": FORMAT,
            "id": _new_id("lqa"),
            "kind": "quiz_attempt",
            "library_id": library_id,
            "quiz_id": quiz_id,
            "submitted_at": _now(),
            "redo_of": redo_of,
            "items": [row["item_id"] for row in rows],
            "answers": rows,
            "summary": summary,
        }
        if client_attempt_id:
            doc["client_attempt_id"] = client_attempt_id[:128]
            doc["payload_sha256"] = fingerprint
        _write_doc(workspace, doc)
        return _public_attempt(doc)


async def list_attempts(library_id: str, quiz_id: str) -> dict[str, Any]:
    from deeptutor.services.study_library import resolve_library_access

    await resolve_library_access(library_id)
    workspace = _workspace()
    quiz = _get_doc(workspace, quiz_id, QUIZ_ID)
    if quiz["library_id"] != library_id:
        raise StudyOutputError("not_found")
    rows = [
        _public_attempt(doc)
        for doc in _docs(workspace, ATTEMPT_ID)
        if doc.get("quiz_id") == quiz_id
    ]
    rows.sort(key=lambda row: row["submitted_at"])
    return {"attempts": rows}


async def review_attempt(
    library_id: str,
    quiz_id: str,
    attempt_id: str,
    *,
    item_id: str,
    verdict: str,
) -> dict[str, Any]:
    """A human verdict lands on the answer row — the recorded auto-verdict
    is never rewritten, the review sits next to it."""
    from deeptutor.services.study_library import resolve_library_access

    await resolve_library_access(library_id)
    if verdict not in {"correct", "incorrect"}:
        raise StudyOutputError("invalid_verdict")
    workspace = _workspace()
    # Read-modify-write under the same lock so two reviewers of different
    # items on one attempt keep both verdicts.
    with study_data_lock(workspace):
        quiz = _get_doc(workspace, quiz_id, QUIZ_ID)
        if quiz["library_id"] != library_id:
            raise StudyOutputError("not_found")
        attempt = _get_doc(workspace, attempt_id, ATTEMPT_ID)
        if attempt.get("quiz_id") != quiz_id:
            raise StudyOutputError("not_found")
        for row in attempt.get("answers") or []:
            if row["item_id"] == item_id:
                row["review"] = {"verdict": verdict, "at": _now()}
                _write_doc(workspace, attempt)
                return _public_attempt(attempt)
    raise StudyOutputError("unknown_item", item_id)


# ---------------------------------------------------------------------------
# mind map
# ---------------------------------------------------------------------------

_MAP_SYSTEM_ZH = (
    "你是学习台资料库的思维导图助手。把列出的证据组织成一棵主题树：root 为"
    "主题根节点，每个节点有 title，可有 ev（支撑该节点的证据编号）与 children"
    "数组。层级不超过 3 层。不要编造证据没有覆盖的主题或出处。"
    "返回一个 JSON 对象，不要 Markdown 围栏。"
)
_MAP_SYSTEM_EN = (
    "You build a mind map for a study library. Organize the listed evidence "
    "into a topic tree: a root node with a title, each node may carry ev "
    "(the evidence entry supporting it) and a children array. Depth at most "
    "3. Never invent topics or sources the evidence does not cover. Return "
    "one JSON object, no Markdown fences."
)


def _map_prompt(entries: list[dict[str, Any]], chinese: bool) -> str:
    instruction = (
        "\n\n请把以上证据组织成主题树，返回 "
        '{"title":"…","children":[{"title":"…","ev":1,"children":[…]}]}。'
        "叶子节点必须带 ev。"
        if chinese
        else "\n\nOrganize the evidence into a topic tree and return "
        '{"title":"…","children":[{"title":"…","ev":1,"children":[…]}]}. '
        "Leaf nodes must carry ev."
    )
    return ("本轮证据：\n" if chinese else "Evidence:\n") + _evidence_block(entries) + instruction


async def _map_node(
    library_id: str,
    by_id: dict[str, dict[str, Any]],
    raw: Any,
    depth: int,
    dropped: list[int],
) -> dict[str, Any] | None:
    """One tree node; an ev the model invented or that no longer re-opens
    is stripped — the node itself stays, honestly uncited."""
    if not isinstance(raw, dict) or depth > MAX_NODE_DEPTH:
        return None
    title = raw.get("title")
    raw_children = raw.get("children", [])
    if not isinstance(title, str) or not title.strip() or not isinstance(raw_children, list):
        dropped[0] += 1
        return None
    title = title.strip()
    node: dict[str, Any] = {"title": title[:200]}
    citation = None
    if raw.get("ev") is not None:
        citation = await _verify_item_citation(library_id, by_id, raw.get("ev"))
        if citation is None:
            dropped[0] += 1
    children = []
    for child in raw_children[:12]:
        built = await _map_node(library_id, by_id, child, depth + 1, dropped)
        if built is not None:
            children.append(built)
    if citation is not None:
        node["citation"] = citation
    if children:
        node["children"] = children
    # A suggested prompt the front end can post into this library's
    # conversation — only a node whose subtree actually cites evidence is
    # actionable; a forged, withdrawn or stale leaf stays visible as a
    # topic heading but is never offered as something to ask about.
    if citation is not None or any(_subtree_cited(child) for child in children):
        node["question"] = title[:200]
    return node


def _subtree_cited(node: dict[str, Any]) -> bool:
    if node.get("citation"):
        return True
    return any(_subtree_cited(child) for child in node.get("children") or [])


def _map_leaf_cited(node: dict[str, Any]) -> bool:
    """A leaf must cite evidence; a node with children stands on theirs."""
    children = node.get("children") or []
    if not children:
        return bool(node.get("citation"))
    return any(_map_leaf_cited(child) for child in children)


def _count_nodes(node: dict[str, Any]) -> int:
    return 1 + sum(_count_nodes(child) for child in node.get("children") or [])


def _public_map(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": doc["id"],
        "kind": "mindmap",
        "library_id": doc["library_id"],
        "created_at": doc["created_at"],
        "status": doc["status"],
        "model": doc.get("model") or "",
        "scope": doc.get("scope") or {},
        "tree": doc.get("tree") or {},
        "nodes": _count_nodes(doc.get("tree") or {}),
        "dropped": doc.get("dropped") or 0,
    }


async def generate_mindmap(
    library_id: str,
    *,
    select: list[Any] | None = None,
    language: str = "",
) -> dict[str, Any]:
    """A topic tree over the resolved scope — same evidence, same
    verification. Persisted only when at least one leaf cites a source the
    server re-opened."""
    from deeptutor.services.study_library import resolve_library_access

    await resolve_library_access(library_id)
    collected = await _collect_evidence(library_id, select)
    entries = collected["entries"]
    base = {
        "library_id": library_id,
        "scope": collected["scope"],
        "skipped": collected["skipped"],
    }
    if not entries:
        return {**base, "status": "no_evidence", "reason_code": "no_evidence", "tree": {}}

    chinese = language.startswith("zh") or not language
    raw = await _complete_json(
        _map_prompt(entries, chinese),
        _MAP_SYSTEM_ZH if chinese else _MAP_SYSTEM_EN,
    )
    if raw is None:
        return {
            **base,
            "status": "generation_failed",
            "reason_code": "invalid_model_response",
            "tree": {},
        }

    by_id = {entry["id"]: entry for entry in entries}
    dropped = [0]
    tree = await _map_node(library_id, by_id, raw, 0, dropped)
    if tree is None or not _map_leaf_cited(tree):
        return {
            **base,
            "status": "unverified_output",
            "reason_code": "unverified_answer",
            "tree": {},
            "dropped": dropped[0],
        }

    doc = {
        "format": FORMAT,
        "id": _new_id("lm"),
        "kind": "mindmap",
        "library_id": library_id,
        "created_at": _now(),
        "status": "ready",
        "model": "",
        "scope": collected["scope"],
        "tree": tree,
        "dropped": dropped[0],
    }
    workspace = _workspace()
    with study_data_lock(workspace):
        _write_doc(workspace, doc)
    return _public_map(doc)


async def get_mindmap(library_id: str, map_id: str) -> dict[str, Any]:
    """Re-open the tree with each stored citation's live state — a source
    withdrawn or re-versioned since shows stale/missing, not the old card."""
    from deeptutor.services.study_library import resolve_library_access
    from deeptutor.services.study_retrieval import locate_source

    await resolve_library_access(library_id)
    doc = _get_doc(_workspace(), map_id, MINDMAP_ID)
    if doc["library_id"] != library_id:
        raise StudyOutputError("not_found")

    async def visit(node: dict[str, Any]) -> dict[str, Any]:
        shown = {"title": node["title"]}
        if node.get("question"):
            shown["question"] = node["question"]
        citation = node.get("citation")
        if citation:
            locate = await locate_source(
                library_id,
                str(citation.get("source_key") or ""),
                {
                    "point_id": citation.get("point_id"),
                    "material_id": citation.get("material_id"),
                    "version": citation.get("version"),
                },
            )
            shown["citation"] = citation
            shown["citation_status"] = locate.get("status") or "missing"
        children = node.get("children") or []
        if children:
            shown["children"] = [await visit(child) for child in children]
        return shown

    public = _public_map(doc)
    public["tree"] = await visit(doc["tree"])
    return public


async def list_mindmaps(library_id: str) -> dict[str, Any]:
    from deeptutor.services.study_library import resolve_library_access

    await resolve_library_access(library_id)
    rows = [
        {
            "id": doc["id"],
            "kind": "mindmap",
            "library_id": doc["library_id"],
            "created_at": doc["created_at"],
            "status": doc["status"],
            "nodes": _count_nodes(doc.get("tree") or {}),
        }
        for doc in _docs(_workspace(), MINDMAP_ID)
        if doc.get("library_id") == library_id
    ]
    rows.sort(key=lambda row: row["created_at"], reverse=True)
    return {"mindmaps": rows}


__all__ = [
    "StudyOutputError",
    "generate_quiz",
    "get_quiz",
    "list_quizzes",
    "submit_attempt",
    "list_attempts",
    "review_attempt",
    "generate_mindmap",
    "get_mindmap",
    "list_mindmaps",
]
