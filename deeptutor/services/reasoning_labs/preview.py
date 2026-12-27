"""Stateless projection shared by the HTTP preview and the course tool."""

from typing import Any, Literal

from .binding import (
    BindingConflict,
    InvalidLabRequest,
    active_scope,
    binding_digest,
    cloze_issue,
    cloze_parts,
    load_selection,
    verified_page,
)
from .contracts import ErrorCode, PackError
from .engine import evaluate
from .projection import project


def preview_reasoning_lab(
    *,
    request_id: str,
    run_id: str,
    rev: int,
    locale: str,
    op: Literal["prepare", "reveal"],
    origin: dict[str, Any],
    change: str,
    rule: str | None,
    binding_ref: str | None = None,
) -> dict[str, Any]:
    if op not in ("prepare", "reveal") or locale not in ("en", "zh-CN"):
        raise InvalidLabRequest
    reveal = op == "reveal"
    if reveal != (binding_ref is not None):
        raise InvalidLabRequest

    transport = {"request_id": request_id, "run_id": run_id, "rev": rev}
    envelope = {
        **transport,
        "schema": "lab-artifact.v1",
        "mode": "teaching",
        "origin": origin,
        "change": change,
    }

    def verify_ref(source_digest: str) -> str:
        ref = binding_digest(run_id, origin, source_digest, locale, change, rule)
        if reveal and binding_ref != ref:
            raise BindingConflict
        return ref

    if origin["kind"] == "pack":
        scope = active_scope()
        case = load_selection(origin, change, rule)
        ref = verify_ref(case.digest)
        try:
            run = evaluate(case, change, rule)
        except PackError as exc:
            if exc.code != ErrorCode.E_WITNESS:
                raise
            return {
                **envelope,
                "state": "no_witness",
                "reason_code": "no_verified_witness",
                "allowed": ["revise", "dismiss"],
            }
        if scope != active_scope():
            raise PermissionError
        return project(
            case, run, phase=op, locale=locale, binding_ref=ref, rule_ref=rule, **transport
        )

    if origin["kind"] != "page" or change != "cloze" or rule is not None:
        raise InvalidLabRequest
    page = verified_page(origin)
    ref = verify_ref(page.source_digest)
    if not page.readable:
        return {
            **envelope,
            "state": "source_only",
            "reason_code": "unreliable_text",
            "allowed": ["source", "dismiss"],
        }
    left, original, right = cloze_parts(
        page.text, origin["start"], origin["end"], origin["quote_digest"]
    )
    issue = cloze_issue(left, original, right)
    if issue:
        return {
            **envelope,
            "state": "needs_binding",
            "reason_code": issue,
            "allowed": ["reselect", "source", "dismiss"],
        }
    artifact = {
        **envelope,
        "state": "await_acceptance" if reveal else "await_prediction",
        "profile": None,
        "binding_ref": ref,
        "rule_ref": None,
        "view": {
            "kind": "cloze",
            "left": left,
            "right": right,
            "page_kind": page.page_kind,
            "page": origin["page"],
        },
        "prompt": "补回原句中遮住的词。" if locale == "zh-CN" else "Recall the missing words.",
        "response": {"kind": "self_check"},
        "allowed": ["revise", "undo", "dismiss"] if reveal else ["predict", "reveal", "dismiss"],
    }
    if reveal:
        artifact["comparison"] = {"original": original, "source_verified": True}
    return artifact
