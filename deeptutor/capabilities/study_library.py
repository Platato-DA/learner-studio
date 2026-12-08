"""Study-library conversation — 学习台资料库对话.

A conversation bound to a ``study_library_id`` answers strictly from what the
server resolved this turn: the same ``study_retrieval.retrieve`` contract the
desk's retrieve endpoint serves, with each passage and web result numbered by
the server as ``ev1..evN``. The model writes prose over that evidence only;
every ``[[ev:N]]`` marker it emits is re-verified against the server-owned
copies before the answer commits — a forged id, a source withdrawn mid-turn,
or a version that moved under the generation all degrade visibly instead of
silently passing as cited.

The agentic loop and its tools deliberately stay out of this path: an answer
here can only claim what this turn's evidence actually read.
"""

from __future__ import annotations

import logging
import re
from typing import Any

from deeptutor.agents._shared.capability_result import emit_capability_result
from deeptutor.core.capability_protocol import CapabilityManifest, TurnCapability
from deeptutor.core.context import UnifiedContext
from deeptutor.runtime.stream_bus import StreamBus
from deeptutor.services.course_materials.grounding import (
    looks_like_followup as _looks_like_followup,
)
from deeptutor.services.llm.config import get_llm_config
from deeptutor.services.llm.factory import complete_with_config
from deeptutor.services.llm.opencode_go import opencode_session_kwargs

logger = logging.getLogger(__name__)

CAPABILITY = "study_library"
# The contract marker is ``[[ev:N]]``; ``[[evN]]`` is accepted rather than
# punished as a forgery — the id still has to be a real one from this turn.
EVIDENCE_PATTERN = re.compile(r"\[\[ev:?([0-9]+)\]\]")
#: How many transcript rows a follow-up may lean on. History explains the
#: question; it never becomes citable evidence.
_HISTORY_TAIL = 6


def _tr(chinese: bool, zh: str, en: str) -> str:
    return zh if chinese else en


def _citation_fields(kind: str, passage: dict[str, Any]) -> dict[str, Any]:
    """The fields ``locate_source`` needs to re-open this passage's source."""
    locator = passage.get("locator") or {}
    if kind == "course_material":
        return {
            "point_id": passage.get("point_id"),
            "material_id": passage.get("material_id"),
            "version": passage.get("version"),
        }
    if kind == "notebook":
        return {
            "record_id": passage.get("record_id"),
            "version": passage.get("version"),
        }
    if kind == "knowledge_base":
        return {
            "file": locator.get("file"),
            "digest": locator.get("digest") or passage.get("version"),
            "page": locator.get("page"),
        }
    if kind == "web_link":
        return {
            "point_id": passage.get("point_id"),
            "version": passage.get("version"),
        }
    return {}


def _evidence_entries(result: dict[str, Any]) -> list[dict[str, Any]]:
    """Number this turn's evidence server-side — ``ev1..evN``.

    Library passages first, then the one-shot web supplement, so a citation
    id always names exactly the span the server scored.
    """
    entries: list[dict[str, Any]] = []
    for passage in result.get("passages") or []:
        if not isinstance(passage, dict):
            continue
        kind = str(passage.get("source_kind") or "")
        locator = passage.get("locator") or {}
        entries.append(
            {
                "id": f"ev{len(entries) + 1}",
                "scope": "library",
                "kind": kind,
                "source_key": str(passage.get("source_key") or ""),
                "locator": locator,
                "title": str(
                    passage.get("title") or passage.get("filename") or locator.get("label") or ""
                ),
                "quote": str(passage.get("quote") or ""),
                "version": str(passage.get("version") or ""),
                "url": str(passage.get("url") or locator.get("url") or "") or None,
                "citation": _citation_fields(kind, passage),
            }
        )
    for item in ((result.get("web") or {}).get("results")) or []:
        if not isinstance(item, dict):
            continue
        entries.append(
            {
                "id": f"ev{len(entries) + 1}",
                "scope": "web",
                "kind": "web_result",
                "source_key": "",
                "locator": {"kind": "web", "url": str(item.get("url") or "")},
                "title": str(item.get("title") or item.get("url") or ""),
                "quote": str(item.get("snippet") or ""),
                "version": "",
                "url": str(item.get("url") or "") or None,
                "citation": {},
            }
        )
    return entries


