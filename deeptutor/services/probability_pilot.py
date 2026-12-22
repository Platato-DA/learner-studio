"""Local, versioned probability tutorial pilot.

This is an additive surface: it owns one directory (``probability-pilot/``)
inside the selected workspace and never edits the canvas, courses, notes or
the old practice log.  Three rules shape it:

* no model is called — questions come from the reviewed bank in
  :mod:`deeptutor.services.probability_pilot_bank`, grades use stable option identities, and the fixed teaching branch for the built-in example is
  identified as such;
* evidence is checked against the material page text stored for the current
  version, and a quote is either copied from that page or reported as
  unavailable/stale rather than invented;
* observable learning states (``unverified``, ``assisted_complete``,
  ``independent_complete``, ``delayed_retained``, ``needs_review``) are derived
  from the recorded attempt facts on every read, so a dispute or a revoked
  judgement cannot leave a stale mastery label behind.

The service accepts an injectable clock (``now``) so tests can construct
"next day" scenarios without changing the system clock.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import re
import threading
from typing import Any, Callable

from deeptutor.services.course_materials import (
    CourseMaterialService,
    MaterialNotFoundError,
    get_course_material_service,
)
from deeptutor.services.course_materials.types import (
    MATERIAL_PARTIAL,
    MATERIAL_READY,
    PageRecord,
    sanitise_segment,
)
from deeptutor.services.courses import (
    CourseNotFoundError,
    CourseService,
    get_course_service,
)
from deeptutor.services.file_io import atomic_write_json
from deeptutor.services.path_service import get_path_service
from deeptutor.services.probability_pilot_bank import (
    CONCEPT_IDS,
    CONCEPTS,
    DEMO_CONCEPT_ID,
    GROUPS_BY_ID,
    Followup,
    PilotGroup,
    PilotQuestion,
    groups_for_concept,
    question_by_id,
)
from deeptutor.services.probability_pilot_english import ENGLISH
from deeptutor.services.probability_pilot_evidence import find_support, is_probability_material
from deeptutor.services.probability_pilot_items import (
    BANK_VERSION,
    bank_item,
    choice_id,
    english_item,
    new_orders,
    order_for,
    present_item,
    reset_input,
    retired,
)
from deeptutor.services.study_backup.locking import study_data_lock

PILOT_DIR = "probability-pilot"
#: A course opt-in signal for this local probability pilot. The built-in
#: probability example matches by both its name and its registered slot; a
#: learner's probability course/handout names itself explicitly. An arbitrary
#: paper that merely mentions a probability formula is not a pilot course.
_PILOT_NEGATION = re.compile(
    r"(?:非|不是|并非|不含|不涉及|无关|不讲|不学|不属于)\s*概率|与\s*概率(?:论)?\s*无关|"
    r"(?:^|[^a-z0-9])(?:not\s+(?:a\s+)?|non\s*|no\s+|without\s+)probability(?![a-z0-9])",
    re.IGNORECASE,
)
_PILOT_COURSE_SIGNAL = re.compile(
    r"概率(?:论|课程|课件|讲义|基础|入门|教程|与统计)|"
    r"^(?:intro(?:duction)? to |(?:applied|basic|elementary|advanced) )?probability$|"
    r"(?:^|[^a-z0-9])probability\s+(?:theory|course|handout|lectures?|notes|"
    r"basics|class|(?:and|&) statistics|\d+)(?![a-z0-9])",
    re.IGNORECASE,
)


def _pilot_title(title: str) -> str:
    """Use the same word and filename boundaries as probabilityPilotEligible."""
    return re.sub(r"[\s_.-]+", " ", re.sub(r"\.[a-zA-Z]{2,5}$", "", title)).strip()


_PILOT_NOT_ELIGIBLE = "probability_pilot_not_eligible"
#: The day boundary for a delayed re-check.  Measured in UTC seconds.
DELAYED_SECONDS = 24 * 60 * 60
MAX_DRAFT_CHARS = 2000
READABLE_MATERIALS = frozenset({MATERIAL_READY, MATERIAL_PARTIAL})
ENV_FLAG = "LEARNER_STUDIO_PROBABILITY_PILOT"

STATUS_UNVERIFIED = "unverified"
STATUS_ASSISTED = "assisted_complete"
STATUS_INDEPENDENT = "independent_complete"
STATUS_DELAYED = "delayed_retained"
STATUS_NEEDS_REVIEW = "needs_review"
STATUS_DISPUTED = "disputed"
STATUS_REVOKED = "revoked"
STATUS_NOT_SCORED = "not_scored"
STATUS_CORRECTION = "correction"

ASSIST_NONE = None
ASSIST_HINT = "hint"
ASSIST_ANSWER = "answer"

UNSURE_ANSWER = "uncertain"


class PilotError(Exception):
    """A refusal with a stable machine code for the router."""

    def __init__(self, code: str, *, extra: dict[str, object] | None = None) -> None:
        self.code = str(code)
        self.extra = dict(extra or {})
        super().__init__(self.code)


def pilot_enabled() -> bool:
    value = os.environ.get(ENV_FLAG)
    if value is None:
        return True
    return value.strip().lower() not in {"0", "false", "off", "no"}


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).isoformat()


def _default_root() -> Path:
    return get_path_service().get_workspace_dir() / PILOT_DIR


def _assistance_rank(mode: str | None) -> int:
    return {None: 0, ASSIST_HINT: 1, ASSIST_ANSWER: 2}.get(mode, 0)


def _stronger_assistance(first: str | None, second: str | None) -> str | None:
    return first if _assistance_rank(first) >= _assistance_rank(second) else second


class ProbabilityPilotStore:
    """Pilot state and deterministic grading for one workspace directory."""

    def __init__(
        self,
        root: Path | None = None,
        *,
        materials: CourseMaterialService | None = None,
        courses: CourseService | None = None,
        sample_spaces: Any = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        self.root = Path(root).resolve() if root is not None else _default_root().resolve()
        self._materials = materials
        self._courses = courses
        self._sample_spaces = sample_spaces
        self._now = now or _utcnow
        self._lock = threading.RLock()

    # -- dependencies -----------------------------------------------------

    @property
    def materials(self) -> CourseMaterialService:
        return self._materials or get_course_material_service()

    @property
    def courses(self) -> CourseService:
        return self._courses or get_course_service()

    @property
    def sample_spaces(self) -> Any:
        if self._sample_spaces is None:
            from deeptutor.services.sample_course import get_sample_space_service

            self._sample_spaces = get_sample_space_service()
        return self._sample_spaces

    def _now_dt(self) -> datetime:
        moment = self._now()
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=timezone.utc)
        return moment.astimezone(timezone.utc)

    # -- storage ----------------------------------------------------------

    def _course_dir(self, course_id: str) -> Path:
        return self.root / sanitise_segment(course_id, fallback="course", limit=48)

    def _doc_path(self, course_id: str, concept_id: str) -> Path:
        return self._course_dir(course_id) / f"{concept_id}.json"

    def _cleared_path(self, course_id: str) -> Path:
        return self._course_dir(course_id) / "cleared.json"

    def _empty_doc(self, course_id: str, concept_id: str) -> dict[str, Any]:
        return {
            "version": 1,
            "course_id": course_id,
            "concept_id": concept_id,
            "active": None,
            "attempts": [],
            "reveals": [],
        }

    def _load_doc(self, course_id: str, concept_id: str) -> dict[str, Any]:
        path = self._doc_path(course_id, concept_id)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return self._empty_doc(course_id, concept_id)
        except (OSError, ValueError) as exc:
            raise PilotError("state_unreadable") from exc
        if (
            not isinstance(raw, dict)
            or raw.get("version") != 1
            or raw.get("course_id") != course_id
            or raw.get("concept_id") != concept_id
            or not isinstance(raw.get("attempts"), list)
            or not isinstance(raw.get("reveals"), list)
        ):
            raise PilotError("state_unreadable")
        return raw

    def _save_doc(self, doc: dict[str, Any]) -> None:
        atomic_write_json(self._doc_path(str(doc["course_id"]), str(doc["concept_id"])), doc)

    def _cleared_rounds(self, course_id: str) -> set[str]:
        try:
            raw = json.loads(self._cleared_path(course_id).read_text(encoding="utf-8"))
        except FileNotFoundError:
            return set()
        except (OSError, ValueError):
            return set()
        rounds = raw.get("cleared_rounds") if isinstance(raw, dict) else None
        return {str(item) for item in rounds} if isinstance(rounds, list) else set()

    def _require_round_open(self, course_id: str, round_id: str) -> None:
        if round_id and round_id in self._cleared_rounds(course_id):
            raise PilotError("retired_round")

    # -- course / material / mode ----------------------------------------

    def _load_course(self, course_id: str) -> Any:
        try:
            course = self.courses.get(course_id)
        except (CourseNotFoundError, ValueError) as exc:
            raise PilotError("unknown_course") from exc
        if not self._pilot_eligible(course):
            raise PilotError(_PILOT_NOT_ELIGIBLE)
        return course

    def _pilot_eligible(self, course: Any) -> bool:
        """Only the built-in probability example or a course that names itself
        as probability teaching may use this local pilot.

        Material content alone is not eligibility: an English paper or another
        subject can contain a conditional-probability formula and still be an
        ordinary course page. The learner opts in through the course or
        handout title, or through the built-in example registration.
        """
        try:
            registered = self.sample_spaces.catalog()
        except Exception:
            registered = []
        if any(
            str(row.get("key") or "") == "probability"
            and str(row.get("course_id") or "") == str(getattr(course, "id", ""))
            for row in registered
            if isinstance(row, dict)
        ):
            return True
        title = _pilot_title(course.name)
        if course.subject_family == "humanities" or _PILOT_NEGATION.search(title):
            return False
        if _PILOT_COURSE_SIGNAL.search(title):
            return True
        try:
            materials = self.materials.list_materials(course.id)
        except Exception:
            return False
        for material in materials:
            filename = _pilot_title(material.filename)
            if not _PILOT_NEGATION.search(filename) and _PILOT_COURSE_SIGNAL.search(filename):
                return True
        return False

    def _resolve_material(self, course_id: str, material_id: str | None) -> Any | None:
        """Never silently substitute another source for an explicit selection."""
        if material_id:
            try:
                return self.materials.get_material(course_id, material_id)
            except MaterialNotFoundError as exc:
                raise PilotError("source_deleted") from exc
        materials = self.materials.list_materials(course_id)
        return materials[0] if len(materials) == 1 else None

    @staticmethod
    def _select_material(doc: dict[str, Any], material_id: str | None) -> None:
        """Keep a resumable position per handout, sharing only course-level facts."""
        current = doc.get("active")
        if not material_id or (current and current.get("material_id") == material_id):
            return
        saved = doc.setdefault("other_materials", {})
        if current:
            saved[current["material_id"]] = current
        doc["active"] = saved.pop(material_id, None)

    def _material_for_round(
        self, course_id: str, doc: dict[str, Any], round_id: str, material_id: str | None
    ) -> Any:
        current = doc.get("active") or {}
        if current.get("round_id") != round_id:
            for saved in doc.get("other_materials", {}).values():
                if saved.get("round_id") == round_id:
                    self._select_material(doc, saved["material_id"])
                    current = saved
                    break
        if current.get("round_id") != round_id:
            raise PilotError("stale_round" if current else "no_active_round")
        if material_id and current.get("material_id") != material_id:
            raise PilotError("stale_version")
        return self._current_material_for_mutation(
            course_id, material_id or current.get("material_id")
        )

    def _mode_for(self, course_id: str, material: Any | None) -> str:
        if material and self.sample_spaces.is_original_material("probability", course_id, material):
            return "sample"
        return "material"

    @staticmethod
    def _validate_concept(concept_id: str) -> str:
        if concept_id not in CONCEPT_IDS:
            raise PilotError("invalid_concept")
        return concept_id

    # -- question helpers -------------------------------------------------

    @staticmethod
    def _seen(doc: dict[str, Any]) -> set[str]:
        # A revoked answer, an abandoned question and an explicit reveal all
        # remain observations. A new shuffle/version does not make them fresh.
        seen = set(doc.get("seen", []))
        for key in ("attempts", "reveals"):
            seen.update(row["item_id"] for row in doc.get(key, []) if row.get("item_id"))
        for position in [doc.get("active"), *doc.get("other_materials", {}).values()]:
            if position:
                seen.update(position.get("used_items", []))
                if position.get("item_id"):
                    seen.add(position["item_id"])
        return seen

    def _pick_group(self, doc: dict[str, Any], concept_id: str) -> PilotGroup:
        groups = groups_for_concept(concept_id)
        completed = {row["group_id"] for row in self._valid_independent_attempts(doc)}
        fresh = [group for group in groups if self._pick_new_item(doc, group)]
        for group in fresh:
            if group.id not in completed:
                return group
        current = (doc.get("active") or {}).get("group_id")
        return next((group for group in fresh if group.id != current), (fresh or groups)[0])

    def _pick_new_item(self, doc: dict[str, Any], group: PilotGroup) -> PilotQuestion | None:
        used = self._seen(doc)
        return next((item for item in (group.new, *group.variants) if item.id not in used), None)

    def _show_item(
        self, doc: dict[str, Any], active: dict[str, Any], item_id: str, stage: str
    ) -> None:
        seen = self._seen(doc)
        reset_input(active)
        active.update(
            stage=stage,
            role=stage,
            item_id=item_id,
            hint_mode=None,
            cause=None,
            stage_note="",
            correction=item_id in seen,
            question_version=BANK_VERSION,
        )
        if not active.get("orders"):
            active["orders"] = new_orders(doc, GROUPS_BY_ID[active["group_id"]])
        self._add_used(active, item_id)
        doc["seen"] = sorted(seen | {item_id})

    def _next_practice(
        self, doc: dict[str, Any], active: dict[str, Any], group: PilotGroup
    ) -> None:
        question = self._pick_new_item(doc, group)
        if question is not None:
            self._show_item(doc, active, question.id, "new")
            return
        reset_input(active)
        active.update(stage="exhausted", item_id="", hint_mode=None, stage_note="", cause=None)

    # -- citations --------------------------------------------------------

    def _pages(self, course_id: str, material: Any) -> list[PageRecord]:
        try:
            pages = self.materials.get_pages(course_id, material.id)
            current = self.materials.get_material(course_id, material.id)
        except (MaterialNotFoundError, OSError, ValueError):
            return []
        if current.version != material.version or current.status not in READABLE_MATERIALS:
            return []
        return pages

    def _resolve_citation(
        self,
        course_id: str,
        material: Any | None,
        concept_id: str,
        question: PilotQuestion | None,
        *,
        active_material_id: str | None = None,
        active_material_version: str | None = None,
        pages: list[PageRecord] | None = None,
        original: tuple[int, str] | None = None,
    ) -> dict[str, object]:
        """Find verified evidence in the material as it exists right now."""
        if material is None:
            return {
                "status": "unavailable",
                "reason": "source_deleted",
                "quote": None,
                "page": None,
            }
        if (
            active_material_id
            and active_material_version
            and (material.id != active_material_id or material.version != active_material_version)
        ):
            return {
                "status": "stale",
                "reason": "material_version_changed",
                "quote": None,
                "page": None,
                "material_id": material.id,
                "version": material.version,
                "previous_material_id": active_material_id,
                "previous_version": active_material_version,
            }
        if material.status not in READABLE_MATERIALS:
            return {
                "status": "unavailable",
                "reason": "material_not_readable",
                "quote": None,
                "page": None,
                "material_id": material.id,
                "version": material.version,
            }

        if pages is None:
            pages = self._pages(course_id, material)
        support = find_support(pages, concept_id, question, original=original)
        source = {
            "material_id": material.id,
            "version": material.version,
            "filename": material.filename,
        }
        if support is None:
            return {
                **source,
                "status": "unavailable",
                "reason": "no_evidence",
                "quote": None,
                "page": None,
            }
        page, quote, scope = support
        return {
            **source,
            "status": "verified",
            "scope": scope,
            "page": page,
            "page_kind": getattr(material, "page_kind", "page") or "page",
            "quote": quote,
            "point_id": None,
        }

    def _sanitize_stored_citation(
        self,
        doc: dict[str, Any],
        attempt: dict[str, Any],
        current: Any | None,
        pages: list[PageRecord] | None,
    ) -> dict[str, object]:
        """Recheck the original page, including v1 token-only receipts. Never relocate it."""
        citation = attempt.get("citation") or {}
        material_id = attempt.get("material_id")
        version = attempt.get("material_version")
        unavailable = {
            "status": "unavailable",
            "reason": "no_evidence",
            "quote": None,
            "page": None,
        }
        if (
            not material_id
            or citation.get("material_id") != material_id
            or citation.get("version") != version
        ):
            return unavailable
        if current is None or current.id != material_id:
            return {
                **unavailable,
                "reason": "source_deleted" if current is None else "different_material",
            }
        if current.version != version:
            return {
                **unavailable,
                "status": "stale",
                "reason": "material_version_changed",
                "material_id": material_id,
                "version": current.version,
                "previous_version": version,
            }
        if citation.get("status") != "verified" or retired(attempt):
            return unavailable
        item = question_by_id(attempt["item_id"])
        if item is None and attempt.get("group_id") in GROUPS_BY_ID:
            item = GROUPS_BY_ID[attempt["group_id"]].first
        page, quote = citation.get("page"), citation.get("quote")
        if type(page) is not int or not isinstance(quote, str) or not quote:
            return unavailable
        return self._resolve_citation(
            doc["course_id"], current, doc["concept_id"], item, pages=pages, original=(page, quote)
        )

    # -- public projections ----------------------------------------------

    def _assistance_for(self, doc: dict[str, Any], round_id: str, item_id: str) -> str | None:
        mode: str | None = None
        for row in doc.get("reveals", []):
            if (
                isinstance(row, dict)
                and row.get("round_id") == round_id
                and row.get("item_id") == item_id
            ):
                mode = _stronger_assistance(mode, str(row.get("mode") or ""))
        return mode

    @staticmethod
    def _correction(doc: dict[str, Any], attempt: dict[str, Any]) -> bool:
        if attempt.get("correction"):
            return True
        # v1 saved no exposure flag. Walk the original append order, including
        # revoked/disputed attempts. A later reveal cannot demote an earlier win.
        for earlier in doc["attempts"]:
            if earlier is attempt or earlier.get("attempt_id") == attempt.get("attempt_id"):
                break
            if earlier.get("item_id") == attempt.get("item_id"):
                return True
        if attempt.get("question_version", 1) == 1:
            when = _parse_time(attempt.get("recorded_at"))
            for event in doc["reveals"]:
                if event.get("item_id") != attempt.get("item_id"):
                    continue
                revealed = _parse_time(event.get("revealed_at"))
                if event.get("round_id") != attempt.get("round_id") and (
                    not when or not revealed or revealed <= when
                ):
                    return True
        return False

    def _valid_independent_attempts(self, doc: dict[str, Any]) -> list[dict[str, Any]]:
        return [
            row
            for row in doc["attempts"]
            if row.get("role") == "new" and self._derive_status(doc, row) == STATUS_INDEPENDENT
        ]

    @staticmethod
    def _unlock_at(row: dict[str, Any]) -> datetime | None:
        when = _parse_time(row.get("recorded_at"))
        if not when:
            return None
        # The previous format truncated a fractional second. Use the upper
        # bound of that uncertainty instead of granting an early pass.
        uncertainty = 0 if row.get("question_version") or when.microsecond else 1
        return when + timedelta(seconds=DELAYED_SECONDS + uncertainty)

    def _baseline(self, doc: dict[str, Any], position: dict[str, Any]) -> dict[str, Any] | None:
        """Bind a re-check to the independent answer that started this wait."""
        for row in reversed(self._valid_independent_attempts(doc)):
            if position.get("baseline_id") and position["baseline_id"] != row["attempt_id"]:
                continue
            if all(
                row.get(k) == position.get(k)
                for k in ("round_id", "group_id", "material_id", "material_version")
            ):
                return row
        return None

    def _derive_status(self, doc: dict[str, Any], attempt: dict[str, Any]) -> str | None:
        if attempt.get("revoked"):
            return STATUS_REVOKED
        if attempt.get("disputed"):
            return STATUS_DISPUTED
        if retired(attempt):
            return STATUS_UNVERIFIED
        role = attempt.get("role")
        if role not in {"new", "delayed"}:
            return None
        if self._correction(doc, attempt):
            return STATUS_CORRECTION
        if attempt.get("verdict") == "incorrect":
            return STATUS_NEEDS_REVIEW
        if attempt.get("verdict") != "correct":
            return STATUS_UNVERIFIED
        if attempt.get("assisted") or attempt.get("assistance"):
            return STATUS_ASSISTED
        if role == "new":
            return STATUS_INDEPENDENT
        when = _parse_time(attempt.get("recorded_at"))
        for row in self._valid_independent_attempts(doc):
            if attempt.get("baseline_id") and attempt["baseline_id"] != row["attempt_id"]:
                continue
            if any(
                row.get(k) != attempt.get(k)
                for k in ("round_id", "group_id", "material_id", "material_version")
            ):
                continue
            unlock = self._unlock_at(row)
            if row["item_id"] != attempt["item_id"] and when and unlock and when >= unlock:
                return STATUS_DELAYED
        return STATUS_UNVERIFIED

    @staticmethod
    def _previous_exposure(doc: dict[str, Any], active: dict[str, Any]) -> bool:
        # Old active positions have no "correction" flag. Earlier answers and
        # reveals are still evidence, even when their verdicts were revoked.
        item = active.get("item_id")
        return bool(
            active.get("correction")
            or any(row["item_id"] == item for row in doc["attempts"])
            or any(
                row["item_id"] == item and row["round_id"] != active["round_id"]
                for row in doc["reveals"]
            )
        )

    def _public_attempt(
        self,
        doc: dict[str, Any],
        attempt: dict[str, Any],
        *,
        current_material: Any | None,
        replayed: bool = False,
        pages: list[PageRecord] | None = None,
    ) -> dict[str, object]:
        status = self._derive_status(doc, attempt)
        active = doc.get("active") or {}
        withhold = active.get("stage") == "followup"
        row: dict[str, object] = {
            "attempt_id": str(attempt.get("attempt_id") or ""),
            "round_id": str(attempt.get("round_id") or ""),
            "concept_id": str(attempt.get("concept_id") or ""),
            "group_id": str(attempt.get("group_id") or ""),
            "item_id": str(attempt.get("item_id") or ""),
            "role": str(attempt.get("role") or ""),
            "stage_before": str(attempt.get("stage_before") or ""),
            "answer": str(attempt.get("answer") or ""),
            "answer_text": str(attempt.get("answer_text") or ""),
            "verdict": str(attempt.get("verdict") or ""),
            "correct": bool(attempt.get("correct")),
            "assisted": bool(attempt.get("assisted")),
            "assistance": attempt.get("assistance"),
            "status": status or STATUS_NOT_SCORED,
            "recorded_at": str(attempt.get("recorded_at") or ""),
            "question_version": attempt.get("question_version", 1),
            "retired": retired(attempt),
            "answer_text_en": attempt.get("answer_text_en"),
            "correction": self._correction(doc, attempt),
            "choice_feedback": str(attempt.get("choice_feedback") or ""),
            "choice_feedback_en": attempt.get("choice_feedback_en"),
            "disputed": bool(attempt.get("disputed")),
            "dispute_resolution": attempt.get("dispute_resolution"),
            "dispute_note": str(attempt.get("dispute_note") or ""),
            "revoked": bool(attempt.get("revoked")),
            "scoring_paused": bool(attempt.get("disputed")),
            "replayed": bool(replayed),
            "answer_withheld": bool(withhold),
            "citation": self._sanitize_stored_citation(doc, attempt, current_material, pages),
        }
        if retired(attempt):
            row.update(
                correct=False, verdict="unverified", choice_feedback="", choice_feedback_en=""
            )
        if withhold:
            if row["citation"].get("status") == "verified":
                row["citation"] = {
                    "status": "unavailable",
                    "reason": "answer_withheld",
                    "quote": None,
                    "page": None,
                    "material_id": attempt.get("material_id"),
                    "version": attempt.get("material_version"),
                }
            # Historical grades and citations can also give away the criterion.
            # Keep the learner's own current mistake and its neutral prompt.
            if attempt.get("attempt_id") != active.get("last_attempt_id") or attempt.get("revoked"):
                row.update(
                    answer="",
                    answer_text="",
                    answer_text_en="",
                    choice_feedback="",
                    choice_feedback_en="",
                    dispute_note="",
                )
            elif attempt.get("question_version", 1) == 1:
                row.update(choice_feedback="", choice_feedback_en="")
        if withhold or retired(attempt):
            return row
        for field in ("expected_answer", "expected_answer_text", "explanation", "grading_basis"):
            row[field] = str(attempt.get(field) or "")
            if field != "expected_answer":
                row[field + "_en"] = attempt.get(field + "_en")
        row["cause"] = attempt.get("cause")
        return row

    @staticmethod
    def _paused(doc: dict[str, Any]) -> bool:
        key = (doc.get("active") or {}).get("last_attempt_id")
        return any(row["attempt_id"] == key and row.get("disputed") for row in doc["attempts"])

    def _delayed_info(
        self, doc: dict[str, Any], now: datetime, material: Any | None
    ) -> dict[str, object]:
        position = doc.get("active") or {}
        group = GROUPS_BY_ID.get(position.get("group_id"))
        current = (
            material is not None
            and material.status in READABLE_MATERIALS
            and material.id == position.get("material_id")
            and material.version == position.get("material_version")
            and not retired(position)
        )
        baseline = self._baseline(doc, position) if current else None
        unlock = self._unlock_at(baseline) if baseline else None
        remaining = max(0, math.ceil((unlock - now).total_seconds())) if unlock else DELAYED_SECONDS
        seen = bool(group and group.delayed.id in self._seen(doc))
        passed = bool(baseline) and any(
            row.get("role") == "delayed"
            and row.get("round_id") == position.get("round_id")
            and row.get("baseline_id", baseline["attempt_id"]) == baseline["attempt_id"]
            and self._derive_status(doc, row) == STATUS_DELAYED
            for row in doc["attempts"]
        )
        return {
            # Eligibility means the action is actually available. A question
            # already served cannot be offered as a new re-check.
            "eligible": bool(
                unlock
                and now >= unlock
                and not seen
                and not self._paused(doc)
                and position.get("stage") in {"waiting_delayed", "done"}
            ),
            "seen": seen,
            "first_independent_at": baseline.get("recorded_at") if baseline else None,
            "unlock_at": _iso(unlock) if unlock else None,
            "remaining_seconds": remaining,
            "passed": passed,
        }

    def _concept_summary(
        self, doc: dict[str, Any], concept_id: str, now: datetime, material: Any | None
    ) -> dict[str, object]:
        # A handout switch changes the current evidence, not the observation
        # that a question was seen. Prior editions remain in the history.
        rows = [
            row
            for row in doc["attempts"]
            if material is not None
            and row.get("material_id") == material.id
            and row.get("material_version") == material.version
        ]
        statuses = [self._derive_status(doc, row) for row in rows]
        first = next(
            (
                row["recorded_at"]
                for row, status in zip(rows, statuses, strict=True)
                if status == STATUS_INDEPENDENT
            ),
            None,
        )
        active = doc.get("active")
        probing = (active or {}).get("stage") == "followup"
        definition = CONCEPTS[concept_id]
        return {
            "concept_id": concept_id,
            "title_zh": definition["title_zh"],
            "title_en": definition["title_en"],
            "summary_zh": "" if probing else definition["summary_zh"],
            "summary_en": "" if probing else definition["summary_en"],
            "has_active": isinstance(active, dict) and bool(active.get("round_id")),
            "active_stage": active.get("stage") if isinstance(active, dict) else None,
            "latest_status": next(
                (s for s in reversed(statuses) if s and s != STATUS_REVOKED), None
            ),
            "statuses": statuses,
            "independent_complete": first is not None,
            "first_independent_at": first,
            "delayed": self._delayed_info(doc, now, material),
            "manual": False,
        }

    def _explanation_block(
        self,
        doc: dict[str, Any],
        active: dict[str, Any],
        feedback: dict[str, object] | None,
    ) -> dict[str, object] | None:
        stage = active.get("stage")
        if stage not in {"explain", "explain_review", "waiting_delayed", "done"}:
            return None
        last_id = str(active.get("last_attempt_id") or "")
        attempt = next(
            (row for row in reversed(doc.get("attempts", [])) if row.get("attempt_id") == last_id),
            None,
        )
        if attempt is None or attempt.get("disputed") or attempt.get("revoked") or retired(attempt):
            return None
        if (
            stage == "waiting_delayed"
            and attempt.get("verdict") == "correct"
            and not attempt.get("assisted")
        ):
            # Independent success: show the answer check but no remedial lecture.
            return None
        if not feedback:
            return None
        # Use the same re-verified page as the original receipt. Searching for
        # a different page here could silently replace a stale citation.
        citation = feedback["citation"]
        cause = active.get("cause")
        cause_label = {
            "concept": "建议核对概念",
            "check": "核对事件与数值",
            "calculation": "建议核对计算或输入",
            "unverified": "未确定",
            "incorrect": "本次做错",
            "assistance": "使用了提示或答案",
            "other": "其他",
        }.get(str(cause) if cause else "", None)
        stage_note = str(active.get("stage_note") or "")
        return {
            "attempt_id": last_id,
            "cause": cause,
            "cause_label": cause_label,
            "stage_note": stage_note,
            "expected_answer": str(attempt.get("expected_answer") or ""),
            "expected_answer_text": str(attempt.get("expected_answer_text") or ""),
            "grading_basis": str(attempt.get("grading_basis") or ""),
            "explanation": str(attempt.get("explanation") or ""),
            "choice_feedback": str(attempt.get("choice_feedback") or ""),
            "citation": citation,
            "explanation_en": attempt.get("explanation_en"),
            "grading_basis_en": attempt.get("grading_basis_en"),
            "expected_answer_text_en": attempt.get("expected_answer_text_en"),
            "dispute_available": True,
        }

    def _build_payload(
        self,
        course_id: str,
        *,
        material_id: str | None,
        concept_id: str | None,
    ) -> dict[str, object]:
        now = self._now_dt()
        course = self._load_course(course_id)
        docs = {cid: self._load_doc(course_id, cid) for cid in CONCEPT_IDS}
        for position in docs.values():
            self._select_material(position, material_id)
        if concept_id is None:
            active_concepts = [cid for cid in CONCEPT_IDS if docs[cid].get("active")]
            concept_id = active_concepts[0] if active_concepts else DEMO_CONCEPT_ID
        concept_id = self._validate_concept(concept_id)
        doc = docs[concept_id]
        bound = (doc.get("active") or {}).get("material_id")
        if bound and not material_id:
            for position in docs.values():
                self._select_material(position, bound)
        try:
            material = self._resolve_material(course_id, material_id or bound)
        except PilotError as exc:
            if not bound or exc.code != "source_deleted":
                raise
            material = None
        mode = self._mode_for(course_id, material)
        readable = bool(material is not None and material.status in READABLE_MATERIALS)
        pages = self._pages(course_id, material) if readable else []
        material_public = (
            {
                "id": material.id,
                "filename": material.filename,
                "version": material.version,
                "page_count": material.page_count,
                "page_kind": getattr(material, "page_kind", "page") or "page",
                "status": material.status,
            }
            if material is not None
            else None
        )

        concepts = [self._concept_summary(docs[cid], cid, now, material) for cid in CONCEPT_IDS]
        delayed = next(row["delayed"] for row in concepts if row["concept_id"] == concept_id)
        active_raw = doc.get("active")
        active: dict[str, object] | None = None
        if isinstance(active_raw, dict) and active_raw.get("round_id"):
            stale_reason: str | None = None
            if material is None:
                stale_reason = "source_deleted"
            elif (
                str(active_raw.get("material_id") or "") != material.id
                or str(active_raw.get("material_version") or "") != material.version
            ):
                stale_reason = "material_changed"
            elif not readable:
                stale_reason = "material_not_readable"
            elif retired(active_raw):
                stale_reason = "question_changed"
            stage = str(active_raw.get("stage") or "")
            hint_mode = active_raw.get("hint_mode")
            hint_mode = hint_mode if hint_mode in {ASSIST_HINT, ASSIST_ANSWER} else None
            item_raw = str(active_raw.get("item_id") or "")
            group_id = str(active_raw.get("group_id") or "")
            item_public = None
            bank = bank_item(item_raw, active_raw.get("question_version", 1))
            question_for_citation = question_by_id(item_raw)
            if isinstance(bank, Followup):
                question_for_citation = GROUPS_BY_ID[group_id].first
            pending = stage in {"diagnostic", "followup", "new", "delayed"}
            if bank is not None and not stale_reason and pending:
                try:
                    item_public = present_item(active_raw, bank, hint_mode)
                except ValueError as exc:
                    raise PilotError("state_unreadable") from exc
            last_attempt_id = str(active_raw.get("last_attempt_id") or "")
            last_attempt = next(
                (
                    row
                    for row in reversed(doc.get("attempts", []))
                    if row.get("attempt_id") == last_attempt_id
                ),
                None,
            )
            feedback = (
                self._public_attempt(doc, last_attempt, current_material=material, pages=pages)
                if isinstance(last_attempt, dict)
                else None
            )
            if feedback and not pending and not stale_reason:
                # All views of a completed answer are bound to the same receipt.
                # A fresh lookup could silently promote another page or example.
                citation = feedback["citation"]
            else:
                citation = self._resolve_citation(
                    course_id,
                    material,
                    concept_id,
                    question_for_citation,
                    active_material_id=str(active_raw.get("material_id") or ""),
                    active_material_version=str(active_raw.get("material_version") or ""),
                    pages=pages,
                )

            # During a probe, neither a source quote nor any historical answer
            # should supply the answer that the follow-up is meant to elicit.
            if citation["status"] == "verified" and (
                stage == "followup"
                or (
                    item_public
                    and not hint_mode == ASSIST_ANSWER
                    and citation.get("scope") == "example"
                )
            ):
                citation = {
                    "status": "unavailable",
                    "reason": "answer_withheld",
                    "quote": None,
                    "page": None,
                    "material_id": material.id,
                    "version": material.version,
                }
            if stale_reason == "question_changed":
                citation = {
                    "status": "unavailable",
                    "reason": "question_changed",
                    "quote": None,
                    "page": None,
                }
            explanation = (
                None if stale_reason else self._explanation_block(doc, active_raw, feedback)
            )
            open_dispute = [
                self._public_attempt(doc, row, current_material=material, pages=pages)
                for row in doc.get("attempts", [])
                if isinstance(row, dict) and row.get("disputed") and row.get("material_id") == bound
            ]
            round_id = str(active_raw.get("round_id") or "")
            round_attempts = [row for row in doc.get("attempts", []) if isinstance(row, dict)]
            already_answered = any(
                row.get("round_id") == round_id
                and row.get("item_id") == item_raw
                and not row.get("revoked")
                for row in round_attempts
            )
            group = GROUPS_BY_ID[group_id]
            fresh = self._pick_new_item(doc, group) is not None
            exhausted = not fresh and stage in {"explain", "explain_review", "done", "exhausted"}
            paused = self._paused(doc)
            if stage == "waiting_delayed" and delayed["seen"] and not fresh:
                exhausted = True
            note = str(active_raw.get("stage_note") or "")
            if stale_reason:
                note = ""
            elif paused:
                note = "已暂停这次判分，请先处理异议。"
            elif (
                pending and feedback and feedback.get("revoked") and feedback["item_id"] != item_raw
            ):
                note = ""
            elif stage == "delayed" and not delayed["first_independent_at"]:
                note = "原独立完成已失效，这道题仅可订正。"
            elif (
                stage == "waiting_delayed"
                and delayed["seen"]
                and feedback
                and feedback["status"] == STATUS_INDEPENDENT
            ):
                note = "这道新题已独立完成。本组复测题已见过，不能再计隔天完成。"
            elif feedback and feedback.get("status") == STATUS_CORRECTION and not pending:
                note = "这道题已见过，本次仅作订正。"
            elif (
                stage in {"waiting_delayed", "done"}
                and feedback
                and feedback["status"] == STATUS_UNVERIFIED
            ):
                note = "本次证据不足，未计入独立完成。"
            if explanation:
                explanation["stage_note"] = note
            correction_only = stage == "delayed" and not delayed["first_independent_at"]
            if pending and already_answered:
                # A v1 exhausted loop may have reopened an answered item.
                exhausted, pending, stage, item_public = True, False, "exhausted", None
            actions: list[str] = []
            if not stale_reason and not paused:
                if stage == "explain" and fresh:
                    actions.append("explain_done")
                if stage in {"explain_review", "done"} and fresh:
                    actions.append("retry_new")
                if delayed["eligible"]:
                    actions.append("delayed")
                if stage in {"waiting_delayed", "done"} or exhausted:
                    actions.append("next_round")
            active = {
                "round_id": round_id,
                "concept_id": concept_id,
                "group_id": group_id,
                "stage": stage,
                "role": str(active_raw.get("role") or stage),
                "item": item_public,
                "can_answer": bool(
                    pending
                    and item_public is not None
                    and not stale_reason
                    and not already_answered
                    and not paused
                ),
                "draft": str(active_raw.get("draft") or ""),
                "presentation_id": active_raw.get("presentation_id", "legacy"),
                "selected_choice": active_raw.get("selected_choice"),
                "draft_revision": active_raw.get("draft_revision", 0),
                "correction": (correction_only or self._previous_exposure(doc, active_raw))
                if pending
                else bool(feedback and feedback["correction"]),
                "exhausted": exhausted,
                "all_exhausted": exhausted
                and not any(
                    self._pick_new_item(doc, other) for other in groups_for_concept(concept_id)
                ),
                "hint_mode": hint_mode,
                "hint": (
                    self._active_hint(active_raw, item_public) if hint_mode == ASSIST_HINT else None
                ),
                "material_id": str(active_raw.get("material_id") or ""),
                "material_version": str(active_raw.get("material_version") or ""),
                "stale": stale_reason is not None,
                "stale_reason": stale_reason,
                "citation": citation,
                "feedback": feedback,
                "explanation": explanation,
                "stage_note": note,
                "open_disputes": open_dispute,
                "used_items": list(active_raw.get("used_items") or []),
                "actions": actions,
            }

        history = [
            self._public_attempt(doc, row, current_material=material, pages=pages)
            for row in doc.get("attempts", [])
            if isinstance(row, dict)
            and row.get("material_id") == (material.id if material else bound)
        ]

        payload: dict[str, object] = {
            "enabled": True,
            "course_id": course_id,
            "course_name": course.name,
            "concept_id": concept_id,
            "mode": mode,
            "available": readable or active is not None,
            "relevant": bool(
                mode == "sample" or is_probability_material(pages) or (active and active["stale"])
            ),
            "reason": None if (readable or active is not None) else "no_readable_material",
            "material": material_public,
            "concepts": concepts,
            "active": active,
            "delayed": delayed,
            "history": history,
            "dispute_available": bool(active is not None and active.get("feedback")),
            "delayed_seconds": DELAYED_SECONDS,
        }
        return payload

    @staticmethod
    def _active_hint(
        active_raw: dict[str, Any], item_public: dict[str, object] | None
    ) -> str | None:
        if isinstance(item_public, dict):
            hint = item_public.get("hint")
            if isinstance(hint, str) and hint:
                return hint
        return None

    # -- public operations ------------------------------------------------

    def status(
        self,
        course_id: str,
        *,
        material_id: str | None = None,
        concept_id: str | None = None,
    ) -> dict[str, object]:
        return self._build_payload(course_id, material_id=material_id, concept_id=concept_id)

    def _ensure_active(
        self,
        doc: dict[str, Any],
        course_id: str,
        material: Any,
        concept_id: str,
        *,
        round_id: str | None = None,
    ) -> dict[str, Any]:
        active = doc.get("active")
        if not isinstance(active, dict) or not active.get("round_id"):
            raise PilotError("no_active_round")
        if round_id and active.get("round_id") != round_id:
            raise PilotError("stale_round")
        if material is None or material.status not in READABLE_MATERIALS:
            raise PilotError("source_deleted" if material is None else "material_not_readable")
        if (
            str(active.get("material_id") or "") != material.id
            or str(active.get("material_version") or "") != material.version
        ):
            raise PilotError("stale_version")
        return active

    @staticmethod
    def _check_presentation(active: dict[str, Any], presentation_id: str | None) -> None:
        if presentation_id is not None and presentation_id != active.get(
            "presentation_id", "legacy"
        ):
            raise PilotError("stale_item")
        if retired(active):
            raise PilotError("stale_item")

    def _new_round(
        self, doc: dict[str, Any], course_id: str, material: Any, concept_id: str
    ) -> None:
        group = self._pick_group(doc, concept_id)
        now = self._now_dt()
        active = {
            "round_id": f"pr_{os.urandom(8).hex()}",
            "concept_id": concept_id,
            "group_id": group.id,
            "mode": self._mode_for(course_id, material),
            "stage": "diagnostic",
            "role": "diagnostic",
            "item_id": "",
            "followup_for": "",
            "draft": "",
            "hint_mode": None,
            "cause": None,
            "stage_note": "",
            "last_attempt_id": "",
            "used_items": [],
            "material_id": material.id,
            "material_version": material.version,
            "started_at": _iso(now),
        }
        self._show_item(doc, active, group.first.id, "diagnostic")
        doc["active"] = active
        self._save_doc(doc)

    def start(
        self,
        course_id: str,
        *,
        material_id: str | None = None,
        concept_id: str | None = None,
        new_round: bool = False,
        version: str | None = None,
        previous_round_id: str | None = None,
    ) -> dict[str, object]:
        with self._lock:
            concept = self._validate_concept(concept_id or DEMO_CONCEPT_ID)
            self._load_course(course_id)
            with study_data_lock(self.root.parent):
                doc = self._load_doc(course_id, concept)
                self._select_material(doc, material_id)
                active = doc.get("active")
                try:
                    material = self._resolve_material(
                        course_id, material_id or (active or {}).get("material_id")
                    )
                except PilotError as exc:
                    if not material_id and exc.code == "source_deleted":
                        raise PilotError("no_readable_material") from exc
                    raise
                if material is None or material.status not in READABLE_MATERIALS:
                    raise PilotError("no_readable_material")
                if version and version != material.version:
                    raise PilotError("stale_version")
                if previous_round_id and previous_round_id != (active or {}).get("round_id"):
                    raise PilotError("stale_round")
                if (
                    isinstance(active, dict)
                    and active.get("round_id")
                    and not new_round
                    and not (
                        active.get("material_id") != material.id
                        or active.get("material_version") != material.version
                    )
                ):
                    # Resume the stored position, including draft and hint state.
                    return self._build_payload(
                        course_id, material_id=material.id, concept_id=concept
                    )
                self._new_round(doc, course_id, material, concept)
            return self._build_payload(course_id, material_id=material.id, concept_id=concept)

    def _current_material_for_mutation(self, course_id: str, material_id: str | None) -> Any:
        material = self._resolve_material(course_id, material_id)
        if material is None:
            raise PilotError("source_deleted")
        if material.status not in READABLE_MATERIALS:
            raise PilotError("material_not_readable")
        return material

    def answer(
        self,
        course_id: str,
        *,
        concept_id: str,
        round_id: str,
        item_id: str,
        answer: str,
        attempt_id: str = "",
        presentation_id: str | None = None,
        option_id: str | None = None,
        draft_revision: int | None = None,
        material_id: str | None = None,
        version: str | None = None,
    ) -> dict[str, object]:
        concept = self._validate_concept(concept_id)
        answer = str(answer or "").strip()
        attempt_key = str(attempt_id or "").strip()

        def replay(
            doc: dict[str, Any],
            existing: dict[str, Any],
        ) -> dict[str, object]:
            self._select_material(doc, existing.get("material_id"))
            try:
                material = self._resolve_material(course_id, existing.get("material_id"))
            except PilotError:
                material = None
            payload = self._build_payload(
                course_id, material_id=existing.get("material_id"), concept_id=concept
            )
            payload["attempt"] = self._public_attempt(
                doc, existing, current_material=material, replayed=True
            )
            payload["replayed"] = True
            return payload

        with self._lock:
            self._load_course(course_id)
            self._require_round_open(course_id, round_id)
            with study_data_lock(self.root.parent):
                doc = self._load_doc(course_id, concept)
                # Idempotency: an attempt id replays its first receipt; the same
                # round + item also replays rather than double-scoring a card.
                if attempt_key:
                    for existing in doc.get("attempts", []):
                        if isinstance(existing, dict) and existing.get("attempt_id") == attempt_key:
                            if (
                                existing.get("round_id") != round_id
                                or existing.get("item_id") != item_id
                                or existing.get("concept_id") != concept
                            ):
                                raise PilotError("idempotency_conflict")
                            return replay(doc, existing)
                for existing in doc.get("attempts", []):
                    if (
                        isinstance(existing, dict)
                        and existing.get("concept_id") == concept
                        and existing.get("round_id") == round_id
                        and existing.get("item_id") == item_id
                        and not existing.get("revoked")
                    ):
                        return replay(doc, existing)
                material = self._material_for_round(course_id, doc, round_id, material_id)
                if version and version != material.version:
                    raise PilotError("stale_version")
                active = self._ensure_active(doc, course_id, material, concept, round_id=round_id)
                self._check_presentation(active, presentation_id)
                if draft_revision is not None and draft_revision != active.get("draft_revision", 0):
                    raise PilotError("draft_conflict")
                if not answer:
                    raise PilotError("invalid_answer")
                if active.get("item_id") != item_id:
                    raise PilotError("stale_item")
                stage = str(active.get("stage") or "")
                if stage not in {"diagnostic", "followup", "new", "delayed"}:
                    raise PilotError("no_pending_question")
                item = bank_item(item_id, active.get("question_version", 1))
                if item is None or retired(active):
                    raise PilotError("stale_item")
                question = (
                    GROUPS_BY_ID[active["group_id"]].first if isinstance(item, Followup) else item
                )
                order = order_for(active, item)
                english = english_item(item_id, active.get("question_version", 1))
                choices_en = english.choices or item.choices
                if answer != UNSURE_ANSWER and answer not in order:
                    raise PilotError("invalid_answer")
                key = order.get(answer, UNSURE_ANSWER)
                selected_id = choice_id(item, key) if key != UNSURE_ANSWER else None
                if option_id is not None and selected_id != option_id:
                    raise PilotError("stale_item")
                correct = key == item.answer
                answer_label = next(label for label, value in order.items() if value == item.answer)
                explanation = (
                    item.explanation_concept if isinstance(item, Followup) else item.explanation
                )
                grading_basis = f"正确选项 {answer_label} · {item.choices[item.answer]}"
                assistance = _stronger_assistance(
                    active.get("hint_mode"), self._assistance_for(doc, round_id, item_id)
                )
                verdict = (
                    "unverified"
                    if answer == UNSURE_ANSWER
                    else ("correct" if correct else "incorrect")
                )
                now = self._now_dt()
                if self._paused(doc):
                    raise PilotError("stale_state")
                if stage == "delayed":
                    delayed = self._delayed_info(doc, now, material)
                    if not delayed["first_independent_at"]:
                        # The baseline can be revoked after this question was
                        # served. Keep the draft usable as a correction only.
                        active["correction"] = True
                    elif delayed["remaining_seconds"]:
                        raise PilotError(
                            "delayed_locked",
                            extra={
                                "unlock_at": delayed["unlock_at"],
                                "remaining_seconds": delayed["remaining_seconds"],
                            },
                        )
                answer_text = "不确定" if answer == UNSURE_ANSWER else item.choices[key]
                citation = self._resolve_citation(
                    course_id,
                    material,
                    concept,
                    question,
                    active_material_id=str(active.get("material_id") or ""),
                    active_material_version=str(active.get("material_version") or ""),
                )
                choice_feedback = ""
                if verdict == "incorrect" and stage != "followup":
                    choice_feedback = question.choice_feedback.get(key, "")
                attempt: dict[str, Any] = {
                    "attempt_id": attempt_key or f"pa_{os.urandom(8).hex()}",
                    "round_id": round_id,
                    "concept_id": concept,
                    "group_id": str(active.get("group_id") or question.group_id),
                    "item_id": item_id,
                    "role": stage,
                    "question_version": active.get("question_version", 1),
                    "presentation_id": active.get("presentation_id", "legacy"),
                    "option_id": selected_id,
                    "order": "".join(order.values()),
                    "correction": self._previous_exposure(doc, active),
                    "baseline_id": (self._baseline(doc, active) or {}).get("attempt_id")
                    if stage == "delayed"
                    else None,
                    "answer_text_en": choices_en.get(key, "Not sure"),
                    "expected_answer_text_en": choices_en[item.answer],
                    "explanation_en": english.explanation,
                    "grading_basis_en": f"Correct option {answer_label} · {choices_en[item.answer]}",
                    "choice_feedback_en": english.feedback.get(key, ""),
                    "stage_before": stage,
                    "answer": answer,
                    "answer_text": answer_text,
                    "verdict": verdict,
                    "correct": verdict == "correct",
                    "assisted": assistance is not None,
                    "assistance": assistance,
                    "recorded_at": _iso(now),
                    "material_id": material.id,
                    "material_version": material.version,
                    "citation": dict(citation),
                    "grading_basis": grading_basis,
                    "expected_answer": answer_label,
                    "expected_answer_text": item.choices[item.answer],
                    "explanation": explanation,
                    "choice_feedback": choice_feedback,
                    "cause": None,
                    "hint_mode_before": active.get("hint_mode"),
                    "disputed": False,
                    "dispute_resolution": None,
                    "dispute_note": "",
                    "revoked": False,
                }
                attempt["correction"] = self._correction(doc, attempt)
                # Advance the teaching state from the evidence of this answer.
                self._advance_after_answer(
                    doc,
                    active,
                    stage=stage,
                    item_id=item_id,
                    question=question,
                    verdict=verdict,
                    answer=key,
                    attempt=attempt,
                )
                doc["attempts"].append(attempt)
                self._save_doc(doc)
                payload = self._build_payload(
                    course_id, material_id=material.id, concept_id=concept
                )
                payload["attempt"] = self._public_attempt(doc, attempt, current_material=material)
                payload["replayed"] = False
                return payload

    def _advance_after_answer(
        self,
        doc: dict[str, Any],
        active: dict[str, Any],
        *,
        stage: str,
        item_id: str,
        question: PilotQuestion,
        verdict: str,
        answer: str,
        attempt: dict[str, Any],
    ) -> None:
        group = GROUPS_BY_ID[active["group_id"]]
        active["last_attempt_id"] = attempt["attempt_id"]
        active["hint_mode"] = None
        reset_input(active)
        if stage == "diagnostic":
            if verdict == "correct":
                self._next_practice(doc, active, group)
                if active["stage"] == "new":
                    active["stage_note"] = "答对了，跳过讲解，直接试一道新题。"
            elif verdict == "incorrect" and question.followup:
                self._show_item(doc, active, question.followup.id, "followup")
                active["followup_for"] = item_id
                active["stage_note"] = (
                    "先别急着下结论，确认题目给的条件范围。"
                    if question.concept_id == DEMO_CONCEPT_ID
                    else "先核对判断独立性的依据。"
                )
            else:
                active.update(
                    stage="explain", cause="unverified", stage_note="还没确定卡在哪里，先看关键点。"
                )
            return
        if stage == "followup":
            followup = question.followup
            if not followup:
                raise PilotError("invalid_state")
            conditional = question.concept_id == DEMO_CONCEPT_ID
            cause = "unverified"
            note = "还没确定卡在哪里，先看关键点。"
            if attempt["assisted"] or attempt["correction"]:
                note = "看过帮助或重做后，暂不能确定上次错误的原因。"
            elif answer in followup.concept_choices:
                cause = "concept"
                note = (
                    "请先核对已知条件限定了哪些对象。" if conditional else "请先核对独立性的定义。"
                )
            elif answer in followup.calculation_choices:
                cause = "calculation" if conditional else "check"
                note = (
                    "这次范围选对了，可以再核对计算和输入。"
                    if conditional
                    else "判据选对了，请再核对原题的事件和数值。"
                )
            attempt["cause"] = cause
            if verdict == "correct":
                attempt["explanation"] = followup.explanation_calculation
                attempt["explanation_en"] = ENGLISH[item_id].check
            active.update(stage="explain", cause=cause, stage_note=note)
            return

        status = self._derive_status(doc, attempt)
        if status == STATUS_INDEPENDENT:
            active.update(
                baseline_id=attempt["attempt_id"],
                stage="waiting_delayed",
                cause=None,
                stage_note="你已独立做对一道新题。下次再试一次。",
            )
        elif status == STATUS_DELAYED:
            active.update(stage="done", cause=None, stage_note="隔天仍独立做对了不同题。")
        elif status == STATUS_CORRECTION:
            active.update(stage="done", cause=None, stage_note="这道题已见过，本次仅作订正。")
        elif status == STATUS_ASSISTED:
            active.update(
                stage="done",
                cause="assistance",
                stage_note="这次使用了提示或答案，记录为提示后完成。",
            )
        elif status == STATUS_NEEDS_REVIEW:
            active.update(
                stage="explain_review",
                cause="incorrect",
                stage_note="这道题需要再看，先核对关键步骤。",
            )
        else:
            active.update(
                stage="explain_review",
                cause="unverified",
                stage_note="这道计为未验证，先看关键点。",
            )

    @staticmethod
    def _add_used(active: dict[str, Any], item_id: str) -> None:
        used = list(active.get("used_items") or [])
        if item_id not in used:
            used.append(item_id)
        active["used_items"] = used

    def reveal(
        self,
        course_id: str,
        *,
        concept_id: str,
        round_id: str,
        item_id: str,
        mode: str = "hint",
        presentation_id: str | None = None,
        material_id: str | None = None,
        version: str | None = None,
    ) -> dict[str, object]:
        concept = self._validate_concept(concept_id)
        mode = str(mode or "").strip()
        if mode not in {ASSIST_HINT, ASSIST_ANSWER}:
            raise PilotError("invalid_reveal")
        with self._lock:
            self._load_course(course_id)
            self._require_round_open(course_id, round_id)
            with study_data_lock(self.root.parent):
                doc = self._load_doc(course_id, concept)
                material = self._material_for_round(course_id, doc, round_id, material_id)
                if version and str(version) != material.version:
                    raise PilotError("stale_version")
                active = self._ensure_active(doc, course_id, material, concept, round_id=round_id)
                self._check_presentation(active, presentation_id)
                if active.get("item_id") != item_id:
                    raise PilotError("stale_item")
                if self._paused(doc):
                    raise PilotError("stale_state")
                if any(
                    isinstance(row, dict)
                    and row.get("round_id") == round_id
                    and row.get("item_id") == item_id
                    and not row.get("revoked")
                    for row in doc.get("attempts", [])
                ):
                    raise PilotError("already_answered")
                stage = str(active.get("stage") or "")
                if stage not in {"diagnostic", "followup", "new", "delayed"}:
                    raise PilotError("no_pending_question")
                now = self._now_dt()
                event = {
                    "round_id": round_id,
                    "concept_id": concept,
                    "item_id": item_id,
                    "mode": mode,
                    "revealed_at": _iso(now),
                    "question_version": active.get("question_version", 1),
                    "presentation_id": active.get("presentation_id"),
                }
                doc["reveals"].append(event)
                active["hint_mode"] = _stronger_assistance(active.get("hint_mode"), mode)
                self._save_doc(doc)
                payload = self._build_payload(
                    course_id, material_id=material.id, concept_id=concept
                )
                shown = payload["active"]["item"]
                payload["revealed"] = {
                    "mode": mode,
                    "item_id": item_id,
                    "hint": shown["hint"] if mode == ASSIST_HINT else None,
                    "hint_en": shown["hint_en"] if mode == ASSIST_HINT else None,
                    **{
                        field: shown.get(field) if mode == ASSIST_ANSWER else None
                        for field in (
                            "answer",
                            "answer_text",
                            "answer_text_en",
                            "explanation",
                            "explanation_en",
                        )
                    },
                }
                return payload

    def draft(
        self,
        course_id: str,
        *,
        concept_id: str,
        round_id: str,
        item_id: str,
        draft: str,
        selected_choice: str | None = None,
        presentation_id: str | None = None,
        material_id: str | None = None,
        version: str | None = None,
        base_revision: int = 0,
        writer_id: str | None = None,
        sequence: int = 0,
    ) -> dict[str, object]:
        """Atomic compare-and-set, plus ordered supersession within one editor.

        Two edits may leave a tab before either receipt arrives. A later sequence
        from that editor can replace its own in-flight save. It cannot replace a
        write from another tab without first reading that tab's revision.
        """
        concept = self._validate_concept(concept_id)
        if len(draft) > MAX_DRAFT_CHARS:
            raise PilotError("draft_too_long")
        if base_revision < 0 or (writer_id and sequence < 1) or (sequence and not writer_id):
            raise PilotError("invalid_revision")
        with self._lock, study_data_lock(self.root.parent):
            self._load_course(course_id)
            self._require_round_open(course_id, round_id)
            doc = self._load_doc(course_id, concept)
            material = self._material_for_round(course_id, doc, round_id, material_id)
            active = doc.get("active")
            if not active or active.get("round_id") != round_id or active.get("item_id") != item_id:
                raise PilotError("stale_state")
            self._ensure_active(doc, course_id, material, concept, round_id=round_id)
            self._check_presentation(active, presentation_id)
            if version and version != material.version:
                raise PilotError("stale_version")
            if active.get("stage") not in {"diagnostic", "followup", "new", "delayed"}:
                raise PilotError("no_pending_question")
            item = bank_item(item_id, active.get("question_version", 1))
            if not item or (
                selected_choice is not None and selected_choice not in order_for(active, item)
            ):
                raise PilotError("invalid_answer")
            if not presentation_id and any(
                row["round_id"] == round_id and row["item_id"] == item_id for row in doc["attempts"]
            ):
                raise PilotError("stale_item")
            current = active.get("draft_revision", 0)
            same_writer = bool(writer_id and writer_id == active.get("draft_writer"))
            previous = active.get("draft_sequence", 0)
            duplicate = (
                same_writer
                and sequence == previous
                and active.get("draft") == draft
                and active.get("selected_choice") == selected_choice
            )
            if not duplicate:
                if same_writer:
                    conflict = (
                        sequence <= previous
                        or not active["writer_base"] <= base_revision <= current
                    )
                else:
                    conflict = base_revision != current
                if conflict:
                    raise PilotError("draft_conflict", extra={"revision": current})
                active.update(
                    draft=draft,
                    selected_choice=selected_choice,
                    draft_revision=current + 1,
                    draft_writer=writer_id,
                    draft_sequence=sequence,
                    writer_base=active["writer_base"] if same_writer else current,
                )
                self._save_doc(doc)
            return {
                "saved": True,
                "round_id": round_id,
                "item_id": item_id,
                "presentation_id": active.get("presentation_id", "legacy"),
                "draft": active["draft"],
                "selected_choice": active.get("selected_choice"),
                "draft_revision": active["draft_revision"],
                "writer_id": writer_id,
                "sequence": sequence,
            }

    def advance(
        self,
        course_id: str,
        *,
        concept_id: str,
        round_id: str,
        action: str,
        material_id: str | None = None,
        version: str | None = None,
        presentation_id: str | None = None,
    ) -> dict[str, object]:
        concept = self._validate_concept(concept_id)
        stages = {
            "explain_done": {"explain"},
            "retry_new": {"explain_review", "done"},
            "delayed": {"waiting_delayed", "done"},
            "skip": {"diagnostic", "followup", "new", "delayed"},
        }
        if action not in stages:
            raise PilotError("invalid_action")
        with self._lock, study_data_lock(self.root.parent):
            self._load_course(course_id)
            self._require_round_open(course_id, round_id)
            doc = self._load_doc(course_id, concept)
            material = self._material_for_round(course_id, doc, round_id, material_id)
            if version and version != material.version:
                raise PilotError("stale_version")
            active = self._ensure_active(doc, course_id, material, concept, round_id=round_id)
            self._check_presentation(active, presentation_id)
            if active["stage"] not in stages[action]:
                raise PilotError("invalid_action")
            if self._paused(doc):
                raise PilotError("stale_state")
            group = GROUPS_BY_ID[active["group_id"]]
            if action == "delayed":
                delayed = self._delayed_info(doc, self._now_dt(), material)
                if delayed["seen"]:
                    raise PilotError("invalid_action")
                if not delayed["eligible"]:
                    raise PilotError(
                        "delayed_locked",
                        extra={
                            "unlock_at": delayed["unlock_at"],
                            "remaining_seconds": delayed["remaining_seconds"],
                        },
                    )
                self._show_item(doc, active, group.delayed.id, "delayed")
                active["baseline_id"] = self._baseline(doc, active)["attempt_id"]
            else:
                self._next_practice(doc, active, group)
            if action == "skip":
                active["last_attempt_id"] = ""
            self._save_doc(doc)
            return self._build_payload(course_id, material_id=material.id, concept_id=concept)

    def _find_attempt(
        self, doc: dict[str, Any], attempt_id: str, *, item_id: str | None = None
    ) -> dict[str, Any]:
        for row in doc.get("attempts", []):
            if (
                isinstance(row, dict)
                and row.get("attempt_id") == attempt_id
                and (item_id is None or row.get("item_id") == item_id)
            ):
                return row
        raise PilotError("unknown_attempt")

    def dispute(
        self,
        course_id: str,
        *,
        concept_id: str,
        round_id: str,
        item_id: str,
        attempt_id: str,
        note: str = "",
    ) -> dict[str, object]:
        concept = self._validate_concept(concept_id)
        with self._lock:
            self._load_course(course_id)
            self._require_round_open(course_id, round_id)
            with study_data_lock(self.root.parent):
                doc = self._load_doc(course_id, concept)
                attempt = self._find_attempt(doc, attempt_id, item_id=item_id)
                self._select_material(doc, attempt.get("material_id"))
                try:
                    material = self._resolve_material(course_id, attempt.get("material_id"))
                except PilotError:
                    material = None
                if attempt.get("round_id") != round_id:
                    raise PilotError("stale_round")
                if attempt.get("revoked"):
                    raise PilotError("attempt_revoked")
                if attempt.get("dispute_resolution"):
                    raise PilotError("dispute_closed")
                if not attempt.get("disputed"):
                    attempt["disputed"] = True
                    attempt["dispute_note"] = str(note or "")[:500]
                    attempt["dispute_opened_at"] = _iso(self._now_dt())
                    self._save_doc(doc)
                payload = self._build_payload(
                    course_id,
                    material_id=attempt.get("material_id"),
                    concept_id=concept,
                )
                payload["dispute_attempt"] = self._public_attempt(
                    doc, attempt, current_material=material
                )
                return payload

    def resolve_dispute(
        self,
        course_id: str,
        *,
        concept_id: str,
        round_id: str,
        item_id: str,
        attempt_id: str,
        action: str,
    ) -> dict[str, object]:
        concept = self._validate_concept(concept_id)
        action = str(action or "").strip()
        if action not in {"accept", "revoke"}:
            raise PilotError("invalid_action")
        with self._lock:
            self._load_course(course_id)
            self._require_round_open(course_id, round_id)
            with study_data_lock(self.root.parent):
                doc = self._load_doc(course_id, concept)
                attempt = self._find_attempt(doc, attempt_id, item_id=item_id)
                self._select_material(doc, attempt.get("material_id"))
                try:
                    material = self._resolve_material(course_id, attempt.get("material_id"))
                except PilotError:
                    material = None
                if attempt.get("round_id") != round_id:
                    raise PilotError("stale_round")
                if attempt.get("dispute_resolution"):
                    if attempt.get("dispute_resolution") == action and not attempt.get("disputed"):
                        payload = self._build_payload(
                            course_id,
                            material_id=attempt.get("material_id"),
                            concept_id=concept,
                        )
                        payload["resolved_attempt"] = self._public_attempt(
                            doc, attempt, current_material=material
                        )
                        payload["replayed"] = True
                        return payload
                    raise PilotError("dispute_closed")
                if attempt.get("revoked"):
                    raise PilotError("attempt_revoked")
                if not attempt.get("disputed"):
                    raise PilotError("not_disputed")
                attempt["disputed"] = False
                attempt["dispute_resolution"] = action
                if action == "revoke":
                    attempt["revoked"] = True
                    if attempt.get("role") == "diagnostic":
                        # A follow-up branch was only asked because of this
                        # diagnostic answer; it retires with it.
                        for row in doc.get("attempts", []):
                            if (
                                isinstance(row, dict)
                                and row is not attempt
                                and row.get("round_id") == attempt.get("round_id")
                                and row.get("concept_id") == concept
                                and row.get("role") == "followup"
                                and not row.get("revoked")
                            ):
                                row["disputed"] = False
                                row["revoked"] = True
                                row["dispute_resolution"] = "revoked_with_parent"
                    active = doc.get("active")
                    if (
                        isinstance(active, dict)
                        and active.get("round_id") == attempt.get("round_id")
                        and active.get("last_attempt_id") == attempt_id
                        and active.get("stage") not in {"new", "delayed"}
                        and not retired(attempt)
                    ):
                        reset_input(active)
                        active["correction"] = True
                        stage_before = str(attempt.get("stage_before") or "")
                        active.update(
                            {
                                "stage": stage_before or "diagnostic",
                                "role": (
                                    "followup"
                                    if stage_before == "followup"
                                    else "diagnostic"
                                    if stage_before == "diagnostic"
                                    else stage_before
                                    if stage_before in {"new", "delayed"}
                                    else "diagnostic"
                                ),
                                "item_id": str(attempt.get("item_id") or ""),
                                "draft": "",
                                "hint_mode": attempt.get("hint_mode_before"),
                                "cause": None,
                                "stage_note": "已撤销该次判断，可以重新作答。",
                                "followup_for": (
                                    str(active.get("followup_for") or "")
                                    if stage_before == "followup"
                                    else ""
                                ),
                            }
                        )
                        if stage_before == "followup":
                            for group in GROUPS_BY_ID.values():
                                if (
                                    group.first.followup is not None
                                    and group.first.followup.id == str(attempt.get("item_id") or "")
                                ):
                                    active["followup_for"] = group.first.id
                                    break
                self._save_doc(doc)
            payload = self._build_payload(
                course_id,
                material_id=attempt.get("material_id"),
                concept_id=concept,
            )
            payload["resolved_attempt"] = self._public_attempt(
                doc, attempt, current_material=material, replayed=False
            )
            return payload

    def clear(
        self, course_id: str, *, concept_id: str | None = None, confirm: bool = False
    ) -> dict[str, object]:
        if not confirm:
            raise PilotError("confirm_required")
        if concept_id is not None:
            concept_id = self._validate_concept(concept_id)
        with self._lock:
            with study_data_lock(self.root.parent):
                concepts = [concept_id] if concept_id else list(CONCEPT_IDS)
                cleared_concepts: list[str] = []
                cleared_rounds: list[str] = []
                for cid in concepts:
                    path = self._doc_path(course_id, cid)
                    try:
                        doc = self._load_doc(course_id, cid)
                    except PilotError:
                        continue
                    if not path.exists():
                        continue
                    active = doc.get("active")
                    if isinstance(active, dict) and active.get("round_id"):
                        cleared_rounds.append(str(active["round_id"]))
                    for saved in doc.get("other_materials", {}).values():
                        if saved.get("round_id"):
                            cleared_rounds.append(str(saved["round_id"]))
                    for row in doc.get("attempts", []):
                        if isinstance(row, dict) and row.get("round_id"):
                            cleared_rounds.append(str(row["round_id"]))
                    for row in doc.get("reveals", []):
                        if isinstance(row, dict) and row.get("round_id"):
                            cleared_rounds.append(str(row["round_id"]))
                    path.unlink(missing_ok=True)
                    cleared_concepts.append(cid)
                if cleared_rounds:
                    existing = self._cleared_rounds(course_id)
                    existing.update(cleared_rounds)
                    atomic_write_json(
                        self._cleared_path(course_id),
                        {
                            "version": 1,
                            "course_id": course_id,
                            "cleared_rounds": sorted(existing),
                        },
                    )
                return {
                    "cleared": True,
                    "course_id": course_id,
                    "concepts": cleared_concepts,
                    "round_ids": sorted(set(cleared_rounds)),
                }


_STORES: dict[Path, ProbabilityPilotStore] = {}
_STORE_LOCK = threading.Lock()


def get_probability_pilot_store() -> ProbabilityPilotStore:
    root = _default_root().resolve()
    with _STORE_LOCK:
        store = _STORES.get(root)
        if store is None:
            store = _STORES[root] = ProbabilityPilotStore(root=root)
        return store


def reset_probability_pilot_store() -> None:
    """Drop cached stores (tests and workspace switches use this)."""
    with _STORE_LOCK:
        _STORES.clear()


__all__ = [
    "DELAYED_SECONDS",
    "ENV_FLAG",
    "PilotError",
    "ProbabilityPilotStore",
    "get_probability_pilot_store",
    "pilot_enabled",
    "reset_probability_pilot_store",
]
