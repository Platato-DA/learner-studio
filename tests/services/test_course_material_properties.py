"""Shrinkable regressions for source reading, citation gates, and study outputs."""

from __future__ import annotations

import asyncio
from pathlib import Path
from string import ascii_letters
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import NAMESPACE_URL, uuid4, uuid5

from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
import pytest

from deeptutor.capabilities.study_library import StudyLibraryCapability
from deeptutor.runtime.stream_bus import StreamBus
from deeptutor.services.course_materials import CourseMaterialService
from deeptutor.services.course_materials.analyze import build_analysis, classify_pages
from deeptutor.services.course_materials.extract import ExtractedPage, ExtractionResult
from deeptutor.services.course_materials.grounding import Passage, review_answer
from deeptutor.services.course_materials.service import (
    MAX_MATERIAL_BYTES,
    MaterialRejectedError,
    _safe_filename,
    _validated_upload,
)
from deeptutor.services.course_materials.types import PAGE_AVAILABLE
from tests.api import test_study_library
from tests.api.test_study_library import _admin, _as, _build_app, _seed_qa_course

isolated = test_study_library.isolated
_NO_HEALTH_WARNING = [HealthCheck.function_scoped_fixture]
WORDS = st.text(alphabet=ascii_letters + "公式独立性条件概率微积分｜＝：", min_size=3, max_size=32)


@given(st.lists(WORDS, min_size=1, max_size=12))
def test_p1_knowledge_point_count_never_demotes_a_page(lines):
    extraction = ExtractionResult(
        pages=[
            ExtractedPage(i, f"条件概率 P(A|B)=P(AB)/P(B)；{line * 10}")
            for i, line in enumerate(lines, 1)
        ],
        total_pages=len(lines),
        parser="text",
    )
    before = classify_pages(extraction)
    after, *_ = build_analysis(
        material_id="mat", material_version="v", extraction=extraction, units=[]
    )
    for original, indexed in zip(before, after, strict=True):
        if original.status == PAGE_AVAILABLE:
            assert indexed.status == PAGE_AVAILABLE


@given(
    st.text(alphabet=ascii_letters + "课程笔记📚：。 ", min_size=1, max_size=300),
    st.sampled_from([".pdf", ".pptx", ".docx", ".md", ".txt", ".png", ".jpeg", ".webp"]),
    st.integers(min_value=-3, max_value=3),
)
def test_p1_filename_and_upload_boundary(stem, suffix, delta):
    safe = _safe_filename("course-" + stem + suffix)
    assert safe.endswith(suffix) and len(safe) <= 180
    if delta > 0:
        with pytest.raises(MaterialRejectedError) as rejected:
            _validated_upload(safe, MAX_MATERIAL_BYTES + delta, require_filename=True)
        assert rejected.value.code == "file_too_large"
    else:
        assert (
            _validated_upload(safe, MAX_MATERIAL_BYTES + delta, require_filename=True)[1] == suffix
        )


@settings(max_examples=25, deadline=None)
@given(st.sampled_from(["独立性", "贝叶斯", "ph", "P(A|B)", "Fourier"]), WORDS, st.integers(0, 420))
def test_p1_p8_stored_pages_remain_fullyphrase_searchable_with_no_points(topic, text, padding):
    with TemporaryDirectory() as folder:
        service = CourseMaterialService(root=Path(folder), reconcile=False)
        content = " " + "背景" * padding + "\n" + topic + " " + text + "\n"
        parsed = service.import_material(
            "course", filename="旧笔记.md", data=content.encode(), background=False
        )
        parsed.knowledge_points = []
        service._save(parsed)
        result = service.search("course", topic)
        row = next(hit for hit in result["passages"] if topic in hit["quote"])
        assert row["point_id"].startswith("pg_")
        evidence = service.read_evidence(
            "course", row["point_id"], material_id=parsed.id, version=parsed.version
        )
        assert (
            evidence["quote"] == row["quote"]
            and not evidence["stale"]
            and evidence["page"] == row["page"]
        )
        # A different edition can never pass the same citation validation.
        assert service.read_evidence(
            "course", row["point_id"], material_id=parsed.id, version="wrong"
        )["stale"]