def _locator_label(entry: dict[str, Any]) -> str:
    locator = entry.get("locator") or {}
    return str(locator.get("label") or locator.get("url") or locator.get("file") or "")


def _evidence_block(entries: list[dict[str, Any]]) -> str:
    lines = []
    for entry in entries:
        where = _locator_label(entry)
        tag = entry["kind"]
        if entry["scope"] == "web":
            tag = "web_result"
        lines.append(
            f"[{entry['id']}] ({tag}) {entry['title']}"
            + (f" — {where}" if where else "")
            + (f" <{entry['url']}>" if entry.get("url") else "")
            + f"\n    {entry['quote']}"
        )
    return "\n".join(lines)


def _history_lines(history: list[dict[str, Any]]) -> str:
    rows = [
        row
        for row in history[-_HISTORY_TAIL:]
        if row.get("role") in {"user", "assistant"} and str(row.get("content") or "").strip()
    ]
    # The question being answered already sits in the transcript tail —
    # context rows stop before it.
    while rows and rows[-1]["role"] == "user":
        rows.pop()
    return "\n".join(f"{row['role']}: {str(row['content'])[:600]}" for row in rows)


def _system_prompt(chinese: bool) -> str:
    return _tr(
        chinese,
        "你是学习台资料库的问答助手。只依据本轮提供的证据回答；"
        "每一条来自证据的论断结尾都要带上 [[ev:N]] 引文标记，N 是证据编号。"
        "课件与教材是本库来源，网页是补充来源，两者要区分说明；"
        "结论冲突时把两边的出处都摆出来，并优先解释本课材料。"
        "历史消息只用来理解追问，不能当作可引用的证据。"
        "证据没有覆盖的地方明确说出缺口，不要凭常识编造出处。",
        "You are the study-desk library tutor. Answer only from the evidence "
        "listed for this turn; every claim drawn from it must end with an "
        "[[ev:N]] citation marker using its evidence number. Courseware and "
        "textbooks are library sources, web results are supplements — keep "
        "them visibly distinct. When conclusions conflict, show both "
        "provenances and prefer explaining through the course materials. "
        "Earlier messages only help you understand follow-ups; they are "
        "never citable evidence. Where the evidence does not cover the "
        "question, name the gap instead of inventing a source.",
    )


def _prompt(
    question: str,
    entries: list[dict[str, Any]],
    history: list[dict[str, Any]],
    chinese: bool,
) -> str:
    parts = [
        _tr(chinese, "本轮证据：", "Evidence for this turn:"),
        _evidence_block(entries),
    ]
    history_text = _history_lines(history)
    if history_text:
        parts.extend(
            [
                "",
                _tr(
                    chinese,
                    "此前的对话（只用于理解追问，不可引用）：",
                    "Earlier conversation (context for the follow-up only, not citable):",
                ),
                history_text,
            ]
        )
    parts.extend(
        [
            "",
            _tr(chinese, "本轮问题：", "Question:"),
            question,
        ]
    )
    return "\n".join(parts)


def _cited_ids(answer: str) -> list[int]:
    seen: list[int] = []
    for match in EVIDENCE_PATTERN.findall(answer or ""):
        number = int(match)
        if number not in seen:
            seen.append(number)
    return seen


_WORD = re.compile(r"\w", re.UNICODE)

# A claim boundary is a blank line *or* a new Markdown list item — each
# list entry stands alone and needs its own marker.
_BLOCK_SPLIT = re.compile(r"(\n\s*\n+|\n(?=\s*(?:[-*+]\s|\d+[.)]\s)))")


