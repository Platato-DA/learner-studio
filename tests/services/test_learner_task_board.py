"""Learner task persistence, old database upgrades and honest help conditions."""

from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3
from uuid import NAMESPACE_URL, uuid5

from pydantic import ValidationError
import pytest

from deeptutor.services.task_board import (
    CreateCard,
    LinkTasks,
    StatusColors,
    TaskBoardConflict,
    TaskBoardStore,
    UpdateCard,
)


def test_learning_task_survives_restart_with_draft_and_independent_languages(tmp_path):
    path = tmp_path / "tasks.sqlite"
    created = TaskBoardStore(path).create(
        CreateCard(
            title="准备统计考试",
            kind="exam",
            course_id="statistics",
            workspace_id="study",
            due_at="2026-11-09T23:00:00+08:00",
            next_action="先尝试一道新题",
            artifact="# My approach\n\n这是我的原始草稿。\n",
            explanation_language="zh",
            output_language="en",
            evidence_state="assisted",
        )
    )
    card = next(card for card in created.cards if card.id == created.created_card_id)
    assert card.due_at == "2026-11-09T15:00:00+00:00"
    reloaded = TaskBoardStore(path).read().cards[0]
    assert reloaded == card
    updated = TaskBoardStore(path).update(card.id, UpdateCard(status="done", due_at=None))
    assert updated.cards[0].evidence_state == "assisted"
    assert updated.cards[0].due_at is None
    assert updated.cards[0].artifact == card.artifact
    assert updated.cards[0].explanation_language == "zh"
    assert updated.cards[0].output_language == "en"


