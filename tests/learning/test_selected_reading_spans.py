"""Offline span decisions over synthetic originals; no real R2 response exists here."""

from __future__ import annotations

import copy

import pytest

from deeptutor.learning import lesson_evidence as lesson
from deeptutor.learning import selected_reading as reading
from tests.learning.test_selected_reading import (
    CONFIG,
)
from tests.learning.test_selected_reading import (
    library as library,
)
from tests.learning.test_selected_reading import (
    model_double as model_double,
)
from tests.learning.test_selected_reading import (
    path_store as path_store,
)


def _source(library, text):
    (library / "allowed/raw/a.md").write_bytes(text.encode("utf-8"))
    return reading.read_selected_files("allowed", ["a.md"])["sources"][0]


def _choice(span_id, supports="The selected original supplies this fact."):
    return {"span_id": span_id, "supports": supports}


def test_spans_partition_all_original_characters_once_without_normalization(library):
    text = "原文 Café e\u0301 👩🏽‍💻。\r\n" * 30 + "\n\n" + "Bounded original sentence! " * 40
    source = _source(library, text)
    payload, manifest = reading.span_candidates([source])
    spans = payload[0]["spans"]
    assert "text" not in payload[0]  # original data is sent once, in its partition
    assert "".join(span["text"] for span in spans) == text
    assert spans[0]["char_start"] == 0 and spans[-1]["char_end"] == len(text)
    assert all(1 <= len(span["text"]) <= reading.MAX_SPAN_CHARS for span in spans)
    assert all(left["char_end"] == right["char_start"] for left, right in zip(spans, spans[1:]))
    assert len(manifest) == len(spans)
    assert all(span["text"] == text[span["char_start"] : span["char_end"]] for span in spans)


def test_later_duplicate_text_keeps_its_actual_character_locator(library):
    block = "Repeat this exact original line.\n" * 16
    source = _source(library, block * 4)
    payload, manifest = reading.span_candidates([source])
    spans = payload[0]["spans"]
    duplicate = next(span for span in spans[1:] if span["text"] == spans[0]["text"])
    entries = reading.copy_selected_spans([source], manifest, [_choice(duplicate["span_id"])])
    entry = entries[0]
    assert entry["quote"] == duplicate["text"]
    assert entry["quote_location"]["char_start"] == duplicate["char_start"] > 0
    assert source["text"].find(entry["quote"]) == 0
    reading.validate_source(entry)
    reading.source_message(entries)


def test_same_unit_multiple_selected_spans_do_not_duplicate_full_source_budget(library):
    source = _source(library, "First original fact. " * 100)
    payload, manifest = reading.span_candidates([source])
    spans = payload[0]["spans"]
    entries = reading.copy_selected_spans(
        [source],
        manifest,
        [
            _choice(spans[0]["span_id"], "First supporting fact"),
            _choice(spans[-1]["span_id"], "Last supporting fact"),
        ],
    )
    assert len(entries) == 1
    assert len(entries[0]["selected_spans"]) == 2
    assert entries[0]["text"] == source["text"]
    assert entries[0]["quote"] == spans[0]["text"]
    reading.validate_source(entries[0])
    reading.source_message(entries)


@pytest.mark.parametrize(
    "change",
    ["unknown", "duplicate", "old_id_quote", "quote", "offset", "blank_support", "bad_id_type"],
)
def test_model_cannot_copy_or_forge_selection_fields(library, change):
    source = _source(library, "Original exact words.\n")
    payload, manifest = reading.span_candidates([source])
    sid = payload[0]["spans"][0]["span_id"]
    selected = [_choice(sid)]
    if change == "unknown":
        selected[0]["span_id"] = "span-not-in-this-selection"
    elif change == "duplicate":
        selected *= 2
    elif change == "old_id_quote":
        selected = [{"id": 0, "quote": source["text"], "supports": "fact"}]
    elif change == "quote":
        selected[0]["quote"] = source["text"]
    elif change == "offset":
        selected[0]["char_start"] = 0
    elif change == "blank_support":
        selected[0]["supports"] = " \n "
    else:
        selected[0]["span_id"] = {"id": sid}
    with pytest.raises(reading.SelectedReadingError):
        reading.copy_selected_spans([source], manifest, selected)


@pytest.mark.parametrize(
    "field,value",
    [
        ("char_start", -1),
        ("char_end", 999999),
        ("char_start", True),
        ("source_index", 1),
        ("source_index", False),
        ("line_start", 99),
    ],
)
def test_bad_server_span_bounds_and_source_indices_fail_closed(library, field, value):
    source = _source(library, "Original exact words.\n")
    payload, manifest = reading.span_candidates([source])
    sid = payload[0]["spans"][0]["span_id"]
    altered = copy.deepcopy(manifest)
    altered[sid][field] = value
    with pytest.raises(reading.SelectedReadingError):
        reading.copy_selected_spans([source], altered, [_choice(sid)])


