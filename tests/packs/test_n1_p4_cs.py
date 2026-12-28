"""Offline public checks for the two computer science counterexamples."""

from dataclasses import replace
from decimal import ROUND_UP, Inexact, Rounded, localcontext
from fractions import Fraction
import json
from pathlib import Path
import subprocess
import sys

import pytest

from deeptutor.packs.__main__ import main
from deeptutor.services.reasoning_labs import projection
from deeptutor.services.reasoning_labs.calculators import birthday_hash, precision_cancel
from deeptutor.services.reasoning_labs.contracts import PackError
from deeptutor.services.reasoning_labs.engine import evaluate
from deeptutor.services.reasoning_labs.pack import check_builtin_pack, check_pack
from deeptutor.services.reasoning_labs.projection import project
from deeptutor.services.reasoning_labs.registry import PROFILES

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "packs/examples"
BIRTHDAY = "hash.birthday"
CANCEL = "float.cancel"


def sample(name):
    return json.loads((EXAMPLES / f"{name}.json").read_bytes())


def check_cli(path, expected_exit):
    cmd = [sys.executable, "-B", "-S", "-m", "deeptutor.packs", "check", str(path), "--json"]
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=10)
    assert proc.returncode == expected_exit, (proc.stdout, proc.stderr)
    (row,) = json.loads(proc.stdout)["results"]
    return row


@pytest.mark.parametrize(
    "name,profile,before,after",
    [
        (BIRTHDAY, "cs.birthday_collision.v1", ["1/32", "1/32"], ["3/16", "33976219/67108864"]),
        (CANCEL, "cs.precision_cancel.v1", ["1", "1"], ["0", "1"]),
    ],
)
def test_red_then_green_offline(tmp_path, name, profile, before, after):
    data = sample(name)
    assert data["profile"] == profile
    assert len(data) == 10
    path = tmp_path / f"{name}.json"
    data["expect"]["after"][1] = after[0]
    path.write_text(json.dumps(data), encoding="utf-8")
    error = check_cli(path, 1)
    assert error["code"] == "E_EXPECT" and error["pointer"] == "/expect/after/1"
    assert (error["declared"], error["computed"]) == tuple(after)
    assert json.loads(path.read_bytes()) == data
    path.write_bytes((EXAMPLES / path.name).read_bytes())
    row = check_cli(path, 0)
    assert row["before"] == before and row["after"] == after
    assert row["visibility"] == "question-only"
    assert row["digest"] == check_builtin_pack(name, 1).case.digest


def test_birthday_collisions():
    run = check_builtin_pack(BIRTHDAY, 1)
    assert run.case.facts == {"buckets": 32, "itemsAfter": 7}
    assert run.derived["pair_counts"] == ["1", "21"]
    assert run.derived["single_target"] == ["1/32", "186238143/1073741824"]
    single = evaluate(run.case, run.change, "single_target")
    assert single.before == run.before
    assert single.after == ("186238143/1073741824", "33976219/67108864")
    assert evaluate(run.case, run.change, "any_pair").first_diff is None


def test_add_first_loses_the_small_term():
    run = check_builtin_pack(CANCEL, 1)
    assert run.case.facts == {"bigBefore": 100, "bigAfter": 10000, "small": 1, "precisionDigits": 4}
    assert run.derived["exact_sums"] == ["101", "10001"]
    assert run.derived["rounded_sums"] == ["101", "10000"]
    assert run.derived["residuals"] == ["1", "0"]
    repaired = evaluate(run.case, run.change, "cancel_first")
    assert repaired.first_diff is None
    assert repaired.before == repaired.after == ("1", "1")


def test_unencodable_witness_is_not_a_correctable_expectation():
    data = sample(BIRTHDAY)
    data["facts"] = {"buckets": 61, "itemsAfter": 10}
    # The exact reduced denominator is 11694146092834141. No v1 pair can contain it.
    with pytest.raises(PackError, match="E_DOMAIN /facts"):
        check_pack(json.dumps(data))
    data["expect"]["after"][1] = "6329639284373341/11694146092834141"
    with pytest.raises(PackError, match="E_SCHEMA /expect/after/1"):
        check_pack(json.dumps(data))