def _claim_segments(answer: str) -> list[dict[str, Any]]:
    """Group the answer into per-block claim spans.

    A block boundary is a hard claim boundary: a marker only vouches for
    the text since the previous marker *inside its own block*, so an
    unmarked paragraph or list item can never inherit a neighbouring
    citation. Whitespace and trailing punctuation after a marker run ride
    with that claim; a markerless tail that carries real words is an
    unbacked claim of its own. Each block keeps the separator that
    preceded it so kept items keep their original list formatting."""
    pieces = re.split(_BLOCK_SPLIT, answer or "")
    blocks: list[dict[str, Any]] = []
    for index in range(0, len(pieces), 2):
        piece = pieces[index]
        spans: list[dict[str, Any]] = []
        matches = list(EVIDENCE_PATTERN.finditer(piece))
        pos = 0
        mark = 0
        while mark < len(matches):
            end = mark
            while (
                end + 1 < len(matches)
                and not piece[matches[end].end() : matches[end + 1].start()].strip()
            ):
                end += 1
            run_end = matches[end].end()
            while run_end < len(piece) and not _WORD.match(piece[run_end]):
                run_end += 1
            spans.append(
                {
                    "text": piece[pos:run_end],
                    "markers": [int(matches[k].group(1)) for k in range(mark, end + 1)],
                }
            )
            pos = run_end
            mark = end + 1
        tail = piece[pos:]
        if tail:
            spans.append({"text": tail, "markers": []})
        blocks.append(
            {
                "sep": pieces[index - 1] if index else "",
                "spans": spans,
            }
        )
    return blocks


def _prior_topic_text(history: list[dict[str, Any]], current: str) -> str:
    """The conversation's last confirmed explicit topic — the most recent
    user message that is not itself anaphoric, so chained follow-ups
    ("那还有呢？" after "为什么必须这样？") still anchor to the real
    subject rather than to the previous follow-up."""
    users = [
        str(row.get("content") or "").strip()
        for row in history or []
        if row.get("role") == "user" and str(row.get("content") or "").strip()
    ]
    if users and users[-1] == current.strip():
        users.pop()
    for text in reversed(users):
        if not _looks_like_followup(text):
            return text
    return ""


def _public_citation(entry: dict[str, Any], locate: dict[str, Any] | None) -> dict[str, Any]:
    """The provenance card the answer bubble and the notes entry both read —
    including the identifiers ``locate`` needs to re-open it later."""
    verified = (locate or {}).get("citation") or {}
    citation = {
        "id": entry["id"],
        "marker": f"[[ev:{entry['id'][2:]}]]",
        "scope": entry["scope"],
        "kind": entry["kind"],
        "source_key": entry.get("source_key") or "",
        "locator": (locate or {}).get("locator") or entry.get("locator") or {},
        "title": entry.get("title") or "",
        "quote": verified.get("quote") or entry.get("quote") or "",
        "version": verified.get("version") or entry.get("version") or "",
        "url": entry.get("url"),
        # Re-open identifiers — the same fields ``locate_source`` consumed
        # when this card was verified.
        "point_id": verified.get("point_id") or (entry.get("citation") or {}).get("point_id"),
        "material_id": verified.get("material_id")
        or (entry.get("citation") or {}).get("material_id"),
        "record_id": verified.get("record_id") or (entry.get("citation") or {}).get("record_id"),
        "file": verified.get("file") or (entry.get("citation") or {}).get("file"),
        "digest": verified.get("digest") or (entry.get("citation") or {}).get("digest"),
    }
    return {key: value for key, value in citation.items() if value is not None and value != ""}


def _scope_echo(result: dict[str, Any]) -> dict[str, Any]:
    scope = result.get("scope") or {}
    return {
        "selection": scope.get("selection"),
        "included": [
            {"key": row.get("key"), "kind": row.get("kind"), "version": row.get("version")}
            for row in scope.get("included") or []
            if isinstance(row, dict)
        ],
        "excluded": [
            {key: row.get(key) for key in ("key", "requested", "reason", "detail") if key in row}
            for row in scope.get("excluded") or []
            if isinstance(row, dict)
        ],
    }


