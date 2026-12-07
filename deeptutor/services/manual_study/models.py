"""Bounded manual practice contracts. These are self-reports, never AI grades."""

from __future__ import annotations

from datetime import datetime, time, timedelta
from pathlib import PurePosixPath
import re
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, Field, StrictInt, field_validator, model_validator

Rating = Literal["again", "hard", "good", "easy"]
REVIEW_SECONDS = {"again": 600, "hard": 86400, "good": 259200, "easy": 604800}
ExerciseStatus = Literal["active", "paused", "archived"]


def normalize_tags(values: list[str]) -> list[str]:
    if len(values) > 30:
        raise ValueError("Use at most 30 tags.")
    result = []
    for value in values:
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value.strip()) > 60
            or "\x00" in value
        ):
            raise ValueError("Tags must contain 1–60 characters.")
        value = value.strip()
        if value not in result:
            result.append(value)
    return result


class NoteReference(BaseModel):
    model_config = ConfigDict(extra="forbid")
    notebook_id: str = Field(min_length=1, max_length=128)
    record_id: str = Field(min_length=1, max_length=128)

    @field_validator("notebook_id", "record_id")
    @classmethod
    def safe_id(cls, value):
        if any(char in value for char in ("/", "\\", "\x00")) or value in {".", ".."}:
            raise ValueError("Choose a saved note from this workspace.")
        return value


class SourceReference(BaseModel):
    """Original bytes identity, with a physical PDF page only when verified."""

    model_config = ConfigDict(extra="forbid")
    kind: Literal["local_original", "selected_text"] = "local_original"
    kb_ref: str = Field(min_length=1, max_length=500)
    document_key: str = Field(min_length=1, max_length=1000)
    source_digest: str
    origin_account: str | None = None
    page_index: StrictInt | None = Field(default=None, ge=0, le=99)
    text_digest: str | None = None
    parser_signature: str | None = Field(default=None, max_length=200)
    char_start: StrictInt | None = Field(default=None, ge=0)
    char_end: StrictInt | None = Field(default=None, ge=0)
    line_start: StrictInt | None = Field(default=None, ge=1)
    line_end: StrictInt | None = Field(default=None, ge=1)

    @field_validator("document_key")
    @classmethod
    def safe_key(cls, value):
        if (
            "\\" in value
            or "\x00" in value
            or PurePosixPath(value).is_absolute()
            or any(part in {"", ".", ".."} for part in value.split("/"))
        ):
            raise ValueError("Choose an original file inside its library.")
        if PurePosixPath(value).suffix.lower() not in {
            ".pdf",
            ".md",
            ".markdown",
            ".txt",
            ".pptx",
            ".docx",
        }:
            raise ValueError("Choose a PDF, Markdown, TXT, PPTX or DOCX original.")
        return value

    @field_validator("source_digest", "text_digest", "origin_account")
    @classmethod
    def digest(cls, value):
        if value is not None and not re.fullmatch(r"[a-f0-9]{64}", value):
            raise ValueError("Invalid original version digest.")
        return value

    @model_validator(mode="after")
    def location(self):
        if "\x00" in self.kb_ref:
            raise ValueError("Invalid library reference.")
        text_fields = (
            self.text_digest,
            self.parser_signature,
            self.char_start,
            self.char_end,
            self.line_start,
            self.line_end,
        )
        if self.kind == "selected_text" and any(value is None for value in text_fields):
            raise ValueError("A selected-text reference requires its original text anchors.")
        if self.kind == "local_original" and any(value is not None for value in text_fields):
            raise ValueError("A file reference cannot invent text anchors.")
        if self.kind == "local_original" and not self.kb_ref.startswith(
            ("account:kb:", "workspace:", "admin:kb:")
        ):
            raise ValueError("Select the original's stable library identity first.")
        if self.kb_ref.startswith("workspace:"):
            workspace, separator, name = self.kb_ref[len("workspace:") :].partition(":kb:")
            if not workspace or not separator or not name:
                raise ValueError("Invalid original library identity.")
        if self.kb_ref in {"account:kb:", "admin:kb:"}:
            raise ValueError("Invalid original library identity.")
        if self.page_index is not None and not self.document_key.lower().endswith(
            (".pdf", ".pptx")
        ):
            raise ValueError("Choose a physical PDF page or PPTX slide.")
        return self


