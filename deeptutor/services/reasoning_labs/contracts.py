"""The engine receives facts, never author expectations or student answers."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from fractions import Fraction
from typing import Any, cast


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


def positive_facts(facts: Facts, *keys: str) -> Mapping[str, int]:
    """Numeric cases can also be constructed directly by engine callers."""
    if facts.keys() != set(keys):
        raise PackError(ErrorCode.E_DOMAIN, "/facts", "unexpected or missing facts")
    for key, value in facts.items():
        if type(value) is not int or value <= 0:
            raise PackError(ErrorCode.E_DOMAIN, f"/facts/{key}", "expected a positive integer")
    return cast(Mapping[str, int], facts)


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
