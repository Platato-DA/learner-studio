"""Conditional frequencies on a fixed population."""

from fractions import Fraction

from ..contracts import Calculation, ErrorCode, Facts, PackError, positive_facts


def calculate(facts: Facts, change: str, rule: str) -> Calculation:
    keys = ("total", "starred", "both", "blueAfter")
    counts = positive_facts(facts, *keys)
    n, stars, both, blue = (counts[k] for k in keys)
    if n != 100:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/total", "the grid holds 100 books")
    if both > stars:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/both", "intersection exceeds starred")
    if not stars < blue <= n - stars + both:
        raise PackError(ErrorCode.E_DOMAIN, "/facts/blueAfter", "need room for new blue covers")

    def cells(b: int) -> list[int]:
        return [both, b - both, stars - both, n - stars - b + both]

    def pair(given: int, other: int) -> tuple[Fraction, Fraction]:
        return Fraction(both, other if rule == "reverse" else given), Fraction(both, given)

    # Swapping the question keeps the entire final population fixed.
    swap = change == "swap_given"
    initial = blue if swap else stars
    denominator = stars if swap else blue
    return Calculation(
        pair(initial, stars),
        pair(denominator, blue if swap else stars),
        {
            "cells_before": cells(initial),
            "cells_after": cells(blue),
            "numerator": both,
            "denominator": denominator,
        },
    )
