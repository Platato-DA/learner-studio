"""Offline witnesses for routing incentives and independent sufficient causes."""

from collections import UserList
from dataclasses import replace
from fractions import Fraction
import json
from pathlib import Path
import subprocess
import sys
from types import MappingProxyType

import pytest

from deeptutor.packs.__main__ import main
from deeptutor.services.reasoning_labs import projection
from deeptutor.services.reasoning_labs.contracts import Calculation, PackError
from deeptutor.services.reasoning_labs.engine import evaluate
from deeptutor.services.reasoning_labs.pack import check_builtin_pack, check_pack
from deeptutor.services.reasoning_labs.projection import project
from deeptutor.services.reasoning_labs.registry import PROFILES

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "packs/examples"
ROAD = "braess.shortcut"
FIRE = "law.overdetermination"


def sample(name):
    return json.loads((EXAMPLES / f"{name}.json").read_bytes())


@pytest.mark.parametrize(
    "name,profile,before,after",
    [
        (ROAD, "game.braess_paradox.v1", ["65", "65"], ["65", "80"]),
        (FIRE, "logic.but_for_causation.v1", [True, True], [False, True]),
    ],
)
def test_cli_red_green_without_site_packages(tmp_path, name, profile, before, after):
    path = tmp_path / f"{name}.json"
    data = sample(name)
    assert len(data) == 10
    home = tmp_path / "unused"

    def check(status):
        raw = json.dumps(data).encode()
        path.write_bytes(raw)
        result = subprocess.run(
            [sys.executable, "-B", "-S", "-m", "deeptutor.packs", "check", path, "--json"],
            cwd=ROOT,
            env={"HOME": str(home), "DEEPTUTOR_HOME": str(home)},
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert result.returncode == status, (result.stdout, result.stderr)
        assert path.read_bytes() == raw and not home.exists()
        (row,) = json.loads(result.stdout)["results"]
        return row

    data["expect"]["after"][1] = after[0]
    error = check(1)
    assert (error["code"], error["pointer"]) == ("E_EXPECT", "/expect/after/1")
    assert error["declared"] == after[0] and error["computed"] == after[1]
    data["expect"]["after"][1] = after[1]
    row = check(0)
    assert (row["id"], row["rev"], row["profile"]) == (name, 1, profile)
    assert row["before"] == before and row["after"] == after
    assert row["visibility"] == "question-only"
    assert row["digest"] == check_builtin_pack(name, 1).case.digest


def test_shortcut_costs_and_fixed_pre_link_benchmark():
    run = check_builtin_pack(ROAD, 1)
    assert run.derived == {
        "flows_before": {"SAT": "2000", "SBT": "2000"},
        "flows_after": {"SAT": "0", "SBT": "0", "SABT": "4000"},
        "minutes_after": {"SAT": "85", "SBT": "85", "SABT": "80"},
        "delay_minutes": "15",
    }
    assert evaluate(run.case, run.change, "social_optimum").after == ("65", "80")
    repaired = evaluate(run.case, run.change, "nash_equilibrium")
    assert repaired.after == ("80", "80") and repaired.first_diff is None


def test_ness_uses_minimal_actual_sets_not_the_full_set():
    run = check_builtin_pack(FIRE, 1)
    assert run.derived["without_a_before"] is False
    assert run.derived["without_a_after"] is True
    assert run.derived["minimal_sets_before"] == [["A"]]
    assert run.derived["minimal_sets_after"] == [["A"], ["B"]]
    assert evaluate(run.case, run.change, "but_for").after == (False, True)
    repaired = evaluate(run.case, run.change, "ness")
    assert repaired.after == (True, True) and repaired.first_diff is None


@pytest.mark.parametrize(
    "n,rate,fixed,old,new",
    [
        (4000, 100, 41, "61", "80"),
        (4000, 100, 59, "79", "80"),
        (7, 3, 3, "25/6", "14/3"),
        (10000, 2, 5001, "7501", "10000"),
        (8000, 10000, 1, "7/5", "8/5"),
        (9000, 1, 10000, "14500", "18000"),
    ],
)
def test_continuous_demand_and_exact_costs(n, rate, fixed, old, new):
    data = sample(ROAD)
    data["facts"] = dict(commuters=n, ratePerMin=rate, fixedMinutes=fixed)
    data["expect"] = dict(before=[old, old], after=[old, new])
    run = check_pack(json.dumps(data))
    assert run.before == (old, old) and run.after == (old, new)
    assert run.derived["flows_before"] == dict.fromkeys(("SAT", "SBT"), str(Fraction(n, 2)))
    assert run.derived["delay_minutes"] == str(Fraction(new) - Fraction(old))
    assert Fraction(old) < Fraction(new) < Fraction(n, rate) + fixed


@pytest.mark.parametrize("fixed", [39, 40, 60, 61, 79, 80, 81])
def test_both_strict_dominance_and_strict_delay_are_required(fixed):
    # At 60 the two equilibria tie. At 61..79 the link helps despite fixed < 2q.
    data = sample(ROAD)
    data["facts"]["fixedMinutes"] = fixed
    with pytest.raises(PackError, match="E_DOMAIN /facts/fixedMinutes"):
        check_pack(json.dumps(data))


@pytest.mark.parametrize("fixed", [39, 40, 60, 65])
def test_oracle_requires_strict_advantage_and_delay_even_with_consistent_prices(fixed):
    run = check_builtin_pack(ROAD, 1)
    profile = PROFILES[run.case.profile]
    rule = profile.rules[0]
    result = profile.calculate(run.case.facts, run.change, rule)
    old = Fraction(20 + fixed)
    alternate = str(40 + fixed)
    # Forge every price and the delay to agree with the changed fixed cost.
    forged = replace(
        result,
        before=(old, old),
        after=(old, Fraction(80)),
        derived={
            **result.derived,
            "minutes_after": {"SAT": alternate, "SBT": alternate, "SABT": "80"},
            "delay_minutes": str(80 - old),
        },
    )
    with pytest.raises(PackError, match="E_ORACLE /after"):
        profile.verify({**run.case.facts, "fixedMinutes": fixed}, run.change, rule, forged)


@pytest.mark.parametrize("key", ["commuters", "ratePerMin", "fixedMinutes"])
@pytest.mark.parametrize("bad", [0, -1, True, "10", 10001, 1.0])
def test_bounded_positive_integers_even_for_direct_callers(key, bad):
    run = check_builtin_pack(ROAD, 1)
    data = sample(ROAD)
    data["facts"][key] = bad
    code = "E_JSON" if type(bad) is float else "E_SCHEMA"
    with pytest.raises(PackError, match=f"{code} /facts/{key}"):
        check_pack(json.dumps(data))
    with pytest.raises(PackError, match=f"E_DOMAIN /facts/{key}"):
        evaluate(replace(run.case, facts=data["facts"]), run.change, None)


@pytest.mark.parametrize(
    "key,bad,code",
    [
        ("actorA", "", "E_SCHEMA"),
        ("actorB", "x" * 97, "E_SCHEMA"),
        ("outcome", False, "E_SCHEMA"),
        ("actorA", " A", "E_SCHEMA"),
        ("actorB", "e\u0301", "E_SCHEMA"),
        ("actorA", "A\u202eB", "E_SCHEMA"),
        ("outcome", "loss\noccurred", "E_SCHEMA"),
        ("actorA", "\u2800", "E_SCHEMA"),
        ("actorB", "\u3164", "E_SCHEMA"),
        ("outcome", "\ufe0f", "E_SCHEMA"),
        ("actorA", "\u200b", "E_SCHEMA"),
        ("actorB", "\u2800 \u3164\ufe0f", "E_SCHEMA"),
        ("actorA", "west\u2028fire", "E_SCHEMA"),
        ("outcome", "warehouse\u2029destroyed", "E_SCHEMA"),
        ("actorA", "data:text", "E_SCHEMA"),
        ("actorB", "<b>fire</b>", "E_SCHEMA"),
        ("outcome", "answer is false", "E_VISIBILITY"),
        ("actorA", "答案是对", "E_VISIBILITY"),
        ("actorB", "NESS=true", "E_VISIBILITY"),
        ("actorA", "But-for: false", "E_VISIBILITY"),
        ("outcome", "NESS 为真", "E_VISIBILITY"),
        ("actorB", "false", "E_VISIBILITY"),
        ("actorB", "West fire", "E_DOMAIN"),
        ("actorB", "West\u00a0fire", "E_DOMAIN"),
        ("actorB", "ＷＥＳＴ   Fire", "E_DOMAIN"),
        ("outcome", "east\u3000FIRE", "E_DOMAIN"),
        ("outcome", "West fire", "E_DOMAIN"),
        ("outcome", "East fire", "E_DOMAIN"),
    ],
)
def test_only_three_distinct_plain_labels(key, bad, code):
    run = check_builtin_pack(FIRE, 1)
    data = sample(FIRE)
    data["facts"][key] = bad
    with pytest.raises(PackError, match=f"{code} /facts/{key}"):
        check_pack(json.dumps(data))
    with pytest.raises(PackError):
        evaluate(replace(run.case, facts=data["facts"]), run.change, None)


@pytest.mark.parametrize("key", ["actorA", "actorB", "outcome"])
@pytest.mark.parametrize(
    "label",
    [
        "But-for test: false, NESS test: true",
        "若无检验为假，NESS检验为真",
        "按NESS为真",
        "Answer：true",
        "But‑for: false",
        "But–for TEST is false",
        "ＢＵＴ—ＦＯＲ　ＴＥＳＴ：ＦＡＬＳＥ",
        "But−for 检验为假",
        "按ＮＥＳＳ检验为真",
        "NE\ufe0fSS: true",
        "But-for test: No, NESS test: Yes",
        "若无检验为否，NESS检验为是",
    ],
)
def test_verdict_never_reaches_a_draft_label(key, label):
    data = sample(FIRE)
    data["id"] = "law.draft"
    data["facts"][key] = label
    with pytest.raises(PackError) as exc:
        check_pack(json.dumps(data))
    assert (exc.value.code, exc.value.pointer) == ("E_VISIBILITY", f"/facts/{key}")


@pytest.mark.parametrize(
    "labels",
    [
        ("False Creek", "Loch Ness", "Business: True North"),
        ("São João", "लपटें", "仓库损毁"),
        ("北側の火事", "حريق شرقي", "🔥\ufe0f"),
        ("Côte\u00a0ouest", "동쪽 화재", "损" * 96),
    ],
)
def test_label_normalization_preserves_multilingual_display(labels):
    data = sample(FIRE)
    data["facts"] = dict(zip(("actorA", "actorB", "outcome"), labels, strict=True))
    run = check_pack(json.dumps(data))
    assert run.case.facts == data["facts"]
    assert run.after == (False, True)


@pytest.mark.parametrize("name", [ROAD, FIRE])
def test_closed_facts_and_profile_actions(name):
    run = check_builtin_pack(name, 1)
    data = sample(name)
    facts = data["facts"]
    for bad in ({**facts, "extra": 1}, dict(list(facts.items())[1:])):
        with pytest.raises(PackError, match="E_SCHEMA /facts/"):
            check_pack(json.dumps({**data, "facts": bad}))
        with pytest.raises(PackError, match="E_DOMAIN /facts"):
            evaluate(replace(run.case, facts=bad), run.change, None)
    with pytest.raises(PackError, match="E_DOMAIN /change"):
        evaluate(run.case, "home", None)
    with pytest.raises(PackError, match="E_DOMAIN /rule"):
        evaluate(run.case, run.change, "converse")


@pytest.mark.parametrize(
    "name,bad,code",
    [
        (ROAD, [65, 80], "E_SCHEMA"),
        (ROAD, ["65", "160/2"], "E_CANON"),
        (FIRE, [0, 1], "E_SCHEMA"),
        (FIRE, ["false", "true"], "E_SCHEMA"),
    ],
)
def test_strict_wire_types(name, bad, code):
    data = sample(name)
    data["expect"]["after"] = bad
    with pytest.raises(PackError, match=f"{code} /expect/after/"):
        check_pack(json.dumps(data))


@pytest.mark.parametrize("name", [ROAD, FIRE])
def test_oracle_precedes_even_matching_forged_expectations(name, tmp_path, monkeypatch, capsys):
    data = sample(name)
    profile = PROFILES[data["profile"]]
    path = tmp_path / f"{name}.json"
    data["expect"]["after"][1] = data["expect"]["after"][0]
    path.write_text(json.dumps(data))

    def corrupted(*args):
        result = profile.calculate(*args)
        return replace(result, after=(result.after[0], result.after[0]))

    monkeypatch.setitem(PROFILES, data["profile"], replace(profile, calculate=corrupted))
    assert main(["check", str(path), "--json"]) == 2
    (row,) = json.loads(capsys.readouterr().out)["results"]
    assert (row["code"], row["pointer"]) == ("E_ORACLE", "/after")


@pytest.mark.parametrize(
    "name,corrupt",
    [
        (ROAD, lambda result: None),
        (FIRE, lambda result: None),
        (ROAD, lambda result: object.__new__(Calculation)),
        (ROAD, lambda result: replace(result, before=list(result.before))),
        (FIRE, lambda result: replace(result, after=result.after[:1])),
        (ROAD, lambda result: replace(result, derived=MappingProxyType(result.derived))),
    ],
)
def test_bad_calculation_shape_is_an_oracle_error(name, corrupt, monkeypatch):
    run = check_builtin_pack(name, 1)
    profile = PROFILES[run.case.profile]

    def broken(*args):
        return corrupt(profile.calculate(*args))

    monkeypatch.setitem(PROFILES, run.case.profile, replace(profile, calculate=broken))
    with pytest.raises(PackError, match="E_ORACLE"):
        evaluate(run.case, run.change, None)


class _Text(str):
    pass


class _Evidence(dict):
    pass


@pytest.mark.parametrize(
    "name,key,wrap",
    [
        (ROAD, "flows_before", MappingProxyType),
        (ROAD, "flows_before", _Evidence),
        (ROAD, "flows_before", lambda flows: {_Text(k): v for k, v in flows.items()}),
        (ROAD, "delay_minutes", _Text),
        (FIRE, "minimal_sets_after", UserList),
        (FIRE, "minimal_sets_after", lambda groups: [UserList(g) for g in groups]),
    ],
)
def test_equal_but_non_json_containers_fail_before_reveal(monkeypatch, name, key, wrap):
    data = sample(name)
    profile = PROFILES[data["profile"]]

    def broken(*args):
        result = profile.calculate(*args)
        evidence = {**result.derived, key: wrap(result.derived[key])}
        assert evidence == result.derived
        return replace(result, derived=evidence)

    monkeypatch.setitem(PROFILES, data["profile"], replace(profile, calculate=broken))
    with pytest.raises(PackError, match="E_ORACLE /derived"):
        check_pack(json.dumps(data))


def test_engine_does_not_swallow_unrelated_calculator_exceptions(monkeypatch):
    run = check_builtin_pack(ROAD, 1)
    profile = PROFILES[run.case.profile]

    def broken(*args):
        raise AttributeError("calculator defect")

    monkeypatch.setitem(PROFILES, run.case.profile, replace(profile, calculate=broken))
    with pytest.raises(AttributeError, match="calculator defect"):
        evaluate(run.case, run.change, None)


@pytest.mark.parametrize(
    "name,key,bad",
    [
        (ROAD, "flows_before", {"SAT": "1999", "SBT": "2001"}),
        (ROAD, "flows_after", {"SAT": "1", "SBT": "0", "SABT": "3999"}),
        (ROAD, "minutes_after", {"SAT": "85", "SBT": "79", "SABT": "80"}),
        (ROAD, "delay_minutes", "0"),
        (FIRE, "without_a_before", 0),
        (FIRE, "without_a_after", False),
        (FIRE, "minimal_sets_before", [["B"]]),
        (FIRE, "minimal_sets_after", [["A"]]),
        (FIRE, "minimal_sets_after", [["A", "B"]]),
    ],
)
def test_oracle_checks_derived_evidence(name, key, bad):
    run = check_builtin_pack(name, 1)
    profile = PROFILES[run.case.profile]
    args = run.case.facts, run.change, profile.rules[0]
    result = profile.calculate(*args)
    with pytest.raises(PackError, match="E_ORACLE /derived"):
        profile.verify(*args, replace(result, derived={**result.derived, key: bad}))


@pytest.mark.parametrize("name", [ROAD, FIRE])
def test_oracle_rejects_missing_evidence(name):
    run = check_builtin_pack(name, 1)
    profile = PROFILES[run.case.profile]
    args = run.case.facts, run.change, profile.rules[0]
    with pytest.raises(PackError, match="E_ORACLE /derived"):
        profile.verify(*args, replace(profile.calculate(*args), derived=None))


@pytest.mark.parametrize("name", [ROAD, FIRE])
@pytest.mark.parametrize("stage", ["before", "after"])
def test_oracle_rejects_equal_valued_integer_impostors(name, stage):
    run = check_builtin_pack(name, 1)
    profile = PROFILES[run.case.profile]
    args = run.case.facts, run.change, profile.rules[0]
    result = profile.calculate(*args)
    impostors = tuple(map(int, getattr(result, stage)))
    with pytest.raises(PackError, match=f"E_ORACLE /{stage}"):
        profile.verify(*args, replace(result, **{stage: impostors}))


@pytest.mark.parametrize(
    "name,kind,response,difference,terms",
    [
        (
            ROAD,
            "braess",
            {"kind": "rational", "unit": "min"},
            "route_choice",
            ("S→A", "B→T", "A→B"),
        ),
        (FIRE, "causation", {"kind": "boolean"}, "independent_sufficiency", ("A", "B", "NESS")),
    ],
)
def test_bilingual_projection_only_reveals_after_prediction(
    name, kind, response, difference, terms
):
    run = check_builtin_pack(name, 1)
    profile = PROFILES[run.case.profile]
    assert run.first_diff == difference
    for locale in ("en", "zh-CN"):
        for rule in (None, *profile.rules):
            evaluated = evaluate(run.case, run.change, rule)
            params = dict(request_id="q", run_id="r", locale=locale, binding_ref="b", rule_ref=rule)
            pre = project(run.case, evaluated, phase="prepare", rev=1, **params)
            assert pre["state"] == "await_prediction"
            assert pre["view"] == {"kind": kind, **run.case.facts}
            assert pre["response"] == response
            assert all(term in pre["prompt"] for term in terms)
            assert pre["prompt"].endswith("?" if locale == "en" else "？")
            assert any("\u4e00" <= c <= "\u9fff" for c in pre["prompt"]) == (locale == "zh-CN")
            question = json.dumps(pre, ensure_ascii=False).lower()
            for hidden in (
                "comparison",
                "expect",
                "derived",
                "oracle",
                "first_diff",
                "source",
                "digest",
                "65",
                "80",
                "85",
                "15",
                "true",
                "false",
                "minimal_sets",
            ):
                assert hidden not in question
            post = project(run.case, evaluated, phase="reveal", rev=2, **params)
            assert post["state"] == "await_acceptance"
            comparison = post["comparison"].copy()
            if name == FIRE:
                text = comparison.pop("explanation")
                assert "NESS" in text and "{A}" in text
                if locale == "en":
                    assert "but-for" in text and "factual causation only" in text
                else:
                    assert "若无检验" in text and "只讨论事实因果" in text
            assert comparison == {
                "before": list(evaluated.before),
                "after": list(evaluated.after),
                "first_diff": evaluated.first_diff,
                "derived": evaluated.derived,
                "oracle": evaluated.oracle,
            }


def prompt_for(run, locale, phase="prepare"):
    return project(
        run.case,
        run,
        phase=phase,
        request_id="q",
        run_id="r",
        rev=1,
        locale=locale,
        binding_ref="b",
        rule_ref=run.rule,
    )["prompt"]


@pytest.mark.parametrize(
    "locale,continuous,benchmark,equilibrium",
    [
        ("en", "continuous", "Pre-opening 50-50 split", "Wardrop equilibrium"),
        ("zh-CN", "连续", "开通前的均分基准", "沃德罗普均衡"),
    ],
)
def test_traffic_wording_distinguishes_original_split_from_equilibrium(
    locale, continuous, benchmark, equilibrium
):
    run = check_builtin_pack(ROAD, 1)
    for rule in (None, "social_optimum", "nash_equilibrium"):
        selected = evaluate(run.case, run.change, rule)
        question = prompt_for(selected, locale)
        assert all(str(v) in question for v in run.case.facts.values())
        assert continuous in question and equilibrium not in question
        reveal = prompt_for(selected, locale, "reveal")
        assert benchmark in reveal and equilibrium in reveal
        assert all(t in reveal for t in ("65", "80", "85"))
        for key in (*run.case.facts, "social_optimum", "nash_equilibrium"):
            assert key not in question and key not in reveal


@pytest.mark.parametrize("n,rate,fixed,old,new", [(8, 2, 5, "7", "8"), (100, 20, 6, "17/2", "10")])
def test_given_number_can_contain_the_answer_but_extras_are_rejected(
    monkeypatch, n, rate, fixed, old, new
):
    data = sample(ROAD)
    data["facts"] = dict(commuters=n, ratePerMin=rate, fixedMinutes=fixed)
    data["expect"] = dict(before=[old, old], after=[old, new])
    raw = json.dumps(data)
    run = check_pack(raw)
    for locale in ("en", "zh-CN"):
        question = prompt_for(run, locale)
        assert all(str(v) in question for v in data["facts"].values())

    def leaking(*args, **kwargs):
        artifact = project(*args, **kwargs)
        artifact["prompt"] += f" {new} min"
        return artifact

    monkeypatch.setattr(projection, "project", leaking)
    with pytest.raises(PackError, match="E_VISIBILITY"):
        check_pack(raw)


def test_warehouse_title_source_and_question_target_ness_for_the_west_fire():
    data = sample(FIRE)
    run = check_builtin_pack(FIRE, 1)
    for text in (data["title"], data["source"]["line"], prompt_for(run, "en")):
        assert "west fire" in text and "NESS" in text and text.endswith("?")
    zh = prompt_for(run, "zh-CN")
    assert all(
        term in zh for term in ("西侧", "东侧", "同时", "独立", "仓库", "充分条件集合中的必要要素")
    )
    assert "西侧" in zh.split("。")[-1] and "事实原因" in zh.split("。")[-1]
    data["facts"] = dict(actorA="Light A", actorB="Light B", outcome="Sensor activated")
    custom = check_pack(json.dumps(data))
    assert "warehouse" not in prompt_for(custom, "en")
    assert "西侧" not in prompt_for(custom, "zh-CN")
