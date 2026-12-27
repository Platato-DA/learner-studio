"""Re-resolve approved sources in the current account, without learning writes."""

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re

from deeptutor.multi_user.context import get_current_user
from deeptutor.multi_user.learning_access import (
    assert_learning_material,
    assert_learning_surface,
    current_learning_policy,
)
from deeptutor.services.course_materials import (
    PAGE_UNAVAILABLE,
    CourseMaterialService,
)
from deeptutor.services.course_materials.extract import (
    OCR_CONFIDENCE_MIN,
    TEXT_SUFFIXES,
    legacy_slide_body,
)
from deeptutor.services.course_materials.types import (
    REASON_FORMULA_TEXT_INCOMPLETE,
    REASON_OCR_LOW_CONFIDENCE,
)
from deeptutor.services.courses import CourseNotFoundError, get_course_service
from deeptutor.services.partners.scope import is_partner_user_id
from deeptutor.services.workspace.context import get_workspace_scope, resolve_workspace_scope

from .contracts import StudyCase
from .pack import load_builtin_pack
from .registry import BUILTINS, profile_for


class InvalidLabRequest(ValueError):
    """The supplied coordinates or operation do not apply to this source."""


class BindingConflict(ValueError):
    """A different source or operation requires a fresh prepare."""


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def binding_digest(
    run_id: str, origin: dict, source_digest: str, locale: str, change: str, rule: str | None
) -> str:
    identity = {
        "run_id": run_id,
        "origin": origin,
        "source_digest": source_digest,
        "locale": locale,
        "change": change,
        "rule": rule,
    }
    return digest(json.dumps(identity, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def active_scope() -> tuple[str, str]:
    user = get_current_user()
    scope = get_workspace_scope()
    if not user.id or is_partner_user_id(user.id):
        raise PermissionError
    if scope and (
        scope.archived
        or (scope.workspace_id and resolve_workspace_scope(scope.workspace_id) != scope)
    ):
        raise PermissionError
    return user.id, scope.workspace_id if scope else ""


def check_course(course_id: str) -> None:
    if get_course_service().get(course_id).status != "active":
        raise CourseNotFoundError(course_id)


def load_selection(origin: dict, change: str, rule: str | None) -> StudyCase:
    builtin = BUILTINS.get(origin["id"])
    if not builtin or origin["kind"] != "pack":
        raise InvalidLabRequest
    if origin["rev"] != builtin.rev:
        raise BindingConflict
    profile = profile_for(builtin.profile)
    if change not in profile.changes or (rule is not None and rule not in profile.rules):
        raise InvalidLabRequest
    return load_builtin_pack(origin["id"], origin["rev"])


def course_labs_enabled() -> bool:
    # A model, turn config or saved chat preference cannot turn the experiment on.
    return os.environ.get("DEEPTUTOR_REASONING_LABS") == "1" and current_learning_policy() is None


def bind_course_lab(course_id: str, selection: dict) -> dict:
    owner, workspace = active_scope()
    check_course(course_id)
    case = load_selection(selection["origin"], selection["change"], selection["rule"])
    return {
        "owner": owner,
        "workspace": workspace,
        "course_id": course_id,
        "selection": selection,
        "digest": case.digest,
    }


@dataclass(frozen=True)
class PageSource:
    text: str
    page_kind: str
    source_digest: str
    readable: bool


def _page_permission(origin: dict) -> tuple[str, str]:
    scope = active_scope()
    assert_learning_surface("reading")
    assert_learning_material(origin["material_id"])
    check_course(origin["course_id"])
    return scope


def verified_page(origin: dict) -> PageSource:
    scope = _page_permission(origin)
    course, material, version = origin["course_id"], origin["material_id"], origin["version"]
    # The singleton can reconcile interrupted import jobs on first open.
    service = CourseMaterialService(reconcile=False)
    location = (course, material, origin["page"])
    first = service.page_text(*location)
    if first["version"] != version:
        raise BindingConflict
    record = service.get_material(course, material)
    _, original = service.read_original(course, material, version=version)
    page = first["page"]
    text = page["text"]
    if record.page_kind == "slide":
        # Speaker notes are indexed for search, never for slide cloze.
        boundary = page.get("body_chars")
        text = (
            legacy_slide_body(original, page["number"], text)
            if boundary is None
            else text[:boundary]
        )
    if _page_permission(origin) != scope:
        raise PermissionError
    current = service.page_text(*location)
    if current != first or record.version != version:
        raise BindingConflict
    if current["material_id"] != material or page["number"] != origin["page"]:
        raise BindingConflict
    readable = (
        bool(text.strip())
        and not (len(text) < origin["end"] <= len(page["text"]))
        and page["status"] != PAGE_UNAVAILABLE
        and page["reason"] not in (REASON_OCR_LOW_CONFIDENCE, REASON_FORMULA_TEXT_INCOMPLETE)
        and not (page["ocr"] and page.get("ocr_confidence", -1) < OCR_CONFIDENCE_MIN)
    )
    # A new extraction can change the page while retaining the same original bytes.
    signature = digest(json.dumps([scope, record.page_kind, text], ensure_ascii=False))
    # Text chunks have no physical pages. Keep the stored extraction in the signature.
    page_kind = (
        "block" if Path(record.filename).suffix.lower() in TEXT_SUFFIXES else record.page_kind
    )
    return PageSource(text, page_kind, signature, readable)


# Offsets are Unicode code points in the stored text, never PDF span offsets.
_SENTENCE_END = re.compile(r"[。！？!?\r\n]|\.(?=\s|$)")
_NEGATION = re.compile(
    r"不|无|并非|非(?!常|洲)|没|未(?!来)|勿|禁止|"
    r"\b(?:not|no|never|neither|nor|without|cannot|none|nothing|nobody|nowhere)\b|n['’]t\b",
    re.IGNORECASE | re.ASCII,
)
_UNFINISHED_CLAUSE = re.compile(
    r"^(?:只有(?!.*才)|如果(?!.*[就则])|只要(?!.*就)|(?:if|unless|because)\b)[^,，]+$|"
    r"(?:[,，、;；:：…—-]|才能|不能|必须|需要|可以|应该|能够|如果|只有|因为|所以|或者|以及|的|与|和|是|在|"
    r"\b(?:a|an|the|and|or|if|because|to|of|with|without|can|could|must|should|will|would|is|are|not))$",
    re.IGNORECASE | re.ASCII,
)


def cloze_parts(text: str, start: int, end: int, quote_digest: str) -> tuple[str, str, str]:
    if not 0 <= start < end <= len(text):
        raise InvalidLabRequest
    original = text[start:end]
    if digest(original) != quote_digest:
        raise BindingConflict
    if not original.strip() or _SENTENCE_END.search(original):
        raise InvalidLabRequest
    first = 0
    last = len(text)
    for stop in _SENTENCE_END.finditer(text):
        if stop.start() < start:
            first = stop.end()
        else:
            last = stop.end()
            break
    if last - first > 280:
        raise InvalidLabRequest
    return text[first:start], original, text[end:last]


def cloze_issue(left: str, original: str, right: str) -> str | None:
    sentence = left + original + right
    # Check word boundaries in the source, not at the edges of the selection.
    start, end = len(left), len(left) + len(original)
    if any(m.start() < end and m.end() > start for m in _NEGATION.finditer(sentence)):
        return "negation_selected"
    word = original.strip().casefold()
    if word in left.casefold() or word in right.casefold():
        return "repeated_answer"
    # A page or line break can end a complete statement or cut it mid-clause.
    if not any(c.isalnum() for c in left + right):
        return "incomplete_sentence"
    sentence = sentence.strip()
    if not sentence.endswith((".", "。", "!", "！", "?", "？")) and _UNFINISHED_CLAUSE.search(
        sentence
    ):
        return "incomplete_sentence"
    return None