class StudyLibraryCapability(TurnCapability):
    manifest = CapabilityManifest(
        name=CAPABILITY,
        description=(
            "Answer one question from the bound study library's own evidence, "
            "with server-verified citations."
        ),
        stages=["retrieving", "responding"],
    )

    async def run(self, context: UnifiedContext, stream: StreamBus) -> None:
        from deeptutor.services.study_retrieval import (
            KB_INDEX_NEEDS_REFRESH,
            locate_source,
            retrieve,
        )

        library_id = str((context.metadata or {}).get("study_library_id") or "").strip()
        if not library_id:
            # The binding is validated at admission; arriving here without one
            # means the context was built by hand — fail the turn, never guess
            # a library.
            raise RuntimeError("A study-library turn needs a bound study_library_id.")
        chinese = str(context.language or "").startswith("zh")
        config = context.config_overrides or {}
        select = config.get("select")
        web = bool(config.get("web"))
        question = context.user_message

        result = await retrieve(library_id, question, select=select, web=web)
        web_block = result.get("web") or {"status": "off"}

        # A clearly anaphoric follow-up ("为什么必须这样？") that finds nothing
        # on its own words resolves its topic from this conversation and
        # re-runs the same bounded retrieval — never widening past the
        # currently permitted scope. The web supplement deliberately does
        # not join the retry: it only ever sees the user's visible question.
        followup_topic = ""
        if not _evidence_entries(result) and _looks_like_followup(question):
            topic = _prior_topic_text(context.conversation_history, question)
            if topic:
                retry = await retrieve(library_id, f"{topic} {question}", select=select, web=False)
                if _evidence_entries(retry):
                    result = {**retry, "web": web_block}
                    followup_topic = topic

        entries = _evidence_entries(result)

        base_receipt: dict[str, Any] = {
            "library_id": library_id,
            "scope": _scope_echo(result),
            "searched": result.get("searched") or [],
            "skipped": result.get("skipped") or [],
            "gaps": result.get("gaps") or [],
            "web": web_block,
        }
        if followup_topic:
            base_receipt["followup_topic"] = followup_topic

        from deeptutor.services.course_materials.outcomes import outcome_text

        async def refuse(
            kind, *, status=None, reason=None, text=None, dropped=None, unresolved=None
        ):
            answer = text or outcome_text(kind, chinese)
            await stream.content(answer, source=CAPABILITY, stage="responding")
            await emit_capability_result(
                stream,
                {
                    **base_receipt,
                    "response": answer,
                    "completed": False,
                    "status": status or kind,
                    "outcome_kind": kind,
                    "reason_code": reason or kind,
                    "citations": [],
                    "dropped_citations": dropped or [],
                    "unresolved_citations": unresolved or [],
                    "metadata": {"failure_kind": kind},
                },
                source=CAPABILITY,
            )

        if not entries:
            searched = result.get("searched") or []
            kind = "no_evidence" if searched else "material_unreadable"
            if "no_sources_selected" in base_receipt["gaps"] and not select:
                kind = "needs_scope"
            if KB_INDEX_NEEDS_REFRESH in base_receipt["gaps"]:
                await refuse(
                    "unverified_answer",
                    status="no_evidence",
                    reason=KB_INDEX_NEEDS_REFRESH,
                    text=_tr(
                        chinese,
                        "无法核对知识库的原件版本或页码。请重新索引，或选择其他资料。",
                        "Re-index the knowledge base or select another source to verify its original.",
                    ),
                )
            else:
                await refuse(kind, status="no_evidence")
            return

        try:
            llm_config = get_llm_config()
        except Exception:
            await refuse("model_error", reason="model_unavailable")
            return
        try:
            raw = await complete_with_config(
                llm_config,
                _prompt(question, entries, context.conversation_history, chinese),
                system_prompt=_system_prompt(chinese),
                single_request=True,
                **opencode_session_kwargs(llm_config, context.session_id or "study-library"),
            )
        except Exception:
            await refuse("model_error")
            return
        answer = str(raw or "").strip()
        if not answer:
            await refuse("model_error", reason="empty_visible_answer")
            return

        # Re-verify every cited id against the server-owned copies: an id the
        # model invented, a source withdrawn mid-turn, or a version that moved
        # while the answer generated is dropped with its real state.
        by_id = {entry["id"]: entry for entry in entries}
        citations: list[dict[str, Any]] = []
        dropped: list[dict[str, Any]] = []
        unresolved: list[str] = []
        for number in _cited_ids(answer):
            entry = by_id.get(f"ev{number}")
            if entry is None:
                marker = f"ev{number}"
                if marker not in unresolved:
                    unresolved.append(marker)
                continue
            if entry["scope"] == "web":
                # One-shot supplement: there is no stored original to re-open —
                # the URL and snippet fetched this turn are the receipt.
                citations.append(_public_citation(entry, None))
                continue
            locate = await locate_source(
                library_id, entry["source_key"], dict(entry.get("citation") or {})
            )
            if locate.get("status") == "ok":
                citations.append(_public_citation(entry, locate))
            else:
                dropped.append(
                    {
                        "id": entry["id"],
                        "kind": entry["kind"],
                        "source_key": entry["source_key"],
                        "status": locate.get("status"),
                        "reason": locate.get("reason"),
                    }
                )

        # Evidence-gated publishing, per claim: each claim span keeps only
        # what its own markers verify. A span citing a dropped or invented
        # id — or carrying no marker at all — is cut rather than riding on a
        # sibling's valid citation. What the reader sees and what history
        # keeps are both decided only after this pass.
        from deeptutor.services.course_materials.grounding import (
            numeric_claims_supported,
            source_wording,
        )

        verified_ids = {row["id"] for row in citations}
        excerpts = 0
        interpretations = 0
        answer_segments = []
        kept_blocks: list[tuple[int, str, str]] = []
        removed = 0
        for b_index, block in enumerate(_claim_segments(answer)):
            kept: list[str] = []
            for span in block["spans"]:
                markers = span["markers"]
                if markers and all(f"ev{n}" in verified_ids for n in markers):
                    original_span = span["text"]
                    claim = EVIDENCE_PATTERN.sub("", original_span).strip()
                    quotes = [str(by_id[f"ev{n}"].get("quote") or "") for n in markers]
                    if not numeric_claims_supported(re.sub(r"^\s*\d+[.)]\s+", "", claim), quotes):
                        removed += 1
                        continue
                    wording, basis = source_wording(claim, quotes)
                    if not wording:
                        removed += 1
                        continue
                    if basis == "source_excerpt":
                        excerpts += 1
                        marker_text = " ".join(f"[[ev:{n}]]" for n in markers)
                        kept.append(f"{wording} {marker_text}")
                    else:
                        interpretations += basis == "model_interpretation"
                        kept.append(original_span)
                    answer_segments.append(
                        {
                            "text": kept[-1],
                            "basis": basis,
                            "citations": [f"ev{n}" for n in markers],
                        }
                    )
                elif kept and not _WORD.search(span["text"]):
                    kept.append(span["text"])
                elif markers or _WORD.search(span["text"]):
                    removed += 1
            if kept:
                kept_blocks.append((b_index, block["sep"], "".join(kept)))
        parts: list[str] = []
        previous = -2
        for b_index, sep, text in kept_blocks:
            parts.append((sep if b_index == previous + 1 else "\n\n") + text)
            previous = b_index
        visible_answer = "".join(parts).strip()

        if not visible_answer:
            await refuse(
                "unverified_answer",
                status="evidence_unavailable" if dropped else "unverified_answer",
                dropped=dropped,
                unresolved=unresolved,
            )
            return

        shown_ids = {ref for segment in answer_segments for ref in segment["citations"]}
        citations = [row for row in citations if row["id"] in shown_ids]
        visible = visible_answer
        if removed or dropped or unresolved:
            visible += "\n\n" + _tr(
                chinese,
                "（部分结论缺少本轮可核对的出处已移除；上方内容只按仍能核对的证据保留。）",
                "(Claims without a citation that still verifies this turn "
                "were removed; what remains stands on the evidence that "
                "still checks out.)",
            )
        await stream.content(
            visible,
            source=CAPABILITY,
            stage="responding",
            metadata={"library_id": library_id, "answer_segments": answer_segments},
        )
        await emit_capability_result(
            stream,
            {
                "response": visible,
                "status": "ok",
                "completed": True,
                "citations": citations,
                "dropped_citations": dropped,
                "unresolved_citations": unresolved,
                "removed_segments": removed,
                "source_excerpts": excerpts,
                "interpretations": interpretations,
                "answer_segments": answer_segments,
                "model": str(context.metadata.get("llm_model") or ""),
                **base_receipt,
            },
            source=CAPABILITY,
        )


__all__ = ["CAPABILITY", "StudyLibraryCapability"]
