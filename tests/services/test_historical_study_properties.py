"""Regressions from the historical studio audit which predate the twelve families."""

from datetime import date, datetime, time, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from deeptutor.services import course_humanities, course_work
from deeptutor.services.study_plan import confirmed_tasks_ics
from deeptutor.services.task_board import CreateCard, TaskBoardStore, UpdateCard
from tests.services.test_course_work import COURSE_ID
from tests.services.test_course_work import workspace as coursework_fixture

# Publish the existing course fixture under a distinct fixture name.
coursework_workspace = coursework_fixture


@settings(max_examples=25, deadline=None)
@given(
    title=st.text(alphabet="数学abc é🙂,;\\", min_size=1, max_size=100),
    first=st.dates(min_value=date(2001, 1, 1), max_value=date(2098, 12, 31)),
    moved=st.dates(min_value=date(2001, 1, 1), max_value=date(2098, 12, 31)),
    excluded=st.sampled_from(
        ("other course", "other workspace", "done", "skipped", "archived", "idea")
    ),
)
def test_calendar_exports_only_the_saved_and_rescheduled_task(title, first, moved, excluded):
    with TemporaryDirectory() as directory:
        board = TaskBoardStore(Path(directory) / "tasks.sqlite")

        def deadline(day):
            return datetime.combine(day, time(12), timezone.utc).isoformat()

        fields = dict(
            title="Study " + title.strip(),
            course_id="history",
            workspace_id="my-work",
            due_at=deadline(first),
        )
        card_id = board.create(CreateCard(**fields)).created_card_id
        changes = {
            "other course": {"course_id": "other"},
            "other workspace": {"workspace_id": "another"},
            "done": {"status": "done"},
            "skipped": {"skipped": True},
            "archived": {"archived": True},
            "idea": {"kind": "idea"},
        }[excluded]
        other_id = board.create(CreateCard(**{**fields, "title": "Excluded task"})).created_card_id
        board.update(other_id, UpdateCard(**changes))
        for day in (first, moved):
            board.update(card_id, UpdateCard(due_at=deadline(day)))
            cards = TaskBoardStore(board.path).read().cards
            output = confirmed_tasks_ics(
                cards, course_id="history", course_name="Study", workspace_id="my-work", tz="UTC"
            )
            lines = output.replace("\r\n ", "").split("\r\n")
            assert lines.count("BEGIN:VEVENT") == lines.count("END:VEVENT") == 1
            assert "UID:" + card_id + "@learner-studio" in lines
            assert "DTSTART;VALUE=DATE:" + day.strftime("%Y%m%d") in lines
            assert "Excluded task" not in output
            assert all(len(line.encode("utf-8")) <= 75 for line in output.split("\r\n"))


@settings(
    max_examples=20, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(
    title=st.text(alphabet="Every课件。123", min_size=1, max_size=65),
    kind=st.sampled_from(("understand", "coursework", "exam", "idea")),
)
def test_blank_cards_have_a_readable_initial_draft_and_no_history(request, title, kind):
    # Each generated card gets a fresh database identity in the shared course fixture.
    store = request.getfixturevalue("coursework_workspace").store
    created = store.create(CreateCard(title=title, kind=kind, course_id=COURSE_ID))
    card_id = created.created_card_id
    state = course_work.state(COURSE_ID, card_id)
    assert state["versions"] == [] and state["baseline"] is None
    assert state["draft"]["version"] == 0 and state["draft"]["artifact"] == ""
    assert course_work.submit_ready(COURSE_ID, card_id)["reason"] == course_work.REASON_NO_BASELINE
    assert store.artifact_versions(card_id, limit=-1).items == []


@given(
    text=st.one_of(st.none(), st.text(max_size=360)),
    citations=st.one_of(
        st.just("omitted"), st.none(), st.lists(st.text(min_size=1, max_size=40), max_size=4)
    ),
)
def test_analysis_card_model_accepts_optional_citation_lists_without_inventing_sources(
    text, citations
):
    payload = {"key": "claim", "text": text}
    if citations != "omitted":
        payload["source_ids"] = citations
    cell = course_humanities._AnalysisCell.model_validate(payload)
    assert cell.source_ids == (citations if isinstance(citations, list) else [])
    assert cell.text == text