@given(st.integers(2, 999), st.sampled_from(["unknown", "stale", "changed_number", "verified"]))
def test_p2_unverified_numeric_assertions_are_not_published(value, action):
    passage = Passage("p", "m", "lesson.md", "v", 1, "page", "数量", f"样本总数为 {value}。", 1)
    quantity = value * 10 if action == "changed_number" else value
    marker = "p" if action != "unknown" else "another"
    decision = review_answer(
        f"样本总数为 {quantity}。[[kp:{marker}]]",
        {"p": passage},
        current_versions={"m": "v2" if action == "stale" else "v"},
    )
    assert bool(decision.text) == (action == "verified")
    if decision.text:
        assert decision.citations[0].quote == passage.quote


@given(WORDS, st.booleans())
def test_p2_library_gap_has_an_incomplete_structured_result(question, readable):
    from deeptutor.core.stream import StreamEventType

    stream = StreamBus()
    receipt = {
        "scope": {"included": [], "excluded": []},
        "passages": [],
        "searched": [{"key": "read"}] if readable else [],
        "gaps": ["no_evidence"],
    }
    context = SimpleNamespace(
        metadata={"study_library_id": "course:test"},
        language="zh",
        config_overrides={},
        user_message=question,
        conversation_history=[],
    )

    async def run():
        with patch("deeptutor.services.study_retrieval.retrieve", AsyncMock(return_value=receipt)):
            await StudyLibraryCapability().run(context, stream)

    asyncio.run(run())
    result = next(event for event in stream._history if event.type == StreamEventType.RESULT)
    assert result.metadata["completed"] is False
    assert result.metadata["outcome_kind"] == ("no_evidence" if readable else "material_unreadable")


@pytest.fixture
def note_library(isolated):
    admin = _admin()
    course, _, _ = _seed_qa_course(admin)
    return admin, f"/api/study-libraries/course:{course.id}"


@settings(max_examples=12, suppress_health_check=_NO_HEALTH_WARNING, deadline=None)
@given(WORDS, st.lists(WORDS, min_size=1, max_size=4))
def test_p8_manual_note_write_replay_and_body_roundtrip(note_library, title, paragraphs):
    admin, path = note_library
    body = "\n\n".join(paragraphs)
    with TestClient(_build_app(admin)) as client:
        request = {
            "request_id": str(uuid5(NAMESPACE_URL, repr((title, body)))),
            "title": title,
            "body": body,
        }
        response = client.post(path + "/outputs/notes", json=request)
        assert response.status_code == 200, response.text
        assert client.post(path + "/outputs/notes", json=request).json() == response.json()
        assert (
            client.post(
                path + "/outputs/notes", json={**request, "body": body + "修订"}
            ).status_code
            == 409
        )
        rows = client.get(path + "/notes").json()["records"]
        assert [row["output"] for row in rows if row["id"] == response.json()["record_id"]] == [
            body
        ]


@settings(max_examples=8, suppress_health_check=_NO_HEALTH_WARNING, deadline=None)
@given(
    st.one_of(
        st.text(alphabet="abc{[", min_size=1, max_size=20),
        st.sampled_from(['{"items":3}', '{"items":false}', "[]", '{"items":[{}]}']),
    )
)
def test_p8_model_format_failure_leaves_no_note(note_library, malformed):
    admin, base = note_library
    with (
        _as(admin),
        TestClient(_build_app(admin)) as client,
        patch(
            "deeptutor.services.study_outputs.activate_llm_selection",
            return_value=(SimpleNamespace(model="test"), None),
        ),
        patch("deeptutor.services.study_outputs.complete", AsyncMock(return_value=malformed)),
    ):
        reply = client.post(base + "/outputs/notes/generate", json={"request_id": str(uuid4())})
        assert reply.status_code == 200, reply.text
        assert reply.json()["reason_code"] in {"invalid_model_response", "unverified_answer"}
        assert client.get(base + "/notes").json()["records"] == []


