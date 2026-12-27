"""Wardrop routing with continuous demand and a one-way zero-time link."""

from collections.abc import Mapping
from fractions import Fraction
from typing import cast

from ..contracts import Calculation, ErrorCode, Facts, PackError, positive_facts
from ..oracle import _require


def calculate(facts: Facts, change: str, rule: str) -> Calculation:
    inputs = positive_facts(facts, "commuters", "ratePerMin", "fixedMinutes")
    for key, value in inputs.items():
        if value > 10_000:
            raise PackError(ErrorCode.E_DOMAIN, f"/facts/{key}", "maximum is 10000")

    demand = inputs["commuters"]
    q = Fraction(demand, inputs["ratePerMin"])
    fixed = Fraction(inputs["fixedMinutes"])
    if not q < fixed < 2 * q:
        raise PackError(
            ErrorCode.E_DOMAIN,
            "/facts/fixedMinutes",
            "need q < fixed < 2q for q = commuters / ratePerMin",
        )

    # The social_optimum rule keeps the old optimal split as a benchmark.
    # It does not re-optimize the expanded network. Strict delay needs f < 3q/2.
    baseline = fixed + q / 2
    equilibrium = 2 * q
    if equilibrium <= baseline:
        raise PackError(
            ErrorCode.E_DOMAIN,
            "/facts/fixedMinutes",
            "strict delay requires fixed < 3q/2 for q = commuters / ratePerMin",
        )
    half = str(Fraction(demand, 2))
    detour = str(fixed + q)
    return Calculation(
        (baseline, baseline),
        (baseline if rule == "social_optimum" else equilibrium, equilibrium),
        {
            "flows_before": {"SAT": half, "SBT": half},
            "flows_after": {"SAT": "0", "SBT": "0", "SABT": str(demand)},
            "minutes_after": {"SAT": detour, "SBT": detour, "SABT": str(equilibrium)},
            "delay_minutes": str(equilibrium - baseline),
        },
    )


def verify_oracle(facts: Facts, change: str, rule: str, result: Calculation) -> str:
    """Price each path from edge loads, including both unused alternatives."""
    inputs = cast(Mapping[str, int], facts)
    demand = Fraction(inputs["commuters"])
    rate, fixed = inputs["ratePerMin"], inputs["fixedMinutes"]

    def costs(upper: Fraction, lower: Fraction, link: Fraction):
        sa = (upper + link) / rate
        bt = (lower + link) / rate
        return sa + fixed, fixed + bt, sa + bt

    half = demand / 2
    zero = Fraction(0)
    old, other, _ = costs(half, half, zero)
    _require(old == other, "/before")
    upper, lower, shortcut = costs(zero, zero, demand)
    # Neither unilateral deviation saves time. This profile excludes ties.
    _require(shortcut < upper and shortcut < lower and shortcut > old, "/after")
    candidate = {"social_optimum": old, "nash_equilibrium": shortcut}[rule]
    for stage, pair, expected in (
        ("before", result.before, (old, other)),
        ("after", result.after, (candidate, shortcut)),
    ):
        _require(pair == expected and all(type(t) is Fraction for t in pair), "/" + stage)
    _require(
        result.derived
        == {
            "flows_before": {"SAT": str(half), "SBT": str(half)},
            "flows_after": {"SAT": "0", "SBT": "0", "SABT": str(demand)},
            "minutes_after": {"SAT": str(upper), "SBT": str(lower), "SABT": str(shortcut)},
            "delay_minutes": str(shortcut - old),
        },
        "/derived",
    )
    return "wardrop_deviations.v1"