def test_old_cards_and_links_are_preserved_by_repeatable_schema_upgrade(tmp_path):
    path = tmp_path / "old.sqlite"
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE cards (
                id TEXT PRIMARY KEY, title TEXT NOT NULL, note TEXT NOT NULL,
                status TEXT NOT NULL, archived INTEGER NOT NULL,
                created_at TEXT NOT NULL, updated_at TEXT NOT NULL, workspace_id TEXT
            );
            CREATE TABLE board_state (id INTEGER PRIMARY KEY, revision INTEGER NOT NULL, colors TEXT NOT NULL);
            CREATE TABLE session_tasks (
                association_id INTEGER PRIMARY KEY AUTOINCREMENT,
                workspace_id TEXT NOT NULL, session_id TEXT NOT NULL, task_id TEXT NOT NULL,
                UNIQUE(workspace_id,session_id,task_id)
            );
            CREATE TABLE session_task_status (
                workspace_id TEXT NOT NULL, session_id TEXT NOT NULL, enabled INTEGER NOT NULL,
                PRIMARY KEY(workspace_id,session_id)
            );
            INSERT INTO cards VALUES ('old','Existing task','Keep my note','doing',1,'before','after','study');
            INSERT INTO session_tasks (workspace_id,session_id,task_id) VALUES ('study','chat','old');
            INSERT INTO session_task_status VALUES ('study','chat',0);
        """)
        db.execute("INSERT INTO board_state VALUES (1,17,?)", (StatusColors().model_dump_json(),))
    first = TaskBoardStore(path).read()
    card = first.cards[0]
    assert (card.id, card.title, card.note, card.status, card.archived) == (
        "old",
        "Existing task",
        "Keep my note",
        "doing",
        True,
    )
    assert (card.created_at, card.updated_at, card.workspace_id) == ("before", "after", "study")
    assert (card.kind, card.course_id, card.artifact, card.evidence_state) == (
        "understand",
        "",
        "",
        "unverified",
    )
    assert first.revision == 17
    assert first.session_links[0].task_ids == ["old"]
    assert not first.session_links[0].status_link_enabled
    assert TaskBoardStore(path).read() == first
    changed = TaskBoardStore(path).update(
        "old", UpdateCard(next_action="Continue the original task")
    )
    assert changed.cards[0].note == "Keep my note"
    assert changed.session_links == first.session_links


@pytest.mark.parametrize(
    "payload",
    [
        {"kind": "anything"},
        {"evidence_state": "mastered"},
        {"output_language": "invalid"},
        {"due_at": "2026-11-09"},
        {"due_at": "2026-11-09T23:00:00"},
        {"due_at": "not a date"},
        {"next_action": "x" * 1001},
        {"artifact": "x" * 80001},
    ],
)
def test_invalid_learning_details_are_rejected_without_writes(tmp_path, payload):
    store = TaskBoardStore(tmp_path / "tasks.sqlite")
    with pytest.raises(ValidationError):
        store.create(CreateCard(title="Task", **payload))
    assert not store.path.exists()


@pytest.mark.parametrize(
    "field",
    [
        "kind",
        "course_id",
        "next_action",
        "artifact",
        "explanation_language",
        "output_language",
        "evidence_state",
    ],
)
def test_explicit_null_does_not_silently_remove_task_details(field):
    with pytest.raises(ValidationError):
        UpdateCard(**{field: None})


def test_concurrent_creations_identify_the_requested_card(tmp_path):
    path = tmp_path / "tasks.sqlite"
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(
            pool.map(
                lambda number: TaskBoardStore(path).create(CreateCard(title=f"Task {number}")),
                range(12),
            )
        )
    assert len({result.created_card_id for result in results}) == 12
    for number, result in enumerate(results):
        assert (
            next(card for card in result.cards if card.id == result.created_card_id).title
            == f"Task {number}"
        )
    assert len(TaskBoardStore(path).read().cards) == 12


def test_concurrent_updates_keep_draft_and_next_action(tmp_path):
    path = tmp_path / "tasks.sqlite"
    card_id = TaskBoardStore(path).create(CreateCard(title="Essay")).created_card_id
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [
            pool.submit(TaskBoardStore(path).update, card_id, UpdateCard(artifact="My argument")),
            pool.submit(
                TaskBoardStore(path).update, card_id, UpdateCard(next_action="Find a source")
            ),
        ]
        for job in jobs:
            job.result()
    card = TaskBoardStore(path).read().cards[0]
    assert card.artifact == "My argument" and card.next_action == "Find a source"
    assert card.evidence_state == "unverified"


def test_task_context_carries_only_active_draft_excerpt_and_self_report(tmp_path):
    store = TaskBoardStore(tmp_path / "tasks.sqlite")
    active = store.create(CreateCard(title="Active", artifact="A" * 5000)).created_card_id
    unrelated = store.create(CreateCard(title="Other", artifact="Unrelated draft")).created_card_id
    store.update(unrelated, UpdateCard(workspace_id="study"))
    store.update(active, UpdateCard(next_action="Try independently", output_language="en"))
    store.link_tasks("chat", LinkTasks(workspace_id="study", task_ids=[active]))
    text = store.context_text("study", "chat")
    data = json.loads(
        text.split("[Task context: user-authored reference data]\n")[1].split("\n[/Task context]")[
            0
        ]
    )
    chosen = next(row for row in data if row["id"] == active)
    assert chosen["artifact_excerpt"] == "A" * 2000
    assert chosen["next_action"] == "Try independently" and chosen["output_language"] == "en"
    assert chosen["evidence_source"] == "self_report"
    assert unrelated not in {row["id"] for row in data}
    assert "Unrelated draft" not in text


def test_legacy_import_preserves_extended_task_details(tmp_path):
    legacy = TaskBoardStore(tmp_path / "legacy" / "cards.sqlite")
    legacy.create(CreateCard(title="Legacy", kind="coursework", artifact="Existing draft"))
    target = TaskBoardStore(tmp_path / "new" / "tasks.sqlite")
    target.import_legacy(legacy.path, "imported")
    target.import_legacy(legacy.path, "imported")
    imported = target.read().cards
    assert len(imported) == 1
    assert imported[0].kind == "coursework" and imported[0].artifact == "Existing draft"
    assert imported[0].workspace_id == "imported"


def test_stale_edit_is_rejected_without_overwriting_the_new_draft(tmp_path):
    store = TaskBoardStore(tmp_path / "tasks.sqlite")
    created = store.create(CreateCard(title="Essay", artifact="Original"))
    initial = created.cards[0]
    current = store.update(initial.id, UpdateCard(artifact="Learner's latest edit")).cards[0]
    with pytest.raises(TaskBoardConflict):
        store.update(
            initial.id, UpdateCard(artifact="Stale tab", expected_updated_at=initial.updated_at)
        )
    assert store.read().cards[0] == current


def test_update_timestamp_changes_even_when_the_clock_does_not_advance(tmp_path, monkeypatch):
    from datetime import datetime as RealDatetime
    from datetime import timezone

    from deeptutor.services import task_board as module

    class FixedDatetime(RealDatetime):
        @classmethod
        def now(cls, tz=None):
            return RealDatetime(2026, 11, 3, tzinfo=timezone.utc)

    monkeypatch.setattr(module, "datetime", FixedDatetime)
    store = TaskBoardStore(tmp_path / "tasks.sqlite")
    initial = store.create(CreateCard(title="Essay")).cards[0]
    first = store.update(initial.id, UpdateCard(artifact="First edit")).cards[0]
    second = store.update(initial.id, UpdateCard(artifact="Second edit")).cards[0]
    assert initial.updated_at < first.updated_at < second.updated_at
    with pytest.raises(TaskBoardConflict):
        store.update(
            initial.id, UpdateCard(artifact="Old edit"), expected_updated_at=first.updated_at
        )


def test_skipped_persists_through_write_and_schema_upgrade(tmp_path):
    store = TaskBoardStore(tmp_path / "tasks.sqlite")
    created = store.create(CreateCard(title="已跳过", skipped=True))
    card = created.cards[0]
    assert card.skipped is True
    assert TaskBoardStore(tmp_path / "tasks.sqlite").read().cards[0].skipped is True
    toggled = store.update(card.id, UpdateCard(skipped=False)).cards[0]
    assert toggled.skipped is False
    with pytest.raises(ValidationError):
        UpdateCard(skipped=None)


def test_confirming_a_plan_twice_reuses_the_same_cards(tmp_path):
    items = [
        {"point_id": "kp_1", "title": "二分查找", "due": "2026-11-10"},
        {"point_id": "kp_2", "title": "复杂度", "due": "2026-11-11"},
    ]
    first = TaskBoardStore(tmp_path / "tasks.sqlite").create_plan_cards(
        "course-1", workspace_id="study", items=items, tz_name="Asia/Shanghai"
    )
    assert len(first["created_card_ids"]) == 2
    assert first["existing_card_ids"] == []
    cards = {card.id: card for card in first["board"].cards}
    exam = cards[first["created_card_ids"][0]]
    assert exam.kind == "exam" and exam.course_id == "course-1"
    # The plan says "on Tuesday": the card is due at Tuesday's end, in the
    # plan's own zone, normalised to UTC for storage.
    assert exam.due_at == "2026-11-10T15:59:59+00:00"
    assert exam.status == "todo" and exam.skipped is False

    second = TaskBoardStore(tmp_path / "tasks.sqlite").create_plan_cards(
        "course-1", workspace_id="study", items=items, tz_name="Asia/Shanghai"
    )
    assert second["created_card_ids"] == []
    assert second["existing_card_ids"] == first["created_card_ids"]
    assert len(second["board"].cards) == 2


def test_the_same_plan_in_another_workspace_is_another_card(tmp_path):
    items = [{"point_id": "kp_1", "title": "二分查找", "due": "2026-11-10"}]
    store = TaskBoardStore(tmp_path / "tasks.sqlite")
    first = store.create_plan_cards("course-1", workspace_id="study", items=items)
    second = store.create_plan_cards("course-1", workspace_id="", items=items)
    assert first["created_card_ids"] != second["created_card_ids"]
    unassigned = second["board"].cards[-1]
    assert unassigned.workspace_id is None


def test_reconfirming_a_plan_patches_the_open_card_date_without_duplicating_it(tmp_path):
    item = {"point_id": "kp_1", "title": "Binary search", "due": "2026-11-10"}
    store = TaskBoardStore(tmp_path / "calendar.sqlite")
    first = store.create_plan_cards("course-1", workspace_id="study", items=[item])
    card_id = first["created_card_ids"][0]

    moved = store.create_plan_cards(
        "course-1", workspace_id="study", items=[{**item, "due": "2026-11-12"}]
    )
    assert moved["created_card_ids"] == []
    assert moved["existing_card_ids"] == [card_id]
    assert moved["updated_card_ids"] == [card_id]
    [card] = moved["board"].cards
    assert card.due_at == "2026-11-12T23:59:59+00:00"

    replay = store.create_plan_cards(
        "course-1", workspace_id="study", items=[{**item, "due": "2026-11-12"}]
    )
    assert replay["created_card_ids"] == []
    assert replay["existing_card_ids"] == [card_id]
    assert replay["updated_card_ids"] == []
    assert len(replay["board"].cards) == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"status": "done"},
        {"skipped": True},
        {"archived": True},
    ],
)
def test_reconfirming_does_not_move_or_duplicate_a_closed_plan_card(tmp_path, changes):
    item = {"point_id": "kp_1", "title": "Binary search", "due": "2026-11-10"}
    store = TaskBoardStore(tmp_path / "calendar.sqlite")
    first = store.create_plan_cards("course-1", workspace_id="study", items=[item])
    card_id = first["created_card_ids"][0]
    before = store.update(card_id, UpdateCard(**changes)).cards[0]

    replay = store.create_plan_cards(
        "course-1", workspace_id="study", items=[{**item, "due": "2026-11-12"}]
    )
    assert replay["created_card_ids"] == []
    assert replay["existing_card_ids"] == [card_id]
    assert replay["updated_card_ids"] == []
    [card] = replay["board"].cards
    assert card.due_at == before.due_at
    assert card.status == before.status
    assert card.skipped == before.skipped
    assert card.archived == before.archived


def test_a_date_based_legacy_plan_card_is_adopted_once_and_then_tracked_by_point(tmp_path):
    path = tmp_path / "calendar.sqlite"
    store = TaskBoardStore(path)
    created = store.create(
        CreateCard(
            title="Binary search",
            kind="exam",
            course_id="course-1",
            workspace_id="study",
            due_at="2026-11-10T23:59:59+00:00",
        )
    )
    manual_id = created.created_card_id
    legacy_id = uuid5(NAMESPACE_URL, "deeptutor/study-plan/1:course-1:study:kp_1:2026-11-10").hex
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE cards SET id=? WHERE id=?", (legacy_id, manual_id))

    item = {"point_id": "kp_1", "title": "Binary search", "due": "2026-11-12"}
    first = store.create_plan_cards("course-1", workspace_id="study", items=[item])
    assert first["created_card_ids"] == []
    assert first["existing_card_ids"] == [legacy_id]
    assert first["updated_card_ids"] == [legacy_id]

    # The second new date can no longer rediscover the legacy date hash; the
    # stored point key is what prevents a duplicate.
    second = store.create_plan_cards(
        "course-1", workspace_id="study", items=[{**item, "due": "2026-11-13"}]
    )
    assert second["created_card_ids"] == []
    assert second["existing_card_ids"] == [legacy_id]
    assert second["updated_card_ids"] == [legacy_id]
    [card] = second["board"].cards
    assert card.due_at == "2026-11-13T23:59:59+00:00"