def test_generated_note_reopens_the_exact_material_and_replays_without_a_second_call(note_library):
    admin, base = note_library
    complete = AsyncMock(
        return_value='{"title":"复习笔记","items":[{"text":"复习阵列","ev":"ev1"}]}'
    )
    with (
        TestClient(_build_app(admin)) as client,
        patch(
            "deeptutor.services.study_outputs.activate_llm_selection",
            return_value=(SimpleNamespace(model="local"), None),
        ),
        patch("deeptutor.services.study_outputs.complete", complete),
    ):
        payload = {"language": "zh", "request_id": str(uuid4())}
        success = client.post(base + "/outputs/notes/generate", json=payload)
        assert success.status_code == 200, success.text
        assert success.json()["status"] == "ready"
        assert client.post(base + "/outputs/notes/generate", json=payload).json() == success.json()
        assert complete.await_count == 1
        (note,) = client.get(base + "/notes").json()["records"]
        (card,) = note["citations"]
        assert card["page"] > 0 and card["quote"] in note["output"]
        assert card["point_id"] and card["material_id"] and card["version"]


@given(WORDS, WORDS, st.sampled_from(["否定", "换主语"]))
def test_p2_same_locator_does_not_certify_a_changed_subject_or_negation(subject, object_, mutation):
    quote = f"{subject} 必须保存在 {object_}。"
    claim = (
        f"{subject} 不必保存在 {object_}。"
        if mutation == "否定"
        else f"另一个{subject} 必须保存在 {object_}。"
    )
    source = Passage("p", "m", "课件.md", "v", 1, "page", "原文", quote, 1.0)
    reviewed = review_answer(claim + "[[kp:p]]", {"p": source}, current_versions={"m": "v"})
    assert claim not in reviewed.text
    assert reviewed.text == "> " + quote
    assert reviewed.checks[0].reason == "source_excerpt"


@settings(max_examples=10, deadline=None)
@given(
    st.sampled_from([("PNG", ".png"), ("JPEG", ".jpg"), ("JPEG", ".jpeg"), ("WEBP", ".webp")]),
    st.integers(12, 180),
    st.integers(12, 180),
)
def test_p1_image_waits_for_consent_then_uses_one_versioned_visual_call(
    format_suffix, width, height
):
    import io

    from PIL import Image

    from deeptutor.services.course_materials import MaterialConflictError

    image_format, suffix = format_suffix
    image = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(image, format=image_format)
    complete = AsyncMock(return_value="条件概率公式 P(A|B)=P(AB)/P(B)，其中 P(B)>0。")
    config = SimpleNamespace(model="gpt-4o", provider_name="openai", binding="openai")
    with (
        TemporaryDirectory() as folder,
        patch(
            "deeptutor.services.course_materials.service._confirmed_vision_config",
            return_value=config,
        ),
        patch("deeptutor.services.llm.factory.complete_with_config", complete),
    ):
        service = CourseMaterialService(root=Path(folder), reconcile=False)
        material = service.import_material(
            "course", filename="camera" + suffix, data=image.getvalue(), background=False
        )
        assert (material.status, material.reason) == ("awaiting_vision", "vision_consent_required")
        assert service.get_job("course", material.id).state == "awaiting_vision"
        assert (
            service.read_original("course", material.id, version=material.version)[1]
            == image.getvalue()
        )
        assert not service.search("course", "概率")["passages"]
        with pytest.raises(MaterialConflictError):
            service.retry(
                "course", material.id, background=False, use_vision=True, version="different"
            )
        with patch("deeptutor.services.llm.supports_vision", return_value=False):
            refused = service.retry(
                "course",
                material.id,
                background=False,
                use_vision=True,
                version=material.version,
                vision_recipient="a" * 64,
            )
            assert (refused.status, refused.reason) == ("awaiting_vision", "vision_model_required")
        complete.assert_not_awaited()
        ready = service.retry(
            "course",
            material.id,
            background=False,
            use_vision=True,
            version=material.version,
            vision_recipient="a" * 64,
        )
        assert ready.status == "ready", ready.reason
        assert service.page_text("course", ready.id, 1)["page"]["text"] == complete.return_value
        complete.assert_awaited_once()
        assert (
            complete.await_args.kwargs["image_filename"] == "page.jpg"
            and complete.await_args.kwargs["single_request"]
        )


