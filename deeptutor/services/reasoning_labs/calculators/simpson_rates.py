"""Compare A/B recovery-rate ratios with observed and equal severity weights."""

from collections.abc import Mapping
from fractions import Fraction
from typing import cast

from ..contracts import Calculation, ErrorCode, Facts, PackError, positive_facts, whole_count
from ..oracle import _require

_RATES = ("mildA", "severeA", "mildB", "severeB")


def _parameters(facts: Facts) -> Mapping[str, int]:
    values = positive_facts(facts, "patientsPerClinic", *_RATES, "severeShareA")
    if values["patientsPerClinic"] > 10000:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/patientsPerClinic", "at most 10000 patients")
    for key in _RATES:
        if values[key] > 100:
            raise PackError(ErrorCode.E_DOMAIN, f"/facts/{key}", "rate exceeds 100 percent")
    if not 50 < values["severeShareA"] < 100:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/severeShareA", "expected 51 to 99 percent")
    return values


def calculate(facts: Facts, change: str, rule: str) -> Calculation:
    values = _parameters(facts)
    n = values["patientsPerClinic"]
    ma, sa, mb, sb = (Fraction(values[key], 100) for key in _RATES)
    if ma <= mb or sa <= sb:
        raise PackError(ErrorCode.E_DOMAIN, "/facts", "A must lead in both groups")

    def clinic(mild_rate: Fraction, severe_rate: Fraction, severe: int):
        mild = n - severe
        cured_mild = whole_count(mild * mild_rate, "/facts/patientsPerClinic")
        cured_severe = whole_count(severe * severe_rate, "/facts/patientsPerClinic")
        rate = Fraction(cured_mild + cured_severe, n)
        return rate, {
            "mild": mild,
            "severe": severe,
            "cured_mild": cured_mild,
            "cured_severe": cured_severe,
            "rate": str(rate),
        }

    # Hold both clinic sizes and the combined number of severe cases fixed.
    standard = ((ma + sa) / 2) / ((mb + sb) / 2)

    def compare(share: Fraction):
        severe_a = whole_count(n * share, "/facts/patientsPerClinic")
        a, row_a = clinic(ma, sa, severe_a)
        b, row_b = clinic(mb, sb, n - severe_a)
        pooled = a / b
        candidate = pooled if rule == "pooled" else standard
        return (candidate, standard), {"A": row_a, "B": row_b}, pooled

    before, original, _ = compare(Fraction(1, 2))
    after, current, pooled = compare(Fraction(values["severeShareA"], 100))
    if pooled >= 1:
        raise PackError(ErrorCode.E_DOMAIN, "/facts", "B must lead strictly after pooling")
    return Calculation(before, after, {"before": original, "after": current})


def verify_oracle(facts: Facts, change: str, rule: str, result: Calculation) -> str:
    """Check the change from equal weights without using the pooled counts for the answer."""
    # A calculator field swap must not silently change both sides of the check.
    _require(
        isinstance(facts, Mapping)
        and facts.keys()
        == {"patientsPerClinic", "mildA", "severeA", "mildB", "severeB", "severeShareA"}
        and all(type(value) is int for value in facts.values()),
        "/facts",
    )
    raw = cast(Mapping[str, int], facts)
    n, share_a = raw["patientsPerClinic"], raw["severeShareA"]
    ma, sa = raw["mildA"], raw["severeA"]
    mb, sb = raw["mildB"], raw["severeB"]
    _require(1 <= n <= 10000, "/facts/patientsPerClinic")
    _require(50 < share_a < 100, "/facts/severeShareA")
    _require(0 < mb < ma <= 100 and 0 < sb < sa <= 100, "/facts")
    equal_a, equal_b = Fraction(ma + sa, 200), Fraction(mb + sb, 200)
    _require(
        isinstance(result.derived, dict) and result.derived.keys() == {"before", "after"},
        "/derived",
    )
    for stage, pct, pair in (
        ("before", 50, result.before),
        ("after", share_a, result.after),
    ):
        # Moving d of each clinic's patients to the opposite severity shifts
        # its rate by d times the difference between its two recovery rates.
        d = Fraction(pct - 50, 100)
        a = equal_a - d * Fraction(ma - sa, 100)
        b = equal_b + d * Fraction(mb - sb, 100)
        _require(a > b if stage == "before" else a < b, f"/{stage}")
        reference = equal_a / equal_b
        _require(
            pair == (a / b if rule == "pooled" else reference, reference)
            and all(type(v) is Fraction for v in pair),
            f"/{stage}",
        )

        rows = result.derived[stage]
        _require(isinstance(rows, dict) and rows.keys() == {"A", "B"}, f"/derived/{stage}")
        for name, rate, mild, severe, share in (("A", a, ma, sa, pct), ("B", b, mb, sb, 100 - pct)):
            row = rows[name]
            counts = {"mild", "severe", "cured_mild", "cured_severe"}
            _require(
                isinstance(row, dict)
                and row.keys() == counts | {"rate"}
                and all(type(row[k]) is int for k in counts)
                and row["mild"] + row["severe"] == n
                and 100 * row["severe"] == n * share
                and 100 * row["cured_mild"] == mild * row["mild"]
                and 100 * row["cured_severe"] == severe * row["severe"]
                and row["cured_mild"] + row["cured_severe"] == n * rate
                and row["rate"] == str(rate),
                f"/derived/{stage}/{name}",
            )
    return "severity_weight_shift.v1"
