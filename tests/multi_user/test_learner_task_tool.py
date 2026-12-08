"""The agent can read its linked task and stage changes for learner confirmation."""

import asyncio
import json
from types import SimpleNamespace

import pytest

from deeptutor.services.task_board import (
    CreateCard,
    LinkTasks,
    TaskBoardConflict,
    UpdateCard,
    get_task_board_store,
)
from deeptutor.tools.learner_task import LearnerTaskTool


def call(**kwargs):
    return asyncio.run(LearnerTaskTool().execute(**kwargs))


def test_paged_read_and_confirmed_append_preserve_learner_draft_and_evidence(as_user):
    with as_user("alice"):
        store = get_task_board_store(migrate_legacy=False)
        created = store.create(CreateCard(title="Essay", artifact="A" * 9000))
        card_id = created.created_card_id
        other = store.create(CreateCard(title="Other task")).created_card_id
        store.link_tasks("chat", LinkTasks(task_ids=[card_id]))
        result = call(action="read", offset=1000, limit=1000, _learner_session_id="chat")
        assert result.success
        data = json.loads(result.content)
        assert data["artifact"] == "A" * 1000 and data["next_offset"] == 2000
        result = call(
            action="update",
            next_action="Check the argument",
            artifact_append="New reasoning",
            expected_updated_at=data["task"]["updated_at"],
            _learner_session_id="chat",
            task_id=other,
            status="done",
            evidence_state="independent",
            course_id="invented",
        )
        assert result.success
        pending = json.loads(result.content)
        assert pending["confirmation_required"] and not pending["saved"]
        assert store.card(card_id).artifact == "A" * 9000
        assert store.card(card_id).next_action == ""
        assert not call(action="confirm", _learner_session_id="chat").success
        confirmed = store.confirm_suggestion(card_id, pending["suggestion_id"])
        saved = next(card for card in confirmed.board.cards if card.id == card_id)
        # The proposal is staged as the baseline; the student's copy holds their
        # own text plus the proposal, and nothing is applied to the live draft
        # until they hand it in through the coursework surface.
        assert confirmed.staged_draft is not None
        assert confirmed.staged_draft.origin == "agent_baseline"
        assert saved.artifact == "A" * 9000 + "\n\nNew reasoning"
        assert saved.next_action == "Check the argument"
        assert saved.status == "todo" and saved.evidence_state == "unverified"
        assert saved.course_id == ""
        assert next(card for card in store.read().cards if card.id == other).next_action == ""
        assert [row.origin for row in store.artifact_versions(card_id).items] == [
            "learner",
            "agent_baseline",
            "learner",
        ]


def test_tool_requires_a_link_in_the_actual_account_and_conversation(as_user):
    with as_user("alice"):
        store = get_task_board_store(migrate_legacy=False)
        card_id = store.create(
            CreateCard(title="Private", artifact="Private draft")
        ).created_card_id
        store.link_tasks("chat", LinkTasks(task_ids=[card_id]))
        assert not call(action="read", _learner_session_id="missing").success
        assert not call(action="read").success
    with as_user("bob"):
        result = call(action="read", _learner_session_id="chat")
        assert not result.success and "Private draft" not in result.content


def test_tool_does_not_read_or_propose_for_tasks_in_another_workspace(as_user):
    from deeptutor.services.workspace import ContentWorkspaceService
    from deeptutor.services.workspace.context import workspace_context

    with as_user("alice"):
        other = ContentWorkspaceService().create_workspace("Other workspace")["workspace_id"]
        store = get_task_board_store(migrate_legacy=False)
        card_id = store.create(
            CreateCard(title="Private draft", workspace_id=other)
        ).created_card_id
        store.link_tasks("chat", LinkTasks(task_ids=[card_id]))
        assert not call(action="read", _learner_session_id="chat").success
        with workspace_context(other):
            store.link_tasks("chat", LinkTasks(workspace_id=other, task_ids=[card_id]))
            assert call(action="read", _learner_session_id="chat").success


def test_stale_append_and_archived_task_leave_newer_work_unchanged(as_user):
    with as_user("alice"):
        store = get_task_board_store(migrate_legacy=False)
        original = store.create(CreateCard(title="Essay", artifact="Original")).cards[0]
        store.link_tasks("chat", LinkTasks(task_ids=[original.id]))
        assert not call(
            action="update", artifact_append="No version", _learner_session_id="chat"
        ).success
        newest = store.update(original.id, UpdateCard(artifact="Newer learner edit")).cards[0]
        stale = call(
            action="update",
            artifact_append="Stale addition",
            expected_updated_at=original.updated_at,
            _learner_session_id="chat",
        )
        assert not stale.success
        assert store.read().cards[0] == newest
        store.update(original.id, UpdateCard(archived=True))
        archived = call(action="read", _learner_session_id="chat")
        assert archived.success and json.loads(archived.content)["task"]["archived"]
        assert not call(
            action="update",
            artifact_append="No archive edits",
            expected_updated_at=newest.updated_at,
            _learner_session_id="chat",
        ).success


