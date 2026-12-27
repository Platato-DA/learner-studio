"""Independent uniform bucket choices, with replacement."""

from fractions import Fraction
from math import comb, perm, prod

from ..contracts import Calculation, ErrorCode, Facts, PackError, positive_facts


def _check_action(change: str, rule: str) -> None:
    if change != "add_keys":
        raise PackError(ErrorCode.E_DOMAIN, "/change", "expected add_keys")
    if rule not in ("linear", "single_target", "any_pair"):
        raise PackError(ErrorCode.E_DOMAIN, "/rule", "unknown collision rule")


def _dimensions(facts: Facts) -> tuple[int, int]:
    values = positive_facts(facts, "buckets", "itemsAfter")
    n, k = values["buckets"], values["itemsAfter"]
    if not 4 <= n <= 100:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/buckets", "need 4 to 100 buckets")
    if not 3 <= k <= min(n, 10):
        raise PackError(ErrorCode.E_DOMAIN, "/facts/itemsAfter", "need 3 to min(buckets, 10) keys")
    return n, k


def calculate(facts: Facts, change: str, rule: str) -> Calculation:
    _check_action(change, rule)
    n, k = _dimensions(facts)
    # Given i distinct occupied buckets, the next key must avoid all i of them.
    initial = Fraction(1, n)
    linear = Fraction(k - 1, n)
    single = 1 - Fraction(n - 1, n) ** (k - 1)
    any_pair = 1 - prod(Fraction(n - i, n) for i in range(k))
    candidate = {"linear": linear, "single_target": single, "any_pair": any_pair}[rule]
    return Calculation(
        (initial, initial),
        (candidate, any_pair),
        {
            "pair_counts": ["1", str(comb(k, 2))],
            "linear": [str(initial), str(linear)],
            "single_target": [str(initial), str(single)],
        },
    )


def verify_oracle(facts: Facts, change: str, rule: str, result: Calculation) -> str:
    """Count ordered assignments directly, independently of the survival product."""
    _check_action(change, rule)
    if facts.keys() != {"buckets", "itemsAfter"}:
        raise PackError(ErrorCode.E_DOMAIN, "/facts", "unexpected or missing facts")
    n = facts["buckets"]
    k = facts["itemsAfter"]
    if type(n) is not int or not 4 <= n <= 100:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/buckets", "invalid bucket count")
    if type(k) is not int or not 3 <= k <= 10 or k > n:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/itemsAfter", "invalid key count")

    details = {"pair_counts": [], "linear": [], "single_target": []}
    for stage, count, pair in (("before", 2, result.before), ("after", k, result.after)):
        total = n**count
        collision = Fraction(total - perm(n, count), total)
        # Fix the first bucket. For h hits, choose the matching keys, then place
        # each of the remaining keys in any of the other n - 1 buckets.
        rest = count - 1
        ways = [comb(rest, h) * (n - 1) ** (rest - h) for h in range(rest + 1)]
        target = Fraction(sum(ways[1:]), n**rest)
        estimate = Fraction(sum(h * weight for h, weight in enumerate(ways)), n**rest)
        candidate = {"linear": estimate, "single_target": target, "any_pair": collision}[rule]
        if pair != (candidate, collision) or any(type(v) is not Fraction for v in pair):
            raise PackError(ErrorCode.E_ORACLE, "/" + stage, "bucket counts disagree")
        details["pair_counts"].append(str(count * (count - 1) // 2))
        details["linear"].append(str(estimate))
        details["single_target"].append(str(target))
    if result.derived != details:
        raise PackError(ErrorCode.E_ORACLE, "/derived", "collision details disagree")
    return "count_assignments.v1"