def test_out_of_scope_other_library_and_old_version_ids_are_not_selectable(library):
    source = _source(library, "Original exact words.\n")
    _, allowed = reading.span_candidates([source])
    other = reading.read_selected_files("other", ["a.md"])["sources"][0]
    other_payload, _ = reading.span_candidates([other])
    with pytest.raises(reading.SelectedReadingError):
        reading.copy_selected_spans(
            [source], allowed, [_choice(other_payload[0]["spans"][0]["span_id"])]
        )
    previous_id = next(iter(allowed))
    changed = _source(library, "Changed source words.\n")
    _, changed_manifest = reading.span_candidates([changed])
    with pytest.raises(reading.SelectedReadingError):
        reading.copy_selected_spans([changed], changed_manifest, [_choice(previous_id)])


@pytest.mark.parametrize(
    "change",
    ["nfc_or_whitespace", "offset", "boolean_offset", "id", "duplicate", "protocol", "main_quote"],
)
def test_every_stored_span_and_protocol_is_rechecked_before_reuse(library, change):
    source = _source(library, "Cafe\u0301\r\nOriginal exact words.\n")
    payload, manifest = reading.span_candidates([source])
    entry = reading.copy_selected_spans(
        [source], manifest, [_choice(payload[0]["spans"][0]["span_id"])]
    )[0]
    changed = copy.deepcopy(entry)
    if change == "nfc_or_whitespace":
        changed["selected_spans"][0]["quote"] = "Café\nOriginal exact words.\n"
    elif change == "offset":
        changed["selected_spans"][0]["quote_location"]["char_start"] += 1
    elif change == "boolean_offset":
        changed["selected_spans"][0]["quote_location"]["char_start"] = False
    elif change == "id":
        changed["selected_spans"][0]["span_id"] = "span-forged"
    elif change == "duplicate":
        changed["selected_spans"] *= 2
    elif change == "protocol":
        changed["span_selection_protocol"] = "old"
    else:
        changed["quote"] = "Original exact words."
    with pytest.raises(reading.SelectedReadingError):
        reading.validate_source(changed)
    with pytest.raises(reading.SelectedReadingError):
        reading.source_message([changed])


@pytest.mark.asyncio
async def test_partial_supported_packet_remains_teaching_only(path_store, monkeypatch):
    async def partial(config, instruction, payload, images=None):
        return {
            "sufficient": False,
            "missing": "The remaining facet is not covered.",
            "selected": [_choice(payload["sources"][0]["spans"][0]["span_id"])],
        }

    monkeypatch.setattr(lesson, "_ask", partial)
    evidence = await lesson.prepare_lesson(path_store, "path", "kp", CONFIG)
    assert evidence["status"] == "ready" and evidence["coverage"]["complete"] is False
    progress = path_store.load("path")
    lesson.validate_evidence(path_store, progress, "kp", evidence, allow_partial=True)
    with pytest.raises(lesson.LessonUnavailable, match="teaching slice"):
        lesson.question_snapshot(path_store, progress, "kp")
    assert progress.mastery_levels == {} and progress.quiz_attempts == []


@pytest.mark.parametrize(
    "kind",
    ["unsupported", "empty_claimed_sufficient", "invalid_boolean", "contradictory_extra_field"],
)
@pytest.mark.asyncio
async def test_unsupported_or_malformed_decision_never_commits_ready(path_store, monkeypatch, kind):
    async def unsupported(config, instruction, payload, images=None):
        decision = {"sufficient": False, "missing": "No support", "selected": []}
        if kind == "empty_claimed_sufficient":
            decision["sufficient"] = True
        elif kind == "invalid_boolean":
            decision["sufficient"] = "true"
        elif kind == "contradictory_extra_field":
            decision.update(
                sufficient=True,
                supported=False,
                selected=[_choice(payload["sources"][0]["spans"][0]["span_id"])],
            )
        return decision

    monkeypatch.setattr(lesson, "_ask", unsupported)
    with pytest.raises(lesson.LessonUnavailable):
        await lesson.prepare_lesson(path_store, "path", "kp", CONFIG)
    progress = path_store.load("path")
    assert progress.lesson_evidence == {} and not progress.source_grounded


@pytest.mark.asyncio
async def test_old_protocol_cache_invalidates_without_rewriting_old_record(
    path_store, model_double
):
    evidence = await lesson.prepare_lesson(path_store, "path", "kp", CONFIG)
    old = copy.deepcopy(evidence)
    old.pop("span_selection_protocol")
    for entry in old["sources"]:
        entry.pop("span_selection_protocol")
        entry.pop("selected_spans")
    progress = path_store.load("path")
    progress.lesson_evidence["kp"] = old
    path_store.save(progress)
    assert lesson.cached_lesson(path_store, path_store.load("path"), "kp", CONFIG) is None
    assert path_store.load("path").lesson_evidence["kp"] == old
    with pytest.raises(lesson.LessonUnavailable, match="older selection protocol"):
        lesson.validate_evidence(path_store, path_store.load("path"), "kp", old)
    assert len(model_double) == 1  # invalidation itself makes no paid call