def test_learner_edit_invalidates_staged_suggestion_without_losing_draft(as_user):
    with as_user("alice"):
        store = get_task_board_store(migrate_legacy=False)
        original = store.create(CreateCard(title="Essay", artifact="First draft")).cards[0]
        store.link_tasks("chat", LinkTasks(task_ids=[original.id]))
        suggestion = call(
            action="propose",
            artifact_append="Suggested change",
            next_action="Read a source",
            expected_updated_at=original.updated_at,
            _learner_session_id="chat",
        )
        assert suggestion.success
        edited = store.update(original.id, UpdateCard(artifact="My revised draft")).cards[0]
        with pytest.raises(TaskBoardConflict):
            store.confirm_suggestion(original.id, suggestion.metadata["suggestion_id"])
        assert store.card(original.id) == edited
        assert [row.artifact for row in store.artifact_versions(original.id).items] == [
            "My revised draft",
            "First draft",
        ]


def test_task_link_is_rechecked_inside_the_write_transaction(as_user, monkeypatch):
    import deeptutor.tools.learner_task as module

    with as_user("alice"):
        store = get_task_board_store(migrate_legacy=False)
        first = store.create(CreateCard(title="First")).cards[0]
        second = store.create(CreateCard(title="Second")).cards[1]
        store.link_tasks("chat", LinkTasks(task_ids=[first.id]))
        lookup = store.linked_task

        def changed_link(workspace_id, session_id, **kwargs):
            found = lookup(workspace_id, session_id, **kwargs)
            store.link_tasks("chat", LinkTasks(task_ids=[second.id]))
            return found

        monkeypatch.setattr(store, "linked_task", changed_link)
        monkeypatch.setattr(module, "get_task_board_store", lambda **kwargs: store)
        result = call(
            action="update",
            next_action="Must not be saved",
            expected_updated_at=first.updated_at,
            _learner_session_id="chat",
        )
        assert not result.success
        assert all(card.next_action == "" for card in store.read().cards)


def test_over_limit_append_does_not_partially_save_the_next_action(as_user):
    with as_user("alice"):
        store = get_task_board_store(migrate_legacy=False)
        original = store.create(CreateCard(title="Long draft", artifact="A" * 79990)).cards[0]
        store.link_tasks("chat", LinkTasks(task_ids=[original.id]))
        result = call(
            action="update",
            artifact_append="Addition",
            next_action="Must remain unchanged",
            expected_updated_at=original.updated_at,
            _learner_session_id="chat",
        )
        assert not result.success
        assert store.read().cards[0] == original


def test_pipeline_overwrites_model_supplied_conversation_binding(tmp_path, monkeypatch):
    from deeptutor.agents.loop.pipeline import AgenticLoopPipeline

    pipeline = object.__new__(AgenticLoopPipeline)
    monkeypatch.setattr(pipeline, "_current_user_id", lambda: "alice")
    monkeypatch.setattr(pipeline, "_active_loop_capabilities", lambda context: [])
    context = SimpleNamespace(
        runtime=SimpleNamespace(workspace=SimpleNamespace(output_dir=str(tmp_path))),
        session_id="actual-conversation",
    )
    kwargs = pipeline._augment_tool_kwargs(
        "learner_task",
        {"action": "read", "_learner_session_id": "forged-conversation"},
        context,
    )
    assert kwargs["_learner_session_id"] == "actual-conversation"


def test_tool_mount_is_gated_by_link_and_respects_builtin_restriction():
    from deeptutor.agents._shared.tool_composition import ToolMountFlags, compose_enabled_tools

    registry = SimpleNamespace(get_enabled=lambda names: [])
    common = {"registry": registry, "requested_tools": [], "optional_whitelist": []}
    assert "learner_task" not in compose_enabled_tools(**common, mount_flags=ToolMountFlags())
    assert "learner_task" in compose_enabled_tools(
        **common,
        mount_flags=ToolMountFlags(has_learner_task=True),
    )
    assert "learner_task" not in compose_enabled_tools(
        **common,
        mount_flags=ToolMountFlags(has_learner_task=True),
        builtin_whitelist=set(),
    )
