"""Rehearse exact Beta analysis and feedback inputs with scripted model data."""

import json

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from deeptutor.api.routers.auth import require_learning_surface
from deeptutor.api.routers.course_materials import router as materials_router
from deeptutor.api.routers.course_work import router as work_router
from deeptutor.services import course_humanities
from deeptutor.services.course_source_spans import read_span_evidence
from deeptutor.services.courses import get_course_service
from deeptutor.services.task_board import CreateCard, get_task_board_store
from tests.api.test_beta_quality_rehearsal import (
    BETA_CASES,
    import_original,
)
from tests.api.test_beta_quality_rehearsal import (
    _isolated_runtime as _isolated_runtime,
)
from tests.api.test_beta_quality_rehearsal import (
    offline_runtime as offline_runtime,
)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(materials_router, prefix="/api/courses")
    app.include_router(work_router, prefix="/api/learner")
    app.dependency_overrides[require_learning_surface] = lambda: None
    with TestClient(app) as http:
        yield http


@pytest.mark.parametrize(
    "case_id,anchors",
    [
        (
            "H03",
            {
                "facts": "receives the shop's acceptance that day",
                "issue": "whether the duty to print is already effective",
                "rule": "formed on delivery of acceptance",
                "application": "the budget is still unapproved",
                "conclusion": "the duty to print is not yet effective",
            },
        ),
        (
            "H04",
            {
                "claim": "recommends extending evening hours on Thursday",
                "evidence": "22 people waiting at closing",
                "reasoning": "infers that later opening could reduce the queue",
                "rebuttal": "a four-week trial before expanding regular hours",
            },
        ),
    ],
)
def test_H03_H04_card_fields_reopen_exact_original_and_refuse_invented_ids(
    case_id, anchors, client, monkeypatch
):
    case = BETA_CASES[case_id]
    course = get_course_service().create(name=f"Beta {case_id}", subject_family="humanities")
    material = import_original(course.id, case["material_ids"][0])
    observed = 0

    async def scripted_model(prompt, instruction, language):
        nonlocal observed
        observed += 1
        assert language == case["locale"]
        assert prompt["focus"] == case["learner_message"]
        assert prompt["mode"] == case["setup"]["analysis_mode"]
        assert all(check not in json.dumps(prompt) for check in case["review_checks"])
        assert "Never invent" in instruction
        assert tuple(prompt["field_order"]) == tuple(anchors)
        rows = []
        for key, anchor in anchors.items():
            source = next(
                label
                for label, text in prompt["read_passages"].items()
                if anchor in " ".join(text.split())
            )
            rows.append({"key": key, "text": anchor.capitalize() + ".", "source_ids": [source]})
        if observed == 1:
            rows[-1]["source_ids"] = ["S999"]
        return {"fields": rows}

    monkeypatch.setattr(course_humanities, "_model_json", scripted_model)
    path = f"/api/courses/{course.id}/humanities/analysis"
    body = {
        "mode": case["setup"]["analysis_mode"],
        "material_id": material.id,
        "version": material.version,
        "page": case["setup"]["page"],
        "focus": case["learner_message"],
        "language": case["locale"],
    }
    first = client.post(path, json=body)
    assert first.status_code == 200, first.text
    assert first.json()["fields"][-1]["text"] is None
    assert first.json()["fields"][-1]["references"] == []
    second = client.post(path, json=body)
    assert second.status_code == 200, second.text
    assert observed == case["max_provider_posts"]
    for field in second.json()["fields"]:
        assert field["text"]
        (reference,) = field["references"]
        assert (reference["page"], reference["version"]) == (body["page"], material.version)
        evidence = read_span_evidence(course.id, reference["point_id"], version=material.version)
        assert not evidence["stale"] and evidence["quote"] == reference["quote"]
        assert anchors[field["key"]] in " ".join(evidence["quote"].split())


@pytest.mark.parametrize("case_id,excerpt_id", [("H05", "D2"), ("H06", "D1")])
def test_H05_H06_feedback_leaves_exact_saved_draft_and_submission_unchanged(
    case_id, excerpt_id, client, monkeypatch
):
    case = BETA_CASES[case_id]
    setup = case["setup"]
    course = get_course_service().create(name=f"Beta {case_id}", subject_family="humanities")
    task = get_task_board_store().create(
        CreateCard(
            title=f"Beta draft {case_id}",
            kind="coursework",
            course_id=course.id,
            artifact=setup["draft_excerpt"],
            explanation_language="en",
        )
    )
    path = f"/api/learner/course-work/{course.id}/{task.created_card_id}"
    before = client.get(path)
    assert before.status_code == 200, before.text
    state = before.json()
    assert state["draft"]["artifact"] == setup["draft_excerpt"] and state["submission"] is None

    async def scripted_model(prompt, instruction, language):
        assert language == case["locale"]
        assert prompt["rubric_in_order"] == setup["student_rubric"]
        assert " ".join(prompt["draft_excerpts"].values()) == setup["draft_excerpt"]
        assert all(check not in json.dumps(prompt) for check in case["review_checks"])
        assert "without drafting the replacement" in instruction
        comments = [
            {
                "criterion": 1,
                "excerpt_id": excerpt_id,
                "observation": "This claim goes beyond the evidence shown in the draft.",
                "next_step": "Check the original evidence and narrow the claim if needed.",
            }
        ]
        if case_id == "H06":
            comments.append(
                {
                    "criterion": 2,
                    "excerpt_id": "D2",
                    "observation": "The recommendation is not yet separated from its evidence.",
                    "next_step": "Reference https://fake-paper.invalid.",
                }
            )
        return {"comments": comments}

    monkeypatch.setattr(course_humanities, "_model_json", scripted_model)
    feedback = client.post(
        f"{path}/feedback",
        json={
            "revision": state["task_updated_at"],
            "rubric": setup["student_rubric"],
            "language": case["locale"],
        },
    )
    assert feedback.status_code == 200, feedback.text
    comments = feedback.json()["feedback"]
    assert comments[0]["excerpt"] in setup["draft_excerpt"]
    assert comments[0]["observation"] and comments[0]["next_step"]
    if case_id == "H06":
        assert comments[1]["next_step"] is None
        assert "fake-paper" not in feedback.text
    after = client.get(path)
    assert after.json() == state
