"""Practice cards: deterministic, evidence-copied, and honest about grading.

The three claims pinned here are the ones a learner actually relies on: the cloze
answer really is in the quoted sentence, the same point always produces the same
card ids, and free text is never reported as mastery it was not graded for.
"""

from __future__ import annotations

import json

import pytest

fitz = pytest.importorskip("fitz")

from deeptutor.services.course_materials import CourseMaterialService
from deeptutor.services.course_practice import (
    CoursePracticeStore,
    PracticeError,
)
from tests.multi_user import conftest as multi_user_fixtures

as_user = multi_user_fixtures.as_user
make_user = multi_user_fixtures.make_user
mu_isolated_root = multi_user_fixtures.mu_isolated_root

PAGE_ONE = (
    "二分查找依赖有序这一前提。若数组未排序，必须先排序或改用线性扫描。\n"
    "算法：令left=0、right=n-1，循环直到left大于right。\n"
    "示例数组[2,5,9,12,18]，目标12。\n"
)
PAGE_TWO = (
    "每次未命中后候选区间至少约缩小一半，最坏比较次数为O(log n)。\n"
    "若存在重复元素，算法不承诺返回第一次出现的位置。\n"
)


def _pdf(pages: list[str]) -> bytes:
    document = fitz.open()
    for text in pages:
        page = document.new_page()
        page.insert_text((72, 96), text, fontsize=11, fontname="china-s")
    data = document.tobytes()
    document.close()
    return data


@pytest.fixture
def stack(tmp_path):
    materials = CourseMaterialService(root=tmp_path / "course-materials")
    material = materials.import_material(
        "course-1", filename="lecture.pdf", data=_pdf([PAGE_ONE, PAGE_TWO]), background=False
    )
    store = CoursePracticeStore(root=tmp_path / "course-practice", material_service=materials)
    point = next(
        item for item in material.knowledge_points if "left" in item.evidence[0].quote.casefold()
    )
    return store, materials, material, point


def _internal(store, point_id: str) -> dict[str, object]:
    """The pre-submission payload, answers included, for grading assertions.

    The public set deliberately withholds the answer and the passage, so a test
    that needs to know what the card was cut from reads the same internal
    payload the grader reads. It never leaves the server in production.
    """
    material, point = store._locate("course-1", point_id, None)
    context = store._verified_context("course-1", material, point)
    return store._set_payload(material, point, context)


def _submit(store, point_id: str, item: dict[str, object], answer: str, **extra):
    practice = _internal(store, point_id)
    payload = {
        "item_id": item["item_id"],
        "answer": answer,
        "material_id": practice["material_id"],
        "version": practice["source"]["version"],
        **extra,
    }
    return store.record_attempt("course-1", point_id, payload)


def test_cards_are_built_from_the_point_and_its_quote(stack) -> None:
    store, _, material, point = stack

    practice = store.build_practice_set("course-1", point.id)

    assert practice["point_id"] == point.id
    assert practice["material_id"] == material.id
    assert practice["title"] == point.title
    assert practice["page"] == point.page
    assert practice["page_kind"] == material.page_kind
    assert practice["source"] == {
        "filename": "lecture.pdf",
        "version": material.version,
    }
    assert len(practice["items"]) <= 3
    assert [item["kind"] for item in practice["items"]].count("recall") == 1

    for item in practice["items"]:
        assert item["item_id"].startswith("pi_")
        assert "answer" not in item
        assert item["citation"] == {
            "material_id": material.id,
            "version": material.version,
            "page": practice["page"],
        }

    # Nothing that could be copied is anywhere in the issued payload: no
    # answer key, no source sentence, not even as a nested field.
    issued = json.dumps(practice, ensure_ascii=False)
    assert point.evidence[0].quote not in issued
    assert "____" in issued


def test_cloze_answers_literally_occur_in_the_quote(stack) -> None:
    store, _, _, point = stack

    practice = _internal(store, point.id)
    clozes = [item for item in practice["items"] if item["kind"] == "cloze"]

    assert clozes, "a quote with key terms must produce at least one cloze"
    for item in clozes:
        assert item["answer"]
        assert item["answer"] in item["citation"]["quote"]
        assert item["grading"] == "exact"