class StudyLinks(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tags: list[str] = Field(default_factory=list, max_length=30)
    related_notes: list[NoteReference] = Field(default_factory=list, max_length=30)
    related_attempts: list[UUID] = Field(default_factory=list, max_length=30)
    sources: list[SourceReference] = Field(default_factory=list, max_length=12)

    @field_validator("tags")
    @classmethod
    def valid_tags(cls, values):
        return normalize_tags(values)


class ExercisePatch(StudyLinks):
    expected_revision: StrictInt = Field(ge=1)
    status: ExerciseStatus | None = None


class SourceResolveRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kb_ref: str = Field(min_length=1, max_length=500)
    document_key: str = Field(min_length=1, max_length=1000)
    page_index: StrictInt | None = Field(default=None, ge=0, le=99)


class SourceCheckRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sources: list[SourceReference] = Field(max_length=12)


class AttemptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", revalidate_instances="always")

    request_id: UUID
    exercise_id: UUID | None = None
    expected_revision: StrictInt | None = Field(default=None, ge=1)
    topic: str = Field(default="", max_length=200)
    question: str = Field(min_length=1, max_length=12000)
    answer: str = Field(min_length=1, max_length=40000)
    reflection: str = Field(default="", max_length=12000)
    rating: Rating
    tags: list[str] | None = None
    related_notes: list[NoteReference] | None = None
    related_attempts: list[UUID] | None = None
    sources: list[SourceReference] | None = None

    @model_validator(mode="after")
    def links(self):
        # Omitted v2 fields stay absent from the original v1 request digest.
        values = {
            key: getattr(self, key)
            for key in StudyLinks.model_fields
            if getattr(self, key) is not None
        }
        normalized = StudyLinks.model_validate(values)
        for key in values:
            setattr(self, key, getattr(normalized, key))
        return self

    @field_validator("question", "answer")
    @classmethod
    def required_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Question and answer must contain text.")
        return value

    @field_validator("topic", "question", "answer", "reflection")
    @classmethod
    def plain_text(cls, value: str) -> str:
        if "\x00" in value:
            raise ValueError("Text cannot contain NUL characters.")
        return value

    @model_validator(mode="after")
    def valid_self_assessment(self):
        if self.rating in {"again", "hard"} and not self.reflection.strip():
            raise ValueError("Write a reflection when choosing again or hard.")
        if self.exercise_id is not None and self.expected_revision is None:
            raise ValueError("expected_revision is required for an existing exercise.")
        if self.exercise_id is None and self.expected_revision is not None:
            raise ValueError("A new exercise cannot specify expected_revision.")
        return self


class Exercise(StudyLinks):
    id: UUID
    topic: str
    question: str
    revision: int
    due_at: float
    last_attempt_id: UUID
    attempt_count: int
    updated_at: float
    status: ExerciseStatus = "active"


class Attempt(StudyLinks):
    id: UUID
    exercise_id: UUID
    revision: int
    topic: str
    question: str
    answer: str
    reflection: str
    rating: Rating
    created_at: float
    due_at: float
    source: Literal["self_assessment"] = "self_assessment"


class AttemptResult(BaseModel):
    attempt: Attempt
    exercise: Exercise
    replayed: bool


def day_bounds(now: float, timezone: str = "America/New_York") -> tuple[float, float]:
    """Local calendar days, including 23/25-hour DST days."""
    try:
        zone = ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError, TypeError) as exc:
        raise ValueError("Choose a valid IANA timezone.") from exc
    date = datetime.fromtimestamp(now, zone).date()
    start = datetime.combine(date, time.min, zone)
    end = datetime.combine(date + timedelta(days=1), time.min, zone)
    return start.timestamp(), end.timestamp()
