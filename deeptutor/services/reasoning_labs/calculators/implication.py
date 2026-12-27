"""Compatibility of an observation with a necessary condition."""

from itertools import product

from ..contracts import Calculation, ErrorCode, Facts, PackError


def truth_row(badge: bool, entered: bool) -> dict[str, bool]:
    if type(badge) is not bool or type(entered) is not bool:
        raise PackError(ErrorCode.E_DOMAIN, "/facts", "both observations must be booleans")
    return {
        "entered": entered,
        "badge": badge,
        "necessary": not entered or badge,
        "converse": not badge or entered,
        "iff": entered == badge,
    }


def calculate(facts: Facts, change: str, rule: str) -> Calculation:
    if facts.keys() != {"event", "required"} or not all(
        isinstance(v, str) and v for v in facts.values()
    ):
        raise PackError(ErrorCode.E_DOMAIN, "/facts", "expected two event labels")
    if facts["event"] == facts["required"]:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/required", "need two distinct events")
    rows = [truth_row(b, e) for b, e in product((False, True), repeat=2)]
    before = rows[3]
    after = rows[2 if change == "stay_out" else 1]
    return Calculation(
        (before[rule], before["necessary"]), (after[rule], after["necessary"]), {"rows": rows}
    )
