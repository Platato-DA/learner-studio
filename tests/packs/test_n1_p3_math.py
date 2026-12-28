"""Exact counterexamples, including the distinction between prefixes and limits."""

from dataclasses import replace
from fractions import Fraction
from itertools import product
import json
from pathlib import Path
import subprocess
import sys

from jsonschema import Draft202012Validator
import pytest

from deeptutor.packs.__main__ import main
from deeptutor.services.reasoning_labs import pack
from deeptutor.services.reasoning_labs.calculators import highdim_shell, series_rearrangement
from deeptutor.services.reasoning_labs.contracts import PackError
from deeptutor.services.reasoning_labs.engine import evaluate
from deeptutor.services.reasoning_labs.pack import check_builtin_pack, check_pack
from deeptutor.services.reasoning_labs.projection import project
from deeptutor.services.reasoning_labs.registry import PROFILES

ROOT = Path(__file__).resolve().parents[2]
EXAMPLES = ROOT / "packs/examples"
SHELL, SERIES = "highdim.shell", "series.rearrangement"


def sample(name):
    return json.loads((EXAMPLES / f"{name}.json").read_bytes())


@pytest.mark.parametrize(
    "name,before,after,oracle",
    [
        (SHELL, "1/5", "8717049/9765625", "binomial_shell.v1"),
        (SERIES, "533/840", "353201/360360", "harmonic_identity.v1"),
    ],
)
def test_offline_red_to_green(tmp_path, name, before, after, oracle):
    path = tmp_path / f"{name}.json"
    data = sample(name)
    assert len(data) == 10
    assert data["expect"] == {"before": [before, before], "after": [before, after]}
    for declared, status in [(before, 1), (after, 0)]:
        data["expect"]["after"][1] = declared
        raw = json.dumps(data).encode()
        path.write_bytes(raw)
        checked = subprocess.run(
            [sys.executable, "-B", "-S", "-m", "deeptutor.packs", "check", str(path), "--json"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert checked.returncode == status, checked.stderr
        assert path.read_bytes() == raw
        (row,) = json.loads(checked.stdout)["results"]
        if status:
            assert (row["code"], row["pointer"]) == ("E_EXPECT", "/expect/after/1")
            assert (row["declared"], row["computed"]) == (before, after)
        else:
            assert row["oracle"] == oracle and row["visibility"] == "question-only"
            assert row["before"] == [before, before] and row["after"] == [before, after]
            assert row["digest"] == check_builtin_pack(name, 1).case.digest


@pytest.mark.parametrize(
    "name,key,value",
    [
        (SHELL, "innerNum", 0),
        (SHELL, "innerNum", -1),
        (SHELL, "innerNum", True),
        (SHELL, "innerNum", 5),
        (SHELL, "innerNum", 6),
        (SHELL, "innerNum", "4"),
        (SHELL, "innerDen", 0),
        (SHELL, "innerDen", 1),
        (SHELL, "innerDen", 21),
        (SHELL, "innerDen", None),
        (SHELL, "dimAfter", 1),
        (SHELL, "dimAfter", 13),
        (SHELL, "dimAfter", 10.0),
        (SHELL, "dimAfter", False),
        (SHELL, "dimBefore", 1),
        (SERIES, "groups", -1),
        (SERIES, "groups", 0),
        (SERIES, "groups", 1),
        (SERIES, "groups", 7),
        (SERIES, "groups", "4"),
        (SERIES, "groups", True),
        (SERIES, "groups", 4.0),
        (SERIES, "posPerNeg", 0),
        (SERIES, "posPerNeg", 1),
        (SERIES, "posPerNeg", 5),
        (SERIES, "posPerNeg", None),
        (SERIES, "posPerNeg", False),
        (SERIES, "negPerGroup", 2),
    ],
)
def test_invalid_facts_rejected_by_file_and_direct_engine(name, key, value):
    data = sample(name)
    data["facts"][key] = value
    with pytest.raises(PackError, match=rf"E_(SCHEMA|JSON|DOMAIN) /facts/{key} "):
        check_pack(json.dumps(data))
    run = check_builtin_pack(name, 1)
    with pytest.raises(PackError, match="E_DOMAIN /facts"):
        evaluate(replace(run.case, facts=data["facts"]), run.change, None)
    profile = PROFILES[run.case.profile]
    valid = profile.calculate(run.case.facts, run.change, profile.rules[0])
    with pytest.raises(PackError, match="E_DOMAIN /facts"):
        profile.verify(data["facts"], run.change, profile.rules[0], valid)


@pytest.mark.parametrize("name", [SHELL, SERIES])
@pytest.mark.parametrize("field", ["before", "after", "derived"])
def test_oracle_vetoes_corruption_before_expectations(monkeypatch, capsys, name, field):
    profile_name = sample(name)["profile"]
    profile = PROFILES[profile_name]

    def tampered(*args):
        result = profile.calculate(*args)
        if field == "derived":
            return replace(result, derived={})
        candidate, reference = getattr(result, field)
        return replace(result, **{field: (candidate, reference + 1)})

    monkeypatch.setitem(PROFILES, profile_name, replace(profile, calculate=tampered))
    assert main(["check", str(EXAMPLES / f"{name}.json"), "--json"]) == 2
    (row,) = json.loads(capsys.readouterr().out)["results"]
    assert (row["code"], row["pointer"]) == ("E_ORACLE", "/" + field)


@pytest.mark.parametrize(
    "name,module,wrong",
    [(SHELL, highdim_shell, (4, 5, 9)), (SERIES, series_rearrangement, (4, 3))],
)
def test_oracles_read_original_facts_when_calculator_parameters_drift(
    monkeypatch, name, module, wrong
):
    run = check_builtin_pack(name, 1)
    monkeypatch.setattr(module, "_parameters", lambda *args: wrong)
    for rule in module.RULES:
        with pytest.raises(PackError, match="E_ORACLE /after"):
            evaluate(run.case, run.change, rule)


def test_oracles_reject_equal_values_of_the_wrong_type():
    shell = PROFILES["geometry.shell_volume.v1"]
    args = (dict(innerNum=1, innerDen=2, dimAfter=2), shell.changes[0], shell.rules[0])
    exact = shell.calculate(*args)
    assert exact.after == (Fraction(1, 2), Fraction(3, 4))
    with pytest.raises(PackError, match="E_ORACLE /after"):
        shell.verify(*args, replace(exact, after=(0.5, 0.75)))

    series = PROFILES["calculus.series_rearrangement.v1"]
    args = (sample(SERIES)["facts"], series.changes[0], series.rules[0])
    exact = series.calculate(*args)
    for impostor in (8.0, Fraction(8)):
        with pytest.raises(PackError, match="E_ORACLE /derived"):
            series.verify(
                *args, replace(exact, derived={**exact.derived, "terms_before": impostor})
            )


@pytest.mark.parametrize(
    "name,profile_name,rules,prompts",
    [
        (SHELL, "geometry.shell_volume.v1", ("linear_shell", "volume_shell"), ("volume", "体积")),
        (
            SERIES,
            "calculus.series_rearrangement.v1",
            ("order_invariant", "rearranged_sum"),
            ("groups", "组"),
        ),
    ],
)
def test_bilingual_question_and_reveal(name, profile_name, rules, prompts):
    witness = check_builtin_pack(name, 1)
    case = witness.case
    assert case.profile == profile_name and PROFILES[profile_name].rules == rules
    assert witness.first_diff
    for rule in (None, *rules):
        run = evaluate(case, witness.change, rule)
        assert run.before == witness.before
        if rule == rules[1]:
            assert run.after == (witness.after[1],) * 2 and run.first_diff is None
        else:
            assert run.after == witness.after and run.first_diff == witness.first_diff
        for locale, keyword in zip(("en", "zh-CN"), prompts, strict=True):
            args = dict(request_id="q", run_id="r", locale=locale, binding_ref="b", rule_ref=rule)
            question = project(case, run, phase="prepare", rev=1, **args)
            assert keyword in question["prompt"]
            assert question["view"] == {"kind": PROFILES[profile_name].kind, **case.facts}
            assert question["response"] == {"kind": "rational"}
            assert question["state"] == "await_prediction"
            encoded = json.dumps(question, ensure_ascii=False)
            for forbidden in (
                *witness.after,
                "comparison",
                "derived",
                "expect",
                "oracle",
                "ln",
                "%",
                "rᵈ",
            ):
                assert forbidden not in encoded
            revealed = project(case, run, phase="reveal", rev=2, **args)
            assert revealed["prompt"].startswith(question["prompt"])
            assert "{" not in revealed["prompt"]
            if name == SHELL:
                assert "[−1, 1]" in question["prompt"]
                if locale == "zh-CN":
                    assert "外壳" in question["prompt"] and "外皮" not in revealed["prompt"]
                assert "20.00%" in revealed["prompt"] and "89.26%" in revealed["prompt"]
                assert "1 − rᵈ" in revealed["prompt"]
            else:
                assert "54.47%" in revealed["prompt"] and "ln 2 + (ln 2)/2" in revealed["prompt"]
                counts = "8 terms and the new order uses 12" if locale == "en" else "8 项和 12 项"
                assert counts in revealed["prompt"]
            assert revealed["comparison"] == {
                "before": list(run.before),
                "after": list(run.after),
                "derived": run.derived,
                "first_diff": run.first_diff,
                "oracle": run.oracle,
            }


@pytest.mark.parametrize(
    "name,english,chinese",
    [
        (SHELL, ("One-axis estimate", "Volume calculation"), ("按单轴长度估算", "按体积计算")),
        (SERIES, ("Original alternating sum", "Rearranged sum"), ("按原顺序求和", "按新顺序求和")),
    ],
)
def test_reveal_names_both_methods_without_spoiling_the_question(name, english, chinese):
    run = check_builtin_pack(name, 1)
    for locale, names in (("en", english), ("zh-CN", chinese)):
        args = dict(request_id="q", run_id="r", locale=locale, binding_ref="b", rule_ref=None)
        question = project(run.case, run, phase="prepare", rev=1, **args)
        reveal = project(run.case, run, phase="reveal", rev=2, **args)
        for label in names:
            assert label not in question["prompt"] and label in reveal["prompt"]
        for rule in PROFILES[run.case.profile].rules:
            assert rule not in reveal["prompt"]


@pytest.mark.parametrize("locale", ["en", "zh-CN"])
def test_rounding_never_erases_a_nonempty_core(locale):
    base = check_builtin_pack(SHELL, 1)
    case = replace(base.case, facts=dict(innerNum=1, innerDen=3, dimAfter=10))
    run = evaluate(case, base.change, None)
    assert run.after[1] == "59048/59049"
    args = dict(request_id="q", run_id="r", locale=locale, binding_ref="b", rule_ref=None)
    question = project(case, run, phase="prepare", rev=1, **args)
    reveal = project(case, run, phase="reveal", rev=2, **args)
    assert "100.00%" not in reveal["prompt"]
    for text in (">99.99%", "1/59049"):
        assert text in reveal["prompt"] and text not in question["prompt"]


def test_shell_domain_against_integer_cell_counts():
    run = check_builtin_pack(SHELL, 1)
    for den in range(2, 21):
        for num, dim in product(range(1, den), range(2, 13)):
            facts = dict(innerNum=num, innerDen=den, dimAfter=dim)
            result = evaluate(replace(run.case, facts=facts), run.change, None)
            linear = Fraction(den - num, den)
            volume = Fraction(den**dim - num**dim, den**dim)
            assert result.before == (str(linear),) * 2
            assert result.after == (str(linear), str(volume))
            assert linear < volume < 1 and volume.denominator < 10**16
            assert result.derived["core_by_dimension"][-1] == str(1 - volume)


def test_series_domain_and_v1_width_limit():
    data = sample(SERIES)
    assert data["title"] == "What is the sum after four groups?"
    validator = Draft202012Validator(
        json.loads((ROOT / "packs/study-pack.v1.schema.json").read_bytes())
    )
    run = check_builtin_pack(SERIES, 1)
    for n, p in product(range(2, 7), range(2, 5)):
        facts = dict(groups=n, posPerNeg=p)
        if (n, p) == (6, 4):
            assert not validator.is_valid({**data, "facts": facts})
            with pytest.raises(PackError, match="E_DOMAIN /facts "):
                evaluate(replace(run.case, facts=facts), run.change, None)
            valid = series_rearrangement.calculate(run.case.facts, run.change, "order_invariant")
            with pytest.raises(PackError, match="E_DOMAIN /facts "):
                series_rearrangement.verify_oracle(facts, run.change, "order_invariant", valid)
            continue
        result = evaluate(replace(run.case, facts=facts), run.change, None)
        ordinary = sum(Fraction((-1) ** (j + 1), j) for j in range(1, 2 * n + 1))
        # The negative terms cancel in the difference at each group boundary.
        extra = sum(Fraction(1, 2 * j - 1) for j in range(n + 1, p * n + 1))
        assert result.before == (str(ordinary),) * 2
        assert result.after == (str(ordinary), str(ordinary + extra))
        assert result.derived["terms_before"] == 2 * n
        assert result.derived["terms_after"] == (p + 1) * n
        data.update(facts=facts, expect=dict(before=list(result.before), after=list(result.after)))
        validator.validate(data)
        assert check_pack(json.dumps(data)).after == result.after


def test_cli_rejects_six_groups_of_four_before_comparing_a_placeholder(tmp_path, capsys):
    data = sample(SERIES)
    data["facts"] = dict(groups=6, posPerNeg=4)
    data["expect"] = {"before": ["18107/27720"] * 2, "after": ["18107/27720", "0"]}
    path = tmp_path / f"{SERIES}.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert main(["check", str(path), "--json"]) == 1
    (failure,) = json.loads(capsys.readouterr().out)["results"]
    assert (failure["code"], failure["pointer"]) == ("E_DOMAIN", "/facts")
    assert "computed" not in failure and "148955362275493578047" not in str(failure)


@pytest.mark.parametrize("oversize", ["10000000000000000", "1/10000000000000000"])
def test_pack_vetoes_undeclarable_results_before_any_mismatch(monkeypatch, oversize):
    data = sample(SERIES)
    data["expect"]["after"][1] = oversize
    with pytest.raises(PackError, match="E_SCHEMA /expect/after/1"):
        check_pack(json.dumps(data))

    run = check_builtin_pack(SERIES, 1)
    invalid = replace(run, after=(run.after[0], oversize))
    monkeypatch.setattr(pack, "evaluate", lambda *args: invalid)
    data = sample(SERIES)
    data["expect"]["before"][0] = "0"
    with pytest.raises(PackError, match="E_DOMAIN /facts ") as error:
        check_pack(json.dumps(data))
    assert "computed" not in error.value.details
