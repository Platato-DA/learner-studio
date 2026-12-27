"""Independent witnesses and the boundaries of the supported profiles."""

from collections import Counter
from dataclasses import replace
from fractions import Fraction
from itertools import product
import json
from pathlib import Path

import pytest

from deeptutor.services.reasoning_labs.calculators import implication, rates
from deeptutor.services.reasoning_labs.contracts import PackError
from deeptutor.services.reasoning_labs.engine import evaluate
from deeptutor.services.reasoning_labs.pack import check_pack, load_builtin_pack
from deeptutor.services.reasoning_labs.registry import PROFILES

EXAMPLES = Path(__file__).resolve().parents[2] / "packs/examples"


def test_two_leg_enumeration_and_fault_detection():
    speeds = (10, 15, 20, 30)
    distinct = Counter()
    wrong_reference = 0
    for a, b, t in product(speeds, speeds, (Fraction(1, 2), 1, 2, 3)):
        mean, fixed, rate = rates.two_leg_rates(a, b, 1, t)
        reference = a + (b - a) * Fraction(t, 1 + t)
        assert (mean, fixed, rate) == (Fraction(a + b, 2), Fraction(a + b * t, 2), reference)
        distinct[len({mean, fixed, rate})] += 1
        wrong_reference += mean != reference
    assert distinct == {1: 16, 2: 12, 3: 36}
    assert wrong_reference == 36
    assert rates.two_leg_rates(15, 15, 1, 3) == (15, 30, 15)


def test_trip_revisions_keep_the_original_clock():
    case = load_builtin_pack("ride.home", 1)
    assert evaluate(case, "home", None).after == ("20", "15")
    equal = evaluate(case, "equal_time", None)
    assert equal.derived["km"] == ["30", "10"]
    assert equal.before == equal.after == ("20", "20")
    assert equal.first_diff is None
    long_trip = replace(case, facts={**case.facts, "outHours": 2})
    fixed = evaluate(long_trip, "home", "fixed_time")
    assert fixed.after == ("30", "15")
    assert fixed.derived == {
        "km": ["60", "60"],
        "hours": ["2", "6"],
        "total_km": "120",
        "total_h": "8",
    }
    repaired = evaluate(long_trip, "home", "total_rate")
    assert repaired.after == ("15", "15")
    assert repaired.first_diff is None


def test_change_facts_then_update_expectation():
    data = json.loads((EXAMPLES / "ride.home.json").read_bytes())
    data["facts"]["backKmh"] = 15
    with pytest.raises(PackError, match="E_EXPECT /expect/before/0"):
        check_pack(json.dumps(data))
    data["expect"] = {"before": ["45/2", "45/2"], "after": ["45/2", "20"]}
    assert check_pack(json.dumps(data)).after == ("45/2", "20")


def test_grid_preserves_the_same_eight_stars_and_swaps_given():
    case = load_builtin_pack("books.blue", 1)
    run = evaluate(case, "grow_blue", None)
    assert run.before == ("4/5", "4/5")
    assert run.after == ("4/5", "1/5")
    stars = {i for i in range(50) if i % 10 < 2}
    new_blue = set(range(40))
    old_blue = (stars & new_blue) | {2, 3}
    assert stars & old_blue == stars & new_blue
    for key, blue in (("cells_before", old_blue), ("cells_after", new_blue)):
        counts = Counter((i in stars, i in blue) for i in range(100))
        assert run.derived[key] == [counts[k] for k in [(1, 1), (0, 1), (1, 0), (0, 0)]]
    assert (run.derived["numerator"], run.derived["denominator"]) == (8, 40)
    swap = evaluate(case, "swap_given", "reverse")
    assert swap.before == run.after
    assert swap.after == ("1/5", "4/5")
    assert swap.derived["cells_before"] == swap.derived["cells_after"] == [8, 32, 2, 58]
    assert (swap.derived["numerator"], swap.derived["denominator"]) == (8, 10)
    assert evaluate(case, "grow_blue", "given").first_diff is None


def test_grid_boundary_all_books_blue():
    case = load_builtin_pack("books.blue", 1)
    case = replace(case, facts={**case.facts, "starred": 8, "blueAfter": 100})
    run = evaluate(case, "grow_blue", None)
    assert run.after == ("1", "2/25")
    assert run.derived["cells_after"] == [8, 92, 0, 0]


def test_logic_directions_and_biconditional():
    case = load_builtin_pack("logic.badge", 1)
    run = evaluate(case, "stay_out", None)
    assert run.before == (True, True)
    assert run.after == (False, True)
    rows = run.derived["rows"]
    assert [(r["badge"], r["entered"]) for r in rows] == list(product((False, True), repeat=2))
    assert [r["necessary"] for r in rows] == [True, False, True, True]
    assert [r["converse"] for r in rows] == [True, True, False, True]
    assert [r["iff"] for r in rows] == [True, False, False, True]
    assert evaluate(case, "stay_out", "necessary").first_diff is None
    assert evaluate(case, "enter_without_badge", "converse").after == (True, False)
    assert evaluate(case, "enter_without_badge", "iff").after == (False, False)
    for invalid in (None, 1, "false"):
        with pytest.raises(PackError, match="E_DOMAIN"):
            implication.truth_row(True, invalid)


@pytest.mark.parametrize("change,rule", [("grow_blue", None), ("home", "reverse"), ("home", "")])
def test_no_cross_profile_actions(change, rule):
    with pytest.raises(PackError, match="E_DOMAIN"):
        evaluate(load_builtin_pack("ride.home", 1), change, rule)


@pytest.mark.parametrize("name", ["ride.home", "books.blue", "logic.badge"])
def test_oracle_vetoes_corrupt_reference_before_matching_expect(monkeypatch, name):
    data = json.loads((EXAMPLES / f"{name}.json").read_bytes())
    profile = PROFILES[data["profile"]]

    def corrupted(*args):
        computed = profile.calculate(*args)
        return replace(computed, after=(computed.after[0], computed.after[0]))

    monkeypatch.setitem(PROFILES, data["profile"], replace(profile, calculate=corrupted))
    data["expect"]["after"][1] = data["expect"]["after"][0]
    with pytest.raises(PackError, match="E_ORACLE"):
        check_pack(json.dumps(data))


@pytest.mark.parametrize(
    "name,change,patch",
    [
        ("ride.home", "home", {"backKmh": 0}),
        ("ride.home", "home", {"outHours": True}),
        ("ride.home", "home", {"unit": "mph"}),
        ("books.blue", "grow_blue", {"both": 0}),
        ("books.blue", "grow_blue", {"total": 101}),
        ("logic.badge", "stay_out", {"event": None}),
    ],
)
def test_direct_evaluation_stops_on_invalid_facts(name, change, patch):
    case = load_builtin_pack(name, 1)
    with pytest.raises(PackError, match="E_DOMAIN"):
        evaluate(replace(case, facts={**case.facts, **patch}), change, None)
