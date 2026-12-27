"""Screening and case mix, checked against integer populations and exact ratios."""

from dataclasses import replace
from fractions import Fraction
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unicodedata

import pytest

from deeptutor.packs.__main__ import main
from deeptutor.services.reasoning_labs import projection
from deeptutor.services.reasoning_labs.calculators import bayes_rate, simpson_rates
from deeptutor.services.reasoning_labs.contracts import PackError
from deeptutor.services.reasoning_labs.engine import evaluate
from deeptutor.services.reasoning_labs.pack import check_builtin_pack, check_pack, load_builtin_pack
from deeptutor.services.reasoning_labs.registry import PROFILES, profile_for

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "packs/examples"
BAYES, SIMPSON = "bayes.screening", "simpson.clinic"


def sample(name):
    return json.loads((EXAMPLES / f"{name}.json").read_bytes())


@pytest.mark.parametrize(
    "name,profile,before,after",
    [
        (BAYES, "bayes.base_rate.v1", ["9/10", "9/10"], ["9/10", "1/12"]),
        (SIMPSON, "simpson.reversals.v1", ["6/5", "6/5"], ["18/37", "6/5"]),
    ],
)
def test_offline_cli_red_to_green(tmp_path, name, profile, before, after):
    path = tmp_path / f"{name}.json"
    home = tmp_path / "unused"

    def cli(content, status):
        path.write_bytes(content)
        proc = subprocess.run(
            [sys.executable, "-B", "-S", "-m", "deeptutor.packs", "check", path, "--json"],
            cwd=ROOT,
            env={"PATH": os.environ["PATH"], "HOME": str(home), "DEEPTUTOR_HOME": str(home)},
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert proc.returncode == status, (proc.stdout, proc.stderr)
        assert not home.exists() and path.read_bytes() == content
        (row,) = json.loads(proc.stdout)["results"]
        return row

    raw = (EXAMPLES / path.name).read_bytes()
    assert unicodedata.is_normalized("NFC", raw.decode("utf-8"))
    draft = json.loads(raw)
    assert len(draft) == 10 and all(type(v) is int for v in draft["facts"].values())
    draft["expect"]["after"][1] = after[0]
    error = cli(json.dumps(draft).encode(), 1)
    assert (error["code"], error["pointer"]) == ("E_EXPECT", "/expect/after/1")
    assert (error["declared"], error["computed"]) == tuple(after)
    good = cli(raw, 0)
    assert good["ok"] and good["visibility"] == "question-only"
    assert (good["id"], good["profile"], good["rev"]) == (name, profile, 1)
    assert (good["before"], good["after"]) == (before, after)
    assert good["digest"] == load_builtin_pack(name, 1).digest


def test_screening_counts_and_conditional_direction():
    run = check_builtin_pack(BAYES, 1)
    assert run.derived == {
        "before": {"tp": 450, "fp": 50, "fn": 50, "tn": 450},
        "after": {"tp": 9, "fp": 99, "fn": 1, "tn": 891},
    }
    assert run.first_diff == "positive_denominator"
    assert run.after == (str(Fraction(9, 10)), str(Fraction(9, 108)))
    assert 1 - Fraction(run.after[1]) == Fraction(11, 12)
    repaired = evaluate(run.case, run.change, "positive_predictive_value")
    assert repaired.after == ("1/12", "1/12") and repaired.first_diff is None
    assert repaired.derived == run.derived


def test_clinic_counts_and_standardization():
    run = check_builtin_pack(SIMPSON, 1)
    assert run.first_diff == "case_mix"
    assert run.derived == {
        "before": {
            "A": {"mild": 50, "severe": 50, "cured_mild": 45, "cured_severe": 15, "rate": "3/5"},
            "B": {"mild": 50, "severe": 50, "cured_mild": 40, "cured_severe": 10, "rate": "1/2"},
        },
        "after": {
            "A": {"mild": 10, "severe": 90, "cured_mild": 9, "cured_severe": 27, "rate": "9/25"},
            "B": {"mild": 90, "severe": 10, "cured_mild": 72, "cured_severe": 2, "rate": "37/50"},
        },
    }
    assert Fraction(9, 10) > Fraction(72, 90) and Fraction(27, 90) > Fraction(2, 10)
    assert run.after == (str(Fraction(9 + 27, 72 + 2)), str(Fraction(45 + 15, 40 + 10)))
    assert Fraction(run.after[0]) < 1 < Fraction(run.after[1])
    # A ratio of equally weighted rates is not the average of two ratios.
    assert Fraction(run.after[1]) != (Fraction(90, 80) + Fraction(30, 20)) / 2
    repaired = evaluate(run.case, run.change, "equal_weights")
    assert repaired.after == ("6/5", "6/5") and repaired.first_diff is None
    assert repaired.derived == run.derived


@pytest.mark.parametrize(
    "name,patch,code",
    [
        (BAYES, {"population": 0}, "E_SCHEMA"),
        (BAYES, {"population": 10001}, "E_SCHEMA"),
        (BAYES, {"population": 999}, "E_DOMAIN"),
        (BAYES, {"sensitivity": True}, "E_SCHEMA"),
        (BAYES, {"sensitivity": 0}, "E_SCHEMA"),
        (BAYES, {"specificity": 100}, "E_SCHEMA"),
        (BAYES, {"sensitivity": 50, "specificity": 50}, "E_SCHEMA"),
        (BAYES, {"specificity": 89}, "E_DOMAIN"),
        (BAYES, {"sensitivity": 95, "specificity": 95}, "E_DOMAIN"),  # 9.5 true positives
        (BAYES, {"prevalence": 0}, "E_SCHEMA"),
        (BAYES, {"prevalence": -1}, "E_SCHEMA"),
        (BAYES, {"prevalence": "1"}, "E_SCHEMA"),
        (BAYES, {"prevalence": 1.0}, "E_JSON"),
        (BAYES, {"prevalence": 50}, "E_SCHEMA"),
        (BAYES, {"prevalence": 10}, "E_DOMAIN"),  # exactly half the positives are false
        (BAYES, {"prevalence": 11}, "E_DOMAIN"),
        (BAYES, {"tp": 9}, "E_SCHEMA"),
        (SIMPSON, {"patientsPerClinic": 0}, "E_SCHEMA"),
        (SIMPSON, {"patientsPerClinic": 10001}, "E_SCHEMA"),
        (SIMPSON, {"patientsPerClinic": 99}, "E_DOMAIN"),
        (SIMPSON, {"severeShareA": 50}, "E_SCHEMA"),
        (SIMPSON, {"severeShareA": 100}, "E_SCHEMA"),  # empty strata
        (SIMPSON, {"severeShareA": 91}, "E_DOMAIN"),  # fractional recoveries
        (SIMPSON, {"severeShareA": False}, "E_SCHEMA"),
        (SIMPSON, {"severeShareA": 90.0}, "E_JSON"),
        (SIMPSON, {"mildB": 0, "severeB": 0}, "E_SCHEMA"),  # undefined ratio
        (SIMPSON, {"mildA": 101}, "E_SCHEMA"),
        (SIMPSON, {"severeB": -1}, "E_SCHEMA"),
        (SIMPSON, {"severeA": "30"}, "E_SCHEMA"),
        (SIMPSON, {"mildA": 80}, "E_DOMAIN"),  # ties in one stratum
        (SIMPSON, {"severeA": 20}, "E_DOMAIN"),
        (SIMPSON, {"mildB": 100}, "E_DOMAIN"),
        (SIMPSON, {"severeB": 40}, "E_DOMAIN"),
        (SIMPSON, {"severeA": 70, "severeShareA": 60}, "E_DOMAIN"),  # A still wins
        (SIMPSON, {"severeA": 40, "severeB": 30, "severeShareA": 60}, "E_DOMAIN"),  # tie
        (SIMPSON, {"severeShareB": 10}, "E_SCHEMA"),  # a second degree of freedom
    ],
)
def test_pack_and_direct_engine_reject_invalid_populations(name, patch, code):
    data = sample(name)
    data["facts"].update(patch)
    with pytest.raises(PackError, match=f"{code} /facts"):
        check_pack(json.dumps(data))
    case = replace(load_builtin_pack(name, 1), facts=data["facts"])
    profile = profile_for(case.profile)
    for rule in profile.rules:
        with pytest.raises(PackError, match="E_DOMAIN /facts"):
            evaluate(case, profile.changes[0], rule)


@pytest.mark.parametrize("name", [BAYES, SIMPSON])
@pytest.mark.parametrize("bad", [None, [], 0, True, "facts", 2.5])
def test_non_mapping_facts_fail_with_domain_error(name, bad):
    run = check_builtin_pack(name, 1)
    with pytest.raises(PackError, match="E_DOMAIN /facts"):
        evaluate(replace(run.case, facts=bad), run.change, None)


@pytest.mark.parametrize("name,other", [(BAYES, SIMPSON), (SIMPSON, BAYES)])
def test_closed_inputs_and_actions(name, other):
    case = load_builtin_pack(name, 1)
    profile = profile_for(case.profile)
    foreign = profile_for(load_builtin_pack(other, 1).profile)
    with pytest.raises(PackError, match="E_DOMAIN /change"):
        evaluate(case, foreign.changes[0], None)
    with pytest.raises(PackError, match="E_DOMAIN /rule"):
        evaluate(case, profile.changes[0], foreign.rules[0])
    for key in case.facts:
        data = sample(name)
        del data["facts"][key]
        with pytest.raises(PackError, match=f"E_SCHEMA /facts/{key}"):
            check_pack(json.dumps(data))
    data = sample(name)
    data["expect"]["after"][1] = "1/0"
    with pytest.raises(PackError, match="E_SCHEMA /expect/after/1"):
        check_pack(json.dumps(data))


@pytest.mark.parametrize(
    "name,patch,first,candidate,reference",
    [
        (
            BAYES,
            {"population": 10000, "sensitivity": 95, "specificity": 95},
            "19/20",
            "19/20",
            "19/118",
        ),
        (BAYES, {"prevalence": 9}, "9/10", "9/10", "81/172"),
        (SIMPSON, {"severeShareA": 60}, "6/5", "27/28", "6/5"),
        (SIMPSON, {"mildA": 100, "severeA": 20, "mildB": 50, "severeB": 10}, "2", "14/23", "2"),
    ],
)
def test_other_valid_inputs_change_the_calculation(name, patch, first, candidate, reference):
    data = sample(name)
    data["facts"].update(patch)
    data["expect"] = {"before": [first, first], "after": [candidate, reference]}
    verified = check_pack(json.dumps(data))
    assert verified.before == (first, first) and verified.after == (candidate, reference)


@pytest.mark.parametrize("name", [BAYES, SIMPSON])
@pytest.mark.parametrize("part", ["before", "after", "derived", "missing_table"])
def test_oracle_vetoes_corruption_before_declared_answers(name, part, monkeypatch, capsys):
    data = sample(name)
    profile = profile_for(data["profile"])

    def corrupt(*args):
        result = profile.calculate(*args)
        if part == "missing_table":
            return replace(result, derived=None)
        if part == "derived":
            # Keep the total fixed. A sum-only check would miss the switched cells.
            cells = result.derived["after"]
            if name == BAYES:
                cells["fn"], cells["tn"] = cells["tn"], cells["fn"]
            else:
                row = cells["A"]
                row["cured_mild"] -= 1
                row["cured_severe"] += 1
            return result
        pair = getattr(result, part)
        return replace(result, **{part: (pair[0], Fraction(1))})

    monkeypatch.setitem(PROFILES, data["profile"], replace(profile, calculate=corrupt))
    if part in ("before", "after"):
        data["expect"][part][1] = "1"
    with pytest.raises(PackError, match="E_ORACLE"):
        check_pack(json.dumps(data))
    assert main(["check", str(EXAMPLES / f"{name}.json"), "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["results"][0]["code"] == "E_ORACLE"


@pytest.mark.parametrize("name", [BAYES, SIMPSON])
def test_oracle_runs_without_calculator_and_checks_candidate(monkeypatch, name):
    case = load_builtin_pack(name, 1)
    profile = profile_for(case.profile)
    args = (case.facts, profile.changes[0], profile.rules[0])
    result = profile.calculate(*args)
    assert all(type(v) is Fraction for v in (*result.before, *result.after))

    def forbidden(*args):
        pytest.fail("oracle called the calculator")

    monkeypatch.setattr(sys.modules[profile.calculate.__module__], "calculate", forbidden)
    assert profile.verify(*args, result)
    corrupted = replace(result, after=(result.after[1], result.after[1]))
    with pytest.raises(PackError, match="E_ORACLE /after"):
        profile.verify(*args, corrupted)


@pytest.mark.parametrize(
    "name,module,patch",
    [
        (BAYES, bayes_rate, {"prevalence": 2}),
        (SIMPSON, simpson_rates, {"severeShareA": 80}),
        (SIMPSON, simpson_rates, {"severeA": 40}),
    ],
)
def test_oracle_reads_original_facts_even_if_calculator_and_expect_agree(
    name, module, patch, monkeypatch
):
    data = sample(name)
    run = check_builtin_pack(name, 1)
    wrong_case = replace(run.case, facts={**run.case.facts, **patch})
    wrong = evaluate(wrong_case, run.change, None)
    data["expect"] = {"before": wrong.before, "after": wrong.after}
    original = module._parameters
    monkeypatch.setattr(module, "_parameters", lambda facts: original({**facts, **patch}))
    for rule in (None, *profile_for(run.case.profile).rules):
        with pytest.raises(PackError, match="E_ORACLE"):
            evaluate(run.case, run.change, rule)
    with pytest.raises(PackError, match="E_ORACLE"):
        check_pack(json.dumps(data))


def test_oracle_is_independent_of_calculator_rate_order(monkeypatch):
    run = check_builtin_pack(SIMPSON, 1)
    profile = profile_for(run.case.profile)
    args = (run.case.facts, run.change, profile.rules[0])
    correct = profile.calculate(*args)
    monkeypatch.setattr(simpson_rates, "_RATES", ("severeA", "mildA", "severeB", "mildB"))
    assert profile.verify(*args, correct) == run.oracle


@pytest.mark.parametrize("name", [BAYES, SIMPSON])
def test_oracle_validates_raw_keys_and_integer_types(name):
    run = check_builtin_pack(name, 1)
    profile = profile_for(run.case.profile)
    args = (run.change, profile.rules[0])
    facts = run.case.facts
    result = profile.calculate(facts, *args)
    for invalid in (None, [], {}, {**facts, "extra": 1}):
        with pytest.raises(PackError, match="E_ORACLE /facts"):
            profile.verify(invalid, *args, result)
    for key, value in facts.items():
        for bad in (0, True, float(value), "1", 10001):
            with pytest.raises(PackError, match="E_ORACLE /facts"):
                profile.verify({**facts, key: bad}, *args, result)


def test_simpson_oracle_rejects_a_consistent_table_with_a_pooled_tie():
    case = load_builtin_pack(SIMPSON, 1)
    profile = profile_for(case.profile)
    facts = {**case.facts, "severeA": 40, "severeB": 30}
    actions = (profile.changes[0], profile.rules[0])
    result = profile.calculate(facts, *actions)
    # At 60% severe in A the two clinics each have 60 recoveries. The ratios
    # still diverge, so the general witness check alone would accept this.
    facts["severeShareA"] = 60
    result.derived["after"] = {
        "A": {"mild": 40, "severe": 60, "cured_mild": 36, "cured_severe": 24, "rate": "3/5"},
        "B": {"mild": 60, "severe": 40, "cured_mild": 48, "cured_severe": 12, "rate": "3/5"},
    }
    tie = replace(result, after=(Fraction(1), Fraction(13, 11)))
    with pytest.raises(PackError, match="E_ORACLE /after"):
        profile.verify(facts, *actions, tie)


@pytest.mark.parametrize(
    "name,locale,summary",
    [
        (BAYES, "en", "Of the 108 positive tests, 9 came from people with the condition."),
        (BAYES, "zh-CN", "108 人测出阳性，其中 9 人真正患病。"),
        (
            SIMPSON,
            "en",
            "B leads overall (A 36% vs B 74%, A/B < 1). "
            "A leads when the groups count equally (A 60% vs B 50%, A/B > 1).",
        ),
        (
            SIMPSON,
            "zh-CN",
            "按实际人数，A 36%、B 74%，A/B 小于 1。两组各占一半，A 60%、B 50%，A/B 大于 1。",
        ),
    ],
)
def test_bilingual_question_and_reveal(name, locale, summary):
    case = load_builtin_pack(name, 1)
    profile = profile_for(case.profile)
    copy = projection.PROBABILITY_COPY[profile.kind][locale]
    assert copy.rules.keys() == set(profile.rules)
    if locale == "en":
        assert copy.title == sample(name)["title"]
    for text in (copy.title, copy.question, copy.change, copy.explanation, *copy.rules.values()):
        assert text.strip() and unicodedata.is_normalized("NFC", text)
        assert bool(re.search(r"[\u4e00-\u9fff]", text)) == (locale == "zh-CN")

    for rule in (None, *profile.rules):
        run = evaluate(case, profile.changes[0], rule)
        args = dict(request_id="q", run_id="r", locale=locale, binding_ref="b", rule_ref=rule)
        question = projection.project(case, run, phase="prepare", rev=1, **args)
        assert question["state"] == "await_prediction"
        assert question["allowed"] == ["predict", "reveal", "dismiss"]
        assert question["view"] == {"kind": profile.kind, **case.facts}
        assert question["response"] == {"kind": "rational"}
        prompt = question["prompt"]
        assert prompt.endswith("?" if locale == "en" else "？")
        if name == BAYES:
            assert re.findall(r"\d+%?", prompt) == ["1000", "90%", "90%", "50%", "1%"]
        else:
            numbers = ["100", "90%", "30%", "80%", "20%", "90%", "10%"]
            if locale == "en":
                numbers.append("50%")
                assert prompt.endswith(
                    "At each clinic, give the mild group and the severe group 50% of the weight "
                    "each. What is A's recovery rate divided by B's?"
                )
                assert "50%" in copy.rules["equal_weights"]
            assert re.findall(r"\d+%?", prompt) == numbers
        encoded = json.dumps(question, ensure_ascii=False)
        for hidden in (
            *run.before,
            *run.after,
            *copy.rules.values(),
            summary,
            copy.explanation,
            "explanation",
            "labels",
            "comparison",
            "expect",
            "derived",
            "oracle",
            "first_diff",
            "source",
            "digest",
            "before",
            "after",
        ):
            assert hidden not in encoded
        revealed = projection.project(case, run, phase="reveal", rev=2, **args)
        explanation = revealed["comparison"]["explanation"]
        assert summary in explanation and copy.explanation in explanation
        if rule == profile.rules[1]:
            assert run.after[1] in explanation
        assert revealed == {
            **question,
            "rev": 2,
            "state": "await_acceptance",
            "allowed": ["revise", "undo", "dismiss"],
            "comparison": {
                "before": list(run.before),
                "after": list(run.after),
                "first_diff": run.first_diff,
                "derived": run.derived,
                "oracle": run.oracle,
                "labels": [copy.rules[rule or profile.rules[0]], copy.rules[profile.rules[1]]],
                "explanation": explanation,
            },
        }


@pytest.mark.parametrize("name", [BAYES, SIMPSON])
@pytest.mark.parametrize("locale", ["en", "zh-CN"])
@pytest.mark.parametrize("leak", ["candidate", "reference", "explanation", "label"])
def test_checker_detects_leak_in_the_template_itself(name, locale, leak, monkeypatch):
    run = check_builtin_pack(name, 1)
    texts = projection.PROBABILITY_COPY[profile_for(run.case.profile).kind]
    copy = texts[locale]
    extra = {
        "candidate": run.after[0],
        "reference": run.after[1],
        "explanation": copy.explanation,
        "label": copy.rules[profile_for(run.case.profile).rules[0]],
    }
    monkeypatch.setitem(texts, locale, copy._replace(question=copy.question + " " + extra[leak]))
    with pytest.raises(PackError, match="E_VISIBILITY"):
        check_builtin_pack(name, 1)


@pytest.mark.parametrize("name", [BAYES, SIMPSON])
@pytest.mark.parametrize("field", ["rule_ref", "change", "origin"])
def test_checker_rejects_answers_or_explanations_in_prepare_metadata(name, field, monkeypatch):
    project = projection.project

    def leak(case, run, **kwargs):
        artifact = project(case, run, **kwargs)
        if field == "origin":
            artifact["origin"]["id"] = run.after[1]
        elif field == "rule_ref":
            artifact[field] = run.after[0]
        else:
            kind = profile_for(case.profile).kind
            artifact[field] = projection.PROBABILITY_COPY[kind][kwargs["locale"]].explanation
        return artifact

    monkeypatch.setattr(projection, "project", leak)
    with pytest.raises(PackError, match="E_VISIBILITY"):
        check_builtin_pack(name, 1)


@pytest.mark.parametrize("locale", ["en", "zh-CN"])
@pytest.mark.parametrize(
    "name,patch,after,numbers",
    [
        (
            BAYES,
            {"population": 10000, "sensitivity": 95, "specificity": 95},
            ("19/20", "19/118"),
            ["590", "95"],
        ),
        (
            SIMPSON,
            {"patientsPerClinic": 10000, "severeA": 40, "severeB": 30, "severeShareA": 61},
            ("119/121", "13/11"),
            ["59.5%", "60.5%", "65%", "55%"],
        ),
    ],
)
def test_reveal_uses_verified_cohort_not_frozen_examples(name, patch, after, numbers, locale):
    original = check_builtin_pack(name, 1)
    case = replace(original.case, facts={**original.case.facts, **patch})
    run = evaluate(case, original.change, None)
    assert run.after == after
    revealed = projection.project(
        case,
        run,
        phase="reveal",
        rev=2,
        request_id="q",
        run_id="r",
        binding_ref="b",
        rule_ref=None,
        locale=locale,
    )
    text = revealed["comparison"]["explanation"]
    assert all(number in text for number in numbers)
