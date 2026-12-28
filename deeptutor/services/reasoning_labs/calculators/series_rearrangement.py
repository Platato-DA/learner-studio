"""Compare the alternating harmonic series at the same number of negative terms."""

from fractions import Fraction

from ..contracts import Calculation, ErrorCode, Facts, PackError, positive_facts
from ..oracle import _require

CHANGE = "rearrange"
RULES = ("order_invariant", "rearranged_sum")


def _parameters(facts: Facts, change: str, rule: str) -> tuple[int, int]:
    if change != CHANGE or rule not in RULES:
        raise PackError(
            ErrorCode.E_DOMAIN, "/change" if change != CHANGE else "/rule", "unknown action"
        )
    values = positive_facts(facts, "groups", "posPerNeg")
    groups, positives = values["groups"], values["posPerNeg"]
    if not 2 <= groups <= 6:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/groups", "expected 2 to 6 groups")
    if not 2 <= positives <= 4:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/posPerNeg", "expected 2 to 4 positive terms")
    if groups * positives > 20:
        raise PackError(ErrorCode.E_DOMAIN, "/facts", "v1 permits at most 20 positive terms")
    return groups, positives


def _partial_sums(groups: int, positives: int) -> list[Fraction]:
    sums = []
    total = Fraction(0)
    odd = 1
    for group in range(1, groups + 1):
        for _ in range(positives):
            total += Fraction(1, odd)
            odd += 2
        total -= Fraction(1, 2 * group)
        sums.append(total)
    return sums


def calculate(facts: Facts, change: str, rule: str) -> Calculation:
    groups, positives = _parameters(facts, change, rule)
    before = _partial_sums(groups, 1)
    after = _partial_sums(groups, positives)
    return Calculation(
        (before[-1], before[-1]),
        (before[-1] if rule == "order_invariant" else after[-1], after[-1]),
        {
            "terms_before": 2 * groups,
            "terms_after": (positives + 1) * groups,
            "sums_before": [str(value) for value in before],
            "sums_after": [str(value) for value in after],
        },
    )


def verify_oracle(facts: Facts, change: str, rule: str, result: Calculation) -> str:
    if change != CHANGE or rule not in RULES:
        raise PackError(
            ErrorCode.E_DOMAIN, "/change" if change != CHANGE else "/rule", "unknown action"
        )
    # Read the original fields independently of the calculator's parameter mapping.
    values = positive_facts(facts, "groups", "posPerNeg")
    groups = values["groups"]
    positives = values["posPerNeg"]
    if not (2 <= groups <= 6 and 2 <= positives <= 4 and groups * positives <= 20):
        raise PackError(ErrorCode.E_DOMAIN, "/facts", "unsupported series grouping")
    harmonic = [Fraction(0)]
    for index in range(1, 2 * positives * groups + 1):
        harmonic.append(harmonic[-1] + Fraction(1, index))

    def prefix(n: int, p: int) -> Fraction:
        # Remove all even reciprocals from H(2pn), then subtract the n negatives.
        return harmonic[2 * p * n] - harmonic[p * n] / 2 - harmonic[n] / 2

    standard = prefix(groups, 1)
    rearranged = prefix(groups, positives)
    candidate = rearranged if rule == "rearranged_sum" else standard
    _require(
        result.before == (standard, standard) and all(type(v) is Fraction for v in result.before),
        "/before",
    )
    _require(
        result.after == (candidate, rearranged) and all(type(v) is Fraction for v in result.after),
        "/after",
    )
    _require(
        result.derived
        == {
            "terms_before": groups + groups,
            "terms_after": positives * groups + groups,
            "sums_before": [str(prefix(n, 1)) for n in range(1, groups + 1)],
            "sums_after": [str(prefix(n, positives)) for n in range(1, groups + 1)],
        }
        and type(result.derived["terms_before"]) is int
        and type(result.derived["terms_after"]) is int,
        "/derived",
    )
    return "harmonic_identity.v1"
