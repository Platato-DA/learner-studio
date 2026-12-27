"""Independent checks. These can veto a run but never supply its answers."""

from collections.abc import Mapping
from fractions import Fraction
from typing import cast

from .contracts import Calculation, ErrorCode, Facts, PackError


def _require(condition: bool, pointer: str) -> None:
    if not condition:
        raise PackError(ErrorCode.E_ORACLE, pointer, "independent verification failed")


def trip(facts: Facts, change: str, rule: str, result: Calculation) -> str:
    speeds = cast(Mapping[str, int], facts)
    a, b, h = speeds["outKmh"], speeds["backKmh"], speeds["outHours"]
    mean = Fraction(a + b, 2)
    home = change == "home"
    reference = Fraction(2 * a * b, a + b) if home else mean
    candidate = {"simple_mean": mean, "fixed_time": a if home else mean, "total_rate": reference}
    _require(result.before == (mean, mean), "/before")
    _require(result.after == (candidate[rule], reference), "/after")
    distance = a * h if home else b * h
    duration = Fraction(distance, b)
    _require(
        result.derived
        == {
            "hours": [str(h), str(duration)],
            "km": [str(a * h), str(distance)],
            "total_km": str(distance + a * h),
            "total_h": str(Fraction(distance + a * h, reference)),
        },
        "/derived",
    )
    return "equal_distance_harmonic.v1" if home else "equal_duration_mean.v1"


def grid(facts: Facts, change: str, rule: str, result: Calculation) -> str:
    # Number the grid row by row. Prefer the first two columns for stars.
    sizes = cast(Mapping[str, int], facts)
    books = range(100)
    stars = sorted(books, key=lambda i: i % 10 >= 2)[: sizes["starred"]]
    overlap = set(stars[: sizes["both"]])
    unstarred = [i for i in books if i not in stars]
    swap = change == "swap_given"
    for stage, pair in (("before", result.before), ("after", result.after)):
        size = len(stars) if stage == "before" and not swap else sizes["blueAfter"]
        blue = overlap.union(unstarred[: size - len(overlap)])
        counts = [0, 0, 0, 0]
        for i in books:
            counts[2 * (i not in blue) + (i not in stars)] += 1
        _require(counts == result.derived.get("cells_" + stage), f"/derived/cells_{stage}")
        given, other = (stars, blue) if swap and stage == "after" else (blue, stars)
        hits = sum(i in other for i in given)
        reference = Fraction(hits, len(given))
        candidate = Fraction(hits, len(other)) if rule == "reverse" else reference
        _require(pair == (candidate, reference), "/" + stage)
        if stage == "after":
            _require(
                result.derived.get("numerator") == hits
                and result.derived.get("denominator") == len(given),
                "/derived",
            )
    return "enumerate_grid.v1"


def logic(facts: Facts, change: str, rule: str, result: Calculation) -> str:
    rows = []
    for world in ("00", "01", "10", "11"):
        rows.append(
            {
                "badge": world[0] == "1",
                "entered": world[1] == "1",
                "converse": world != "10",
                "necessary": world != "01",
                "iff": world not in ("01", "10"),
            }
        )
    _require(result.derived.get("rows") == rows, "/derived/rows")
    _require(result.before[0] is True and result.before[1] is True, "/before")
    row = rows[1 if change == "enter_without_badge" else 2]
    _require(result.after[0] is row[rule] and result.after[1] is row["necessary"], "/after")
    return "forbidden_rows.v1"