@pytest.mark.parametrize(
    "n,k,estimate,target,collision",
    [
        (4, 3, "1/2", "7/16", "5/8"),
        (4, 4, "3/4", "37/64", "29/32"),
        (59, 10, "9/59", "1235337079010011/8662995818654939", "4798732439678939/8662995818654939"),
        (
            100,
            10,
            "9/100",
            "86482752516359101/1000000000000000000",
            "145251363454963/390625000000000",
        ),
    ],
)
def test_birthday_boundaries(n, k, estimate, target, collision):
    data = sample(BIRTHDAY)
    data["facts"] = {"buckets": n, "itemsAfter": k}
    data["expect"] = {"before": [f"1/{n}"] * 2, "after": [estimate, collision]}
    run = check_pack(json.dumps(data))
    assert run.derived["single_target"] == [f"1/{n}", target]
    assert run.after == (estimate, collision)


@pytest.mark.parametrize(
    "digits,before,after,small,rounded,residual",
    [
        (2, 10, 100, 4, 100, 0),  # below halfway
        (2, 10, 100, 5, 100, 0),  # tie, even retained digit
        (2, 10, 110, 5, 120, 10),  # tie, odd retained digit
        (2, 10, 990, 5, 1000, 10),  # carry into the next decade
        (2, 10, 100, 6, 110, 10),
        (8, 1000, 10**8, 999, 100001000, 1000),
        (8, 1000, 10**15, 999, 10**15, 0),
    ],
)
def test_rounding_in_an_unrelated_decimal_context(digits, before, after, small, rounded, residual):
    data = sample(CANCEL)
    data["facts"] = dict(bigBefore=before, bigAfter=after, small=small, precisionDigits=digits)
    data["expect"] = {"before": [str(small)] * 2, "after": [str(residual), str(small)]}
    with localcontext() as ambient:
        ambient.prec = 1
        ambient.rounding = ROUND_UP
        ambient.traps[Inexact] = ambient.traps[Rounded] = True
        ambient.clear_flags()
        run = check_pack(json.dumps(data))
        assert not any(ambient.flags.values())
        assert (ambient.prec, ambient.rounding) == (1, ROUND_UP)
    assert run.derived["rounded_sums"] == [str(before + small), str(rounded)]
    assert run.after == (str(residual), str(small))


@pytest.mark.parametrize(
    "name,patch,code",
    [
        (BIRTHDAY, {"buckets": 3}, "E_SCHEMA"),
        (BIRTHDAY, {"buckets": 101}, "E_SCHEMA"),
        (BIRTHDAY, {"buckets": False}, "E_SCHEMA"),
        (BIRTHDAY, {"buckets": "32"}, "E_SCHEMA"),
        (BIRTHDAY, {"itemsAfter": 2}, "E_SCHEMA"),
        (BIRTHDAY, {"itemsAfter": 11}, "E_SCHEMA"),
        (BIRTHDAY, {"itemsAfter": 7.0}, "E_JSON"),
        (BIRTHDAY, {"itemsAfter": None}, "E_SCHEMA"),
        (BIRTHDAY, {"itemsBefore": 2}, "E_SCHEMA"),
        (BIRTHDAY, {"buckets": 4, "itemsAfter": 5}, "E_DOMAIN"),
        (CANCEL, {"precisionDigits": 1}, "E_SCHEMA"),
        (CANCEL, {"precisionDigits": 9}, "E_SCHEMA"),
        (CANCEL, {"precisionDigits": True}, "E_SCHEMA"),
        (CANCEL, {"precisionDigits": 4.0}, "E_JSON"),
        (CANCEL, {"small": 0}, "E_SCHEMA"),
        (CANCEL, {"small": 1000}, "E_SCHEMA"),
        (CANCEL, {"small": True}, "E_SCHEMA"),
        (CANCEL, {"bigBefore": -1}, "E_SCHEMA"),
        (CANCEL, {"bigAfter": 0}, "E_SCHEMA"),
        (CANCEL, {"bigAfter": 10**15 + 1}, "E_SCHEMA"),
        (CANCEL, {"bigAfter": "10000"}, "E_SCHEMA"),
        (CANCEL, {"rounding": "ROUND_UP"}, "E_SCHEMA"),
        (CANCEL, {"bigAfter": 100}, "E_DOMAIN"),
        (CANCEL, {"bigAfter": 99}, "E_DOMAIN"),
        (CANCEL, {"bigAfter": 10001}, "E_DOMAIN"),
        (CANCEL, {"precisionDigits": 2, "small": 101}, "E_DOMAIN"),
    ],
)
def test_invalid_facts_rejected_by_checker_and_direct_engine(name, patch, code):
    run = check_builtin_pack(name, 1)
    data = sample(name)
    data["facts"].update(patch)
    with pytest.raises(PackError, match=f"{code} /facts"):
        check_pack(json.dumps(data))
    with pytest.raises(PackError, match="E_DOMAIN /facts"):
        evaluate(replace(run.case, facts=data["facts"]), run.change, None)
    profile = PROFILES[run.case.profile]
    rule = profile.rules[0]
    result = profile.calculate(run.case.facts, run.change, rule)
    with pytest.raises(PackError, match="E_DOMAIN /facts"):
        profile.verify(data["facts"], run.change, rule, result)


