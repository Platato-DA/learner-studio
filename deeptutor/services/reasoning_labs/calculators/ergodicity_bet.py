"""A mean-preserving spread on a fixed fraction of current wealth each round."""

from collections.abc import Mapping
from fractions import Fraction
from itertools import product
from typing import cast

from ..contracts import Calculation, ErrorCode, Facts, PackError, positive_facts
from ..oracle import _require


def calculate(facts: Facts, change: str, rule: str) -> Calculation:
    values = positive_facts(facts, "gainPct", "lossPct", "betPct")
    for key, limit in (("gainPct", 100), ("lossPct", 99), ("betPct", 100)):
        if values[key] > limit:
            raise PackError(ErrorCode.E_DOMAIN, f"/facts/{key}", f"at most {limit} percent")
    gain = Fraction(values["gainPct"], 100)
    loss = Fraction(values["lossPct"], 100)
    stake = Fraction(values["betPct"], 100)

    def balanced(f: Fraction) -> Fraction:
        return (1 + f * gain) * (1 - f * loss)

    # Require the reversal at full exposure. Smaller bets can recover positive growth.
    if gain <= loss:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/gainPct", "gain must exceed loss")
    if balanced(Fraction(1)) >= 1:
        raise PackError(
            ErrorCode.E_DOMAIN, "/facts", "one head and one tail must lose points at full stake"
        )

    def pair(high: Fraction, low: Fraction) -> tuple[Fraction, Fraction]:
        path = high * low
        candidate = ((high + low) / 2) ** 2 if rule == "ensemble_mean" else path
        return candidate, path

    steady = 1 + stake * (gain - loss) / 2
    heads, tails = 1 + stake * gain, 1 - stake * loss
    # For a fair coin, expected log growth is half the log of balanced(f).
    # This concave quadratic peaks halfway to the nonzero break-even stake.
    break_even = (gain - loss) / (gain * loss)
    kelly = break_even / 2
    return Calculation(
        pair(steady, steady),
        pair(heads, tails),
        {
            "heads": str(heads),
            "tails": str(tails),
            "round_mean": str((heads + tails) / 2),
            "variance": str(((heads - tails) / 2) ** 2),
            "paths": [str(heads**2), str(heads * tails), str(tails * heads), str(tails**2)],
            "kelly_fraction": str(kelly),
            "break_even_fraction": str(break_even),
            "kelly_pair": str(balanced(kelly)),
            "half_stake_pair": str(balanced(Fraction(1, 2))),
            "half_kelly_pair": str(balanced(kelly / 2)),
        },
    )


def verify_oracle(facts: Facts, change: str, rule: str, result: Calculation) -> str:
    # Enumerate HH, HT, TH, TT with independent fair flips. Only HT and TH
    # represent the balanced path. They need not occur in every two rounds.
    pct = cast(Mapping[str, int], facts)
    up, down, bet = pct["gainPct"], pct["lossPct"], pct["betPct"]
    # The nonzero break-even stake must lie strictly between zero and full
    # exposure, independently of the chosen bet and the calculator's checks.
    _require(0 < 100 * (up - down) < up * down, "/facts")
    h, t = Fraction(10000 + bet * up, 10000), Fraction(10000 - bet * down, 10000)
    paths = [x * y for x, y in product((h, t), repeat=2)]
    average = sum(paths, Fraction(0)) / 4
    mean = 1 + Fraction(bet * (up - down), 20000)
    variance = Fraction(bet * (up + down), 20000) ** 2
    balanced = mean**2 - variance
    _require(average == mean**2 and paths[1] == paths[2] == balanced, "/after")
    candidate = {"ensemble_mean": average, "time_compound": balanced}[rule]
    for stage, expected in (("before", (mean**2, mean**2)), ("after", (candidate, balanced))):
        pair = getattr(result, stage)
        _require(pair == expected and all(type(value) is Fraction for value in pair), "/" + stage)

    # Complete the square in 1 + f(up-down)/100 - f² up down/10000. At half Kelly
    # the excess over 1 is three quarters of the maximum.
    optimum = Fraction(50, down) - Fraction(50, up)
    excess = Fraction((up - down) ** 2, 4 * up * down)
    _require(
        result.derived
        == {
            "heads": str(h),
            "tails": str(t),
            "round_mean": str(mean),
            "variance": str(variance),
            "paths": list(map(str, paths)),
            "kelly_fraction": str(optimum),
            "break_even_fraction": str(2 * optimum),
            "kelly_pair": str(1 + excess),
            "half_stake_pair": str(1 + Fraction(up - down, 200) - Fraction(up * down, 40000)),
            "half_kelly_pair": str(1 + 3 * excess / 4),
        },
        "/derived",
    )
    return "paths_and_variance.v1"
