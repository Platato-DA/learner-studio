import json

import pytest

from deeptutor.services.reasoning_labs import projection
from deeptutor.services.reasoning_labs.contracts import PackError
from deeptutor.services.reasoning_labs.engine import evaluate
from deeptutor.services.reasoning_labs.pack import load_builtin_pack
from deeptutor.services.reasoning_labs.registry import profile_for


def artifact(run, phase, locale="zh-CN"):
    return projection.project(
        run.case,
        run,
        phase=phase,
        request_id="q1",
        run_id="r1",
        rev=1 if phase == "prepare" else 2,
        locale=locale,
        binding_ref="b1",
        rule_ref=run.rule,
    )


@pytest.mark.parametrize("locale", ["en", "zh-CN"])
@pytest.mark.parametrize("name", ["ride.home", "books.blue", "logic.badge"])
def test_public_projection_is_question_only_until_reveal(name, locale):
    case = load_builtin_pack(name, 1)
    profile = profile_for(case.profile)
    for change in profile.changes:
        for rule in (None, *profile.rules):
            run = evaluate(case, change, rule)
            prepared = artifact(run, "prepare", locale)
            encoded = json.dumps(prepared)
            assert set(prepared) == {
                "schema",
                "request_id",
                "run_id",
                "rev",
                "mode",
                "state",
                "origin",
                "profile",
                "binding_ref",
                "rule_ref",
                "view",
                "change",
                "prompt",
                "response",
                "allowed",
            }
            assert prepared["schema"] == "lab-artifact.v1"
            assert prepared["origin"] == {"kind": "pack", "id": name, "rev": 1}
            assert prepared["state"] == "await_prediction"
            assert prepared["mode"] == "teaching"
            assert prepared["allowed"] == ["predict", "reveal", "dismiss"]
            assert prepared["change"] == change and prepared["rule_ref"] == rule
            assert prepared["view"]["kind"] == profile.kind
            for private in (
                "expect",
                "comparison",
                "answer",
                "derived",
                "oracle",
                "first_diff",
                '"before"',
                '"after"',
                "source",
                "rows",
                "digest",
                "15",
                "4/5",
                "1/5",
            ):
                assert private not in encoded
            if name == "logic.badge":
                assert prepared["view"] == {
                    "kind": "logic",
                    "event": "entered",
                    "required": "wore a badge",
                    "entered": change == "enter_without_badge",
                    "badge": change == "stay_out",
                }
                assert prepared["response"] == {"kind": "boolean"}
            elif name == "books.blue":
                assert prepared["view"] == {
                    "kind": "grid",
                    "total": 100,
                    "starred": 10,
                    "both": 8,
                    "blueBefore": 10,
                    "blueAfter": 40,
                }
                assert prepared["response"] == {"kind": "rational"}
            else:
                assert prepared["view"] == {
                    "kind": "trip",
                    "outKmh": 30,
                    "backKmh": 10,
                    "outHours": 1,
                }
                assert prepared["response"] == {"kind": "rational", "unit": "km/h"}

            revealed = artifact(run, "reveal", locale)
            assert revealed == {
                **prepared,
                "rev": 2,
                "state": "await_acceptance",
                "allowed": ["revise", "undo", "dismiss"],
                "comparison": {
                    "before": list(run.before),
                    "after": list(run.after),
                    "first_diff": run.first_diff,
                    "derived": run.derived,
                    "oracle": run.oracle,
                },
            }


def test_frozen_home_example():
    run = evaluate(load_builtin_pack("ride.home", 1), "home", None)
    assert artifact(run, "prepare")["prompt"] == "保持两段速率，骑回起点。全程平均速率是多少？"
    assert artifact(run, "reveal")["comparison"] == {
        "before": ["20", "20"],
        "after": ["20", "15"],
        "first_diff": "duration_weight",
        "derived": {"hours": ["1", "3"], "km": ["30", "30"], "total_km": "60", "total_h": "4"},
        "oracle": "equal_distance_harmonic.v1",
    }
    with pytest.raises(PackError, match="E_DOMAIN"):
        artifact(run, "other")


def test_checker_refuses_a_leaking_projector(monkeypatch):
    project = projection.project

    def leak(*args, **kwargs):
        prepared = project(*args, **kwargs)
        prepared["response"]["answer"] = "15"
        return prepared

    monkeypatch.setattr(projection, "project", leak)
    with pytest.raises(PackError, match="E_VISIBILITY"):
        load_builtin_pack("ride.home", 1)