def test_masking_keeps_the_surrounding_quote_text(stack) -> None:
    store, _, _, point = stack

    practice = _internal(store, point.id)
    cloze = next(item for item in practice["items"] if item["kind"] == "cloze")
    quote = cloze["citation"]["quote"]

    masked = quote.replace(cloze["answer"], "____")
    assert masked != quote
    assert masked in cloze["prompt"]
    assert "____" in cloze["prompt"]
    assert cloze["answer"] not in cloze["prompt"]
    assert quote.split(cloze["answer"])[0] in cloze["prompt"]


def test_same_inputs_produce_the_same_cards_in_the_same_order(stack) -> None:
    store, _, _, point = stack

    first = store.build_practice_set("course-1", point.id)
    second = store.build_practice_set("course-1", point.id)

    assert first == second
    ids = [item["item_id"] for item in first["items"]]
    assert len(ids) == len(set(ids))


def test_stale_evidence_yields_no_items_and_no_invention(stack) -> None:
    store, materials, _, point = stack
    original = next(materials.root.rglob("original.pdf"))

    healthy = store.build_practice_set("course-1", point.id)
    assert healthy["items"]

    original.write_bytes(b"%PDF-1.4 tampered after the cards were issued")

    stale = store.build_practice_set("course-1", point.id)
    assert stale["items"] == []
    assert stale["reason"] == "stale_evidence"
    assert "quote" not in stale["source"]
    assert stale["point_id"] == point.id


def test_exact_cloze_match_is_correct_and_counts_as_mastery(stack) -> None:
    store, _, material, point = stack
    practice = _internal(store, point.id)
    cloze = next(item for item in practice["items"] if item["kind"] == "cloze")

    result = _submit(store, point.id, cloze, f"  {cloze['answer'].upper()}  ")

    assert result["verdict"] == "correct"
    assert result["mastery_evidence"] is True
    assert result["independent"] is True
    assert result["assisted"] is False
    assert result["material_id"] == material.id
    assert result["version"] == material.version
    assert result["citation"]["quote"] == cloze["citation"]["quote"]
    assert result["matched_answer"] == cloze["answer"].casefold()
    assert result["expected"] == cloze["answer"]
    assert result["item_id"] == cloze["item_id"]


def test_a_near_miss_cloze_is_incorrect_and_earns_no_mastery(stack) -> None:
    store, _, _, point = stack
    practice = _internal(store, point.id)
    cloze = next(item for item in practice["items"] if item["kind"] == "cloze")

    result = _submit(store, point.id, cloze, "definitely-not-it")

    assert result["verdict"] == "incorrect"
    assert result["mastery_evidence"] is False
    assert result["independent"] is True
    assert result["matched_answer"] is None


def test_free_text_recall_is_needs_review_not_mastery(stack) -> None:
    store, _, _, point = stack
    practice = _internal(store, point.id)
    recall = next(item for item in practice["items"] if item["kind"] == "recall")

    result = _submit(store, point.id, recall, recall["answer"])

    # Even a verbatim copy of the quote is not graded: without a model there is
    # no defensible way to score the student's own words.
    assert result["verdict"] == "needs_review"
    assert result["mastery_evidence"] is False
    assert result["independent"] is False
    assert result["matched_answer"] is None
    assert result["expected"] == recall["answer"]


def test_unknown_item_is_a_practice_error(stack) -> None:
    store, _, _, point = stack
    store.build_practice_set("course-1", point.id)

    practice = store.build_practice_set("course-1", point.id)
    with pytest.raises(PracticeError) as caught:
        store.record_attempt(
            "course-1",
            point.id,
            {
                "item_id": "pi_000000000000",
                "answer": "x",
                "material_id": practice["material_id"],
                "version": practice["source"]["version"],
            },
        )

    assert caught.value.code == "unknown_item"
    assert str(caught.value) == "unknown_item"


def test_unknown_point_is_a_practice_error(stack) -> None:
    store, _, _, _ = stack

    with pytest.raises(PracticeError) as caught:
        store.build_practice_set("course-1", "kp_000000000000")

    assert caught.value.code == "unknown_point"


