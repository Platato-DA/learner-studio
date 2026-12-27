"""Compare two evaluation orders at a fixed decimal precision."""

from fractions import Fraction

from ..contracts import Calculation, ErrorCode, Facts, PackError, positive_facts

_KEYS = ("bigBefore", "bigAfter", "small", "precisionDigits")


def _check_action(change: str, rule: str) -> None:
    if change != "increase_big":
        raise PackError(ErrorCode.E_DOMAIN, "/change", "expected increase_big")
    if rule not in ("add_first", "cancel_first"):
        raise PackError(ErrorCode.E_DOMAIN, "/rule", "unknown evaluation order")


def _operands(facts: Facts) -> tuple[int, int, int, int]:
    values = positive_facts(facts, *_KEYS)
    before, after, small, digits = (values[key] for key in _KEYS)
    if not 2 <= digits <= 8:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/precisionDigits", "need 2 to 8 digits")
    if small > 999:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/small", "small must not exceed 999")
    if not before < after <= 10**15:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/bigAfter", "increase A up to 10^15")

    # Start with exact operands so the only loss can occur during arithmetic.
    for key in ("bigBefore", "bigAfter", "small"):
        if len(str(values[key]).rstrip("0")) > digits:
            raise PackError(ErrorCode.E_DOMAIN, f"/facts/{key}", "operand needs more digits")
    return before, after, small, digits


def calculate(facts: Facts, change: str, rule: str) -> Calculation:
    from decimal import ROUND_HALF_EVEN, Context

    _check_action(change, rule)
    before, after, small, digits = _operands(facts)
    ctx = Context(prec=digits, rounding=ROUND_HALF_EVEN, Emin=-99, Emax=99, traps=[])
    rounded_sums = []
    residuals = []
    differences = []

    def pair(big: int) -> tuple[Fraction, Fraction]:
        rounded = ctx.add(big, small)
        residual = ctx.subtract(rounded, big)
        difference = ctx.subtract(big, big)
        regrouped = ctx.add(small, difference)
        rounded_sums.append(str(int(rounded)))
        residuals.append(str(int(residual)))
        differences.append(str(int(difference)))
        return Fraction(residual if rule == "add_first" else regrouped), Fraction(regrouped)

    return Calculation(
        pair(before),
        pair(after),
        {
            "precision_digits": str(digits),
            "exact_sums": [str(before + small), str(after + small)],
            "rounded_sums": rounded_sums,
            "residuals": residuals,
            "differences": differences,
        },
    )


def _round_integer(value: int, digits: int) -> int:
    """Round a nonnegative integer to significant digits, breaking ties by parity."""
    scale = 10 ** max(0, len(str(value)) - digits)
    kept, remainder = divmod(value, scale)
    if 2 * remainder > scale or (2 * remainder == scale and kept % 2):
        kept += 1
    return kept * scale


def verify_oracle(facts: Facts, change: str, rule: str, result: Calculation) -> str:
    """Reconstruct both rounded operations with integers and compare against the identity B."""
    _check_action(change, rule)
    if facts.keys() != {"bigBefore", "bigAfter", "small", "precisionDigits"}:
        raise PackError(ErrorCode.E_DOMAIN, "/facts", "unexpected or missing facts")
    digits = facts["precisionDigits"]
    small = facts["small"]
    before = facts["bigBefore"]
    after = facts["bigAfter"]
    if type(digits) is not int or not 2 <= digits <= 8:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/precisionDigits", "invalid precision")
    if type(small) is not int or not 1 <= small <= 999:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/small", "invalid small operand")
    if type(before) is not int or not 1 <= before <= 10**15:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/bigBefore", "invalid initial A")
    if type(after) is not int or not before < after <= 10**15:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/bigAfter", "invalid final A")
    for key, value in (("bigBefore", before), ("bigAfter", after), ("small", small)):
        if _round_integer(value, digits) != value:
            raise PackError(ErrorCode.E_DOMAIN, f"/facts/{key}", "operand needs more digits")

    details = {
        "precision_digits": str(digits),
        "exact_sums": [],
        "rounded_sums": [],
        "residuals": [],
        "differences": ["0", "0"],
    }
    for stage, big, pair in (("before", before, result.before), ("after", after, result.after)):
        exact = big + small
        rounded = _round_integer(exact, digits)
        residual = _round_integer(rounded - big, digits)
        candidate = small if rule == "cancel_first" else residual
        if pair != (candidate, small) or any(type(v) is not Fraction for v in pair):
            raise PackError(ErrorCode.E_ORACLE, "/" + stage, "integer rounding disagrees")
        details["exact_sums"].append(str(exact))
        details["rounded_sums"].append(str(rounded))
        details["residuals"].append(str(residual))
    if result.derived != details:
        raise PackError(ErrorCode.E_ORACLE, "/derived", "rounding steps disagree")
    return "integer_half_even.v1"