@settings(max_examples=10, suppress_health_check=_NO_HEALTH_WARNING, deadline=None)
@given(
    st.sampled_from(["quizzes", "mindmaps"]),
    st.one_of(st.integers(), st.booleans(), st.dictionaries(WORDS, st.integers(), max_size=2)),
)
def test_p8_malformed_model_collections_do_not_write_an_output(note_library, endpoint, malformed):
    import json

    admin, base = note_library
    invalid = (
        {
            "items": [
                {
                    "kind": "choice",
                    "prompt": "Which?",
                    "options": malformed,
                    "answer": "one",
                    "ev": 1,
                }
            ]
        }
        if endpoint == "quizzes"
        else {"title": "Tree", "children": malformed, "ev": 1}
    )
    with (
        TestClient(_build_app(admin)) as client,
        patch(
            "deeptutor.services.study_outputs.activate_llm_selection",
            return_value=(SimpleNamespace(model="test"), None),
        ),
        patch(
            "deeptutor.services.study_outputs.complete", AsyncMock(return_value=json.dumps(invalid))
        ),
    ):
        response = client.post(base + "/" + endpoint, json={})
        assert response.status_code == 200, response.text
        assert response.json()["reason_code"] == "unverified_answer"
        assert "id" not in response.json()
        assert client.get(base + "/" + endpoint).json()[endpoint] == []


def test_p1_nested_slides_preserve_group_text_chart_labels_values_and_speaker_notes(tmp_path):
    import io

    from pptx import Presentation
    from pptx.chart.data import CategoryChartData
    from pptx.enum.chart import XL_CHART_TYPE
    from pptx.util import Inches

    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    group = slide.shapes.add_group_shape()
    for _ in range(5):
        group = group.shapes.add_group_shape()
    group.shapes.add_textbox(0, 0, Inches(3), Inches(1)).text = "Grouped annotation"
    data = CategoryChartData()
    data.categories = ["Experimental cohort", "Control cohort"]
    data.add_series("Pressure", [81, 47])
    slide.shapes.add_chart(XL_CHART_TYPE.COLUMN_CLUSTERED, 0, 0, Inches(4), Inches(3), data)
    slide.notes_slide.notes_text_frame.text = "Speaker notes explain the pressure measurement."
    output = io.BytesIO()
    deck.save(output)
    service = CourseMaterialService(root=tmp_path, reconcile=False)
    parsed = service.import_material(
        "course", filename="nested.pptx", data=output.getvalue(), background=False
    )
    assert parsed.status == "ready", parsed.reason
    text = service.get_pages("course", parsed.id)[0].text
    for phrase in (
        "Grouped annotation",
        "Experimental cohort 81",
        "Control cohort 47",
        "Speaker notes",
    ):
        assert phrase in text
        assert any(phrase in row["quote"] for row in service.search("course", phrase)["passages"])


@settings(max_examples=12, deadline=None)
@given(WORDS, st.sampled_from(["file_changed", "page_changed", "none"]), st.booleans())
def test_p2_course_gate_reopens_the_issued_quote_before_release(text, mutation, after_preview):
    import json

    from deeptutor.services.course_materials.answer_gate import CourseAnswerGate

    with TemporaryDirectory() as folder:
        service = CourseMaterialService(root=Path(folder), reconcile=False)
        quote = "The controlled measurement records " + text + "."
        material = service.import_material(
            "course", filename="lesson.txt", data=quote.encode(), background=False
        )
        row = service.search("course", "controlled measurement")["passages"][0]
        gate = CourseAnswerGate(
            "course",
            versions=lambda: service.citation_versions("course"),
            verify_passage=lambda p: service.verifies_passage("course", p),
        )
        gate.record_sources([{**row, "snippet": row["quote"]}])
        draft = row["quote"] + "[[kp:" + row["point_id"] + "]]"
        if after_preview:
            assert gate.review(draft).citations
        if mutation == "file_changed":
            service._original_path("course", material.id, material.filename).write_text(
                "Other bytes"
            )
        elif mutation == "page_changed":
            path = service._pages_file("course", material.id)
            store = json.loads(path.read_text())
            store["pages"][0]["text"] = "Changed transcription."
            path.write_text(json.dumps(store))
        decision = gate.review(draft, final=after_preview)
        assert bool(decision.citations) == (mutation == "none")
        assert bool(decision.text) == (mutation == "none")