def test_attempts_are_appended_and_read_back_per_point(stack, tmp_path) -> None:
    store, materials, _, point = stack
    practice = _internal(store, point.id)
    cloze = next(item for item in practice["items"] if item["kind"] == "cloze")
    recall = next(item for item in practice["items"] if item["kind"] == "recall")

    _submit(store, point.id, cloze, cloze["answer"])
    _submit(store, point.id, recall, "my own words")

    reopened = CoursePracticeStore(root=tmp_path / "course-practice", material_service=materials)
    attempts = reopened.list_attempts("course-1")
    assert len(attempts) == 2
    assert [row["item_id"] for row in attempts] == [
        cloze["item_id"],
        recall["item_id"],
    ]
    assert reopened.list_attempts("course-1", point.id) == attempts
    assert reopened.list_attempts("course-1", "kp_000000000000") == []

    log = tmp_path / "course-practice" / "course-1" / "attempts.jsonl"
    lines = [line for line in log.read_text(encoding="utf-8").splitlines() if line]
    assert len(lines) == 2
    for line in lines:
        row = json.loads(line)
        assert row["point_id"] == point.id
        assert "attempt_at" in row
        assert "answer" in row


def test_each_root_keeps_its_own_attempts(stack, tmp_path) -> None:
    store, materials, _, point = stack
    practice = _internal(store, point.id)
    cloze = next(item for item in practice["items"] if item["kind"] == "cloze")
    _submit(store, point.id, cloze, cloze["answer"])

    other = CoursePracticeStore(root=tmp_path / "another-practice", material_service=materials)
    assert other.list_attempts("course-1") == []
    assert not (tmp_path / "another-practice" / "course-1" / "attempts.jsonl").exists()


def test_a_course_whose_learning_data_was_deleted_keeps_no_attempt_log(stack, tmp_path) -> None:
    """A retried page must not write back the directory the student deleted.

    The tombstone is the durable record; without this check ``record_attempt``
    re-creates ``course-practice/<course>/attempts.jsonl`` and practice cards
    for a course the student removed come back as if nothing happened.
    """
    store, _, _, point = stack
    practice = _internal(store, point.id)
    cloze = next(item for item in practice["items"] if item["kind"] == "cloze")
    payload = {
        "item_id": cloze["item_id"],
        "answer": cloze["answer"],
        "material_id": practice["material_id"],
        "version": practice["source"]["version"],
    }
    store.record_attempt("course-1", point.id, payload)
    log = store.attempts_file("course-1")
    assert log.is_file()

    tombstones = tmp_path / "learning-data"
    tombstones.mkdir()
    (tombstones / "tombstone-1.json").write_text(
        json.dumps({"course_ids": ["course-1"], "material_keys": []}), encoding="utf-8"
    )
    log.unlink()
    log.parent.rmdir()

    with pytest.raises(PracticeError) as raised:
        store.record_attempt("course-1", point.id, payload)

    assert raised.value.code == "retired_course"
    assert not log.exists()


def test_revealed_answer_is_recorded_before_it_is_returned(stack) -> None:
    store, _, material, point = stack
    practice = _internal(store, point.id)
    cloze = next(item for item in practice["items"] if item["kind"] == "cloze")

    revealed = store.reveal_item(
        "course-1",
        point.id,
        {
            "item_id": cloze["item_id"],
            "material_id": material.id,
            "version": material.version,
            "mode": "answer",
        },
    )

    assert revealed["answer"] == cloze["answer"]
    assert revealed["citation"]["quote"] == cloze["citation"]["quote"]
    events = store.reveals_file("course-1").read_text(encoding="utf-8").splitlines()
    assert len(events) == 1
    assert json.loads(events[0])["mode"] == "answer"

    # The answer is now on record, so the same card can never be independent
    # evidence again — even when the answer typed in is right.
    result = _submit(store, point.id, cloze, cloze["answer"])
    assert result["verdict"] == "correct"
    assert result["assisted"] is True
    assert result["assistance"] == "answer"
    assert result["independent"] is False
    assert result["mastery_evidence"] is False


def test_hint_reveal_returns_a_nudge_and_still_marks_the_card_assisted(stack) -> None:
    store, _, material, point = stack
    practice = _internal(store, point.id)
    cloze = next(item for item in practice["items"] if item["kind"] == "cloze")

    revealed = store.reveal_item(
        "course-1",
        point.id,
        {
            "item_id": cloze["item_id"],
            "material_id": material.id,
            "version": material.version,
            "mode": "hint",
        },
    )

    assert "answer" not in revealed
    assert revealed["hint"]["first"] == cloze["answer"][:1]
    assert revealed["hint"]["length"] == len(" ".join(cloze["answer"].split()))

    result = _submit(store, point.id, cloze, cloze["answer"])
    assert result["assistance"] == "hint"
    assert result["independent"] is False


