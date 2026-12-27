"""Construct the public lab-artifact.v1 without forwarding private pack data."""

from typing import Any, Literal

from .contracts import CheckedRun, ErrorCode, PackError, StudyCase
from .registry import profile_for

_PROMPTS = {
    "home": (
        "Keep both speeds and ride all the way home. What is the average speed?",
        "保持两段速率，骑回起点。全程平均速率是多少？",
    ),
    "equal_time": (
        "Ride for the same time each way. What is the average speed?",
        "去程和回程用时相同。全程平均速率是多少？",
    ),
    "grow_blue": (
        "Give more unstarred books blue covers. What fraction of blue books have a star?",
        "给更多无星书换上蓝封面。蓝封书中有星的占几成？",
    ),
    "swap_given": (
        "Keep the new covers. What fraction of starred books are blue?",
        "保持换封面后的书不变。带星书中蓝封的占几成？",
    ),
    "stay_out": (
        "Only students with badges entered. Is a badge holder staying out consistent with this?",
        "只有佩证的学生入场了。有人佩证却没入场，与原句相容吗？",
    ),
    "enter_without_badge": (
        "Only students with badges entered. Is entering without a badge consistent with this?",
        "只有佩证的学生入场了。有人没佩证却入场了，与原句相容吗？",
    ),
}


def project(
    case: StudyCase,
    evaluated: CheckedRun,
    *,
    phase: Literal["prepare", "reveal"],
    request_id: str,
    run_id: str,
    rev: int,
    locale: str,
    binding_ref: str,
    rule_ref: str | None,
) -> dict[str, Any]:
    if phase not in ("prepare", "reveal") or locale not in ("en", "zh-CN"):
        raise PackError(ErrorCode.E_DOMAIN, "", "invalid phase or locale")
    if evaluated.case != case or evaluated.rule != rule_ref:
        raise PackError(ErrorCode.E_DOMAIN, "/rule_ref", "run does not match case and rule")

    change = evaluated.change
    kind = profile_for(case.profile).kind
    facts = case.facts
    if kind == "trip":
        view = {k: facts[k] for k in ("outKmh", "backKmh", "outHours")}
        response = {"kind": "rational", "unit": "km/h"}
    elif kind == "grid":
        view = {k: facts[k] for k in ("total", "starred", "both", "blueAfter")}
        view["blueBefore"] = facts["starred"]
        response = {"kind": "rational"}
    else:
        view = {
            "event": facts["event"],
            "required": facts["required"],
            "entered": change == "enter_without_badge",
            "badge": change == "stay_out",
        }
        response = {"kind": "boolean"}

    reveal = phase == "reveal"
    artifact = {
        "schema": "lab-artifact.v1",
        "request_id": request_id,
        "run_id": run_id,
        "rev": rev,
        "mode": "teaching",
        "state": "await_acceptance" if reveal else "await_prediction",
        "origin": {"kind": "pack", "id": case.id, "rev": case.rev},
        "profile": case.profile,
        "binding_ref": binding_ref,
        "rule_ref": rule_ref,
        "view": {"kind": kind, **view},
        "change": change,
        "prompt": _PROMPTS[change][0 if locale == "en" else 1],
        "response": response,
        "allowed": ["revise", "undo", "dismiss"] if reveal else ["predict", "reveal", "dismiss"],
    }
    if reveal:
        artifact["comparison"] = {
            "before": list(evaluated.before),
            "after": list(evaluated.after),
            "first_diff": evaluated.first_diff,
            "derived": evaluated.derived,
            "oracle": evaluated.oracle,
        }
    return artifact