@given(st.text(alphabet=ascii_letters, min_size=1, max_size=14), st.integers(30, 9999))
def test_p2_a_course_identifier_is_not_a_quantity(label, value):
    from deeptutor.services.course_materials.grounding import numeric_claims_supported

    assert numeric_claims_supported(f"平均数是 16。记录 {label}{value}", ["平均数是 16。"])
    assert not numeric_claims_supported(f"平均数是 {value}。", ["平均数是 16。"])


def test_p2_verbatim_distinguishes_changed_word_boundaries():
    from deeptutor.services.course_materials.grounding import source_wording

    quote = "Nowhere is forbidden."
    assert source_wording(quote, [quote]) == (quote, "verbatim")
    change = "Now here is forbidden."
    assert source_wording(change, [quote])[1] != "verbatim"


@pytest.mark.parametrize(
    ("endpoint", "payload"),
    [
        (
            "outputs/notes/generate",
            {"title": "Notes", "items": [{"text": "Review the passage.", "ev": 1}]},
        ),
        (
            "quizzes",
            {
                "items": [
                    {"kind": "short", "prompt": "Name a condition.", "answer": "Sorted", "ev": 1}
                ]
            },
        ),
        ("mindmaps", {"title": "Course", "children": [{"title": "Review source", "ev": 1}]}),
    ],
)
def test_p8_a_readable_source_with_zero_points_supports_each_output(
    note_library, endpoint, payload
):
    import json

    from deeptutor.services.course_materials import get_course_material_service

    admin, base = note_library
    course = base.rsplit(":", 1)[1]
    with _as(admin):
        service = get_course_material_service()
        materials = service.list_materials(course)
        for material in materials:
            material.knowledge_points = []
            service._save(material)
    with (
        TestClient(_build_app(admin)) as client,
        patch(
            "deeptutor.services.study_outputs.activate_llm_selection",
            return_value=(SimpleNamespace(model="test"), None),
        ),
        patch(
            "deeptutor.services.study_outputs.complete", AsyncMock(return_value=json.dumps(payload))
        ),
    ):
        request = {"request_id": str(uuid4())} if endpoint.startswith("outputs/") else {}
        response = client.post(base + "/" + endpoint, json=request)
        assert response.status_code == 200, response.text
        result = response.json()
        assert result["status"] == "ready"
        if endpoint == "quizzes":
            card = client.get(base + "/quizzes/" + result["id"]).json()["items"][0]["citation"]
        elif endpoint == "mindmaps":
            card = client.get(base + "/mindmaps/" + result["id"]).json()["tree"]["children"][0][
                "citation"
            ]
        else:
            card = client.get(base + "/notes").json()["records"][0]["citations"][0]
        assert card["point_id"].startswith("pg_")
        page = client.get(
            base + "/locate",
            params={key: card[key] for key in ("material_id", "point_id", "version")}
            | {"source": card["source_key"]},
        )
        located = page.json()
        assert located["status"] == "ok" and located["citation"]["quote"] == card["quote"]


def test_p2_low_confidence_transcripts_are_unreadable_for_both_course_and_library(note_library):
    from deeptutor.services.course_materials import get_course_material_service

    admin, base = note_library
    course = base.rsplit(":", 1)[1]
    with _as(admin):
        service = get_course_material_service()
        for material in service.list_materials(course):
            pages = service.get_pages(course, material.id)
            for page in pages:
                page.status = "partial"
                page.reason = "ocr_low_confidence"
            service._write_pages(material, pages)
            service._save(material)
        found = service.search(course, "sorted")
        assert found["passages"] == [] and found["materials_searched"] == []
    with TestClient(_build_app(admin)) as client:
        result = client.post(base + "/retrieve", json={"question": "sorted"}).json()
        assert result["passages"] == [] and result["searched"] == []
        assert {row["reason"] for row in result["skipped"]} == {"unreadable"}