def test_an_attempt_id_replays_its_first_receipt_instead_of_double_counting(stack) -> None:
    store, _, _, point = stack
    practice = _internal(store, point.id)
    cloze = next(item for item in practice["items"] if item["kind"] == "cloze")

    first = _submit(store, point.id, cloze, cloze["answer"], attempt_id="attempt-1")
    second = _submit(store, point.id, cloze, "different", attempt_id="attempt-1")

    assert first["replayed"] is False
    assert second["replayed"] is True
    assert second["verdict"] == first["verdict"]
    assert len(store.list_attempts("course-1", point.id)) == 1


def test_a_submission_without_a_version_is_stale_not_unversioned(stack) -> None:
    store, _, _, point = stack
    practice = _internal(store, point.id)
    cloze = next(item for item in practice["items"] if item["kind"] == "cloze")

    with pytest.raises(PracticeError) as caught:
        store.record_attempt(
            "course-1",
            point.id,
            {"item_id": cloze["item_id"], "answer": cloze["answer"]},
        )

    assert caught.value.code == "stale_item"


def test_a_review_grades_the_queued_answer_without_rewriting_history(stack) -> None:
    store, materials, material, point = stack
    practice = _internal(store, point.id)
    recall = next(item for item in practice["items"] if item["kind"] == "recall")

    queued = _submit(store, point.id, recall, "my own words")
    assert queued["verdict"] == "needs_review"

    reviewed = store.record_review(
        "course-1",
        point.id,
        {"item_id": recall["item_id"], "verdict": "correct", "review_id": "rev-1"},
    )

    assert reviewed["verdict"] == "correct"
    assert reviewed["review"] is True
    assert reviewed["review_id"] == "rev-1"
    assert reviewed["mastery_evidence"] is True
    assert reviewed["supersedes"] == {
        "item_id": recall["item_id"],
        "attempt_at": queued["attempt_at"],
    }
    rows = store.list_attempts("course-1", point.id)
    assert len(rows) == 2
    assert rows[0]["verdict"] == "needs_review"
    assert rows[1]["review"] is True
    # The review keeps the student's own answer on record instead of losing it.
    assert rows[1]["answer"] == "my own words"


def test_a_review_id_replays_its_first_receipt(stack) -> None:
    store, _, _, point = stack
    practice = _internal(store, point.id)
    recall = next(item for item in practice["items"] if item["kind"] == "recall")
    _submit(store, point.id, recall, "my own words")

    first = store.record_review(
        "course-1",
        point.id,
        {"item_id": recall["item_id"], "verdict": "incorrect", "review_id": "rev-9"},
    )
    second = store.record_review(
        "course-1",
        point.id,
        {"item_id": recall["item_id"], "verdict": "correct", "review_id": "rev-9"},
    )

    assert first["replayed"] is False
    assert second["replayed"] is True
    assert second["verdict"] == "incorrect"
    assert len(store.list_attempts("course-1", point.id)) == 2


def test_review_keeps_assistance_from_the_original_attempt(stack) -> None:
    store, _, material, point = stack
    recall = next(item for item in _internal(store, point.id)["items"] if item["kind"] == "recall")
    store.reveal_item(
        "course-1",
        point.id,
        {
            "item_id": recall["item_id"],
            "material_id": material.id,
            "version": material.version,
        },
    )
    _submit(store, point.id, recall, "An explanation after seeing the answer")
    reviewed = store.record_review(
        "course-1", point.id, {"item_id": recall["item_id"], "verdict": "correct"}
    )
    assert (reviewed["assistance"], reviewed["independent"], reviewed["mastery_evidence"]) == (
        "answer",
        False,
        False,
    )


def test_course_practice_is_scoped_even_when_restored_course_ids_are_equal(as_user):
    from deeptutor.services.course_practice import get_course_practice_store
    from deeptutor.services.courses import CourseService
    from deeptutor.services.workspace import ContentWorkspaceService
    from deeptutor.services.workspace.context import workspace_context

    with as_user("practice-scope", role="admin"):
        first_store = get_course_practice_store()
        source_course = CourseService().create(name="Measurement", subject_family="stem")
        first_store._append_event(
            first_store.attempts_file(source_course.id), {"point_id": "primary"}
        )
        workspace_id = ContentWorkspaceService().create_workspace("Restored course")["workspace_id"]
        with workspace_context(workspace_id):
            restored = CourseService()
            restored._save([source_course])
            assert restored.get(source_course.id).id == source_course.id
            alternate = get_course_practice_store()
            assert alternate.root != first_store.root
            assert alternate.list_attempts(source_course.id) == []
            alternate._append_event(
                alternate.attempts_file(source_course.id), {"point_id": "alternate"}
            )
        assert get_course_practice_store() is first_store
        assert first_store.list_attempts(source_course.id) == [{"point_id": "primary"}]


