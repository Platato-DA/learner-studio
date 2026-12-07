"""Exercise plan confirmation and rubric grading through the same services as the student UI."""

import asyncio
from datetime import date, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from hypothesis import given, settings
from hypothesis import strategies as st

from deeptutor.api.routers import study_plan
from deeptutor.services import course_humanities, course_work
from deeptutor.services.task_board import CreateCard, TaskBoardStore, UpdateCard
from tests.api import test_study_plan_router
from tests.services import test_course_work

plan_api = test_study_plan_router.api
coursework_workspace = test_course_work.workspace


@given(
    title=st.text(alphabet="Study 数学课abc", min_size=1, max_size=30),
    original=st.dates(date(2026, 11, 8), date(2090, 12, 1)),
    shifts=st.lists(st.integers(1, 85), min_size=2, max_size=5),
    close_first=st.booleans(),
)
@settings(deadline=None, max_examples=30)
def test_reconfirming_same_named_points_reschedules_each_open_card_once(
    request, title, original, shifts, close_first
):
    client, _, state = request.getfixturevalue("plan_api")
    items = [
        {
            "point_id": f"point-{i}",
            "material_id": f"material-{i}",
            "title": "Topic " + title,
            "due": original.isoformat(),
        }
        for i in range(len(shifts))
    ]
    state["proposal"] = {"items": items}
    base = {
        "expected_plan_version": "abc123",
        "workspace_id": "study",
        "limit": len(items),
        "tz": "UTC",
    }

    def confirm(body):
        response = client.post("/api/learner/study-plan/course-1/confirm", json=body)
        assert response.status_code == 200
        return response.json()

    with TemporaryDirectory() as directory:
        path = Path(directory) / "tasks.sqlite"
        with patch.object(
            study_plan, "get_task_board_store", side_effect=lambda: TaskBoardStore(path)
        ):
            created = confirm(base)
            ids = created["created_card_ids"]
            assert len(set(ids)) == len(items)
            assert created["existing_card_ids"] == []
            if close_first:
                TaskBoardStore(path).update(ids[0], UpdateCard(status="done"))
            dates = [(original + timedelta(days=n)).isoformat() for n in shifts]
            overrides = [
                {k: item[k] for k in ("point_id", "material_id")} | {"due": day}
                for item, day in zip(items, dates, strict=True)
            ]
            edits = {**base, "due_overrides": overrides}
            changed = confirm(edits)
            assert changed["created_card_ids"] == []
            assert changed["existing_card_ids"] == ids
            assert changed["updated_card_ids"] == (ids[1:] if close_first else ids)
            actual_dates = {card.id: card.due_at[:10] for card in TaskBoardStore(path).read().cards}
            if close_first:
                dates[0] = original.isoformat()
            assert actual_dates == dict(zip(ids, dates, strict=True))
            replay = confirm(edits)
            assert replay["existing_card_ids"] == ids
            assert replay["updated_card_ids"] == []
            assert replay["board"]["revision"] == changed["board"]["revision"]


criterion_rows = st.lists(
    st.tuples(
        st.sampled_from(("scored", "qualitative", "unverified")),
        st.integers(0, 10),
        st.integers(1, 100),
    ),
    min_size=1,
    max_size=12,
)


@given(rows=criterion_rows, suffix=st.text(alphabet="数学逻辑abc", min_size=1, max_size=30))
@settings(deadline=None, max_examples=22)
def test_saved_rubric_reports_weighted_scores_and_preserves_the_draft(request, rows, suffix):
    workspace = request.getfixturevalue("coursework_workspace")
    cid = test_course_work.COURSE_ID
    task = workspace.store.create(
        CreateCard(title="Rubric " + suffix, kind="coursework", course_id=cid)
    )
    task_id = task.created_card_id
    initial = course_work.start_draft(cid, task_id)
    section = initial["sections"][0]
    written = "I checked the evidence for case " + suffix + "."
    changed = initial["draft"]["artifact"].replace(section["body"], written, 1)
    saved = course_work.save_draft(
        cid, task_id, changed, expected_updated_at=initial["task_updated_at"]
    )
    history = course_work.history(cid, task_id)
    criteria = [f"Explain part {i} {suffix}" for i in range(1, len(rows) + 1)]

    async def model(prompt, _instruction, _language):
        assert prompt["rubric_in_order"] == criteria
        assert written in prompt["draft_excerpts"].values()
        comments = []
        for index, (kind, tenths, weight) in enumerate(rows, 1):
            row = {
                "criterion": index,
                "excerpt_id": "D404" if kind == "unverified" else "D1",
                "observation": "The draft states a reason.",
                "next_step": "Check the claim.",
                "max_score": weight,
            }
            if kind != "qualitative":
                row["score"] = tenths / 10
            comments.append(row)
        return {"comments": list(reversed(comments))}

    params = course_humanities.DraftFeedbackRequest(
        revision=saved["task_updated_at"], section_id=section["id"], rubric=criteria
    )
    with patch.object(course_humanities, "_model_json", model):
        result = asyncio.run(course_humanities.request_draft_feedback(cid, task_id, params))
    expected_scores = [
        tenths / 10 if kind == "scored" else 0.5 if kind == "qualitative" else 0.0
        for kind, tenths, _ in rows
    ]
    weights = [weight for _, _, weight in rows]
    feedback = result["feedback"]
    assert [r["criterion"] for r in feedback] == criteria
    assert [r["score"] for r in feedback] == expected_scores
    assert [r["weight"] for r in feedback] == weights
    assert [r["excerpt"] for r in feedback] == [
        None if kind == "unverified" else written for kind, _, _ in rows
    ]
    total = sum(score * weight for score, weight in zip(expected_scores, weights, strict=True))
    assert result["summary"]["score"] == round(total, 3)
    assert result["summary"]["max_score"] == sum(weights)
    assert result["summary"]["normalized_score"] == round(total / sum(weights), 3)
    assert course_work.history(cid, task_id) == history
