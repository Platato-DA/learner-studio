"""Per-course glossary: terms the courseware named, plus the student's own translations.

Two sources of truth, merged on read:

- Derived entries come from the knowledge points the parser already extracted —
  each ``terms`` list on a point is re-read here, never recomputed from raw
  text, so the glossary always agrees with what the materials page shows. When
  a point names exactly one term in each script (one Latin-script term and one
  CJK term), that pair is reported as an ``original`` translation: the
  bilingual pairing the file itself made.
- Suggested entries are written by the student through the API and stored
  separately under the course-materials directory. They are keyed by course
  and term, not by material version, so realignment and re-parsing cannot
  discard them; a suggestion whose term stops appearing simply stays until it
  is deleted, and a term no material uses can still carry one.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import threading
import time
from typing import Iterable, Iterator

from deeptutor.services.course_materials.types import sanitise_segment
from deeptutor.services.file_io import atomic_write_json
from deeptutor.services.path_service import get_path_service

#: A single point's source list is capped so one frequently-cited term does not
#: produce an unbounded payload.
MAX_SOURCES_PER_TERM = 12
#: Hard ceiling on glossary size — a workbook's worth of terms, not a corpus.
MAX_TERMS = 500


def _language_of(term: str) -> str:
    """Best-effort script tag for a term, used for the language column."""
    if re.search(r"[぀-ヿ]", term):
        return "ja"
    if re.search(r"[가-힯]", term):
        return "ko"
    if re.search(r"[一-鿿]", term):
        return "zh"
    if re.search(r"[Ѐ-ӿ]", term):
        return "ru"
    return "en"


def _key_of(term: str) -> str:
    """Storage key for a term: spacing and case do not make two entries."""
    return " ".join(str(term or "").casefold().split())


def _sources(point: object, material: object) -> dict[str, object]:
    return {
        "material_id": getattr(material, "id", ""),
        "filename": getattr(material, "filename", ""),
        "point_id": getattr(point, "id", ""),
        "page": getattr(point, "page", 0),
    }


def _entry(*, term: str, origin: str) -> dict[str, object]:
    return {
        "term": term,
        "language": _language_of(term),
        "origin": origin,
        "sources": [],
        "translations": [],
    }


def _paired_translations(terms: list[str]) -> Iterator[tuple[str, str]]:
    """The original bilingual pairs inside one point's term list.

    Conservative on purpose: a pair is only called original when the point
    offers exactly one term per script side. Two Chinese terms next to two
    English ones would make the pairing a guess, and the glossary reports
    what the file says, not what it might have meant.
    """
    zh_side = [term for term in terms if _language_of(term) != "en"]
    en_side = [term for term in terms if _language_of(term) == "en"]
    if len(zh_side) == 1 and len(en_side) == 1:
        yield zh_side[0], en_side[0]


class CourseGlossaryService:
    """Workspace-scoped glossary store, one file per course."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or (get_path_service().get_workspace_dir() / "course-materials")

    # -- persistence ------------------------------------------------------

    def _glossary_file(self, course_id: str) -> Path:
        return self.root / sanitise_segment(course_id, limit=48) / "glossary.json"

    def _load_suggestions(self, course_id: str) -> dict[str, dict[str, object]]:
        path = self._glossary_file(course_id)
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, json.JSONDecodeError):
            return {}
        rows = raw.get("suggestions", {}) if isinstance(raw, dict) else {}
        suggestions: dict[str, dict[str, object]] = {}
        for key, row in rows.items() if isinstance(rows, dict) else []:
            if not isinstance(row, dict):
                continue
            term = str(row.get("term") or "").strip()
            translation = str(row.get("translation") or "").strip()
            if not term or not translation:
                continue
            suggestions[key] = {
                "term": term[:160],
                "translation": translation[:160],
                "updated_at": float(row.get("updated_at") or 0.0),
            }
        return suggestions

    def _save_suggestions(self, course_id: str, suggestions: dict[str, dict[str, object]]) -> None:
        path = self._glossary_file(course_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_json(path, {"suggestions": suggestions})

    # -- read -------------------------------------------------------------

    def glossary(
        self,
        course_id: str,
        materials: Iterable[object],
    ) -> dict[str, object]:
        """Derived terms merged with the student's suggested translations."""
        entries: dict[str, dict[str, object]] = {}
        for material in materials:
            version = getattr(material, "version", "")
            material_id = getattr(material, "id", "")
            filename = getattr(material, "filename", "")
            for point in getattr(material, "knowledge_points", []) or []:
                terms = [
                    str(term).strip()
                    for term in (getattr(point, "terms", None) or [])
                    if str(term).strip()
                ]
                if not terms:
                    continue
                material_label = f"{filename} · v{str(version)[:8]}"
                for term in terms:
                    key = _key_of(term)
                    if key not in entries:
                        if len(entries) >= MAX_TERMS:
                            continue
                        entries[key] = _entry(term=term, origin="derived")
                    entry = entries[key]
                    source = {
                        **_sources(point, material),
                        "material_label": material_label,
                    }
                    if (
                        source not in entry["sources"]
                        and len(entry["sources"]) < MAX_SOURCES_PER_TERM
                    ):
                        entry["sources"].append(source)
                for left, right in _paired_translations(terms):
                    for term, counterpart in ((left, right), (right, left)):
                        entry = entries.setdefault(
                            _key_of(term), _entry(term=term, origin="derived")
                        )
                        pairing = {
                            "text": counterpart,
                            "language": _language_of(counterpart),
                            "kind": "original",
                            "updated_at": None,
                        }
                        if pairing["text"] not in {item["text"] for item in entry["translations"]}:
                            entry["translations"].append(pairing)

        suggestions = self._load_suggestions(course_id)
        for key, suggestion in suggestions.items():
            entry = entries.setdefault(
                key, _entry(term=str(suggestion["term"]), origin="suggested")
            )
            entry["translations"].append(
                {
                    "text": suggestion["translation"],
                    "language": _language_of(str(suggestion["translation"])),
                    "kind": "suggested",
                    "updated_at": suggestion["updated_at"],
                }
            )

        ordered = sorted(
            entries.values(),
            key=lambda item: (str(item["term"]).casefold(), str(item["term"])),
        )
        return {"course_id": course_id, "entries": ordered, "suggested": len(suggestions)}

    # -- write ------------------------------------------------------------

    def set_translation(
        self,
        course_id: str,
        term: str,
        translation: str,
        materials: Iterable[object],
    ) -> dict[str, object]:
        """Attach, replace or remove one student translation for a term.

        An empty ``translation`` deletes the suggestion. Suggestions are stored
        under the term key rather than any material id, so realignment and a
        new file version leave them untouched.
        """
        clean_term = " ".join(str(term or "").split()).strip()
        if not clean_term:
            raise ValueError("A term is required.")
        key = _key_of(clean_term)
        suggestions = self._load_suggestions(course_id)
        clean_translation = " ".join(str(translation or "").split()).strip()
        if clean_translation:
            suggestions[key] = {
                "term": clean_term[:160],
                "translation": clean_translation[:160],
                "updated_at": time.time(),
            }
        else:
            suggestions.pop(key, None)
        self._save_suggestions(course_id, suggestions)
        return self.glossary(course_id, materials)


#: One service per workspace root; see the same rule in the course-material
#: service — the process serves several accounts and must not pin the first
#: caller's directory for everyone after it.
_SERVICES: dict[str, CourseGlossaryService] = {}
_SERVICE_LOCK = threading.Lock()


def get_course_glossary_service() -> CourseGlossaryService:
    root = get_path_service().get_workspace_dir() / "course-materials"
    key = str(root)
    with _SERVICE_LOCK:
        service = _SERVICES.get(key)
        if service is None:
            service = CourseGlossaryService(root=root)
            _SERVICES[key] = service
        return service


def reset_course_glossary_service() -> None:
    """Drop every cached service (tests and workspace switches use this)."""
    with _SERVICE_LOCK:
        _SERVICES.clear()


__all__ = [
    "CourseGlossaryService",
    "get_course_glossary_service",
    "reset_course_glossary_service",
]