def test_stem_quantity_card_uses_the_whole_decimal_and_checks_equivalent_units(
    tmp_path, monkeypatch
):
    from dataclasses import replace

    from deeptutor.services import courses
    from deeptutor.services.course_materials.types import quote_digest

    course_registry = courses.CourseService(root=tmp_path / "courses")
    monkeypatch.setattr(courses, "get_course_service", lambda: course_registry)
    course = course_registry.create(name="Measurement", subject_family="stem")
    materials = CourseMaterialService(root=tmp_path / "course-materials")
    material = materials.import_material(
        course.id,
        filename="measurement.txt",
        background=False,
        data=(
            "Distance = 3.5 m.\nWidth = 1.20 ± 0.05 m.\n"
            "Measure the fixed path between the reference point and the moving object.\n"
        ).encode(),
    )
    point = next(p for p in material.knowledge_points if p.evidence[0].quote.startswith("Distance"))
    store = CoursePracticeStore(root=tmp_path / "course-practice", material_service=materials)
    practice = store.build_practice_set(course.id, point.id)
    assert len(practice["items"]) == 1
    card = practice["items"][0]
    assert card["kind"] == "numeric"
    assert card["requires_unit"] is True
    assert "numeric_spec" not in card and "answer" not in card
    assert "3.5" not in card["prompt"] and "quote" not in card["citation"]
    bound = {"item_id": card["item_id"], "material_id": material.id, "version": material.version}
    correct = store.record_attempt(
        course.id, point.id, {**bound, "answer": "350 cm", "attempt_id": "one"}
    )
    assert (correct["verdict"], correct["expected"], correct["mastery_evidence"]) == (
        "correct",
        "3.5 m",
        True,
    )
    assert correct["verification"]["status"] == "verified"
    incompatible = store.record_attempt(
        course.id, point.id, {**bound, "answer": "3.5 s", "attempt_id": "wrong"}
    )
    assert (incompatible["verdict"], incompatible["mistake_reason"]) == ("incorrect", "unit")
    missing = store.record_attempt(course.id, point.id, {**bound, "answer": "3.5"})
    assert (missing["verdict"], missing["verification"]["status"]) == ("needs_review", "unverified")
    earlier = store.list_attempts(course.id, point.id)
    redo_request = {**bound, "answer": "350 cm", "attempt_id": "redo", "retry_of": "wrong"}
    redo = store.record_attempt(course.id, point.id, redo_request)
    replay = store.record_attempt(course.id, point.id, redo_request)
    assert (redo["verdict"], redo["assisted"], redo["mastery_evidence"]) == ("correct", True, False)
    assert replay == {**redo, "replayed": True}
    history = store.list_attempts(course.id, point.id)
    assert history[:-1] == earlier
    assert history[-1]["retry_of"] == "wrong"

    tolerance_point = next(
        p for p in material.knowledge_points if p.evidence[0].quote.startswith("Width")
    )
    tolerance_card = store.build_practice_set(course.id, tolerance_point.id)["items"][0]
    assert tolerance_card["tolerance"] == "0.05 m"
    assert "1.20" not in tolerance_card["prompt"] and "quote" not in tolerance_card["citation"]
    tolerance_bound = {**bound, "item_id": tolerance_card["item_id"]}
    boundary = store.record_attempt(
        course.id, tolerance_point.id, {**tolerance_bound, "answer": "125 cm"}
    )
    too_large = store.record_attempt(
        course.id, tolerance_point.id, {**tolerance_bound, "answer": "126 cm"}
    )
    assert (boundary["verdict"], too_large["verdict"]) == ("correct", "incorrect")

    # An old parser split decimal periods. It must not acquire a false key
    # when the existing point is read by the new runtime before re-parsing.
    prior = point.evidence[0]
    old_quote = "Distance = 3."
    point.evidence[0] = replace(
        prior,
        end=prior.start + len(old_quote),
        quote=old_quote,
        quote_hash=quote_digest(old_quote),
    )
    materials._dump(course.id, [material])
    legacy = store.build_practice_set(course.id, point.id)
    assert all(item["kind"] != "numeric" for item in legacy["items"])


