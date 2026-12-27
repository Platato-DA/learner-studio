"""The single calculation entry point for validated cases."""

from .contracts import CheckedRun, ErrorCode, PackError, Pair, StudyCase
from .registry import profile_for


def _wire(pair: Pair) -> tuple[str | bool, ...]:
    return tuple(value if type(value) is bool else str(value) for value in pair)


def evaluate(case: StudyCase, change: str, rule: str | None) -> CheckedRun:
    profile = profile_for(case.profile)
    if change not in profile.changes:
        raise PackError(ErrorCode.E_DOMAIN, "/change", "unsupported change for this profile")
    selected = profile.rules[0] if rule is None else rule
    if selected not in profile.rules:
        raise PackError(ErrorCode.E_DOMAIN, "/rule", "unsupported rule for this profile")

    result = profile.calculate(case.facts, change, selected)
    oracle = profile.verify(case.facts, change, selected, result)
    difference = None
    if any(h != r for h, r in (result.before, result.after)):
        difference = {
            "trip": "total_time" if selected == "fixed_time" else "duration_weight",
            "grid": "denominator",
            "logic": "implication_direction",
        }[profile.kind]
    return CheckedRun(
        case,
        change,
        rule,
        _wire(result.before),
        _wire(result.after),
        difference,
        result.derived,
        oracle,
    )