def test_library_view_carries_the_photo_authorization_reason(note_library):
    import io

    from PIL import Image

    from deeptutor.services.course_materials import get_course_material_service

    admin, base = note_library
    course = base.rsplit(":", 1)[1]
    image = io.BytesIO()
    Image.new("RGB", (2, 2), "white").save(image, format="PNG")
    with _as(admin):
        service = get_course_material_service()
        material = service.import_material(
            course, filename="photo.png", data=image.getvalue(), background=False
        )
    with TestClient(_build_app(admin)) as client:
        rows = client.get(base).json()["sources"]
        row = next(row for row in rows if row["ref_id"] == material.id)
        assert row["detail"]["status"] == "awaiting_vision"
        assert row["detail"]["reason"] == "vision_consent_required"
        assert row["ref"]["version"] == material.version and not row["qa_ready"]


@given(
    st.sampled_from(["冰面", "木板", "塑料板"]),
    st.sampled_from(["红色外套", "绿色围巾", "紫色帽子"]),
    st.sampled_from(["课文要求上课时必须穿", "教材规定返校当天穿", "本书表示进教室时穿"]),
    st.booleans(),
)
def test_p2_disjoint_dress_rule_does_not_borrow_a_verified_physics_passage(
    surface, clothing, lead, inline
):
    quote = f"{surface}的摩擦力会影响小车停止的距离。"
    false = f"{lead}{clothing}。"
    interpretation = f"{surface}的摩擦力会改变小车滑行的距离。"
    source = Passage("p", "m", "物理.pdf", "v", 1, "page", "小车", quote, 1)
    bound = {source.point_id: source}
    if inline:
        # An exact first sentence must not lend its terms to the following claim.
        decision = review_answer(f"{quote}{false} [[kp:p]]", bound)
        assert decision.text == "" and not decision.citations
        assert [c.reason for c in decision.checks] == ["unrelated_claim"]
    else:
        decision = review_answer(
            f"{quote} [[kp:p]]\n\n{false} [[kp:p]]\n\n{interpretation} [[kp:p]]", bound
        )
        assert false not in decision.text and not decision.ok
        assert [c.kind for c in decision.checks] == ["grounded", "unsupported", "interpretation"]
        assert [r["basis"] for r in decision.answer_segments] == [
            "verbatim",
            "model_interpretation",
        ]
        assert [r["text"] for r in decision.answer_segments] == [quote, interpretation]
        assert decision.cited == ["p"]
        assert decision.content_metadata["course_grounding"] == "source_anchored"


@given(
    st.sampled_from(["pupils", "visitors", "teachers"]),
    st.sampled_from(["scarves", "sneakers", "blazers"]),
)
def test_p2_unrelated_english_claim_is_refused_while_cross_script_explanation_is_distinct(
    subject, item
):
    quote = "Friction changes the distance a cart travels before it stops."
    source = Passage("p", "m", "cart.pdf", "v", 1, "page", "Friction", quote, 1)
    wrong = f"The {subject} must wear green {item} today."
    decision = review_answer(wrong + " [[kp:p]]", {"p": source})
    assert not decision.text and not decision.citations
    assert decision.checks[0].reason == "unrelated_claim"
    translation = "摩擦力会影响小车停下前滑行的距离。"
    translated = review_answer(translation + " [[kp:p]]", {"p": source})
    assert translated.text == translation and translated.citations[0].quote == quote
    assert translated.answer_segments[0]["basis"] == "model_interpretation"