@pytest.mark.parametrize("before,after", [(100, 1000), (10000, 100000)])
def test_require_a_split_only_after_the_change(before, after):
    data = sample(CANCEL)
    data["facts"].update(bigBefore=before, bigAfter=after)
    with pytest.raises(PackError, match="E_WITNESS /facts"):
        check_pack(json.dumps(data))


@pytest.mark.parametrize("name", [BIRTHDAY, CANCEL])
@pytest.mark.parametrize("stage", ["before", "after", "derived"])
def test_oracle_veto_precedes_expectation_matching(name, stage, monkeypatch, capsys):
    profile_id = sample(name)["profile"]
    profile = PROFILES[profile_id]

    def corrupt(*args):
        result = profile.calculate(*args)
        if stage == "derived":
            key = "single_target" if name == BIRTHDAY else "rounded_sums"
            return replace(result, derived={**result.derived, key: ["0", "0"]})
        candidate, reference = getattr(result, stage)
        return replace(result, **{stage: (candidate, reference + Fraction(1, 2))})

    monkeypatch.setitem(PROFILES, profile_id, replace(profile, calculate=corrupt))
    assert main(["check", str(EXAMPLES / f"{name}.json"), "--json"]) == 2
    (error,) = json.loads(capsys.readouterr().out)["results"]
    assert (error["code"], error["pointer"]) == ("E_ORACLE", "/" + stage)


def test_oracle_distinguishes_booleans_from_exact_zero_and_one():
    run = check_builtin_pack(CANCEL, 1)
    profile = PROFILES[run.case.profile]
    result = profile.calculate(run.case.facts, run.change, "add_first")
    with pytest.raises(PackError, match="E_ORACLE /after"):
        profile.verify(
            run.case.facts, run.change, "add_first", replace(result, after=(False, True))
        )


@pytest.mark.parametrize(
    "name,patch",
    [(BIRTHDAY, {"itemsAfter": 11}), (CANCEL, {"precisionDigits": 9})],
)
def test_standalone_verifier_checks_bounds_before_recomputing(name, patch):
    run = check_builtin_pack(name, 1)
    profile = PROFILES[run.case.profile]
    rule = profile.rules[0]
    result = profile.calculate(run.case.facts, run.change, rule)
    with pytest.raises(PackError, match="E_DOMAIN /facts"):
        profile.verify({**run.case.facts, **patch}, run.change, rule, result)


@pytest.mark.parametrize("name", [BIRTHDAY, CANCEL])
@pytest.mark.parametrize("method", ["calculate", "verify"])
@pytest.mark.parametrize("field,invalid", [("change", "home"), ("rule", "given"), ("rule", [])])
def test_direct_functions_reject_foreign_actions(name, method, field, invalid):
    run = check_builtin_pack(name, 1)
    profile = PROFILES[run.case.profile]
    args = dict(facts=run.case.facts, change=run.change, rule=profile.rules[0])
    if method == "verify":
        args["result"] = profile.calculate(**args)
    args[field] = invalid
    with pytest.raises(PackError, match=f"E_DOMAIN /{field}"):
        getattr(profile, method)(**args)


