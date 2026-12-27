"""Berkson selection on A or B, starting from an independent population."""

from collections.abc import Mapping
from fractions import Fraction
from typing import cast

from ..contracts import Calculation, ErrorCode, Facts, PackError, positive_facts
from ..oracle import _require


def calculate(facts: Facts, change: str, rule: str) -> Calculation:
    keys = ("both", "aOnly", "bOnly", "neither")
    counts = positive_facts(facts, *keys)
    for key, count in counts.items():
        if count > 10000:
            raise PackError(ErrorCode.E_DOMAIN, f"/facts/{key}", "at most 10000 per cell")
    both, a_only, b_only, neither = (counts[key] for key in keys)
    if both * neither != a_only * b_only:
        raise PackError(ErrorCode.E_DOMAIN, "/facts", "A and B must start independent")

    # The gate removes only people who failed both tests. Every A passer stays.
    a_passed = both + a_only
    b_passed = both + b_only
    admitted = a_passed + b_only
    total = admitted + neither
    given_a = Fraction(both, a_passed)

    def pair(size: int) -> tuple[Fraction, Fraction]:
        pool_rate = Fraction(b_passed, size)
        return (given_a if rule == "given_a" else pool_rate, pool_rate)

    return Calculation(
        pair(total),
        pair(admitted),
        {
            "cells_before": [both, a_only, b_only, neither],
            "cells_after": [both, a_only, b_only, 0],
            "total": total,
            "admitted": admitted,
            "a_passed": a_passed,
            "b_passed": b_passed,
        },
    )


def verify_oracle(facts: Facts, change: str, rule: str, result: Calculation) -> str:
    # In cell order 11, 10, 01, 00, A is the first two cells and B every other cell.
    counts = cast(Mapping[str, int], facts)
    cells = (counts["both"], counts["aOnly"], counts["bOnly"], counts["neither"])
    admitted = cells[:3]
    for stage, pool in (("before", cells), ("after", admitted)):
        a_group = pool[:2]
        conditional = Fraction(a_group[0], sum(a_group))
        baseline = Fraction(sum(pool[::2]), sum(pool))
        _require(conditional == baseline if stage == "before" else conditional < baseline, "/facts")
        candidate = {"given_a": conditional, "pool_rate": baseline}[rule]
        pair = getattr(result, stage)
        _require(
            pair == (candidate, baseline) and all(type(value) is Fraction for value in pair),
            "/" + stage,
        )
    _require(
        result.derived
        == {
            "cells_before": list(cells),
            "cells_after": [*admitted, 0],
            "total": sum(cells),
            "admitted": sum(admitted),
            "a_passed": sum(cells[:2]),
            "b_passed": sum(cells[::2]),
        },
        "/derived",
    )
    # Numeric equality alone would accept True for one person or 0.0 for an empty cell.
    for field in result.derived.values():
        entries = field if isinstance(field, list) else (field,)
        _require(all(type(entry) is int for entry in entries), "/derived")
    return "subset_counts.v1"
