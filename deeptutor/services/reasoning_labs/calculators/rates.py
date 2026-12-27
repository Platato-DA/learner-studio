"""Two constant-speed legs with no stops. All times are in hours."""

from fractions import Fraction
from typing import NamedTuple

from ..contracts import Calculation, ErrorCode, Facts, PackError, positive_facts


class Rates(NamedTuple):
    simple_mean: Fraction
    fixed_time: Fraction
    total_rate: Fraction


def two_leg_rates(a: int, b: int, h: int, t: int | Fraction) -> Rates:
    """Compare averaging speeds, reusing the old clock and using elapsed time."""
    if any(type(v) not in (int, Fraction) or v <= 0 for v in (a, b, h, t)):
        raise PackError(ErrorCode.E_DOMAIN, "/facts", "need positive exact speeds and times")
    distance = a * h + b * t
    return Rates(Fraction(a + b, 2), Fraction(distance, 2 * h), Fraction(distance, h + t))


def calculate(facts: Facts, change: str, rule: str) -> Calculation:
    speeds = positive_facts(facts, "outKmh", "backKmh", "outHours")
    a, b, h = speeds["outKmh"], speeds["backKmh"], speeds["outHours"]
    if a <= b:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/backKmh", "return speed must be lower")
    t = Fraction(a * h, b) if change == "home" else Fraction(h)
    before = two_leg_rates(a, b, h, h)
    after = two_leg_rates(a, b, h, t)
    return Calculation(
        (getattr(before, rule), before.total_rate),
        (getattr(after, rule), after.total_rate),
        {
            "hours": [str(h), str(t)],
            "km": [str(a * h), str(b * t)],
            "total_km": str(a * h + b * t),
            "total_h": str(h + t),
        },
    )
