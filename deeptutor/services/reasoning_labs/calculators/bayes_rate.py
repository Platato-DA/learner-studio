"""The same screening test in two populations. Inputs are integer percentages."""

from collections.abc import Mapping
from fractions import Fraction
from typing import cast

from ..contracts import Calculation, ErrorCode, Facts, PackError, positive_facts, whole_count
from ..oracle import _require


def _parameters(facts: Facts) -> tuple[int, int, int, int]:
    keys = ("population", "sensitivity", "specificity", "prevalence")
    values = positive_facts(facts, *keys)
    n, sensitivity, specificity, prevalence = (values[k] for k in keys)
    if n > 10000:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/population", "at most 10000 people")
    if not 50 < sensitivity < 100:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/sensitivity", "expected 51 to 99 percent")
    if specificity != sensitivity:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/specificity", "must equal sensitivity")
    if prevalence >= 50:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/prevalence", "must fall below 50 percent")
    return n, sensitivity, specificity, prevalence


def calculate(facts: Facts, change: str, rule: str) -> Calculation:
    n, sensitivity, specificity, prevalence = _parameters(facts)
    hit, false_alarm = Fraction(sensitivity, 100), 1 - Fraction(specificity, 100)

    def screen(prior: Fraction):
        true_positive = prior * hit
        false_positive = (1 - prior) * false_alarm
        posterior = true_positive / (true_positive + false_positive)
        candidate = hit if rule == "sensitivity" else posterior
        cells = {
            "tp": true_positive,
            "fp": false_positive,
            "fn": prior - true_positive,
            "tn": 1 - prior - false_positive,
        }
        return (candidate, posterior), {
            key: whole_count(n * probability, "/facts/population")
            for key, probability in cells.items()
        }

    before, original = screen(Fraction(1, 2))
    after, current = screen(Fraction(prevalence, 100))
    if current["fp"] <= current["tp"]:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/prevalence", "need a false-positive majority")
    return Calculation(before, after, {"before": original, "after": current})


def verify_oracle(facts: Facts, change: str, rule: str, result: Calculation) -> str:
    """Split an integer cohort by health status, then count the test outcomes."""
    # Read the original fields independently of the calculator's parameter ordering.
    _require(
        isinstance(facts, Mapping)
        and facts.keys() == {"population", "sensitivity", "specificity", "prevalence"}
        and all(type(value) is int for value in facts.values()),
        "/facts",
    )
    raw = cast(Mapping[str, int], facts)
    n, prevalence = raw["population"], raw["prevalence"]
    sensitivity, specificity = raw["sensitivity"], raw["specificity"]
    _require(1 <= n <= 10000, "/facts/population")
    _require(50 < sensitivity == specificity < 100, "/facts")
    _require(0 < prevalence < 50, "/facts/prevalence")
    _require(
        isinstance(result.derived, dict) and result.derived.keys() == {"before", "after"},
        "/derived",
    )
    for stage, pct, pair in (("before", 50, result.before), ("after", prevalence, result.after)):
        sick, sick_remainder = divmod(n * pct, 100)
        well = n - sick
        tp, tp_remainder = divmod(sick * sensitivity, 100)
        tn, tn_remainder = divmod(well * specificity, 100)
        fn, fp = sick - tp, well - tn
        _require(sick_remainder == tp_remainder == tn_remainder == 0, "/facts/population")
        _require(0 < tp + fn == sick and 0 < fp + tn == well and tp + fp + fn + tn == n, "/facts")
        cells = result.derived[stage]
        _require(
            isinstance(cells, dict)
            and cells == {"tp": tp, "fp": fp, "fn": fn, "tn": tn}
            and all(type(v) is int for v in cells.values()),
            f"/derived/{stage}",
        )
        _require(tp > fp if stage == "before" else tp < fp, f"/{stage}")
        positives = tp + fp
        given = sick if rule == "sensitivity" else positives
        _require(
            pair == (Fraction(tp, given), Fraction(tp, positives))
            and all(type(v) is Fraction for v in pair),
            f"/{stage}",
        )
    return "screening_frequencies.v1"
