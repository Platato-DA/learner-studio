"""Coursework drafts: evidence the server can vouch for, a prose gate, a record.

The store is real (SQLite in ``tmp_path``) because the whole point of the module
is that versions, conflicts and submissions go through the task board's own
mechanism. The course, its syllabus and the courseware index are faked, so a
quote in these tests is exactly the quote the evidence service hands back.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from deeptutor.services import course_work
from deeptutor.services.course_materials import KP_CONFIRMED, KP_STALE, MaterialNotFoundError
from deeptutor.services.courses import CourseNotFoundError, SyllabusUnit
from deeptutor.services.task_board import (
    AGENT_BASELINE_ORIGIN,
    CreateCard,
    LinkTasks,
    TaskBoardConflict,
    TaskBoardStore,
)

COURSE_ID = "statistics"
QUOTE = "令 left=0，right=n-1，循环条件写 left <= right。"


class FakeCourses:
    def __init__(self, course: SimpleNamespace) -> None:
        self.course = course

    def get(self, course_id: str) -> SimpleNamespace:
        if course_id != self.course.id:
            raise CourseNotFoundError(course_id)
        return self.course


class FakeMaterials:
    def __init__(self, materials: list[SimpleNamespace], evidence: dict[str, dict]) -> None:
        self.materials = materials
        self.evidence = evidence
        self.reads: list[str] = []

    def list_materials(self, course_id: str) -> list[SimpleNamespace]:
        return list(self.materials)

    def read_evidence(
        self,
        course_id: str,
        point_id: str,
        *,
        material_id: str | None = None,
    ) -> dict:
        self.reads.append(point_id)
        if point_id not in self.evidence:
            raise MaterialNotFoundError(point_id)
        return dict(self.evidence[point_id])


def _point(point_id: str, title: str, page: int, unit_id: str | None, status: str = KP_CONFIRMED):
    return SimpleNamespace(
        id=point_id,
        title=title,
        summary="",
        page=page,
        evidence=[
            SimpleNamespace(
                page=page, start=0, end=len(QUOTE), quote=QUOTE, quote_hash="h", ocr=False
            )
        ],
        syllabus_matches=[SimpleNamespace(unit_id=unit_id, score=0.9, basis="terms")]
        if unit_id
        else [],
        status=status,
        terms=[],
    )


def _evidence(point_id: str, title: str, page: int, **overrides) -> dict:
    payload = {
        "point_id": point_id,
        "title": title,
        "material_id": "cm_lecture",
        "filename": "lecture.pdf",
        "version": "v1",
        "status": KP_CONFIRMED,
        "evidence": {
            "page": page,
            "start": 0,
            "end": len(QUOTE),
            "quote": QUOTE,
            "quote_hash": "h",
            "ocr": False,
        },
        "quote": QUOTE,
        "stale": False,
        "reason": "ok",
        "page": page,
    }
    payload.update(overrides)
    return payload


def _course() -> SimpleNamespace:
    return SimpleNamespace(
        id=COURSE_ID,
        name="统计学",
        description="",
        color="#2563eb",
        created_at="2026-11-01T00:00:00+00:00",
        updated_at="2026-11-01T00:00:00+00:00",
        instructions="",
        agent_notes="",
        default_capability="chat",
        default_persona="",
        resources=[],
        status="active",
        archived_at=None,
        syllabus=[
            SyllabusUnit(
                id="u1",
                position=1,
                title="二分的边界",
                topics=["维护区间"],
                covered=False,
                weight=40.0,
                exam_date="2026-12-15",
            ),
            SyllabusUnit(
                id="u2",
                position=2,
                title="复杂度证明",
                topics=[],
                covered=False,
                weight=None,
                exam_date="",
            ),
        ],
    )


@pytest.fixture()
def workspace(tmp_path, monkeypatch) -> SimpleNamespace:
    store = TaskBoardStore(tmp_path / "tasks.sqlite")
    board = store.create(
        CreateCard(
            title="写一份二分查找报告",
            note="说明边界如何维护，并给出复杂度。",
            kind="coursework",
            course_id=COURSE_ID,
        )
    )
    materials = FakeMaterials(
        materials=[
            SimpleNamespace(
                id="cm_lecture",
                filename="lecture.pdf",
                page_kind="page",
                status="ready",
                knowledge_points=[
                    _point("kp_edge", "区间的边界", 3, "u1"),
                    _point("kp_cost", "复杂度", 7, "u2"),
                    _point("kp_extra", "老师补充的例题", 11, None),
                    _point("kp_gone", "已经过期的知识点", 12, "u1", status=KP_STALE),
                ],
                units=[
                    {
                        "unit_id": "u1",
                        "status": "confirmed",
                        "candidates": [{"point_id": "kp_edge"}, {"point_id": "kp_gone"}],
                    },
                    {
                        "unit_id": "u2",
                        "status": "confirmed",
                        "candidates": [{"point_id": "kp_cost"}],
                    },
                ],
            )
        ],
        evidence={
            "kp_edge": _evidence("kp_edge", "区间的边界", 3),
            "kp_cost": _evidence("kp_cost", "复杂度", 7),
            "kp_extra": _evidence("kp_extra", "老师补充的例题", 11),
        },
    )
    monkeypatch.setattr(course_work, "get_course_service", lambda: FakeCourses(_course()))
    monkeypatch.setattr(course_work, "get_course_material_service", lambda: materials)
    monkeypatch.setattr(course_work, "get_task_board_store", lambda **_: store)
    return SimpleNamespace(store=store, card=board.cards[0], materials=materials)


def _edit_under(text: str, number: int, line: str) -> str:
    marker = f"## {number}."
    index = text.index(marker)
    end = text.index("\n", index) + 1
    return f"{text[:end]}\n{line}\n{text[end:]}"


def test_outline_uses_the_quote_the_evidence_service_returned(workspace) -> None:
    payload = course_work.outline(COURSE_ID, workspace.card.id)

    assert payload["language"] == "zh"
    assert [section["id"] for section in payload["sections"]] == ["s1", "s2", "s3", "s4"]
    assert payload["sections"][0]["title"] == "要求与背景"
    unit = payload["sections"][1]
    assert unit["title"] == "二分的边界"
    assert unit["point_ids"] == ["kp_edge"]
    assert unit["evidence"] == [
        {
            "point_id": "kp_edge",
            "title": "区间的边界",
            "filename": "lecture.pdf",
            "page": 3,
            "page_kind": "page",
            "quote": QUOTE,
            "stale": False,
            "reason": "ok",
        }
    ]
    assert unit["intent"].startswith("考纲单元：二分的边界")
    assert "权重 40%" in unit["intent"]
    assert "考试 2026-12-15" in unit["intent"]
    # The point nobody matched keeps its own section instead of being guessed in.
    assert payload["sections"][3]["title"] == "考纲之外的课件内容"
    assert payload["sections"][3]["point_ids"] == ["kp_extra"]
    # A stale point is counted, never silently attached to a unit.
    assert {"code": "stale_points", "count": 1} in payload["notes"]
    assert {point for section in payload["sections"] for point in section["point_ids"]} == {
        "kp_edge",
        "kp_cost",
        "kp_extra",
    }


def test_outline_is_deterministic_and_reads_each_point_once(workspace) -> None:
    first = course_work.outline(COURSE_ID, workspace.card.id)
    second = course_work.outline(COURSE_ID, workspace.card.id)

    assert first == second
    assert workspace.materials.reads == ["kp_edge", "kp_cost", "kp_extra"] * 2


def test_outline_reports_stale_evidence_without_its_text(workspace, monkeypatch) -> None:
    workspace.materials.evidence["kp_edge"] = _evidence(
        "kp_edge",
        "区间的边界",
        3,
        quote="",
        stale=True,
        reason="stale_evidence",
    )

    payload = course_work.outline(COURSE_ID, workspace.card.id)
    row = payload["sections"][1]["evidence"][0]

    assert row["stale"] is True
    assert row["quote"] == ""
    assert {"code": "stale_quotes", "count": 1} in payload["notes"]


@pytest.mark.parametrize("kind", ["coursework", "exam", "understand", "idea"])
def test_state_on_a_blank_card_without_versions_is_a_stable_empty_surface(workspace, kind) -> None:
    board = workspace.store.create(
        CreateCard(
            title=f"空白的 {kind} 卡片",
            kind=kind,
            course_id=COURSE_ID,
        )
    )
    card = board.cards[0]

    payload = course_work.state(COURSE_ID, card.id)

    # This is JSON the router can return with 200; the version-0 draft is only
    # a structural placeholder, not a row in the task-board history.
    json.dumps(payload)
    assert payload["draft"] == {
        "version": 0,
        "artifact": "",
        "created_at": card.updated_at,
        "origin": None,
    }
    assert payload["versions"] == []
    assert payload["baseline"] is None
    assert payload["baseline_state"] == course_work.BASELINE_CURRENT
    assert payload["sections"] == []
    assert payload["gate"]["reason"] == course_work.REASON_NO_BASELINE
    assert payload["gate"]["requires_confirmation"] is False
    assert payload["outline"] is not None

    ready = course_work.submit_ready(COURSE_ID, card.id)
    assert ready["reason"] == course_work.REASON_NO_BASELINE
    assert ready["working_version"] == 0
    lineage = course_work.history(COURSE_ID, card.id)
    assert lineage["working_version"] == 0
    assert lineage["items"] == []
    filename, markdown = course_work.export_markdown(COURSE_ID, card.id)
    assert filename.endswith(".md") and "draft_version: 0" in markdown


def test_start_draft_writes_a_baseline_and_a_working_copy(workspace) -> None:
    state = course_work.start_draft(COURSE_ID, workspace.card.id)

    assert state["baseline_version"] == 1
    assert state["working_version"] == 2
    assert state["baseline"]["origin"] == course_work.BASELINE_ORIGIN
    assert state["baseline"]["artifact"] == state["draft"]["artifact"]
    assert state["outline"] is None
    assert QUOTE in state["baseline"]["artifact"]
    assert state["gate"]["reason"] == course_work.REASON_NO_CHANGE

    again = course_work.start_draft(COURSE_ID, workspace.card.id)
    assert again["replayed"] is True
    assert again["working_version"] == 2


def test_gate_refuses_a_copy_that_only_changed_its_formatting(workspace) -> None:
    state = course_work.start_draft(COURSE_ID, workspace.card.id)
    # Only formatting moves: CRLF, blank lines between every line, padding,
    # inline emphasis, and a bullet where the baseline used a quote marker.
    reformatted = "\r\n\r\n".join(
        f"  {line.replace('这一节以引用原文为依据。', '**这一节以引用原文为依据。**')}  ".replace(
            "> 令 left=0", "- 令 left=0"
        )
        for line in state["draft"]["artifact"].splitlines()
    ).replace("## 2. 二分的边界", "## 2. **二分的边界**")

    saved = course_work.save_draft(
        COURSE_ID,
        workspace.card.id,
        reformatted,
        expected_updated_at=state["task_updated_at"],
    )

    assert saved["gate"] == {
        "reason": course_work.REASON_NO_CHANGE,
        "requires_confirmation": False,
        "changed_sections": [],
        "unchanged_sections": ["s1", "s2", "s3", "s4"],
        "changed_characters": 0,
    }
    with pytest.raises(course_work.CourseWorkError) as refused:
        course_work.submit(
            COURSE_ID,
            workspace.card.id,
            expected_updated_at=saved["task_updated_at"],
            confirmed=True,
        )
    assert refused.value.reason == course_work.REASON_NO_CHANGE


def test_gate_accepts_a_real_edit_and_names_the_section(workspace) -> None:
    state = course_work.start_draft(COURSE_ID, workspace.card.id)
    edited = _edit_under(state["draft"]["artifact"], 2, "我先证明循环每一步都保持区间不变。")

    saved = course_work.save_draft(
        COURSE_ID,
        workspace.card.id,
        edited,
        expected_updated_at=state["task_updated_at"],
    )

    gate = saved["gate"]
    assert gate["reason"] == course_work.REASON_CHANGED
    assert gate["requires_confirmation"] is True
    assert gate["changed_sections"] == ["s2"]
    assert gate["unchanged_sections"] == ["s1", "s3", "s4"]
    assert gate["changed_characters"] > 0


def test_saving_against_a_stale_pointer_is_a_conflict(workspace) -> None:
    course_work.start_draft(COURSE_ID, workspace.card.id)

    with pytest.raises(TaskBoardConflict):
        course_work.save_draft(
            COURSE_ID,
            workspace.card.id,
            "new text",
            expected_updated_at="2026-01-01T00:00:00+00:00",
        )


def test_the_draft_survives_a_reopened_store(workspace, monkeypatch) -> None:
    state = course_work.start_draft(COURSE_ID, workspace.card.id)
    edited = _edit_under(state["draft"]["artifact"], 2, "刷新页面之后这一句还在。")
    course_work.save_draft(
        COURSE_ID,
        workspace.card.id,
        edited,
        expected_updated_at=state["task_updated_at"],
    )

    # A page refresh is a new store on the same file: nothing may live in memory.
    reopened = TaskBoardStore(workspace.store.path)
    monkeypatch.setattr(course_work, "get_task_board_store", lambda **_: reopened)

    restored = course_work.state(COURSE_ID, workspace.card.id)
    assert restored["draft"]["artifact"] == edited
    assert restored["draft"]["version"] == 3
    assert restored["baseline"]["version"] == 1
    assert restored["gate"]["changed_sections"] == ["s2"]
    assert [
        item["version"] for item in course_work.history(COURSE_ID, workspace.card.id)["items"]
    ] == [3, 2, 1]
    # A second start replays the saved draft instead of overwriting it.
    assert course_work.start_draft(COURSE_ID, workspace.card.id)["replayed"] is True


def test_submit_needs_the_student_and_a_real_change(workspace) -> None:
    state = course_work.start_draft(COURSE_ID, workspace.card.id)
    edited = _edit_under(state["draft"]["artifact"], 3, "补充一句：这一步把区间缩小一半。")
    saved = course_work.save_draft(
        COURSE_ID,
        workspace.card.id,
        edited,
        expected_updated_at=state["task_updated_at"],
    )

    with pytest.raises(course_work.CourseWorkError) as unconfirmed:
        course_work.submit(
            COURSE_ID,
            workspace.card.id,
            expected_updated_at=saved["task_updated_at"],
            confirmed=False,
        )
    assert unconfirmed.value.reason == "confirmation_required"
    assert unconfirmed.value.gate["requires_confirmation"] is True

    result = course_work.submit(
        COURSE_ID,
        workspace.card.id,
        expected_updated_at=saved["task_updated_at"],
        confirmed=True,
    )
    assert result["replayed"] is False
    assert result["submission"]["version"] == saved["draft"]["version"]
    assert result["submission"]["changed_sections"] == ["s3"]
    assert result["submission"]["submitted_at"].endswith("+00:00")


def test_a_repeated_submit_returns_the_same_record(workspace) -> None:
    state = course_work.start_draft(COURSE_ID, workspace.card.id)
    edited = _edit_under(state["draft"]["artifact"], 2, "写下第一句自己的分析。")
    saved = course_work.save_draft(
        COURSE_ID,
        workspace.card.id,
        edited,
        expected_updated_at=state["task_updated_at"],
    )
    first = course_work.submit(
        COURSE_ID,
        workspace.card.id,
        expected_updated_at=saved["task_updated_at"],
        confirmed=True,
    )
    second = course_work.submit(
        COURSE_ID,
        workspace.card.id,
        expected_updated_at=saved["task_updated_at"],
        confirmed=True,
    )

    assert second["replayed"] is True
    assert second["submission"] == first["submission"]
    assert course_work.state(COURSE_ID, workspace.card.id)["submission"] == first["submission"]


def test_history_is_newest_first_and_names_each_origin(workspace) -> None:
    state = course_work.start_draft(COURSE_ID, workspace.card.id)
    edited = _edit_under(state["draft"]["artifact"], 2, "写下第一句自己的分析。")
    course_work.save_draft(
        COURSE_ID,
        workspace.card.id,
        edited,
        expected_updated_at=state["task_updated_at"],
    )

    lineage = course_work.history(COURSE_ID, workspace.card.id)

    assert lineage["baseline_version"] == 1
    assert lineage["working_version"] == 3
    assert [item["version"] for item in lineage["items"]] == [3, 2, 1]
    assert [item["origin"] for item in lineage["items"]] == [
        "learner",
        "learner",
        course_work.BASELINE_ORIGIN,
    ]
    assert [item["summary"] for item in lineage["items"]] == ["edited", "working_copy", "baseline"]
    assert lineage["items"][0]["sections_changed"] == ["s2"]
    assert lineage["items"][1]["sections_changed"] == []
    # Timestamps come from the stored rows, so they only ever move forward.
    stamps = [item["created_at"] for item in reversed(lineage["items"])]
    assert stamps == sorted(stamps)


def test_export_lists_every_version_and_the_current_draft(workspace) -> None:
    state = course_work.start_draft(COURSE_ID, workspace.card.id)
    edited = _edit_under(state["draft"]["artifact"], 2, "写下第一句自己的分析。")
    saved = course_work.save_draft(
        COURSE_ID,
        workspace.card.id,
        edited,
        expected_updated_at=state["task_updated_at"],
    )
    course_work.submit(
        COURSE_ID,
        workspace.card.id,
        expected_updated_at=saved["task_updated_at"],
        confirmed=True,
    )

    filename, markdown = course_work.export_markdown(COURSE_ID, workspace.card.id)

    assert filename == "写一份二分查找报告.md"
    assert markdown.startswith("---\n")
    assert 'task: "写一份二分查找报告"' in markdown
    assert "versions:\n" in markdown
    assert markdown.count("  - version: ") == 3
    assert f"    origin: {course_work.BASELINE_ORIGIN}" in markdown
    assert "    origin: learner" in markdown
    assert "    summary: working_copy" in markdown
    assert "submission:\n  version: 3" in markdown
    assert "写下第一句自己的分析。" in markdown


def test_a_task_from_another_course_or_a_missing_course_is_not_found(workspace) -> None:
    with pytest.raises(course_work.CourseWorkError) as missing_task:
        course_work.outline(COURSE_ID, "task-that-does-not-exist")
    assert missing_task.value.status == 404

    with pytest.raises(CourseNotFoundError):
        course_work.outline("physics", workspace.card.id)


# --------------------------------------------------------------------------
# A confirmed AI suggestion is a starting point, not an edit
# --------------------------------------------------------------------------


def _card_with(workspace, artifact: str) -> str:
    board = workspace.store.create(
        CreateCard(
            title="带正文的课业",
            kind="coursework",
            course_id=COURSE_ID,
            artifact=artifact,
        )
    )
    card_id = board.created_card_id
    workspace.store.link_tasks("sess", LinkTasks(task_ids=[card_id]))
    return card_id


def _accept(workspace, card_id: str, text: str):
    card = workspace.store.card(card_id)
    proposal = workspace.store.propose(
        card_id,
        "",
        "sess",
        expected_updated_at=card.updated_at,
        next_action=None,
        artifact_append=text,
    )
    return workspace.store.confirm_suggestion(card_id, proposal.id)


def test_accepting_a_suggestion_makes_the_whole_copy_the_baseline(workspace) -> None:
    card_id = _card_with(workspace, "我原来的正文。")
    confirmed = _accept(workspace, card_id, "AI 追加的建议。")

    assert confirmed.staged_draft is not None
    assert confirmed.staged_draft.baseline_version == 2
    assert confirmed.staged_draft.working_version == 3

    state = course_work.state(COURSE_ID, card_id)
    working = "我原来的正文。\n\nAI 追加的建议。"
    assert state["baseline"]["version"] == 2
    assert state["baseline"]["artifact"] == working
    assert state["draft"]["artifact"] == working
    assert state["baseline_state"] == course_work.BASELINE_CURRENT
    # The student has not written anything yet, so nothing is submitted.
    assert state["gate"]["reason"] == course_work.REASON_NO_CHANGE
    assert course_work.submit_ready(COURSE_ID, card_id)["requires_confirmation"] is False
    with pytest.raises(course_work.CourseWorkError) as refused:
        course_work.submit(
            COURSE_ID,
            card_id,
            expected_updated_at=state["task_updated_at"],
            confirmed=True,
        )
    assert refused.value.reason == course_work.REASON_NO_CHANGE


def test_accepting_a_suggestion_on_a_blank_task_uses_the_same_gate(workspace) -> None:
    card_id = _card_with(workspace, "")
    confirmed = _accept(workspace, card_id, "AI 起草的段落。")

    assert confirmed.staged_draft is not None
    assert confirmed.staged_draft.baseline_version == 1
    assert confirmed.staged_draft.working_version == 2
    state = course_work.state(COURSE_ID, card_id)
    assert state["baseline"]["artifact"] == "AI 起草的段落。"
    assert state["gate"]["reason"] == course_work.REASON_NO_CHANGE
    with pytest.raises(course_work.CourseWorkError) as refused:
        course_work.submit(
            COURSE_ID,
            card_id,
            expected_updated_at=state["task_updated_at"],
            confirmed=True,
        )
    assert refused.value.reason == course_work.REASON_NO_CHANGE


def test_a_format_only_edit_after_accepting_a_suggestion_is_still_refused(workspace) -> None:
    card_id = _card_with(workspace, "我原来的正文。")
    _accept(workspace, card_id, "AI 追加的建议。")
    state = course_work.state(COURSE_ID, card_id)
    reformatted = state["draft"]["artifact"].replace("我原来的正文。", "**我原来的正文。**")

    saved = course_work.save_draft(
        COURSE_ID,
        card_id,
        reformatted,
        expected_updated_at=state["task_updated_at"],
    )

    assert saved["gate"]["reason"] == course_work.REASON_NO_CHANGE
    with pytest.raises(course_work.CourseWorkError) as refused:
        course_work.submit(
            COURSE_ID,
            card_id,
            expected_updated_at=saved["task_updated_at"],
            confirmed=True,
        )
    assert refused.value.reason == course_work.REASON_NO_CHANGE


def test_a_real_edit_after_accepting_a_suggestion_is_submitted_and_marked(workspace) -> None:
    card_id = _card_with(workspace, "我原来的正文。")
    _accept(workspace, card_id, "AI 追加的建议。")
    state = course_work.state(COURSE_ID, card_id)
    edited = state["draft"]["artifact"] + "\n\n这是我自己补的一句分析。"

    saved = course_work.save_draft(
        COURSE_ID,
        card_id,
        edited,
        expected_updated_at=state["task_updated_at"],
    )
    result = course_work.submit(
        COURSE_ID,
        card_id,
        expected_updated_at=saved["task_updated_at"],
        confirmed=True,
    )

    assert saved["gate"]["reason"] == course_work.REASON_CHANGED
    assert result["submission"]["version"] == saved["draft"]["version"]
    assert result["submission"]["baseline_version"] == state["baseline"]["version"]
    lineage = course_work.history(COURSE_ID, card_id)
    assert lineage["submission_version"] == saved["draft"]["version"]
    assert [item["submitted"] for item in lineage["items"]] == [True, False, False, False]
    _filename, markdown = course_work.export_markdown(COURSE_ID, card_id)
    assert "    submitted: true" in markdown
    assert "baseline_state: current" in markdown
    assert f"  baseline_version: {state['baseline']['version']}" in markdown


def test_an_old_version_pointer_cannot_submit_over_a_newer_draft(workspace) -> None:
    card_id = _card_with(workspace, "我原来的正文。")
    _accept(workspace, card_id, "AI 追加的建议。")
    state = course_work.state(COURSE_ID, card_id)
    edited = state["draft"]["artifact"] + "\n\n第一版补充。"
    saved = course_work.save_draft(
        COURSE_ID,
        card_id,
        edited,
        expected_updated_at=state["task_updated_at"],
    )
    course_work.submit(
        COURSE_ID,
        card_id,
        expected_updated_at=saved["task_updated_at"],
        confirmed=True,
    )
    newer = course_work.save_draft(
        COURSE_ID,
        card_id,
        edited + "\n\n第二版补充。",
        expected_updated_at=saved["task_updated_at"],
    )

    with pytest.raises(TaskBoardConflict):
        course_work.submit(
            COURSE_ID,
            card_id,
            expected_updated_at=saved["task_updated_at"],
            confirmed=True,
        )
    assert newer["draft"]["version"] > saved["draft"]["version"]

    # The conflict loses nothing: reload the current pointer and submit the
    # draft that is actually on screen.
    recovered = course_work.submit(
        COURSE_ID,
        card_id,
        expected_updated_at=newer["task_updated_at"],
        confirmed=True,
    )
    assert recovered["replayed"] is False
    assert recovered["submission"]["version"] == newer["draft"]["version"]
    assert (
        course_work.state(COURSE_ID, card_id)["submission"]["version"] == newer["draft"]["version"]
    )


def test_an_old_pair_is_recovered_from_the_working_copy_it_wrote(workspace) -> None:
    card_id = _card_with(workspace, "旧正文。")
    card = workspace.store.card(card_id)
    with workspace.store._connect() as connection, connection:  # noqa: SLF001
        connection.execute("BEGIN IMMEDIATE")
        workspace.store.append_versions(
            connection,
            card,
            [(AGENT_BASELINE_ORIGIN, "旧建议。"), ("learner", "旧正文。\n\n旧建议。")],
        )

    state = course_work.state(COURSE_ID, card_id)

    assert state["baseline_state"] == course_work.BASELINE_RECOVERED
    assert state["baseline"]["artifact"] == "旧正文。\n\n旧建议。"
    assert state["gate"]["reason"] == course_work.REASON_NO_CHANGE


def test_an_unverifiable_old_pair_is_kept_but_cannot_be_submitted(workspace) -> None:
    card_id = _card_with(workspace, "旧正文。")
    card = workspace.store.card(card_id)
    with workspace.store._connect() as connection, connection:  # noqa: SLF001
        connection.execute("BEGIN IMMEDIATE")
        workspace.store.append_versions(
            connection,
            card,
            [(AGENT_BASELINE_ORIGIN, "旧建议。"), ("learner", "旧正文改过了。\n\n旧建议。")],
        )

    state = course_work.state(COURSE_ID, card_id)
    assert state["baseline_state"] == course_work.BASELINE_UNVERIFIED
    assert course_work.submit_ready(COURSE_ID, card_id)["reason"] == (
        course_work.REASON_BASELINE_UNVERIFIED
    )
    with pytest.raises(course_work.CourseWorkError) as refused:
        course_work.submit(
            COURSE_ID,
            card_id,
            expected_updated_at=state["task_updated_at"],
            confirmed=True,
        )
    assert refused.value.reason == course_work.REASON_BASELINE_UNVERIFIED
    assert refused.value.status == 409
    # The draft and its history are untouched by the refusal.
    assert (
        course_work.state(COURSE_ID, card_id)["draft"]["artifact"] == "旧正文改过了。\n\n旧建议。"
    )

    rebased = course_work.rebase_draft(COURSE_ID, card_id)
    assert rebased["baseline_state"] == course_work.BASELINE_CURRENT
    assert rebased["baseline"]["artifact"] == "旧正文改过了。\n\n旧建议。"
    assert rebased["gate"]["reason"] == course_work.REASON_NO_CHANGE

    edited = rebased["draft"]["artifact"] + "\n\n从这里继续写。"
    saved = course_work.save_draft(
        COURSE_ID,
        card_id,
        edited,
        expected_updated_at=rebased["task_updated_at"],
    )
    result = course_work.submit(
        COURSE_ID,
        card_id,
        expected_updated_at=saved["task_updated_at"],
        confirmed=True,
    )
    assert result["submission"]["version"] == saved["draft"]["version"]


@pytest.mark.asyncio
async def test_rubric_feedback_uses_saved_section_without_editing_workspace(workspace, monkeypatch):
    from deeptutor.services import course_humanities

    task_id = workspace.card.id
    initial = course_work.start_draft(COURSE_ID, task_id)
    section = initial["sections"][0]
    student_text = "The bounds narrow to an empty range when the item is missing."
    edited = initial["draft"]["artifact"].replace(section["body"], student_text, 1)
    saved = course_work.save_draft(
        COURSE_ID, task_id, edited, expected_updated_at=initial["task_updated_at"]
    )
    existing = course_work.history(COURSE_ID, task_id)

    async def model(prompt, _instruction, _language):
        assert prompt["rubric_in_order"] == [
            "Explains the stopping condition",
            "Names a counterexample",
            "Uses the draft evidence",
        ]
        assert list(prompt["draft_excerpts"].values()) == [student_text]
        return {
            "comments": [
                {
                    "criterion": 1,
                    "excerpt_id": "D1",
                    "observation": "The stopping condition is stated.",
                    "next_step": "Explain why crossing bounds implies an empty range.",
                    "score": 0.25,
                    "max_score": 2,
                },
                {
                    "criterion": 2,
                    "excerpt_id": "D999",
                    "observation": "Invented excerpt.",
                    "next_step": "Invented comment.",
                    "score": 0.9,
                },
                {
                    "criterion": 3,
                    "excerpt_id": "D1",
                    "observation": "The draft gives one piece of evidence.",
                    "next_step": "Connect that evidence to the claim.",
                },
            ]
        }

    monkeypatch.setattr(course_humanities, "_model_json", model)
    request = course_humanities.DraftFeedbackRequest(
        revision=saved["task_updated_at"],
        section_id=section["id"],
        rubric=[
            "Explains the stopping condition",
            "Names a counterexample",
            "Uses the draft evidence",
        ],
    )
    payload = await course_humanities.request_draft_feedback(COURSE_ID, task_id, request)
    comments = payload["feedback"]
    assert comments[0]["excerpt"] == student_text
    assert comments[0]["score"] == 0.25
    assert comments[0]["weight"] == 2
    assert comments[0]["score_basis"] == "model"
    assert comments[1]["observation"] is None
    assert comments[1]["score"] == 0
    assert comments[1]["score_basis"] == "insufficient_evidence"
    # A backwards-compatible qualitative row still has a stable, transparent
    # partial-score fallback instead of disappearing from the total.
    assert comments[2]["score"] == 0.5
    assert comments[2]["score_basis"] == "fallback_partial"
    assert payload["summary"]["score"] == 1
    assert payload["summary"]["max_score"] == 4
    assert payload["summary"]["normalized_score"] == 0.25
    assert [row["criterion_index"] for row in payload["summary"]["weaknesses"]] == [2, 1, 3]
    assert payload["summary"]["weaknesses"][0]["reason"] == "insufficient_evidence"
    assert course_work.history(COURSE_ID, task_id) == existing

    monkeypatch.setattr(course_work, "current_workspace_id", lambda: "another-space")
    with pytest.raises(course_work.CourseWorkError) as refused:
        await course_humanities.request_draft_feedback(COURSE_ID, task_id, request)
    assert refused.value.status == 404
