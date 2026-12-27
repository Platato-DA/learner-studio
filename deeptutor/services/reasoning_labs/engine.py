"""The single calculation entry point for validated cases."""

from fractions import Fraction

from .contracts import Calculation, CheckedRun, ErrorCode, PackError, Pair, StudyCase
from .oracle import _require
from .registry import profile_for


def _json_value(value: object) -> bool:
    if type(value) is dict:
        return all(type(k) is str and _json_value(v) for k, v in value.items())
    if type(value) is list:
        return all(_json_value(item) for item in value)
    return type(value) in (str, int, bool)


def _check_shape(result: Calculation) -> None:
    """Equality alone cannot distinguish JSON containers from their proxies."""
    _require(isinstance(result, Calculation), "")
    for name in ("before", "after"):
        pair = getattr(result, name, None)
        _require(
            type(pair) is tuple
            and len(pair) == 2
            and type(pair[0]) in (Fraction, bool)
            and type(pair[1]) is type(pair[0]),
            "/" + name,
        )
    derived = getattr(result, "derived", None)
    try:
        valid = type(derived) is dict and _json_value(derived)
    except RecursionError:
        valid = False  # Cyclic or excessively nested evidence cannot be serialized.
    _require(valid, "/derived")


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
    _check_shape(result)
    oracle = profile.verify(case.facts, change, selected, result)
    difference = None
    if any(h != r for h, r in (result.before, result.after)):
        difference = {
            "trip": "total_time" if selected == "fixed_time" else "duration_weight",
            "grid": "denominator",
            "logic": "implication_direction",
            "bayes": "positive_denominator",
            "simpson": "case_mix",
            "collider": "selection_pool",
            "ergodicity": "volatility_drag",
            "shell": "volume_scaling",
            "series": "positive_terms",
            "birthday": "collision_scope",
            "precision": "rounded_sum",
            "braess": "route_choice",
            "causation": "independent_sufficiency",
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
