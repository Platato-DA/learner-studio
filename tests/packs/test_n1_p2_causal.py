"""Exact selection and compounding witnesses at the offline Study Pack boundary."""

from dataclasses import replace
from fractions import Fraction
from itertools import product
import json
import os
from pathlib import Path
import re
import subprocess
import sys

import pytest

from deeptutor.packs.__main__ import main
from deeptutor.services.reasoning_labs import projection
from deeptutor.services.reasoning_labs.contracts import Calculation, PackError
from deeptutor.services.reasoning_labs.engine import evaluate
from deeptutor.services.reasoning_labs.pack import check_builtin_pack, check_pack, load_builtin_pack
from deeptutor.services.reasoning_labs.projection import project
from deeptutor.services.reasoning_labs.registry import PROFILES

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "packs/examples"
COLLIDER = "berkson.filter"
GAMBLE = "ergodic.gamble"


def sample(name):
    return json.loads((EXAMPLES / f"{name}.json").read_bytes())


@pytest.mark.parametrize(
    "name,profile,before,after,oracle",
    [
        (COLLIDER, "causal.collider.v1", "1/5", ["1/5", "5/6"], "subset_counts.v1"),
        (GAMBLE, "decision.ergodicity.v1", "441/400", ["441/400", "9/10"], "paths_and_variance.v1"),
    ],
)
def test_offline_red_then_green(tmp_path, name, profile, before, after, oracle):
    path = tmp_path / f"{name}.json"
    home = tmp_path / "unused"
    data = sample(name)
    assert len(data) == 10
    assert data["title"] and data["source"]["line"] and data["source"]["credit"]

    def check(code):
        raw = json.dumps(data).encode()
        path.write_bytes(raw)
        result = subprocess.run(
            [sys.executable, "-B", "-S", "-m", "deeptutor.packs", "check", path, "--json"],
            cwd=ROOT,
            env={"PATH": os.environ["PATH"], "HOME": str(home), "DEEPTUTOR_HOME": str(home)},
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == code, (result.stdout, result.stderr)
        assert path.read_bytes() == raw and not home.exists()
        (row,) = json.loads(result.stdout)["results"]
        return row

    data["expect"]["after"][1] = after[0]
    failure = check(1)
    assert (failure["code"], failure["pointer"]) == ("E_EXPECT", "/expect/after/1")
    assert (failure["declared"], failure["computed"]) == tuple(after)
    data["expect"]["after"][1] = after[1]
    row = check(0)
    assert row["ok"] and row["id"] == name and row["profile"] == profile
    assert row["before"] == [before, before] and row["after"] == after
    assert row["oracle"] == oracle and row["visibility"] == "question-only"
    assert row["digest"] == load_builtin_pack(name, 1).digest


def test_only_neither_leaves_the_pool():
    run = check_builtin_pack(COLLIDER, 1)
    assert run.derived == {
        "cells_before": [1, 4, 19, 76],
        "cells_after": [1, 4, 19, 0],
        "total": 100,
        "admitted": 24,
        "a_passed": 5,
        "b_passed": 20,
    }
    assert run.first_diff == "selection_pool"
    repaired = evaluate(run.case, "admit_either", "pool_rate")
    assert repaired.after == ("5/6", "5/6") and repaired.first_diff is None


def test_independent_populations_from_crossed_lists():
    case = load_builtin_pack(COLLIDER, 1)
    for a, b, c, d in product((1, 2, 100), repeat=4):
        # Cross two independent lists, each with a positive and a negative group.
        facts = {"both": a * c, "aOnly": a * d, "bOnly": b * c, "neither": b * d}
        p, q = Fraction(a, a + b), Fraction(c, c + d)
        baseline = q / (p + q - p * q)
        run = evaluate(replace(case, facts=facts), "admit_either", None)
        assert run.before == (str(q), str(q))
        assert run.after == (str(q), str(baseline))
        assert q < baseline < 1


def test_mean_preserving_spread_and_kelly_turning_point():
    run = check_builtin_pack(GAMBLE, 1)
    paths = [Fraction(9, 4), Fraction(9, 10), Fraction(9, 10), Fraction(9, 25)]
    assert run.derived == {
        "heads": "3/2",
        "tails": "3/5",
        "round_mean": "21/20",
        "variance": "81/400",
        "paths": list(map(str, paths)),
        "kelly_fraction": "1/4",
        "break_even_fraction": "1/2",
        "kelly_pair": "81/80",
        "half_stake_pair": "1",
        "half_kelly_pair": "323/320",
    }
    assert sum(paths) / 4 == Fraction(run.after[0])
    assert Fraction(run.after[0]) - Fraction(run.derived["variance"]) == Fraction(run.after[1])
    assert run.first_diff == "volatility_drag"
    repaired = evaluate(run.case, "add_volatility", "time_compound")
    assert repaired.after == ("9/10", "9/10") and repaired.first_diff is None

    # Check the optimum and break-even independently over all whole-percent stakes.
    outcomes = {}
    for pct in range(1, 101):
        case = replace(run.case, facts={**run.case.facts, "betPct": pct})
        outcomes[pct] = Fraction(evaluate(case, run.change, None).after[1])
    assert max(outcomes, key=outcomes.get) == 25
    assert outcomes[49] > outcomes[50] == 1 > outcomes[51]


@pytest.mark.parametrize(
    "gain,loss,bet,mean_pair,time_pair",
    [
        (50, 40, 1, "4004001/4000000", "50049/50000"),
        (50, 40, 25, "6561/6400", "81/80"),
        (50, 40, 50, "1681/1600", "1"),
        (100, 80, 25, "1681/1600", "1"),
        (50, 41, 100, "43681/40000", "177/200"),
        (75, 50, 100, "81/64", "7/8"),
        (100, 99, 100, "40401/40000", "1/50"),
    ],
)
def test_non_default_spreads_and_stakes(gain, loss, bet, mean_pair, time_pair):
    data = sample(GAMBLE)
    data["facts"] = {"gainPct": gain, "lossPct": loss, "betPct": bet}
    data["expect"] = {"before": [mean_pair, mean_pair], "after": [mean_pair, time_pair]}
    run = check_pack(json.dumps(data))
    assert run.after == (mean_pair, time_pair)
    if gain == 75:
        assert run.derived["kelly_fraction"] == "1/3"
        assert run.derived["half_stake_pair"] == "33/32"


@pytest.mark.parametrize(
    "name,key,upper",
    [
        (COLLIDER, "both", 10000),
        (COLLIDER, "aOnly", 10000),
        (COLLIDER, "bOnly", 10000),
        (COLLIDER, "neither", 10000),
        (GAMBLE, "gainPct", 100),
        (GAMBLE, "lossPct", 99),
        (GAMBLE, "betPct", 100),
    ],
)
@pytest.mark.parametrize("invalid", [True, 0, -1, "1", 1.0, None, "over"])
def test_fact_bounds_in_packs_and_direct_calls(name, key, upper, invalid):
    data = sample(name)
    if invalid is None:
        del data["facts"][key]
    else:
        data["facts"][key] = upper + 1 if invalid == "over" else invalid
    code = "E_JSON" if type(invalid) is float else "E_SCHEMA"
    with pytest.raises(PackError, match=f"{code} /facts/{key} "):
        check_pack(json.dumps(data))
    run = check_builtin_pack(name, 1)
    pointer = "/facts" if invalid is None else f"/facts/{key}"
    with pytest.raises(PackError, match=f"E_DOMAIN {pointer} "):
        evaluate(replace(run.case, facts=data["facts"]), run.change, None)


@pytest.mark.parametrize(
    "name,patch",
    [
        (COLLIDER, {"neither": 75}),
        (COLLIDER, {"both": 9999, "aOnly": 10000, "bOnly": 9998, "neither": 9999}),
        (GAMBLE, {"gainPct": 40}),
        (GAMBLE, {"gainPct": 39}),
        (GAMBLE, {"gainPct": 25, "lossPct": 20}),
        (GAMBLE, {"gainPct": 26, "lossPct": 20}),
    ],
)
def test_reject_false_premises(name, patch):
    data = sample(name)
    data["facts"].update(patch)
    with pytest.raises(PackError, match="E_DOMAIN /facts"):
        check_pack(json.dumps(data))


@pytest.mark.parametrize("name", [COLLIDER, GAMBLE])
@pytest.mark.parametrize("facts", [None, [], 0, True, "facts", 2.5])
def test_direct_evaluation_rejects_non_mapping_facts(name, facts):
    run = check_builtin_pack(name, 1)
    with pytest.raises(PackError, match="E_DOMAIN /facts "):
        evaluate(replace(run.case, facts=facts), run.change, None)


def test_oracle_vetoes_full_stake_break_even_despite_matching_expectations(monkeypatch):
    data = sample(GAMBLE)
    data["facts"] = {"gainPct": 25, "lossPct": 20, "betPct": 100}
    # All four paths, variance and Kelly data are consistent. Only the strict
    # full-stake reversal fails: 5/4 times 4/5 is exactly one.
    mean_pair = Fraction(1681, 1600)
    result = Calculation(
        (mean_pair, mean_pair),
        (mean_pair, Fraction(1)),
        {
            "heads": "5/4",
            "tails": "4/5",
            "round_mean": "41/40",
            "variance": "81/1600",
            "paths": ["25/16", "1", "1", "16/25"],
            "kelly_fraction": "1/2",
            "break_even_fraction": "1",
            "kelly_pair": "81/80",
            "half_stake_pair": "81/80",
            "half_kelly_pair": "323/320",
        },
    )
    data["expect"] = {"before": ["1681/1600", "1681/1600"], "after": ["1681/1600", "1"]}
    profile = PROFILES[data["profile"]]
    monkeypatch.setitem(PROFILES, data["profile"], replace(profile, calculate=lambda *_: result))
    with pytest.raises(PackError, match="E_ORACLE /facts "):
        check_pack(json.dumps(data))


@pytest.mark.parametrize("name", [COLLIDER, GAMBLE])
def test_refuse_unknown_facts_and_cross_profile_actions(name):
    data = sample(name)
    data["facts"]["guess"] = 1
    with pytest.raises(PackError, match="E_SCHEMA /facts/guess"):
        check_pack(json.dumps(data))
    run = check_builtin_pack(name, 1)
    with pytest.raises(PackError, match="E_DOMAIN /facts"):
        evaluate(replace(run.case, facts=data["facts"]), run.change, None)
    with pytest.raises(PackError, match="E_DOMAIN /change"):
        evaluate(run.case, "home", None)
    with pytest.raises(PackError, match="E_DOMAIN /rule"):
        evaluate(run.case, run.change, "given")


@pytest.mark.parametrize("name", [COLLIDER, GAMBLE])
@pytest.mark.parametrize("stage,index", [("before", 0), ("before", 1), ("after", 0), ("after", 1)])
def test_oracle_rejects_even_matching_tampered_expectations(
    name, stage, index, tmp_path, monkeypatch, capsys
):
    data = sample(name)
    profile = PROFILES[data["profile"]]

    def corrupt(*args):
        result = profile.calculate(*args)
        pair = list(getattr(result, stage))
        pair[index] = Fraction(7, 11)
        return replace(result, **{stage: tuple(pair)})

    monkeypatch.setitem(PROFILES, data["profile"], replace(profile, calculate=corrupt))
    data["expect"][stage][index] = "7/11"
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert main(["check", str(path), "--json"]) == 2
    (row,) = json.loads(capsys.readouterr().out)["results"]
    assert (row["code"], row["pointer"]) == ("E_ORACLE", "/" + stage)


@pytest.mark.parametrize("name", [COLLIDER, GAMBLE])
def test_every_derived_field_is_verified(name):
    run = check_builtin_pack(name, 1)
    profile = PROFILES[run.case.profile]
    for rule in profile.rules:
        args = run.case.facts, run.change, rule
        result = profile.calculate(*args)
        assert all(type(value) is Fraction for value in (*result.before, *result.after))
        for key in result.derived:
            broken = replace(result, derived={**result.derived, key: None})
            with pytest.raises(PackError, match="E_ORACLE /derived"):
                profile.verify(*args, broken)


@pytest.mark.parametrize(
    "key,value",
    [("cells_before", [True, 4, 19, 76]), ("cells_after", [1, 4, 19, False]), ("admitted", 24.0)],
)
def test_oracle_rejects_noninteger_counts_even_when_numerically_equal(key, value):
    run = check_builtin_pack(COLLIDER, 1)
    profile = PROFILES[run.case.profile]
    args = run.case.facts, run.change, profile.rules[0]
    result = profile.calculate(*args)
    broken = replace(result, derived={**result.derived, key: value})
    with pytest.raises(PackError, match="E_ORACLE /derived"):
        profile.verify(*args, broken)


@pytest.mark.parametrize("language", [0, 1])
@pytest.mark.parametrize(
    "name,leak",
    [
        (COLLIDER, "1/5"),
        (COLLIDER, "5/6"),
        (COLLIDER, "20/24"),
        (GAMBLE, "441/400"),
        (GAMBLE, "9/10"),
    ],
)
def test_checker_blocks_either_column_in_either_prompt(monkeypatch, language, name, leak):
    change = check_builtin_pack(name, 1).change
    prompts = list(projection._PROMPTS[change])
    prompts[language] += (" Look at " if language == 0 else " 看看") + leak
    monkeypatch.setitem(projection._PROMPTS, change, tuple(prompts))
    with pytest.raises(PackError, match="E_VISIBILITY"):
        check_builtin_pack(name, 1)


@pytest.mark.parametrize("name", [COLLIDER, GAMBLE])
@pytest.mark.parametrize("locale", ["en", "zh-CN"])
def test_bilingual_question_only_until_reveal(name, locale):
    case = load_builtin_pack(name, 1)
    profile = PROFILES[case.profile]
    for change, rule in product(profile.changes, (None, *profile.rules)):
        run = evaluate(case, change, rule)
        refs = dict(
            request_id="q", run_id="r", rev=1, locale=locale, binding_ref="b", rule_ref=rule
        )
        question = project(case, run, phase="prepare", **refs)
        assert question["state"] == "await_prediction"
        assert question["view"] == {"kind": profile.kind, **case.facts}
        assert question["response"] == {"kind": "rational"}
        assert question["allowed"] == ["predict", "reveal", "dismiss"]
        assert question["origin"] == {"kind": "pack", "id": name, "rev": 1}
        prompt = question["prompt"]
        assert prompt.count("?") + prompt.count("？") == 1
        assert prompt.endswith("?" if locale == "en" else "？")
        if name == COLLIDER:
            assert re.findall(r"\d+", prompt) == ["1", "4", "19", "76"]
            assert "team" not in prompt
            assert "负关联" not in prompt and "negative association" not in prompt
            assert prompt.endswith(
                "Among all players who passed at least one test, what fraction passed the accuracy test?"
                if locale == "en"
                else "速度或准确率至少一项达标就入选。所有入选者中，准确率达标的占几分之几？"
            )
        else:
            assert re.findall(r"\d+%", prompt) == ["100%", "50%", "40%"]
            if locale == "en":
                assert "fair" in prompt and "In two flips, you get one head and one tail." in prompt
            else:
                assert "公平" in prompt and "每轮的期望收益率不变" in prompt
        raw = json.dumps(question)
        for hidden in (
            "comparison",
            "explanation",
            "oracle",
            "derived",
            "first_diff",
            "expect",
            "source",
            "digest",
        ):
            assert f'"{hidden}"' not in raw
        assert not any(value in raw for value in (*run.before, *run.after))
        reveal = project(case, run, phase="reveal", **refs)
        comparison = reveal["comparison"].copy()
        if name == COLLIDER:
            text = comparison.pop("explanation")
            assert "1/5" in text and "20/24" in text and "5/6" in text
            if locale == "en":
                assert "speed-passers, the accuracy pass rate is still 1/5" in text
                assert "all admitted players, it is 20/24 (5/6)" in text
                assert "negative association" in text and "cause" in text
                if rule == "pool_rate":
                    assert "both methods count all admitted players" in text
                else:
                    assert "first column counts only speed-passers" in text
            else:
                assert "速度达标者中，准确率达标的仍占 1/5" in text
                assert "全体入选者中，准确率达标的占 20/24（5/6）" in text
                assert "负关联" in text and "因果" in text
                if rule == "pool_rate":
                    assert "两列同为 5/6，因为两种方法都统计全体入选者" in text
                else:
                    assert "第一列只统计速度达标者，第二列统计全体入选者" in text
        else:
            text = comparison.pop("explanation")
            assert "3/2 × 3/5 = 9/10" in text and "441/400" in text
            if locale == "en":
                assert "four equally likely paths" in text and "long-run" in text
            else:
                assert "四条等可能路径" in text and "长期规律" in text
        assert comparison == {
            "before": list(run.before),
            "after": list(run.after),
            "first_diff": run.first_diff,
            "derived": run.derived,
            "oracle": run.oracle,
        }


def test_pool_rerun_explains_both_populations_for_changed_counts():
    case = replace(
        load_builtin_pack(COLLIDER, 1),
        facts={"both": 2, "aOnly": 4, "bOnly": 6, "neither": 12},
    )
    run = evaluate(case, "admit_either", "pool_rate")
    assert run.after == ("2/3", "2/3")
    refs = dict(request_id="q", run_id="r", rev=1, binding_ref="b", rule_ref=run.rule)
    for locale in ("en", "zh-CN"):
        reveal = project(case, run, phase="reveal", locale=locale, **refs)
        assert re.findall(r"\d+", reveal["prompt"]) == ["2", "4", "6", "12"]
        text = reveal["comparison"]["explanation"]
        assert "1/3" in text and "8/12" in text and "2/3" in text
        assert "1/5" not in text and "5/6" not in text


def test_break_even_integer_leak_is_distinct_from_a_stated_percentage(monkeypatch):
    data = sample(GAMBLE)
    data["facts"] = {"gainPct": 100, "lossPct": 80, "betPct": 25}
    data["expect"] = {"before": ["1681/1600", "1681/1600"], "after": ["1681/1600", "1"]}
    raw = json.dumps(data)
    run = check_pack(raw)
    question = project(
        run.case,
        run,
        phase="prepare",
        locale="zh-CN",
        request_id="q",
        run_id="r",
        rev=1,
        binding_ref="b",
        rule_ref=None,
    )
    assert re.findall(r"\d+%", question["prompt"]) == ["25%", "100%", "80%"]
    en, zh = projection._PROMPTS[run.change]
    monkeypatch.setitem(projection._PROMPTS, run.change, (en, zh + " 看看1。"))
    with pytest.raises(PackError, match="E_VISIBILITY"):
        check_pack(raw)