@pytest.mark.parametrize("worker_outcome", ["ready", "failed"])
def test_p1_same_original_keeps_its_verified_pages_through_queued_running_and_failed_rereads(
    isolated, worker_outcome
):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from deeptutor.services.course_materials import get_course_material_service
    from deeptutor.services.course_materials import service as parser
    from deeptutor.services.course_materials.extract import MaterialExtractionError
    from deeptutor.services.courses import get_course_service
    from deeptutor.services.study_library import _material_entry
    from tests.api.test_study_library import _import_pdf

    admin = _admin()
    quote = "冰面的摩擦力会影响小车停止的距离。"
    with _as(admin):
        course = get_course_service().create(name="同版重读")
        material = _import_pdf(admin, course.id, "小车笔记.pdf", quote)
        service = get_course_material_service()
        original = parser.extract_original
        started, release = Event(), Event()

        def assert_retained(status):
            row = service.get_material(course.id, material.id)
            assert row.status == status and row.version == material.version
            results = service.search(course.id, "摩擦力")
            hit = next(r for r in results["passages"] if r["page"] == 1)
            assert hit["version"] == material.version and quote in hit["quote"]
            reopened = service.read_evidence(
                course.id, hit["point_id"], material_id=row.id, version=row.version
            )
            assert reopened["quote"] == hit["quote"] and not reopened["stale"]
            assert _material_entry(course.id, row)["qa_ready"]
            return hit["point_id"]

        def blocked(*args, **kwargs):
            started.set()
            assert release.wait(10)
            if worker_outcome == "failed":
                raise MaterialExtractionError("time_budget")
            return original(*args, **kwargs)

        with patch.object(service, "_spawn"):
            service.retry(course.id, material.id, version=material.version)
        anchor = assert_retained("queued")
        with (
            patch.object(parser, "extract_original", blocked),
            ThreadPoolExecutor(max_workers=1) as pool,
        ):
            from contextvars import copy_context

            pending = pool.submit(copy_context().run, service.process, course.id, material.id)
            try:
                assert started.wait(10)
                assert assert_retained("parsing") == anchor
            finally:
                release.set()
            assert pending.result(10).status == worker_outcome
        assert assert_retained(worker_outcome) == anchor

        # A fresh version has no right to the retired version's text or anchors.
        with patch.object(service, "_spawn"):
            replacement = service.replace_original(
                course.id,
                material.id,
                filename="新内容.txt",
                data="新原文说明云层的高度。".encode(),
                expected_version=material.version,
            )
        assert replacement.status == "queued" and replacement.version != material.version
        assert not _material_entry(course.id, replacement)["qa_ready"]
        assert not service.search(course.id, "摩擦力")["passages"]


@given(
    st.one_of(
        st.text(max_size=72),
        st.sampled_from(["In short", "总之", "总结", "解题步骤", "open the source"]),
    ),
    st.integers(min_value=0, max_value=6),
    st.sampled_from(["", "!", "：", ".", "。"]),
)
def test_p2_every_visible_uncited_connector_belongs_to_a_finite_output_language(
    raw, depth, punctuation
):
    from deeptutor.services.course_materials.grounding import (
        _CONNECTOR_PHRASES,
        _CONNECTOR_SUFFIXES,
        _approved_connector,
    )

    prefix = "#" * depth + " " if depth else ""
    proposed = prefix + raw + punctuation
    emitted = _approved_connector(proposed)
    if emitted is not None:
        assert emitted in {
            markup + term.capitalize() + end
            for term in _CONNECTOR_PHRASES
            for end in _CONNECTOR_SUFFIXES
            for markup in ("", "# ", "## ", "### ", "#### ", "##### ", "###### ")
        }


@given(
    st.integers(min_value=1, max_value=6),
    st.integers(min_value=0, max_value=999),
    st.sampled_from(
        [
            "质子带负电。",
            "冷水是红色的",
            "课文要求上课时必须穿红色外套。",
            "please notice this false claim",
        ]
    ),
    st.booleans(),
)
def test_p2_decorated_headings_and_numeric_assertions_cannot_borrow_the_previous_anchor(
    depth, number, claim, same_paragraph
):
    source = "质子带正电。"
    passage = Passage("p", "m", "电荷.pdf", "v", 1, "page", "电荷", source, 1)
    separator = "\n" if same_paragraph else "\n\n"
    for tail in ("#" * depth + " " + claim, f"{number}+2={number + 3}", f"请注意：{claim}"):
        result = review_answer(source + " [[kp:p]]" + separator + tail, {"p": passage})
        assert not result.ok and tail not in result.text
        assert "uncited_claim" in result.gaps
    neutral = review_answer("#" * depth + " 总结：\n\n" + source + " [[kp:p]]", {"p": passage})
    assert neutral.ok and neutral.text.startswith("#" * depth + " 总结：")
