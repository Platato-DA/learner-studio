"""Factual causation in a two-input OR model, without a liability determination."""

from itertools import product
import re
from typing import Any

from ..contracts import ANSWER_PATTERN, Calculation, ErrorCode, Facts, PackError, label_key
from ..oracle import _require

_VERDICT = re.compile(
    r"^(?:true|false|真|假)$|"
    r"(?:(?<![a-z0-9])(?:ness|but\s*[-_]?\s*for)|若无)\s*(?:test|检验)?\s*"
    r"(?:[:=]|is\b|为|是)\s*(?:(?:true|false|yes|no)(?![a-z])|[真假是否])"
)


def calculate(facts: Facts, change: str, rule: str) -> Calculation:
    keys = ("actorA", "actorB", "outcome")
    if facts.keys() != set(keys):
        raise PackError(ErrorCode.E_DOMAIN, "/facts", "expected two causes and one outcome")
    seen = set()
    for key in keys:
        label = facts[key]
        if type(label) is not str or not 1 <= len(label) <= 96:
            raise PackError(ErrorCode.E_DOMAIN, f"/facts/{key}", "expected a short text label")
        normalized = label_key(label, f"/facts/{key}")
        if ANSWER_PATTERN.search(normalized) or _VERDICT.search(normalized):
            raise PackError(
                ErrorCode.E_VISIBILITY, f"/facts/{key}", "remove the verdict from the label"
            )
        if normalized in seen:
            raise PackError(ErrorCode.E_DOMAIN, f"/facts/{key}", "need three distinct labels")
        seen.add(normalized)

    derived: dict[str, Any] = {}

    def pair(stage: str, b: bool) -> tuple[bool, bool]:
        actual = {"A": True, "B": b}
        # For OR each active cause suffices alone, and the empty set does not.
        minimal = [[cause] for cause, active in actual.items() if active]
        without_a = actual["B"]
        but_for = any(actual.values()) and not without_a
        ness = any("A" in group for group in minimal)
        derived["without_a_" + stage] = without_a
        derived["minimal_sets_" + stage] = minimal
        return (but_for if rule == "but_for" else ness), ness

    return Calculation(pair("before", False), pair("after", True), derived)


def verify_oracle(facts: Facts, change: str, rule: str, result: Calculation) -> str:
    """Test sufficiency in every completion, then discard nonminimal subsets."""
    _require(isinstance(result.derived, dict) and len(result.derived) == 4, "/derived")
    worlds = {
        frozenset(name for name, present in (("A", a), ("B", b)) if present): a or b
        for a, b in product((False, True), repeat=2)
    }
    for stage, actual, pair in (
        ("before", {"A"}, result.before),
        ("after", {"A", "B"}, result.after),
    ):
        without_a = worlds[frozenset(actual - {"A"})]
        sufficient = [
            subset
            for subset in worlds
            if subset <= actual
            and all(outcome for world, outcome in worlds.items() if subset <= world)
        ]
        minimal = sorted(
            sorted(s) for s in sufficient if not any(other < s for other in sufficient)
        )
        ness = any("A" in subset for subset in minimal)
        candidate = {"but_for": not without_a, "ness": ness}[rule]
        _require(pair == (candidate, ness) and all(type(v) is bool for v in pair), "/" + stage)
        _require(
            result.derived.get("without_a_" + stage) is without_a, "/derived/without_a_" + stage
        )
        _require(
            result.derived.get("minimal_sets_" + stage) == minimal, "/derived/minimal_sets_" + stage
        )
    return "minimal_sufficient_sets.v1"
