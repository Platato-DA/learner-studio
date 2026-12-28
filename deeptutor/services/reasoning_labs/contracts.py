"""The engine receives facts, never author expectations or student answers."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction
import re
from typing import Any, cast
import unicodedata


class ErrorCode(StrEnum):
    E_JSON = "E_JSON"
    E_SCHEMA = "E_SCHEMA"
    E_PROFILE = "E_PROFILE"
    E_DOMAIN = "E_DOMAIN"
    E_CANON = "E_CANON"
    E_WITNESS = "E_WITNESS"
    E_EXPECT = "E_EXPECT"
    E_VISIBILITY = "E_VISIBILITY"
    E_ORACLE = "E_ORACLE"


class PackError(ValueError):
    def __init__(self, code: ErrorCode, pointer: str, message: str, **details: Any):
        self.code = code
        self.pointer = pointer
        self.details = details
        self.message = message
        super().__init__(f"{code} {pointer} {message}")


Facts = Mapping[str, int | str]
Pair = tuple[Fraction, Fraction] | tuple[bool, bool]


_UNSAFE = re.compile(
    r"[<>\\`/]|"
    r"(?:\b[a-z][\w+.-]*://|\b(?:https?|file|data|javascript|vbscript|mailto):|\bwww\.)|"
    r"\bon[a-z]+\s*=|\b(?:eval|exec|alert)\s*\(|\]\(",
    re.IGNORECASE,
)
ANSWER_PATTERN = re.compile(
    r"\b(?:answer|solution)\s*(?:is\b|[:：=])|(?:答案|结果)\s*[是为:：=]", re.I
)


def require_plain_text(value: str, path: str) -> None:
    if (
        value != value.strip()
        or not unicodedata.is_normalized("NFC", value)
        or any(unicodedata.category(c) in {"Cc", "Cf", "Cs"} for c in value)
        or _UNSAFE.search(re.sub(r"\bkm/h\b|公里/时|(?<!\w)\d+/\d+(?!\w)", "", value))
    ):
        raise PackError(ErrorCode.E_SCHEMA, path, "expected plain NFC text")
    if ANSWER_PATTERN.search(value):
        raise PackError(ErrorCode.E_VISIBILITY, path, "remove the answer from the question")


_DASHES = str.maketrans({c: "-" for c in "‐‑‒–—―−"})
_FILLERS = re.compile(r"[\u034f\u115f\u1160\u2800\ufe00-\ufe0f\U000e0100-\U000e01ef]")


def label_key(value: str, path: str) -> str:
    """Compare single-line labels without changing their original display text."""
    require_plain_text(value, path)
    if "\u2028" in value or "\u2029" in value:
        raise PackError(ErrorCode.E_SCHEMA, path, "expected a single-line label")
    text = unicodedata.normalize("NFKC", value).casefold().translate(_DASHES)
    # NFKC maps the Hangul filler U+3164 to U+1160. Keep combining marks
    # in names, but a mark or a variation selector alone is not a label.
    key = " ".join(_FILLERS.sub("", text).split())
    if not any(unicodedata.category(c)[0] in "LNPS" for c in key):
        raise PackError(ErrorCode.E_SCHEMA, path, "expected a visible label")
    return key


def positive_facts(facts: Facts, *keys: str) -> Mapping[str, int]:
    """Numeric cases can also be constructed directly by engine callers."""
    if not isinstance(facts, Mapping) or facts.keys() != set(keys):
        raise PackError(ErrorCode.E_DOMAIN, "/facts", "unexpected or missing facts")
    for key, value in facts.items():
        if type(value) is not int or value <= 0:
            raise PackError(ErrorCode.E_DOMAIN, f"/facts/{key}", "expected a positive integer")
    return cast(Mapping[str, int], facts)


def whole_count(value: Fraction, pointer: str) -> int:
    """A finite cohort must realize each stated rate without rounding."""
    if value.denominator != 1:
        raise PackError(ErrorCode.E_DOMAIN, pointer, "rates must give whole numbers of people")
    return value.numerator


@dataclass(frozen=True)
class StudyCase:
    id: str
    rev: int
    profile: str
    facts: Facts
    digest: str


@dataclass(frozen=True)
class Calculation:
    before: Pair
    after: Pair
    derived: dict[str, Any]


@dataclass(frozen=True)
class CheckedRun:
    case: StudyCase
    change: str
    rule: str | None
    before: tuple[str | bool, ...]
    after: tuple[str | bool, ...]
    first_diff: str | None
    derived: dict[str, Any]
    oracle: str