@pytest.mark.parametrize(
    "name,module,reader,wrong",
    [
        (BIRTHDAY, birthday_hash, "_dimensions", (32, 6)),
        (CANCEL, precision_cancel, "_operands", (100, 1000, 1, 4)),
        # The wrong precision happens to produce exactly the same two answers.
        (CANCEL, precision_cancel, "_operands", (100, 10000, 1, 3)),
    ],
)
def test_oracle_reads_original_facts_when_calculator_misreads_them(
    name, module, reader, wrong, monkeypatch
):
    run = check_builtin_pack(name, 1)
    monkeypatch.setattr(module, reader, lambda facts: wrong)
    with pytest.raises(PackError, match="E_ORACLE"):
        evaluate(run.case, run.change, None)


@pytest.mark.parametrize(
    "name,kind,difference,oracle,keywords",
    [
        (BIRTHDAY, "birthday", "collision_scope", "count_assignments.v1", ("bucket", "桶")),
        (CANCEL, "precision", "rounded_sum", "integer_half_even.v1", ("ties to even", "偶数")),
    ],
)
def test_bilingual_question_and_reveal_for_all_rules(name, kind, difference, oracle, keywords):
    default = check_builtin_pack(name, 1)
    assert (default.first_diff, default.oracle) == (difference, oracle)
    case = default.case
    for rule in (None, *PROFILES[case.profile].rules):
        run = evaluate(case, default.change, rule)
        for locale, keyword in zip(("en", "zh-CN"), keywords, strict=True):
            args = dict(request_id="q", run_id="r", locale=locale, binding_ref="b", rule_ref=rule)
            question = project(case, run, phase="prepare", rev=1, **args)
            assert question["view"] == {"kind": kind, **case.facts}
            assert question["response"] == {"kind": "rational"}
            assert question["state"] == "await_prediction"
            assert question["allowed"] == ["predict", "reveal", "dismiss"]
            assert keyword in question["prompt"]
            digits = "".join(c for c in question["prompt"] if c.isdigit())
            assert digits == ("4" if name == CANCEL else "")
            for private in (
                "comparison",
                "derived",
                "oracle",
                "expect",
                "first_diff",
                "digest",
                "explanation",
                "traces",
                "rule_labels",
            ):
                assert private not in json.dumps(question).casefold()
            reveal = project(case, run, phase="reveal", rev=2, **args)
            assert reveal["prompt"] == question["prompt"]
            comparison = reveal["comparison"]
            extra = {"rule_labels", "explanation"}
            if name == CANCEL:
                extra.add("traces")
            assert extra <= comparison.keys()
            assert {k: v for k, v in comparison.items() if k not in extra} == {
                "before": list(run.before),
                "after": list(run.after),
                "derived": run.derived,
                "first_diff": run.first_diff,
                "oracle": oracle,
            }


def frames(run, locale):
    args = dict(request_id="q", run_id="r", locale=locale, binding_ref="b", rule_ref=run.rule)
    prepared = project(run.case, run, phase="prepare", rev=1, **args)
    revealed = project(run.case, run, phase="reveal", rev=2, **args)
    assert prepared["rule_ref"] == revealed["rule_ref"] == run.rule
    return prepared["prompt"], revealed["comparison"]


@pytest.mark.parametrize("rule", [None, "add_first", "cancel_first"])
@pytest.mark.parametrize("locale", ["en", "zh-CN"])
def test_precision_question_selects_one_order_but_reveal_always_traces_both(rule, locale):
    default = check_builtin_pack(CANCEL, 1)
    run = evaluate(default.case, default.change, rule)
    prompt, comparison = frames(run, locale)
    assert "(A + B) − A" in prompt and "B + (A − A)" in prompt
    labels = comparison["rule_labels"]
    assert set(labels) == {"add_first", "cancel_first"}
    assert "(A + B) − A" in labels["add_first"]
    assert "B + (A − A)" in labels["cancel_first"]
    assert labels[rule or "add_first"] in prompt
    assert labels["add_first" if rule == "cancel_first" else "cancel_first"] not in prompt
    assert comparison["after"] == (["1", "1"] if rule == "cancel_first" else ["0", "1"])
    assert comparison["traces"] == {
        "add_first": {
            "before": "100 + 1 = 101, 101 − 100 = 1",
            "after": "10000 + 1 = 10001 → 10000, 10000 − 10000 = 0",
        },
        "cancel_first": {
            "before": "100 − 100 = 0, 1 + 0 = 1",
            "after": "10000 − 10000 = 0, 1 + 0 = 1",
        },
    }
    explanation = comparison["explanation"]
    assert "(A + B) − A" in explanation and "B + (A − A)" in explanation
    if locale == "en":
        assert "Round each step to 4 significant decimal digits, with ties to even." in prompt
        assert "What do (A + B) − A and B + (A − A) each give?" in prompt
        assert "add first" in labels["add_first"] and "cancel A first" in labels["cancel_first"]
        assert "addition" in explanation and "before subtraction" in explanation
    else:
        assert (
            "每步都保留 4 位十进制有效数字。若正好在两个可表示数中间，选末位为偶数的那个。"
            in prompt
        )
        assert "两种算法各得到多少？" in prompt
        assert "先加后减" in labels["add_first"] and "先抵消" in labels["cancel_first"]
        assert "加法舍入" in explanation and "减法之前" in explanation


