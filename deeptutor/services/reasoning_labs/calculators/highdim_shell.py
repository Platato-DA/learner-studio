"""Shell volume as a fraction of the full cube, with the same trim on every axis."""

from fractions import Fraction
from math import comb

from ..contracts import Calculation, ErrorCode, Facts, PackError, positive_facts
from ..oracle import _require

CHANGE = "raise_dimension"
RULES = ("linear_shell", "volume_shell")


def _parameters(facts: Facts, change: str, rule: str) -> tuple[int, int, int]:
    if change != CHANGE or rule not in RULES:
        raise PackError(
            ErrorCode.E_DOMAIN, "/change" if change != CHANGE else "/rule", "unknown action"
        )
    values = positive_facts(facts, "innerNum", "innerDen", "dimAfter")
    num, den, dim = values["innerNum"], values["innerDen"], values["dimAfter"]
    if not 2 <= den <= 20:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/innerDen", "expected 2 to 20")
    if num >= den:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/innerNum", "core must be smaller than cube")
    if not 2 <= dim <= 12:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/dimAfter", "expected 2 to 12 dimensions")
    return num, den, dim


def calculate(facts: Facts, change: str, rule: str) -> Calculation:
    num, den, dim = _parameters(facts, change, rule)
    ratio = Fraction(num, den)
    core = [ratio**d for d in range(1, dim + 1)]
    linear, volume = 1 - ratio, 1 - core[-1]
    return Calculation(
        (linear, linear),
        (linear if rule == "linear_shell" else volume, volume),
        {"core_by_dimension": [str(value) for value in core]},
    )


def verify_oracle(facts: Facts, change: str, rule: str, result: Calculation) -> str:
    if change != CHANGE or rule not in RULES:
        raise PackError(
            ErrorCode.E_DOMAIN, "/change" if change != CHANGE else "/rule", "unknown action"
        )
    # Read the original fields independently of the calculator's parameter mapping.
    values = positive_facts(facts, "innerNum", "innerDen", "dimAfter")
    num = values["innerNum"]
    den = values["innerDen"]
    dim = values["dimAfter"]
    if not (0 < num < den <= 20 and 2 <= dim <= 12):
        raise PackError(ErrorCode.E_DOMAIN, "/facts", "unsupported shell dimensions or ratio")
    inside, outside = Fraction(num, den), Fraction(den - num, den)

    # Disjoint cases: exactly k coordinates lie outside the central interval.
    def shell(d: int) -> Fraction:
        return sum(
            (comb(d, k) * outside**k * inside ** (d - k) for k in range(1, d + 1)),
            Fraction(0),
        )

    shells = [shell(d) for d in range(1, dim + 1)]
    candidate = shells[-1] if rule == "volume_shell" else shells[0]
    # Python considers some floats equal to exact fractions (e.g. 0.5 == 1/2).
    _require(
        result.before == (shells[0], shells[0]) and all(type(v) is Fraction for v in result.before),
        "/before",
    )
    _require(
        result.after == (candidate, shells[-1]) and all(type(v) is Fraction for v in result.after),
        "/after",
    )
    _require(
        result.derived == {"core_by_dimension": [str(1 - value) for value in shells]},
        "/derived",
    )
    return "binomial_shell.v1"
