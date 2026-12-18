"""Shrinkable regressions through the material, humanities and study-page entry points."""

import asyncio
import json
from pathlib import Path
from string import ascii_lowercase
from tempfile import TemporaryDirectory
from textwrap import wrap
from types import SimpleNamespace
from unittest.mock import patch
from uuid import uuid4

from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st
import pytest

from deeptutor.agents.loop.agent_loop import AgentLoopState
from deeptutor.services import course_humanities, study_pages
from deeptutor.services.course_materials import CourseMaterialService
from deeptutor.services.course_materials.service import MaterialConfirmationRequiredError
from deeptutor.services.course_source_spans import read_source_page, read_span_evidence
from deeptutor.tools import course_lookup
from tests.agents.loop.test_course_citation_report import _finalizing_loop
from tests.api import test_study_library, test_study_pages
from tests.services import test_course_humanities
from tests.services.test_course_materials import PAGE_ONE, _pdf, _slides

cases = settings(
    max_examples=12, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
stores = test_study_pages.stores
isolated = test_study_library.isolated
material = test_course_humanities.material
names = st.text(alphabet=ascii_lowercase + "课程笔记甲乙", min_size=1, max_size=15)


@cases
@given(st.lists(st.text(alphabet="理据条件过程", max_size=15), min_size=1, max_size=5))
def test_p0_05_real_slides_without_punctuation_keep_their_points_and_source_pages(suffixes):
    titles = [
        base + suffix
        for base, suffix in zip(
            ("交叉验证", "概率分布", "线性回归", "函数变换", "分类模型"), suffixes
        )
    ]
    contents = [(title, ["观察并记录" + title + "的变化"]) for title in titles]
    with TemporaryDirectory() as folder:
        service = CourseMaterialService(root=Path(folder), reconcile=False)
        deck = service.import_material(
            "course", filename="课程.pptx", data=_slides(contents), background=False
        )
        assert deck.status == "ready" and deck.counts["available"] == len(titles)
        by_title = {point.title: point for point in deck.knowledge_points}
        for page, title in enumerate(titles, 1):
            point = by_title[title]
            quote = service.read_evidence(
                "course", point.id, material_id=deck.id, version=deck.version
            )
            assert quote["page"] == page and not quote["stale"]
            assert any(hit["page"] == page for hit in service.search("course", title)["passages"])
            assert quote["quote"] in service.get_pages("course", deck.id)[page - 1].text


@cases
@given(names, names, st.integers(1, 4), st.integers(1, 9999))
def test_p0_06_renamed_identical_bytes_preserve_confirmations_through_repeated_uploads(
    first, second, retries, number
):
    original = _pdf([PAGE_ONE + f" Edition {number}."])
    first, second = "甲-" + first + ".pdf", "乙-" + second + ".pdf"
    with TemporaryDirectory() as folder:
        service = CourseMaterialService(root=Path(folder), reconcile=False)

        def upload(name, *, confirm=False):
            return service.import_material(
                "course", filename=name, data=original, background=False, confirm_replace=confirm
            )

        before = upload(first)
        point = before.knowledge_points[0]
        confirmed = service.confirm_point("course", before.id, point.id, confirmed=True)
        checked_at = next(
            row.confirmed_at for row in confirmed.knowledge_points if row.id == point.id
        )
        for _ in range(retries):
            with pytest.raises(MaterialConfirmationRequiredError) as error:
                upload(second)
            assert (
                error.value.confirmed_count == 1 and error.value.existing_material_id == before.id
            )
            latest = service.get_material("course", before.id)
            assert latest.filename == first and latest.version == before.version
            assert (
                next(row.confirmed_at for row in latest.knowledge_points if row.id == point.id)
                == checked_at
            )
        accepted = upload(second, confirm=True)
        assert accepted.id == before.id and [m.id for m in service.list_materials("course")] == [
            before.id
        ]
        restored = next(row for row in accepted.knowledge_points if row.id == point.id)
        assert restored.status == "confirmed" and restored.confirmed_at == checked_at
        assert service.read_original("course", accepted.id, version=before.version) == (
            second,
            original,
        )


@cases
@given(
    st.lists(st.sampled_from(["omit", "null", "empty", "unknown", "S1"]), min_size=4, max_size=4),
    st.integers(1, 15),
    st.booleans(),
)
def test_p0_08_legal_argument_card_schema_survives_optional_fields_and_one_repair(
    material, references, page, repair
):
    service, original = material
    calls = []

    async def model(prompt, instruction, _language):
        calls.append(prompt)
        assert '"source_ids": []' in instruction
        if repair and len(calls) == 1:
            return {"fields": [{"text": "missing field key"}]}
        request = prompt.get("original_request", prompt)
        passage = request["read_passages"]["S1"].splitlines()[0]
        fields = []
        for key, selection in zip(request["field_order"], references, strict=True):
            cell = {"key": key, "text": passage}
            if selection != "omit":
                cell["source_ids"] = {"null": None, "empty": [], "unknown": ["S999"], "S1": ["S1"]}[
                    selection
                ]
            fields.append(cell)
        return {"fields": fields}

    with patch.object(course_humanities, "_model_json", model):
        card = asyncio.run(
            course_humanities.analyze_source(
                test_course_humanities.COURSE_ID,
                course_humanities.HumanitiesAnalysisRequest(
                    mode="argument", material_id=original.id, version=original.version, page=page
                ),
            )
        )
    assert len(calls) == 1 + repair
    if repair:
        assert calls[1]["retry_reason"] == "schema_validation_failed"
    assert [row["key"] for row in card["fields"]] == ["claim", "evidence", "reasoning", "rebuttal"]
    for selection, row in zip(references, card["fields"], strict=True):
        assert bool(row["text"]) == (selection == "S1")
        if selection == "S1":
            ref = row["references"][0]
            original_ref = read_span_evidence(
                test_course_humanities.COURSE_ID,
                ref["point_id"],
                version=ref["version"],
                service=service,
            )
            assert (
                original_ref["page"] == page
                and original_ref["quote"] == ref["quote"]
                and not original_ref["stale"]
            )
        else:
            assert row["references"] == []


@cases
@example("zh", "en", 0, True, "unrelated zebra")
@example("en", "zh", 0, False, "unrelated zebra")
@given(
    st.sampled_from(["zh", "en"]),
    st.sampled_from(["zh", "en"]),
    st.integers(0, 2),
    st.booleans(),
    st.sampled_from(["unrelated zebra", "volcanic orchard", "一种无关的水果"]),
)
def test_p0_09_p2_01_self_test_follows_material_language_and_persists_correct_grades(
    stores, source_language, ui_language, variant, repair, wrong_answer
):
    client, _, courses, materials, *_ = stores
    if source_language == "zh":
        term, mechanism = [
            ("数组有序", "折半查找"),
            ("粒子守恒", "热量传递"),
            ("函数连续", "极限收敛"),
        ][variant]
        quote = f"课程要求{term}，并采用{mechanism}的处理过程。"
        questions = ["课程要求什么条件？", "课程采用哪种处理方式？"]
    else:
        term, mechanism = [
            ("sorted array", "interval halving"),
            ("steady pressure", "thermal transfer"),
            ("continuous function", "limit convergence"),
        ][variant]
        quote = f"The procedure requires a {term} and uses {mechanism} in the measured sequence."
        questions = [
            "What initial condition does this method require?",
            "Which procedure is used in the measured sequence?",
        ]
    course = courses.create(name=("示例" if ui_language == "zh" else "Example") + uuid4().hex[:12])
    source = materials.import_material(
        course.id, filename="source.md", data=quote.encode(), background=False
    )
    point = source.knowledge_points[0]
    request = test_study_pages._request(course.id, kind="point", point_id=point.id)
    page = client.post(test_study_pages.PREFIX, json={**request, "language": ui_language}).json()
    assert page["content_language"] == source_language
    calls = []

    async def complete(**call):
        calls.append(call)
        if repair and len(calls) == 1:
            return json.dumps({"items": [{"prompt": questions[0]}]})
        return json.dumps(
            {
                "items": [
                    {"prompt": question, "expected": answer, "point_id": point.id}
                    for question, answer in zip(questions, (term, mechanism), strict=True)
                ]
            },
            ensure_ascii=False,
        )

    with (
        patch.object(study_pages, "complete_with_config", complete),
        patch.object(
            study_pages,
            "activate_llm_selection",
            return_value=(SimpleNamespace(model="fixture"), None),
        ),
        patch.object(study_pages, "reset_llm_selection"),
    ):
        base = f"{test_study_pages.PREFIX}/{page['id']}/blocks/self_test"
        response = client.post(base + "/generate", json={"expected_attempt": 0})
        if repair:
            failed = response.json()["blocks"]["self_test"]
            assert failed["status"] == "failed" and len(calls) == 1
            assert failed["error"] == "study_block_invalid_response"
            assert failed["error_detail"]["repair_attempted"] is False
            response = client.post(base + "/generate", json={"expected_attempt": failed["attempt"]})
    assert (
        response.status_code == 200 and response.json()["blocks"]["self_test"]["status"] == "ready"
    )
    language = "Simplified Chinese" if source_language == "zh" else "English"
    assert all(
        f"Write all learner-facing content in {language}" in call["system_prompt"] for call in calls
    )
    assert len(calls) == 1 + repair and '"expected"' not in response.text
    partial = term[:2] if source_language == "zh" else term.split()[0]
    for attempt, (answer, grade) in enumerate(
        [(wrong_answer, "wrong"), (partial, "partial"), (term, "correct")], 1
    ):
        receipt = client.post(base + "/answer", json={"item_id": "self_test_1", "answer": answer})
        assert receipt.status_code == 200
        result = receipt.json()
        assert result["result"] == grade and result["correct"] is (grade == "correct")
        assert result["attempt_count"] == attempt and len(result["feedback_history"]) == attempt


@cases
@example(1001, 3, 2, "txt")
@example(4501, 2, 3, "pdf")
@given(st.integers(80, 8500), st.integers(1, 7), st.integers(1, 3), st.sampled_from(["pdf", "txt"]))
def test_p1_08_original_page_handoff_reaches_every_character_and_reopens_the_tail(
    length, chunk_limit, selected_page, format_name
):
    from deeptutor.services.course_source_spans import read_focused_passages

    tail = " Terminus on the original."
    body = ("Primary text from the original. " * (length // 32 + 2))[:length].rstrip() + tail
    if format_name == "pdf":
        import pymupdf

        lines = wrap(body, width=72)
        body = "\n".join(lines)
        with pymupdf.open() as pdf:
            for _ in range(selected_page - 1):
                pdf.new_page().insert_text((32, 56), "Earlier page with a different original.")
            page = pdf.new_page(width=650, height=max(800, 15 * len(lines) + 150))
            page.insert_text((32, 56), body, fontsize=8)
            original = pdf.tobytes()
    else:
        prefix = (("Earlier page containing different material. " * 95) + "\n") * (
            selected_page - 1
        )
        original = (prefix + body).encode()
    with TemporaryDirectory() as folder:
        service = CourseMaterialService(root=Path(folder), reconcile=False)
        material = service.import_material(
            "course", filename="lesson." + format_name, data=original, background=False
        )

        def read_page(offset):
            return read_source_page(
                "course",
                material.id,
                version=material.version,
                page=selected_page,
                offset=offset,
                service=service,
            )

        first = read_page(0)
        parts = [first["text"]]
        cursor = first["next_offset"]
        while cursor is not None:
            response = read_page(cursor)
            parts.append(response["text"])
            cursor = response["next_offset"]
        assert "".join(parts) == body
        snippets = []
        locator = {"page": selected_page, "offset": 0}
        while locator:
            batch = read_focused_passages(
                "course",
                material.id,
                version=material.version,
                **locator,
                limit=chunk_limit,
                service=service,
            )
            snippets.extend(batch["passages"])
            next_locator = batch["next"]
            assert not next_locator or next_locator["offset"] > locator["offset"]
            locator = next_locator
        assert "".join(hit["quote"] for hit in snippets) == body
        final = read_span_evidence(
            "course", snippets[-1]["point_id"], version=material.version, service=service
        )
        assert final["page"] == selected_page and final["version"] == material.version
        assert final["quote"] == snippets[-1]["quote"] and not final["stale"]


@cases
@example(120, "supported")
@example(120, "absent")
@given(st.integers(8, 350), st.sampled_from(["supported", "bad_citation", "absent"]))
def test_p1_17_long_chat_question_distinguishes_missing_evidence_from_bad_citations(
    isolated, padding, state
):
    from deeptutor.services.course_materials.service import get_course_material_service
    from deeptutor.services.courses import get_course_service

    with test_study_library._as(test_study_library._admin()):
        course = get_course_service().create(name="Crystallography " + uuid4().hex)
        materials = get_course_material_service()
        materials.import_material(
            course.id,
            filename="source.txt",
            data=b"Zeolitestone retains water in the crystal lattice.",
            background=False,
        )
        loop = _finalizing_loop(SimpleNamespace())
        loop.context.metadata = {"course_id": course.id}
        term = "quasipulsar" if state == "absent" else "zeolitestone"
        loop.context.user_message = "wondering " * padding + term + "?"

        async def lookup(name, args, *, stream):
            assert name == "course_lookup"
            result = await course_lookup.CourseLookupTool().execute(**args)
            return {
                "success": result.success,
                "sources": result.sources,
                "result_text": result.content,
            }

        loop.pipeline._execute_tool_call = lookup
        turn = AgentLoopState()
        asyncio.run(loop._read_course_seed(turn))
        assert bool(turn.sources) is (state != "absent")
        if state == "supported":
            hit = turn.sources[0]
            answer = f"{hit['snippet']} [[kp:{hit['point_id']}]]"
        else:
            answer = "Zeolitestone retains water. [[kp:missing]]"
        result = asyncio.run(loop._finalize_finish(answer))
        assert result.final_text
        assert result.completed is (state == "supported")
        if state == "supported":
            assert "water" in result.final_text
        else:
            assert result.failure_kind == (
                "no_evidence" if state == "absent" else "unverified_answer"
            )


@cases
@given(
    st.sampled_from(["Methods", "Method", "Methodology"]),
    st.sampled_from(["论文用的是什么方法？", "研究方法是什么？", "实验采用哪种方法？"]),
    st.integers(1, 6),
)
def test_p1_17_chinese_method_questions_reopen_the_english_methods_page(
    heading, question, selected
):
    pages = ["Context for the enrolled cohort and participating sites."] * (selected - 1)
    method = f"{heading}: paired observations compared each reading."
    pages += [method, "Results describe the observed variation between readers."]
    with TemporaryDirectory() as folder:
        service = CourseMaterialService(root=Path(folder), reconcile=False)
        source = service.import_material(
            "course", filename="article.pdf", data=_pdf(pages), background=False
        )
        hits = service.search("course", question)["passages"]
        row = next(hit for hit in hits if hit["page"] == selected)
        proof = service.read_evidence(
            "course", row["point_id"], version=source.version, material_id=source.id
        )
        assert not proof["stale"] and "paired observations" in proof["quote"]
        assert service.search("course", "无关天体的运行轨迹")["passages"] == []
