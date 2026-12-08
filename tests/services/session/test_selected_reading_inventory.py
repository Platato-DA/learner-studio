"""Current-turn full-text bounds, distinct from strict mastery evidence."""

from __future__ import annotations

import pytest

from deeptutor.services.session.source_inventory import (
    SourceEntry,
    SourceInventory,
    build_inventory,
    render_manifest,
)


def _entry(sid, text, *, fresh=True):
    return SourceEntry(sid, "attachment", sid + ".txt", text, fresh, 1)


@pytest.fixture(autouse=True)
def pilot_mode(monkeypatch):
    monkeypatch.setenv("DEEPTUTOR_SELECTED_READING", "1")


def test_fresh_selection_has_complete_text_and_no_prior_source():
    inv = SourceInventory()
    inv.add(_entry("at-A", "earlier unique fact", fresh=False))
    inv.add(_entry("at-B", "本轮完整原文\n第二行。"))
    manifest, source_index = render_manifest(inv)
    assert source_index == {"at-B": "本轮完整原文\n第二行。"}
    assert "earlier unique fact" not in manifest
    assert "at-A" not in manifest
    assert "ordinary chat is not a verified" in manifest
    assert len(inv.entries) == 2  # Rendering does not mutate durable inventory.


@pytest.mark.parametrize("text", ["x" * 12000, "中" * 4000])
def test_exact_utf8_budget_is_complete(text):
    inv = SourceInventory()
    inv.add(_entry("at-B", text))
    _, source_index = render_manifest(inv)
    assert source_index == {"at-B": text}


@pytest.mark.parametrize("text", ["x" * 12001, "中" * 4001])
def test_over_budget_never_returns_a_partial_prefix(text):
    inv = SourceInventory()
    inv.add(_entry("at-B", text))
    manifest, source_index = render_manifest(inv)
    assert source_index == {}
    assert "No partial prefix" in manifest
    assert "preview:" not in manifest


def test_budget_covers_the_whole_selection_not_each_file():
    inv = SourceInventory()
    inv.add(_entry("at-A", "甲" * 2500))
    inv.add(_entry("at-B", "乙" * 2500))
    manifest, source_index = render_manifest(inv)
    assert source_index == {}
    assert manifest.count("No partial prefix") == 2


@pytest.mark.asyncio
async def test_historical_source_loader_is_not_invoked(monkeypatch):
    import deeptutor.services.session.source_inventory as module

    async def forbidden(*args, **kwargs):
        raise AssertionError("old source contents were loaded before filtering")

    monkeypatch.setattr(module, "_add_historical", forbidden)
    inventory = await build_inventory(
        object(),
        session_id="session",
        leaf_message_id="old-message",
        current_turn_ordinal=2,
        fresh_attachment_records=[{"id": "B", "filename": "B.txt", "extracted_text": "B only"}],
        fresh_notebook_records=[],
        fresh_book_context_text="",
        fresh_book_references=[],
        fresh_history_session_ids=[],
        fresh_question_entry_ids=[],
    )
    assert render_manifest(inventory)[1] == {"at-B": "B only"}


@pytest.mark.asyncio
async def test_sqlite_refresh_keeps_old_history_but_does_not_reattach_A(tmp_path):
    from deeptutor.services.session.sqlite_store import SQLiteSessionStore

    path = tmp_path / "chat.db"
    store = SQLiteSessionStore(path)
    session = await store.create_session(title="Selected sources", session_id="selection")
    message_id = await store.add_message(
        session["id"],
        "user",
        "Read A",
        attachments=[{"id": "A", "filename": "A.txt", "extracted_text": "A-only fact"}],
    )
    restarted = SQLiteSessionStore(path)
    messages = await restarted.get_messages(session["id"])
    assert messages[0]["attachments"][0]["extracted_text"] == "A-only fact"
    inventory = await build_inventory(
        restarted,
        session_id=session["id"],
        leaf_message_id=message_id,
        current_turn_ordinal=2,
        fresh_attachment_records=[
            {"id": "B", "filename": "B.txt", "extracted_text": "B-only fact"}
        ],
        fresh_notebook_records=[],
        fresh_book_context_text="",
        fresh_book_references=[],
        fresh_history_session_ids=[],
        fresh_question_entry_ids=[],
    )
    manifest, source_index = render_manifest(inventory)
    assert source_index == {"at-B": "B-only fact"}
    assert "A-only fact" not in manifest
    # Retained conversational history is explicitly not a strict source gate.
    assert "Earlier conversation messages" in manifest
