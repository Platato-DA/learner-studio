"""Practice cards generated from one knowledge point and its stored evidence.

A knowledge point on its own is still a statement the student reads. Practice is
what turns it into something they can be wrong about. Two rules keep that honest
without a model in the loop:

* every card is copied out of the page text the material store already verified,
  so a card cannot outlive the file it came from (a changed original makes the
  set empty instead of inventing a question);
* the only auto-graded item is the cloze whose answer literally occurs in that
  quote. Free-text recall cannot be judged without a model, so it is returned as
  ``needs_review`` and never contributes mastery evidence.

Generation is deterministic: the same point and evidence produce the same item
ids and the same order, so a card a student saw yesterday is the same card today.
Attempts are append-only JSONL inside the account's own workspace; nothing here
opens a socket or calls an LLM.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import threading
from typing import Any

from deeptutor.services.course_materials import (
    CourseMaterialService,
    MaterialNotFoundError,
    get_course_material_service,
)
from deeptutor.services.course_materials.analyze import token_set
from deeptutor.services.course_materials.grounding import unit_label
from deeptutor.services.course_materials.types import (
    MATERIAL_PARTIAL,
    MATERIAL_READY,
    MAX_QUOTE_CHARS,
    REASON_FORMULA_TEXT_INCOMPLETE,
    sanitise_segment,
    stable_id,
)
from deeptutor.services.math_check import grade_numeric_answer, is_stem_space
from deeptutor.services.path_service import get_path_service
from deeptutor.services.study_backup.locking import study_data_lock

#: A practice set is a short warm-up, not an exam: one recall card plus at most
#: two cloze cards out of the same quote.
MAX_ITEMS = 3
# Two cloze cards over the same passage would each show the other's answer in
# its masked prompt, so a set carries at most one exact card per quote.
MAX_CLOZE_ITEMS = 1
MAX_ATTEMPT_ANSWER_CHARS = 1000
#: Material states whose evidence may still be copied. A failed or in-flight
#: parse is treated like stale evidence: no card, no guess.
READABLE_MATERIALS = frozenset({MATERIAL_READY, MATERIAL_PARTIAL})
GRADING_EXACT = "exact"
GRADING_NEEDS_REVIEW = "needs_review"
GRADING_NUMERIC = "numeric"
KIND_RECALL = "recall"
KIND_CLOZE = "cloze"
KIND_NUMERIC = "numeric"
_DECIMAL = r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]{1,2})?"
_NUMERIC_EVIDENCE = re.compile(
    r"(?P<label>[A-Za-z][A-Za-z_ -]{0,43}|[\u3400-\u9fff]{1,16})\s*[=＝]\s*"
    rf"(?P<value>[+−-]?{_DECIMAL})(?:[ \t]*±[ \t]*(?P<tolerance>{_DECIMAL}))?"
    r"(?:[ \t]*(?P<unit>[A-Za-zµμ°\u3400-\u9fff][\wµμ°²³^*/·-]{0,37}))?\s*[.。]?"
)
#: How a student asked to see what the card was hiding. Both modes are recorded
#: before the answer is handed over, so a later submission on the same card is
#: stored as assisted practice rather than as independent evidence.
ASSIST_MODE_ANSWER = "answer"
ASSIST_MODE_HINT = "hint"
ASSIST_MODES = frozenset({ASSIST_MODE_ANSWER, ASSIST_MODE_HINT})
#: Verdicts a string comparison can actually measure. ``needs_review`` is the
#: student's prose waiting for a person or a model, not a measurement.
MEASURED_VERDICTS = frozenset({"correct", "incorrect"})

_APPEND_LOCKS: dict[str, threading.Lock] = {}
_APPEND_LOCKS_GUARD = threading.Lock()
#: Courses whose learning data was deleted by the student in this process. The
#: tombstone on disk is the durable record; this set keeps a write that is
#: already in flight from re-creating the directory it removed.
_RETIRED: set[str] = set()
_RETIRED_LOCK = threading.Lock()


class PracticeError(Exception):
    """A practice request that cannot be answered as asked.

    ``code`` is the stable reason the router maps onto a status: ``unknown_item``
    is a 400 (the card is gone or was never issued), ``unknown_point`` is a 404
    (there is no such knowledge point in this course).
    """

    def __init__(self, code: str) -> None:
        self.code = str(code)
        super().__init__(self.code)


def _append_lock_for(path: Path) -> threading.Lock:
    key = str(path)
    with _APPEND_LOCKS_GUARD:
        lock = _APPEND_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _APPEND_LOCKS[key] = lock
        return lock


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _default_root() -> Path:
    """Use the same account and workspace as the verified course material."""
    return get_path_service().get_workspace_dir() / "course-practice"


def _normalise_answer(value: object) -> str:
    """Case-insensitive, whitespace-collapsed comparison form."""
    return " ".join(str(value or "").split()).casefold()


def _term_pattern(term: str) -> re.Pattern[str]:
    """Find a term in a quote, with word edges only where words have edges.

    A latin term must not match inside a longer word (``left`` in ``leftmost``);
    a CJK term is matched as written because Chinese has no such boundary.
    """
    escaped = re.escape(term)
    if term and term[0].isascii() and term[0].isalnum():
        return re.compile(rf"(?<![0-9A-Za-z]){escaped}(?![0-9A-Za-z])", re.IGNORECASE)
    return re.compile(escaped, re.IGNORECASE)


def _surface_in(quote: str, candidate: str) -> str:
    """The term as it actually appears in the quote, or an empty string."""
    term = " ".join(str(candidate or "").split())
    if len(term) < 2 or not quote:
        return ""
    match = _term_pattern(term).search(quote)
    return match.group(0) if match else ""


def _is_usable_term(surface: str, quote: str) -> bool:
    if len(surface) < 2 or not any(char.isalnum() or char.isalpha() for char in surface):
        return False
    # Blanking a term that is the whole quote leaves no context to read.
    return len(quote.strip()) - len(surface) >= 8


def _cloze_terms(point, quote: str) -> list[str]:
    """Key terms to blank, deterministically ordered.

    The analyser's own terms (``point.terms``) come first because they were
    chosen as the sentence's named ideas. When it found none — ordinary Chinese
    prose rarely has quoted terms — the analyser's token set is used instead, so
    there is still one tokenizer and not a second copy in this module.
    """
    found: list[str] = []
    seen: set[str] = set()

    def add(surface: str) -> None:
        key = surface.casefold()
        if not surface or key in seen or not _is_usable_term(surface, quote):
            return
        # The title is echoed by the recall card, so a term it contains would be
        # readable there before the cloze card is answered.
        if key in point.title.casefold():
            return
        seen.add(key)
        found.append(surface)

    for term in point.terms:
        add(_surface_in(quote, term))
    for token in sorted(token_set(quote)):
        add(_surface_in(quote, token))

    def rank(surface: str) -> tuple[int, int, int, str]:
        key = surface.casefold()
        in_title = 0 if key in point.title.casefold() else 1
        position = quote.casefold().find(key)
        return (in_title, -len(surface), position, key)

    return sorted(found, key=rank)[:MAX_CLOZE_ITEMS]


def _mask(quote: str, term: str) -> str:
    """Replace every occurrence of the term, keeping the rest of the quote."""
    return _term_pattern(term).sub("____", quote)


def _citation(material_id: str, version: str, page: int, quote: str) -> dict[str, object]:
    return {
        "material_id": material_id,
        "version": version,
        "page": page,
        "quote": quote,
    }


def _public_set(payload: dict[str, object]) -> dict[str, object]:
    """The set as it may leave the server before an attempt exists.

    Neither the answer nor the citation quote is included: a cloze quote
    literally contains the missing term, and a recall quote is the passage the
    student is asked to reproduce. Both are released by ``record_attempt`` (or
    by an explicit ``reveal``) and never by the issued card.
    """
    out = dict(payload)
    source = payload.get("source")
    if isinstance(source, dict):
        out["source"] = {key: value for key, value in source.items() if key != "quote"}
    items: list[dict[str, object]] = []
    for item in payload.get("items") or []:
        row = {key: value for key, value in item.items() if key not in {"answer", "numeric_spec"}}
        citation = item.get("citation")
        if isinstance(citation, dict):
            row["citation"] = {key: value for key, value in citation.items() if key != "quote"}
        items.append(row)
    out["items"] = items
    return out


def _public_attempt(row: dict[str, object], *, replayed: bool = False) -> dict[str, object]:
    """One graded submission, including what the card was hiding."""
    outcome = {
        "point_id": str(row.get("point_id") or ""),
        "item_id": str(row.get("item_id") or ""),
        "verdict": str(row.get("verdict") or ""),
        "matched_answer": row.get("matched_answer"),
        "expected": str(row.get("expected") or ""),
        "attempt_at": str(row.get("attempt_at") or ""),
        "mastery_evidence": bool(row.get("mastery_evidence")),
        "independent": bool(row.get("independent")),
        "assisted": bool(row.get("assisted")),
        "assistance": row.get("assistance"),
        "material_id": str(row.get("material_id") or ""),
        "version": str(row.get("version") or ""),
        "citation": dict(row.get("citation") or {}),
        "review": bool(row.get("review")),
        "review_id": row.get("review_id"),
        "supersedes": row.get("supersedes") or None,
        "replayed": replayed,
    }
    for key in ("verification", "mistake_reason"):
        if row.get(key) is not None:
            outcome[key] = row[key]
    return outcome


@dataclass(slots=True)
class _PointContext:
    """The page location and quote a card is allowed to be copied from."""

    page: int
    page_kind: str
    quote: str
    complete_numeric_line: bool = False


class CoursePracticeStore:
    """Practice cards and attempt history for one account's workspace."""

    def __init__(
        self,
        root: Path | None = None,
        *,
        material_service: CourseMaterialService | None = None,
    ) -> None:
        self.root = Path(root).resolve() if root is not None else _default_root()
        # Resolved lazily so a test (or a workspace switch) that resets the
        # material singleton is picked up instead of keeping a stale one.
        self._material_service = material_service

    @property
    def materials(self) -> CourseMaterialService:
        return self._material_service or get_course_material_service()

    # -- paths ------------------------------------------------------------

    def _course_dir(self, course_id: str) -> Path:
        return self.root / sanitise_segment(course_id, fallback="course", limit=48)

    def attempts_file(self, course_id: str) -> Path:
        return self._course_dir(course_id) / "attempts.jsonl"

    def reveals_file(self, course_id: str) -> Path:
        """Where "I asked to see it" is recorded, before the answer is shown."""
        return self._course_dir(course_id) / "reveals.jsonl"

    def retired(self, course_id: str) -> bool:
        """Whether this course's learning data was deleted for this account.

        Same contract as the courseware store: a course the student deleted is
        treated as absent, so a retry of an old page cannot write an attempt
        log back into a directory that was removed on purpose.
        """
        key = f"{self.root}:{course_id}"
        with _RETIRED_LOCK:
            if key in _RETIRED:
                return True
        try:
            from deeptutor.services.learning_data import course_tombstoned
        except Exception:  # pragma: no cover - import cycle guard
            return False
        return course_tombstoned(course_id, self.root.parent)

    # -- generation -------------------------------------------------------

    def build_practice_set(
        self, course_id: str, point_id: str, *, material_id: str | None = None
    ) -> dict[str, object]:
        """Cards for one point, or an empty set when the evidence is stale.

        The returned items carry the prompt, the page reference and the version
        they were cut from, but never the answer or the source quote: those are
        released only after a submission or an explicit reveal.
        """
        material, point = self._locate(course_id, point_id, material_id)
        context = self._verified_context(course_id, material, point)
        if context is None:
            return _public_set(self._stale_set(material, point))
        return _public_set(self._set_payload(material, point, context))

    def _set_payload(self, material, point, context: _PointContext) -> dict[str, object]:
        """The full set, answers included — internal until an attempt exists."""
        quote = context.quote
        citation = _citation(material.id, material.version, context.page, quote)
        numeric = _NUMERIC_EVIDENCE.fullmatch(quote.strip())
        if numeric and context.complete_numeric_line and is_stem_space(material.course_id):
            label = numeric["label"].strip()
            unit = numeric["unit"]
            value = numeric["value"]
            tolerance = numeric["tolerance"]
            prompt = f'Fill in the numeric value from the original passage: "{label} = ____".'
            if unit:
                prompt += " Include a compatible unit."
            # Other cards from this same line would reveal the numeric answer.
            return {
                "point_id": point.id,
                "material_id": material.id,
                "title": label,
                "page": context.page,
                "page_kind": context.page_kind,
                "source": {
                    "filename": material.filename,
                    "version": material.version,
                    "quote": quote,
                },
                "items": [
                    {
                        "item_id": stable_id("pi", point.id, KIND_NUMERIC, "0"),
                        "kind": KIND_NUMERIC,
                        "prompt": prompt,
                        "answer": f"{value} {unit}" if unit else value,
                        "citation": dict(citation),
                        "grading": GRADING_NUMERIC,
                        "requires_unit": bool(unit),
                        "tolerance": " ".join(part for part in (tolerance, unit) if part)
                        if tolerance
                        else None,
                        "numeric_spec": {
                            "expression": value.replace("−", "-"),
                            "unit": unit,
                            "absolute_tolerance": tolerance or "0",
                        },
                    }
                ],
            }
        terms = _cloze_terms(point, quote)
        items: list[dict[str, object]] = [
            {
                "item_id": stable_id("pi", point.id, KIND_RECALL, "0"),
                "kind": KIND_RECALL,
                "prompt": (
                    f'Explain the idea behind "{point.title}" from memory. '
                    f"Reference: {material.filename}, "
                    f"{unit_label(context.page_kind, context.page)}."
                ),
                "answer": quote,
                "citation": dict(citation),
                "grading": GRADING_NEEDS_REVIEW,
            }
        ]
        for index, term in enumerate(terms):
            masked = _mask(quote, term)
            if masked == quote:
                continue
            items.append(
                {
                    "item_id": stable_id("pi", point.id, KIND_CLOZE, str(index + 1)),
                    "kind": KIND_CLOZE,
                    "prompt": f'Fill in the missing term from the original passage: "{masked}"',
                    "answer": term,
                    "citation": dict(citation),
                    "grading": GRADING_EXACT,
                }
            )
        return {
            "point_id": point.id,
            "material_id": material.id,
            "title": point.title,
            "page": context.page,
            "page_kind": context.page_kind,
            "source": {
                "filename": material.filename,
                "version": material.version,
                "quote": quote,
            },
            "items": items[:MAX_ITEMS],
        }

    def _locate(self, course_id: str, point_id: str, material_id: str | None) -> tuple[Any, Any]:
        """The material and point, or ``PracticeError('unknown_point')``."""
        if material_id:
            try:
                material = self.materials.get_material(course_id, material_id)
            except MaterialNotFoundError as exc:
                raise PracticeError("unknown_point") from exc
            point = next((item for item in material.knowledge_points if item.id == point_id), None)
            if point is None:
                raise PracticeError("unknown_point")
            return material, point
        try:
            return self.materials.find_point(course_id, point_id)
        except MaterialNotFoundError as exc:
            raise PracticeError("unknown_point") from exc

    def _verified_context(self, course_id: str, material, point) -> _PointContext | None:
        """Copy the quote out of the stored page again, or report it as stale."""
        if material.status not in READABLE_MATERIALS or not point.evidence:
            return None
        evidence = point.evidence[0]
        try:
            view = self.materials.read_evidence(course_id, point.id, material_id=material.id)
        except MaterialNotFoundError:
            return None
        if view.get("stale") or view.get("reason") != "ok":
            return None
        quote = str(view.get("quote") or "")
        try:
            page = int(view.get("page") or evidence.page or point.page)
        except (TypeError, ValueError):
            return None
        if not quote:
            return None
        try:
            stored = self.materials.page_text(course_id, material.id, page)
        except MaterialNotFoundError:
            return None
        page_row = stored.get("page") if isinstance(stored, dict) else None
        page_text = str(page_row.get("text") or "") if isinstance(page_row, dict) else ""
        # Belt and braces over ``read_evidence``: the card must be copied from
        # text that is still stored on that page, never from a summary field.
        if not page_text or quote not in page_text:
            return None
        # A pre-upgrade point may contain only the integer part of a decimal.
        # Numeric grading requires the whole original line, including its units.
        before = page_text[: evidence.start].rsplit("\n", 1)[-1]
        after = page_text[evidence.end :].split("\n", 1)[0]
        complete_numeric_line = (
            not before.strip()
            and not after.strip()
            and len(quote) <= MAX_QUOTE_CHARS
            and not bool(page_row.get("ocr"))
            and page_row.get("reason") != REASON_FORMULA_TEXT_INCOMPLETE
        )
        page_kind = getattr(material, "page_kind", "page") or "page"
        return _PointContext(
            page=page,
            page_kind=page_kind,
            quote=quote[:MAX_QUOTE_CHARS],
            complete_numeric_line=complete_numeric_line,
        )

    @staticmethod
    def _stale_set(material, point) -> dict[str, object]:
        page_kind = getattr(material, "page_kind", "page") or "page"
        return {
            "point_id": point.id,
            "material_id": material.id,
            "title": point.title,
            "page": point.page,
            "page_kind": page_kind,
            "source": {
                "filename": material.filename,
                "version": material.version,
                "quote": "",
            },
            "items": [],
            "reason": "stale_evidence",
        }

    # -- grading ----------------------------------------------------------

    @staticmethod
    def _require_current(practice: dict[str, object], material_id: str, version: str) -> None:
        """Refuse a submission that is not for the version on screen now.

        The item ids are stable across a re-upload, so an id alone cannot tell
        a card cut from the old text apart from the same card cut from the new
        one. The version the card was issued with is therefore part of the
        request, and a mismatch is ``stale_item``: the student is asked to
        refresh the cards instead of being graded against text they never saw.
        """
        if not material_id or not version:
            raise PracticeError("stale_item")
        if str(practice.get("material_id") or "") != material_id:
            raise PracticeError("stale_item")
        source = practice.get("source")
        current = str(source.get("version") or "") if isinstance(source, dict) else ""
        if current != version:
            raise PracticeError("stale_item")

    def _assistance(
        self,
        course_id: str,
        point_id: str,
        item_id: str,
        material_id: str,
        version: str,
    ) -> str | None:
        """The strongest reveal recorded for this card before it was answered.

        Only events bound to the same material version count: a reveal on the
        previous upload says nothing about the text in front of the student now.
        """
        mode: str | None = None
        for row in self._read_log(self.reveals_file(course_id)):
            if (
                str(row.get("point_id") or "") != point_id
                or str(row.get("item_id") or "") != item_id
                or str(row.get("material_id") or "") != material_id
                or str(row.get("version") or "") != version
            ):
                continue
            if str(row.get("mode") or "") == ASSIST_MODE_ANSWER:
                return ASSIST_MODE_ANSWER
            mode = str(row.get("mode") or "") or ASSIST_MODE_HINT
        return mode

    def reveal_item(
        self, course_id: str, point_id: str, payload: dict[str, object]
    ) -> dict[str, object]:
        """Record that the student asked to see the card, then show it.

        The event is written before the answer leaves the server. That ordering
        is the whole point: a submission that follows cannot later be mistaken
        for independent work, and a reveal that failed to persist cannot leak
        an answer the log does not know about.
        """
        if self.retired(course_id):
            raise PracticeError("retired_course")
        item_id = str(payload.get("item_id") or "").strip()
        if not item_id:
            raise PracticeError("invalid_attempt")
        material_id = str(payload.get("material_id") or "").strip()
        version = str(payload.get("version") or "").strip()
        mode = str(payload.get("mode") or ASSIST_MODE_ANSWER).strip()
        if mode not in ASSIST_MODES:
            raise PracticeError("invalid_reveal")

        material, point = self._locate(course_id, point_id, material_id or None)
        context = self._verified_context(course_id, material, point)
        if context is None:
            raise PracticeError("stale_item")
        practice = self._set_payload(material, point, context)
        self._require_current(practice, material_id, version)
        item = next((row for row in practice["items"] if row["item_id"] == item_id), None)
        if item is None:
            raise PracticeError("unknown_item")

        revealed_at = _now_iso()
        event: dict[str, object] = {
            "point_id": point_id,
            "item_id": item_id,
            "material_id": material_id,
            "version": version,
            "mode": mode,
            "revealed_at": revealed_at,
        }
        self._append_event(self.reveals_file(course_id), event)

        answer = str(item["answer"])
        result: dict[str, object] = {
            **event,
            "citation": dict(item["citation"]),
        }
        if mode == ASSIST_MODE_ANSWER:
            result["answer"] = answer
        else:
            # A hint is a nudge, not the term: the first character and the
            # length, both already visible in the masked prompt's shape.
            result["hint"] = {
                "first": answer[:1],
                "length": len(" ".join(answer.split())),
            }
        return result

    def record_attempt(
        self, course_id: str, point_id: str, payload: dict[str, object]
    ) -> dict[str, object]:
        """Grade one submission against the exact card version it names."""
        if self.retired(course_id):
            raise PracticeError("retired_course")
        item_id = str(payload.get("item_id") or "").strip()
        if not item_id:
            raise PracticeError("invalid_attempt")
        answer = str(payload.get("answer") or "")
        attempt_id = str(payload.get("attempt_id") or "").strip()
        retry_of = str(payload.get("retry_of") or "").strip()
        if attempt_id:
            # A retried request replays its first receipt instead of appending a
            # second row; the client can retry a timeout without inventing a
            # second attempt.
            for row in self.list_attempts(course_id, point_id):
                if str(row.get("attempt_id") or "") == attempt_id:
                    return _public_attempt(row, replayed=True)

        material_id = str(payload.get("material_id") or "").strip()
        version = str(payload.get("version") or "").strip()
        material, point = self._locate(course_id, point_id, material_id or None)
        context = self._verified_context(course_id, material, point)
        if context is None:
            # The file moved after the cards were issued: nothing here can be
            # graded against the text the student actually read.
            raise PracticeError("stale_item")
        practice = self._set_payload(material, point, context)
        self._require_current(practice, material_id, version)
        item = next((row for row in practice["items"] if row["item_id"] == item_id), None)
        if item is None:
            # Either the id was never issued or the evidence changed since the
            # card was rendered. Both mean "cannot grade what is not there".
            raise PracticeError("unknown_item")

        expected = str(item["answer"])
        verdict = GRADING_NEEDS_REVIEW
        matched_answer: str | None = None
        verification = None
        mistake_reason = None
        if item["kind"] == KIND_CLOZE:
            normalised = _normalise_answer(answer)
            if normalised and normalised == _normalise_answer(expected):
                verdict = "correct"
                # What the student wrote, in the form the comparison used.
                matched_answer = normalised
            else:
                verdict = "incorrect"
        elif item["kind"] == KIND_NUMERIC:
            spec = item["numeric_spec"]
            checked = grade_numeric_answer(
                answer,
                spec["expression"],
                unit=spec["unit"],
                absolute_tolerance=spec["absolute_tolerance"],
            )
            latest_material, latest_point = self._locate(course_id, point_id, material_id)
            if (
                latest_material.version != version
                or self._verified_context(course_id, latest_material, latest_point) is None
            ):
                raise PracticeError("stale_item")
            verification = checked.model_dump(exclude_none=True)
            if checked.status == "verified" and checked.equivalent is not None:
                verdict = "correct" if checked.equivalent else "incorrect"
            if checked.reason == "incompatible_units":
                mistake_reason = "unit"
        with study_data_lock(self.root.parent):
            if self.retired(course_id):
                raise PracticeError("retired_course")
            assistance = self._assistance(course_id, point_id, item_id, material_id, version)
            if retry_of:
                earlier = next(
                    (
                        row
                        for row in self.list_attempts(course_id, point_id)
                        if row.get("attempt_id") == retry_of
                        and row.get("item_id") == item_id
                        and row.get("material_id") == material_id
                        and row.get("version") == version
                    ),
                    None,
                )
                if earlier is None:
                    raise PracticeError("unknown_attempt")
                # The previous result already showed the answer to this item.
                assistance = "answer"
            # A recall answer is the student's own prose. Without a model there is
            # no defensible way to call it right, so it stays needs_review.
            #
            # "Independent" is a statement about the record, not about the student:
            # no answer or hint was handed over for this card and version before
            # this submission, and the objective grader produced the verdict. A
            # revealed card keeps its history but can never become mastery evidence.
            independent = assistance is None and verdict in MEASURED_VERDICTS
            mastery = independent and verdict == "correct"

            attempt_at = _now_iso()
            record: dict[str, object] = {
                "point_id": point_id,
                "item_id": item_id,
                "verdict": verdict,
                "matched_answer": matched_answer,
                "expected": expected,
                "attempt_at": attempt_at,
                "mastery_evidence": mastery,
                "independent": independent,
                "assisted": assistance is not None,
                "assistance": assistance,
                "material_id": material_id,
                "version": version,
                "kind": str(item["kind"]),
                "citation": dict(item["citation"]),
                # Kept for a teacher/parent review of a needs_review card; it is
                # the student's own answer in the student's own workspace.
                "answer": answer[:MAX_ATTEMPT_ANSWER_CHARS],
                "attempt_id": attempt_id,
                "verification": verification,
                "mistake_reason": mistake_reason,
            }
            if retry_of:
                record["retry_of"] = retry_of
            previous = self._append_event(
                self.attempts_file(course_id), record, replay_key="attempt_id"
            )
            return _public_attempt(previous or record, replayed=previous is not None)

    def record_review(
        self, course_id: str, point_id: str, payload: dict[str, object]
    ) -> dict[str, object]:
        """Resolve one ``needs_review`` submission with a definitive verdict.

        A review is a new log row that supersedes the queued attempt rather
        than an edit of it — the attempt log stays append-only and the original
        answer stays readable. The review resolves the verdict and preserves
        whether the original work used a hint or a revealed answer.
        """
        with study_data_lock(self.root.parent):
            if self.retired(course_id):
                raise PracticeError("retired_course")
            item_id = str(payload.get("item_id") or "").strip()
            verdict = str(payload.get("verdict") or "")
            if not item_id or verdict not in MEASURED_VERDICTS:
                raise PracticeError("invalid_review")
            material_id = str(payload.get("material_id") or "").strip()
            material, point = self._locate(course_id, point_id, material_id or None)
            rows = self.list_attempts(course_id, point_id)
            review_id = str(payload.get("review_id") or "").strip()
            if review_id:
                # Same retry contract as record_attempt: a repeated request replays
                # its first receipt instead of grading the card a second time.
                for row in rows:
                    if str(row.get("review_id") or "") == review_id:
                        return _public_attempt(row, replayed=True)
            latest = next(
                (row for row in reversed(rows) if str(row.get("item_id") or "") == item_id),
                None,
            )
            if latest is None:
                raise PracticeError("unknown_attempt")
            if str(latest.get("verdict") or "") != GRADING_NEEDS_REVIEW:
                raise PracticeError("invalid_review")
            if latest.get("version") and (
                latest.get("material_id") != material.id
                or latest["version"] != material.version
                or self._verified_context(course_id, material, point) is None
            ):
                raise PracticeError("stale_item")

            independent = not bool(latest.get("assisted") or latest.get("assistance"))
            record: dict[str, object] = {
                "point_id": point_id,
                "item_id": item_id,
                "verdict": verdict,
                "matched_answer": latest.get("matched_answer"),
                "expected": str(latest.get("expected") or ""),
                "attempt_at": _now_iso(),
                "mastery_evidence": independent and verdict == "correct",
                "independent": independent,
                "assisted": not independent,
                "assistance": latest.get("assistance"),
                "material_id": str(latest.get("material_id") or ""),
                "version": str(latest.get("version") or ""),
                "kind": str(latest.get("kind") or ""),
                "citation": dict(latest.get("citation") or {}),
                "answer": str(latest.get("answer") or ""),
                "attempt_id": "",
                "review": True,
                "review_id": review_id,
                "supersedes": {
                    "item_id": item_id,
                    "attempt_at": str(latest.get("attempt_at") or ""),
                },
            }
            previous = self._append_event(
                self.attempts_file(course_id), record, replay_key="review_id"
            )
            return _public_attempt(previous or record, replayed=previous is not None)

    def _append_event(
        self, path: Path, record: dict[str, object], *, replay_key: str | None = None
    ) -> dict[str, object] | None:
        """One JSON object, one line, one atomic append (no rewrite of history)."""
        payload = (json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
        with study_data_lock(self.root.parent), _append_lock_for(path):
            if replay_key and record.get(replay_key):
                for old in self._read_log(path):
                    if old.get(replay_key) == record[replay_key] and old.get(
                        "point_id"
                    ) == record.get("point_id"):
                        return old
            path.parent.mkdir(parents=True, exist_ok=True)
            descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                view = memoryview(payload)
                while view:
                    written = os.write(descriptor, view)
                    if written <= 0:  # pragma: no cover - defensive
                        raise OSError("could not append the event")
                    view = view[written:]
                os.fsync(descriptor)
            finally:
                os.close(descriptor)
        return None

    @staticmethod
    def _read_log(path: Path) -> list[dict[str, object]]:
        """Read an append-only log, skipping lines that cannot be trusted."""
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            return []
        rows: list[dict[str, object]] = []
        for line in lines:
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(row, dict):
                rows.append(row)
        return rows

    def list_attempts(self, course_id: str, point_id: str | None = None) -> list[dict[str, object]]:
        """Read the append-only log back, skipping lines that cannot be trusted."""
        rows = self._read_log(self.attempts_file(course_id))
        if point_id:
            return [row for row in rows if str(row.get("point_id") or "") == point_id]
        return rows


_STORES: dict[Path, CoursePracticeStore] = {}
_STORE_LOCK = threading.Lock()


def get_course_practice_store() -> CoursePracticeStore:
    root = _default_root().resolve()
    with _STORE_LOCK:
        store = _STORES.get(root)
        if store is None:
            store = _STORES[root] = CoursePracticeStore(root=root)
        return store


def reset_course_practice_store() -> None:
    """Drop the cached store (tests and workspace switches use this)."""
    with _STORE_LOCK:
        _STORES.clear()


def build_practice_set(
    course_id: str, point_id: str, *, material_id: str | None = None
) -> dict[str, object]:
    """Practice cards for one knowledge point, built from its stored evidence."""
    return get_course_practice_store().build_practice_set(
        course_id, point_id, material_id=material_id
    )


def record_attempt(course_id: str, point_id: str, payload: dict[str, object]) -> dict[str, object]:
    """Grade and persist one submission for a card issued from this point."""
    return get_course_practice_store().record_attempt(course_id, point_id, payload)


def reveal_item(course_id: str, point_id: str, payload: dict[str, object]) -> dict[str, object]:
    """Record an explicit reveal, then return what the card was hiding."""
    return get_course_practice_store().reveal_item(course_id, point_id, payload)


def record_review(course_id: str, point_id: str, payload: dict[str, object]) -> dict[str, object]:
    """Resolve one needs_review submission with a definitive verdict."""
    return get_course_practice_store().record_review(course_id, point_id, payload)


def list_attempts(course_id: str, point_id: str | None = None) -> list[dict[str, object]]:
    """Attempts recorded for this course, optionally narrowed to one point."""
    return get_course_practice_store().list_attempts(course_id, point_id)


__all__ = [
    "CoursePracticeStore",
    "GRADING_EXACT",
    "GRADING_NEEDS_REVIEW",
    "KIND_CLOZE",
    "KIND_RECALL",
    "MAX_ITEMS",
    "PracticeError",
    "build_practice_set",
    "get_course_practice_store",
    "list_attempts",
    "record_attempt",
    "record_review",
    "reset_course_practice_store",
    "reveal_item",
]
