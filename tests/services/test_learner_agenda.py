from datetime import datetime, timezone
from types import SimpleNamespace

from deeptutor.capabilities.study_agenda import AgendaIntent, render_agenda
from deeptutor.services import learner_agenda, learner_today
from deeptutor.services.task_board import CreateCard, TaskBoardStore, UpdateCard


def test_calendar_week_keeps_fourth_item_and_filters_board_by_scope(tmp_path, monkeypatch):
    board = TaskBoardStore(tmp_path / "board.db")
    courses = {
        key: SimpleNamespace(id=key, name=key, color="", status="active", syllabus=[])
        for key in ("Probability", "Statistics")
    }
    monkeypatch.setattr(learner_today, "get_task_board_store", lambda: board)
    monkeypatch.setattr(
        learner_today,
        "get_course_material_service",
        lambda: SimpleNamespace(list_materials=lambda _: []),
    )
    monkeypatch.setattr(
        learner_agenda,
        "get_course_service",
        lambda: SimpleNamespace(list_courses=lambda: courses.values()),
    )
    monkeypatch.setattr(
        learner_agenda,
        "get_sqlite_session_store",
        lambda: SimpleNamespace(db_path=tmp_path / "bank.db"),
    )
    monkeypatch.setattr(
        learner_agenda,
        "PracticeStore",
        lambda _: SimpleNamespace(
            overview=lambda _: {
                "due": 1,
                "total": 3,
                "reviewed_today": 2,
            }
        ),
    )
    monkeypatch.setattr(
        learner_agenda,
        "get_manual_study_store",
        lambda: SimpleNamespace(
            summary=lambda *args, **kwargs: {
                "stats": {"due_count": 2, "exercise_count": 4},
            }
        ),
    )

    board.create(
        CreateCard(
            title="Overdue in A",
            course_id="Probability",
            due_at="2026-11-15T20:00:00Z",
            workspace_id="",
        )
    )
    for index in range(1, 5):
        board.create(
            CreateCard(
                title=f"Statistics {index}",
                course_id="Statistics",
                due_at="2026-11-19T20:00:00Z",
                workspace_id="",
            )
        )
    done = board.create(
        CreateCard(title="Hidden done", due_at="2026-11-19T20:00:00Z", workspace_id="")
    ).created_card_id
    board.update(done, UpdateCard(status="done"))
    board.create(
        CreateCard(title="Hidden idea", due_at="2026-11-19T20:00:00Z", kind="idea", workspace_id="")
    )
    board.create(
        CreateCard(title="Hidden scope", due_at="2026-11-16T20:00:00Z", workspace_id="other")
    )
    # In New York this UTC date still falls within the configured week.
    board.create(
        CreateCard(title="Unassigned boundary", due_at="2026-11-23T02:00:00Z", workspace_id="")
    )

    agenda = learner_agenda.build_agenda(
        "America/New_York", now=datetime(2026, 11, 18, tzinfo=timezone.utc)
    )
    assert agenda["tasks"][0]["overdue"] is True
    assert agenda["tasks"][-1]["due"] == "2026-11-22"
    answer = render_agenda(agenda, AgendaIntent(view="week"), chinese=False, model=False)
    assert "Statistics · 4 this week" in answer and "Statistics 4" in answer
    assert "Probability · 1 overdue" in answer and "Unassigned · 1 this week" in answer
    assert "Hidden" not in answer
    assert "Question bank" in answer and "2 due for review" in answer