@pytest.mark.parametrize("locale", ["en", "zh-CN"])
@pytest.mark.parametrize("rule", [None, "linear", "single_target", "any_pair"])
def test_birthday_reveal_distinguishes_mean_and_two_events(rule, locale):
    default = check_builtin_pack(BIRTHDAY, 1)
    run = evaluate(default.case, default.change, rule)
    prompt, comparison = frames(run, locale)
    labels = comparison["rule_labels"]
    assert labels[rule or "linear"] in prompt
    assert set(labels) == {"linear", "single_target", "any_pair"}
    meanings = (
        ("number", "first key", "any two keys")
        if locale == "en"
        else ("期望个数", "首键", "任意两键")
    )
    text = comparison["explanation"]
    assert ("expected number" if locale == "en" else "期望个数") in text
    for key, term, value in zip(
        ("linear", "single_target", "any_pair"),
        meanings,
        ("3/16", "186238143/1073741824", "33976219/67108864"),
        strict=True,
    ):
        assert term in labels[key] and term.casefold() in text.casefold()
        assert value in text and value not in prompt
    assert ("at least one" if locale == "en" else "至少一个") in text


@pytest.mark.parametrize("locale", ["en", "zh-CN"])
def test_tie_rounded_up_is_not_described_as_total_loss(locale):
    data = sample(CANCEL)
    data["facts"] = dict(bigBefore=10, bigAfter=110, small=5, precisionDigits=2)
    data["expect"] = {"before": ["5", "5"], "after": ["10", "5"]}
    prompt, comparison = frames(check_pack(json.dumps(data)), locale)
    assert "2" in prompt
    assert comparison["traces"]["add_first"]["after"] == "110 + 5 = 115 → 120, 120 − 110 = 10"
    assert comparison["traces"]["cancel_first"]["after"] == "110 − 110 = 0, 5 + 0 = 5"
    assert ("distorted" if locale == "en" else "偏差") in comparison["explanation"]


@pytest.mark.parametrize("language", [0, 1])
@pytest.mark.parametrize(
    "name,rule,leak",
    [
        (CANCEL, "cancel_first", "0"),
        (CANCEL, "cancel_first", "1"),
        (BIRTHDAY, "single_target", "3/16"),
        (BIRTHDAY, "single_target", "186238143/1073741824"),
        (BIRTHDAY, "single_target", "33976219/67108864"),
        (BIRTHDAY, "any_pair", "33976219/67108864"),
    ],
)
def test_rejects_answer_in_a_nondefault_rule_label(monkeypatch, language, name, rule, leak):
    labels = list(projection._RULE_LABELS[rule])
    labels[language] += " " + leak
    monkeypatch.setitem(projection._RULE_LABELS, rule, tuple(labels))
    with pytest.raises(PackError, match="E_VISIBILITY"):
        check_builtin_pack(name, 1)


def test_precision_equal_to_small_allows_only_the_precision_in_the_question(monkeypatch):
    data = sample(CANCEL)
    data["facts"]["small"] = 4
    data["expect"] = {"before": ["4", "4"], "after": ["0", "4"]}
    raw = json.dumps(data)
    run = check_pack(raw)
    for locale in ("en", "zh-CN"):
        prompt, _ = frames(run, locale)
        assert prompt.count("4") == 1

    def leak(*args, **kwargs):
        question = project(*args, **kwargs)
        question["prompt"] += " B = 4"
        return question

    monkeypatch.setattr(projection, "project", leak)
    with pytest.raises(PackError, match="E_VISIBILITY"):
        check_pack(raw)