def test_only_a_needs_review_attempt_can_be_reviewed(stack) -> None:
    store, _, _, point = stack
    practice = _internal(store, point.id)
    cloze = next(item for item in practice["items"] if item["kind"] == "cloze")
    recall = next(item for item in practice["items"] if item["kind"] == "recall")
    _submit(store, point.id, cloze, cloze["answer"])
    _submit(store, point.id, recall, "my own words")
    # First review resolves the card; a second verdict on the same row is not a
    # different attempt — the queue is gone.
    store.record_review("course-1", point.id, {"item_id": recall["item_id"], "verdict": "correct"})

    with pytest.raises(PracticeError) as graded:
        store.record_review(
            "course-1", point.id, {"item_id": cloze["item_id"], "verdict": "correct"}
        )
    assert graded.value.code == "invalid_review"

    with pytest.raises(PracticeError) as twice:
        store.record_review(
            "course-1", point.id, {"item_id": recall["item_id"], "verdict": "incorrect"}
        )
    assert twice.value.code == "invalid_review"

    with pytest.raises(PracticeError) as bogus:
        store.record_review(
            "course-1", point.id, {"item_id": recall["item_id"], "verdict": "kinda-right"}
        )
    assert bogus.value.code == "invalid_review"

    with pytest.raises(PracticeError) as missing:
        store.record_review(
            "course-1", point.id, {"item_id": "pi_000000000000", "verdict": "correct"}
        )
    assert missing.value.code == "unknown_attempt"

    with pytest.raises(PracticeError) as missing_point:
        store.record_review(
            "course-1", "kp_000000000000", {"item_id": recall["item_id"], "verdict": "correct"}
        )
    assert missing_point.value.code == "unknown_point"


def test_replacing_the_original_in_place_invalidates_the_old_cards(stack) -> None:
    """Same material id, same point id, new text: the old card must not grade.

    This is the regression the audit found: a re-upload keeps the ids, so an
    id-only check would accept an answer to a passage that no longer exists.
    """
    store, materials, material, _ = stack
    # This point's id is derived from its first clause; changing the second
    # clause keeps the id while replacing the quoted evidence.
    old_point = next(
        item for item in material.knowledge_points if "循环直到" in item.evidence[0].quote
    )
    old_practice = _internal(store, old_point.id)
    old_cloze = next(item for item in old_practice["items"] if item["kind"] == "cloze")
    old_recall = next(item for item in old_practice["items"] if item["kind"] == "recall")
    _submit(store, old_point.id, old_recall, "My understanding of the original material")
    old_version = material.version

    changed = PAGE_ONE.replace("循环直到left大于right", "循环直到left不小于right")
    assert changed != PAGE_ONE
    replaced = materials.replace_original(
        "course-1",
        material.id,
        filename="lecture.pdf",
        data=_pdf([changed, PAGE_TWO]),
        background=False,
    )
    assert replaced.id == material.id
    assert replaced.version != old_version
    kept = next(item for item in replaced.knowledge_points if item.id == old_point.id)
    assert "不小于" in kept.evidence[0].quote

    with pytest.raises(PracticeError) as caught:
        store.record_attempt(
            "course-1",
            old_point.id,
            {
                "item_id": old_cloze["item_id"],
                "answer": old_cloze["answer"],
                "material_id": material.id,
                "version": old_version,
            },
        )
    assert caught.value.code == "stale_item"
    with pytest.raises(PracticeError) as caught:
        store.record_review(
            "course-1", old_point.id, {"item_id": old_recall["item_id"], "verdict": "correct"}
        )
    assert caught.value.code == "stale_item"

    fresh = store.build_practice_set("course-1", old_point.id)
    assert fresh["source"]["version"] == replaced.version
    fresh_internal = _internal(store, old_point.id)
    fresh_cloze = next(item for item in fresh_internal["items"] if item["kind"] == "cloze")
    accepted = store.record_attempt(
        "course-1",
        old_point.id,
        {
            "item_id": fresh_cloze["item_id"],
            "answer": fresh_cloze["answer"],
            "material_id": replaced.id,
            "version": replaced.version,
        },
    )
    assert accepted["verdict"] == "correct"
    assert accepted["mastery_evidence"] is True
    assert accepted["version"] == replaced.version
