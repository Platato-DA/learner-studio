"""Preview through the mounted application, including its normal account guard."""

import hashlib
import json
import re

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest

from deeptutor.api.contracts.reasoning_labs import ReasoningLabPreviewResponse
from deeptutor.services.course_materials import CourseMaterialService
from deeptutor.services.courses import get_course_service
from deeptutor.services.reasoning_labs.contracts import ErrorCode, PackError

PATH = "/api/reasoning-labs/preview"
PACK = {
    "request_id": "q1",
    "run_id": "r1",
    "rev": 1,
    "op": "prepare",
    "locale": "zh-CN",
    "origin": {"kind": "pack", "id": "ride.home", "rev": 1},
    "change": "home",
    "rule": None,
}


@pytest.fixture
def client(initialized_agent_settings, local_admin_token):
    from deeptutor.api.main import app

    api = TestClient(
        app,
        base_url="http://127.0.0.1:8001",
        client=("127.0.0.1", 51001),
        headers={"Authorization": f"Bearer {local_admin_token}"},
    )
    yield api
    api.close()


def _post(client, payload, status=200):
    response = client.post(PATH, json=payload)
    assert response.headers["cache-control"] == "no-store"
    assert response.status_code == status, response.text
    return response.json()


def _reveal(payload, artifact):
    return {
        **payload,
        "op": "reveal",
        "rev": 2,
        "request_id": "q2",
        "binding_ref": artifact["binding_ref"],
    }


@pytest.mark.parametrize(
    ("flag", "policy", "expected"),
    [(None, None, False), ("0", None, False), ("1", None, True), ("1", {}, False)],
)
def test_tools_report_course_lab_availability(client, monkeypatch, flag, policy, expected):
    if flag is None:
        monkeypatch.delenv("DEEPTUTOR_REASONING_LABS", raising=False)
    else:
        monkeypatch.setenv("DEEPTUTOR_REASONING_LABS", flag)
    monkeypatch.setattr(
        "deeptutor.services.reasoning_labs.binding.current_learning_policy", lambda: policy
    )
    response = client.get("/api/tools")
    assert response.status_code == 200
    assert response.json()["reasoning_labs_enabled"] is expected


def test_preview_errors_are_not_cached_and_validation_input_is_redacted(client):
    denied = client.post(PATH, headers={"Sec-Fetch-Site": "same-site"}, json=PACK)
    assert denied.status_code == 403
    assert denied.headers["cache-control"] == "no-store"

    conflict = client.post(
        PATH, json={**_reveal(PACK, _post(client, PACK)), "binding_ref": "stale"}
    )
    assert conflict.status_code == 409
    assert conflict.headers["cache-control"] == "no-store"

    invalid = client.post(PATH, json={**PACK, "rev": "private-input"})
    assert invalid.status_code == 422
    assert invalid.headers["cache-control"] == "no-store"
    assert "private-input" not in invalid.text


@pytest.mark.parametrize(
    ("name", "change", "kind", "before", "after", "difference"),
    [
        ("ride.home", "home", "trip", ["20", "20"], ["20", "15"], "duration_weight"),
        ("books.blue", "grow_blue", "grid", ["4/5", "4/5"], ["4/5", "1/5"], "denominator"),
        ("logic.badge", "stay_out", "logic", [True, True], [False, True], "implication_direction"),
    ],
)
def test_pack_only_reveals_verified_comparison_on_request(
    client, name, change, kind, before, after, difference
):
    payload = {**PACK, "change": change, "origin": {**PACK["origin"], "id": name}}
    question = _post(client, payload)
    assert question["schema"] == "lab-artifact.v1"
    assert question["state"] == "await_prediction"
    assert question["view"]["kind"] == kind
    assert question["allowed"] == ["predict", "reveal", "dismiss"]
    assert question["rule_ref"] is None
    assert len(question["binding_ref"]) == 64
    for key in ("answer", "comparison", "original", "expect", "derived", "oracle", "first_diff"):
        assert f'"{key}"' not in json.dumps(question)
    assert (
        _post(client, {**payload, "rev": 99, "request_id": "repeat"})["binding_ref"]
        == question["binding_ref"]
    )
    shown = _post(client, _reveal(payload, question))
    comparison = shown.pop("comparison")
    assert comparison["before"] == before and comparison["after"] == after
    assert comparison["first_diff"] == difference
    assert shown == {
        **question,
        "state": "await_acceptance",
        "allowed": ["revise", "undo", "dismiss"],
        "request_id": "q2",
        "rev": 2,
    }


@pytest.mark.parametrize(
    "mutation",
    [
        {"binding_ref": "wrong"},
        {"change": "equal_time"},
        {"rule": "total_rate"},
        {"run_id": "different"},
        {"locale": "en"},
        {"origin": {**PACK["origin"], "rev": 2}},
    ],
)
def test_reveal_conflict(client, mutation):
    payload = _reveal(PACK, _post(client, PACK))
    _post(client, {**payload, **mutation}, 409)


@pytest.mark.parametrize(
    "mutation",
    [
        {"rule": "given"},
        {"change": "swap_given"},
        {"change": "cloze"},
        {"origin": {**PACK["origin"], "id": "unlisted"}},
        {"origin": {**PACK["origin"], "rev": True}},
        {"origin": {**PACK["origin"], "page": 1}},
        {"answer": "15"},
        {"op": "reveal"},
        {"op": "score"},
        {"binding_ref": "precomputed"},
        {"rev": "1"},
        {"locale": "fr"},
    ],
)
def test_closed_invalid_requests(client, mutation):
    _post(client, {**PACK, **mutation}, 422)


@pytest.mark.parametrize("locale", ["zh-CN", "en"])
@pytest.mark.parametrize(
    ("name", "changes", "rules"),
    [
        ("bayes.screening", ["lower_prevalence"], ["sensitivity", "positive_predictive_value"]),
        ("berkson.filter", ["admit_either"], ["given_a", "pool_rate"]),
        ("books.blue", ["grow_blue", "swap_given"], ["reverse", "given"]),
        ("braess.shortcut", ["open_shortcut"], ["social_optimum", "nash_equilibrium"]),
        ("ergodic.gamble", ["add_volatility"], ["ensemble_mean", "time_compound"]),
        ("float.cancel", ["increase_big"], ["add_first", "cancel_first"]),
        ("hash.birthday", ["add_keys"], ["linear", "single_target", "any_pair"]),
        ("highdim.shell", ["raise_dimension"], ["linear_shell", "volume_shell"]),
        ("law.overdetermination", ["add_cause_b"], ["but_for", "ness"]),
        ("logic.badge", ["stay_out", "enter_without_badge"], ["converse", "necessary", "iff"]),
        ("ride.home", ["home", "equal_time"], ["simple_mean", "fixed_time", "total_rate"]),
        ("series.rearrangement", ["rearrange"], ["order_invariant", "rearranged_sum"]),
        ("simpson.clinic", ["shift_case_mix"], ["pooled", "equal_weights"]),
    ],
)
def test_every_pack_has_a_closed_preview_and_bound_rerun(client, locale, name, changes, rules):
    from deeptutor.services.reasoning_labs.preview import preview_reasoning_lab

    for change in changes:
        previous = None
        for rule in (None, *rules):
            body = {
                **PACK,
                "origin": {**PACK["origin"], "id": name},
                "locale": locale,
                "change": change,
                "rule": rule,
            }
            question = _post(client, body)
            assert question == preview_reasoning_lab(**body)
            assert question["state"] == "await_prediction"
            assert (
                not {"comparison", "explanation", "derived", "traces", "labels", "rule_labels"}
                & question.keys()
            )
            if previous:
                _post(client, _reveal(body, previous), 409)
            reveal = _reveal(body, question)
            _post(client, {**reveal, "binding_ref": "wrong"}, 409)
            _post(client, {**reveal, "run_id": "stale"}, 409)
            _post(client, {**reveal, "rule": rules[0] if rule is None else None}, 409)
            receipt = _post(client, reveal)
            assert receipt == preview_reasoning_lab(**reveal)
            assert receipt["rule_ref"] == rule
            assert receipt["state"] == "await_acceptance"
            assert len(receipt["comparison"]["after"]) == 2
            previous = question
            if name in {"ride.home", "books.blue", "logic.badge"}:
                continue
            if name in {"highdim.shell", "series.rearrangement", "braess.shortcut"}:
                assert receipt["prompt"].startswith(question["prompt"])
                explanation = receipt["prompt"].removeprefix(question["prompt"]).strip()
            else:
                assert receipt["prompt"] == question["prompt"]
                explanation = receipt["comparison"]["explanation"]
            assert explanation.strip() and explanation not in question["prompt"]
            assert bool(re.search(r"[\u4e00-\u9fff]", explanation)) == (locale == "zh-CN")


@pytest.mark.parametrize(
    ("name", "change"),
    [("ergodic.gamble", "add_volatility"), ("law.overdetermination", "add_cause_b")],
)
def test_reveal_contract_rejects_missing_or_blank_explanation(client, name, change):
    body = {**PACK, "origin": {**PACK["origin"], "id": name}, "change": change}
    receipt = _post(client, _reveal(body, _post(client, body)))
    ReasoningLabPreviewResponse.model_validate(receipt)
    receipt["comparison"].pop("explanation")
    with pytest.raises(ValidationError, match="localized explanation"):
        ReasoningLabPreviewResponse.model_validate(receipt)
    receipt["comparison"]["explanation"] = "  "
    with pytest.raises(ValidationError, match="explanation"):
        ReasoningLabPreviewResponse.model_validate(receipt)


def test_agreement_is_not_a_counterexample(client):
    request = {**PACK, "rule": "total_rate"}
    result = _post(client, _reveal(request, _post(client, request)))
    assert result["comparison"]["first_diff"] is None


def test_route_is_guarded_and_cross_site_request_is_denied(client, monkeypatch):
    blocked = client.post(PATH, headers={"Origin": "https://other.invalid"}, json=PACK)
    assert blocked.status_code == 403 and blocked.headers["cache-control"] == "no-store"
    monkeypatch.setattr(
        "deeptutor.multi_user.learning_access.current_learning_policy",
        lambda: {"allowed_surfaces": ["reading", "chat"]},
    )
    _post(client, PACK, 403)
    del client.headers["authorization"]
    _post(client, PACK, 401)


@pytest.fixture
def page(client):
    return _page_request("先看这句。🚲骑行需要保持平衡。其他内容不应出现。", "平衡")


def _page_request(content, word):
    course = get_course_service().create(name="合成材料")
    service = CourseMaterialService(reconcile=False)
    material = service.import_material(
        course.id,
        filename="synthetic.md",
        data=content.encode(),
        background=False,
    )
    text = service.page_text(course.id, material.id, 1)["page"]["text"]
    start = text.index(word)
    origin = {
        "kind": "page",
        "page": 1,
        "course_id": course.id,
        "material_id": material.id,
        "version": material.version,
        "start": start,
        "end": start + len(word),
        "quote_digest": hashlib.sha256(word.encode()).hexdigest(),
    }
    return {**PACK, "change": "cloze", "origin": origin}


@pytest.mark.parametrize(
    "content, word, reason",
    [
        ("氧气不能燃烧。", "不能", "negation_selected"),
        ("No smoking.", "No", "negation_selected"),
        ("只有佩证的学生才能", "佩证", "incomplete_sentence"),
        ("Balance depends on balance.", "balance", "repeated_answer"),
    ],
)
def test_unsafe_cloze_requests_reselection_without_answer(client, content, word, reason):
    result = _post(client, _page_request(content, word))
    assert result["state"] == "needs_binding"
    assert result["reason_code"] == reason
    assert result["allowed"] == ["reselect", "source", "dismiss"]
    assert not {"view", "comparison", "binding_ref", "response"} & result.keys()


def test_cloze_keeps_negation_visible_in_complete_statement(client):
    request = _page_request("氧气不能燃烧", "燃烧")
    prepared = _post(client, request)
    assert prepared["state"] == "await_prediction"
    assert prepared["view"]["left"] == "氧气不能"
    assert _post(client, _reveal(request, prepared))["comparison"]["original"] == "燃烧"


def test_page_is_self_check_and_preserves_data(client, page):
    root = get_course_service().root.parent

    def snapshot():
        return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.rglob("*") if p.is_file()}

    baseline = snapshot()
    prepared = _post(client, page)
    assert prepared["view"] == {
        "kind": "cloze",
        "left": "🚲骑行需要保持",
        "right": "。",
        "page": 1,
        "page_kind": "block",
    }
    assert prepared["response"] == {"kind": "self_check"} and prepared["profile"] is None
    assert "平衡" not in json.dumps(prepared, ensure_ascii=False)
    assert "comparison" not in prepared
    shown = _post(client, _reveal(page, prepared))
    assert shown["view"]["page_kind"] == "block"
    assert shown["comparison"] == {"original": "平衡", "source_verified": True}
    assert snapshot() == baseline


@pytest.mark.parametrize(
    ("mutation", "status"),
    [
        ({"page": 2}, 404),
        ({"course_id": "unknown"}, 404),
        ({"material_id": "unknown"}, 404),
        ({"version": "0" * 64}, 409),
        ({"quote_digest": "0" * 64}, 409),
        ({"end": 9000}, 422),
    ],
)
def test_page_coordinates_and_version(client, page, mutation, status):
    _post(client, {**page, "origin": {**page["origin"], **mutation}}, status)


def test_page_permissions_are_rechecked_on_reveal(client, page, monkeypatch):
    request = _reveal(page, _post(client, page))
    _post(client, {**page, "rule": "fixed_time"}, 422)

    def deny(*args):
        raise PermissionError

    with monkeypatch.context() as m:
        m.setattr("deeptutor.services.reasoning_labs.binding.assert_learning_material", deny)
        _post(client, request, 403)
    with monkeypatch.context() as m:
        m.setattr("deeptutor.services.reasoning_labs.binding.assert_learning_surface", deny)
        _post(client, request, 403)
    get_course_service().set_status(page["origin"]["course_id"], "archived")
    _post(client, request, 404)


def test_replaced_original_is_a_conflict_even_with_the_old_index(client, page):
    request = _reveal(page, _post(client, page))
    service = CourseMaterialService(reconcile=False)
    origin = page["origin"]
    material = service.get_material(origin["course_id"], origin["material_id"])
    service._validated_original_file(material).write_bytes(b"New synthetic text.")
    _post(client, request, 409)


@pytest.mark.parametrize(
    ("code", "status"), [(ErrorCode.E_ORACLE, 503), (ErrorCode.E_WITNESS, 200)]
)
def test_no_synthetic_answer_on_engine_failure(client, monkeypatch, code, status):
    def unavailable(*_args):
        raise PackError(code, "private", "untrusted details")

    monkeypatch.setattr("deeptutor.services.reasoning_labs.preview.evaluate", unavailable)
    result = _post(client, PACK, status)
    assert "comparison" not in result and "untrusted" not in str(result)
    if status == 200:
        assert result["state"] == "no_witness" and "checked_count" not in result


@pytest.mark.parametrize("legacy", [False, True])
def test_slide_quiz_can_select_visible_text_but_never_speaker_notes(client, monkeypatch, legacy):
    import io

    from pptx import Presentation
    from pptx.util import Inches

    deck = Presentation()
    body = "A bicycle has wheels."
    notes = "These remarks are for the speaker."
    for visible, remarks in ((body, ""), (body, notes), ("", notes)):
        slide = deck.slides.add_slide(deck.slide_layouts[6])
        if visible:
            slide.shapes.add_textbox(0, 0, Inches(6), Inches(1)).text = visible
        if remarks:
            slide.notes_slide.notes_text_frame.text = remarks
    data = io.BytesIO()
    deck.save(data)
    course = get_course_service().create(name="Synthetic lecture")
    service = CourseMaterialService(reconcile=False)
    material = service.import_material(
        course.id, filename="notes.pptx", data=data.getvalue(), background=False
    )
    if legacy:
        # Earlier readers persisted the same combined text with no boundary.
        read = CourseMaterialService.page_text

        def old_page(self, *args):
            result = read(self, *args)
            page = result["page"]
            page.pop("body_chars", None)
            page.pop("notes_chars", None)
            page.update(status="available", reason="text_layer")
            if page["number"] == 3:
                page["text"] = notes
            return result

        monkeypatch.setattr(CourseMaterialService, "page_text", old_page)

    def request(number, start, word):
        origin = {
            "kind": "page",
            "course_id": course.id,
            "material_id": material.id,
            "version": material.version,
            "page": number,
            "start": start,
            "end": start + len(word),
            "quote_digest": hashlib.sha256(word.encode()).hexdigest(),
        }
        return {**PACK, "change": "cloze", "origin": origin}

    for number in (1, 2):
        visible = request(number, 2, "bicycle")
        question = _post(client, visible)
        assert question["state"] == "await_prediction"
        assert question["view"]["page_kind"] == "slide"
        assert _post(client, _reveal(visible, question))["comparison"]["original"] == "bicycle"

    for number, start in ((2, len(body) + 1), (3, 0)):
        blocked = _post(client, request(number, start, "These"))
        assert blocked["state"] == "source_only"
        assert "view" not in blocked and "comparison" not in blocked


def test_slide_detail_restores_legacy_quiz_boundary_without_removing_notes(client, monkeypatch):
    from dataclasses import replace
    import io

    from pptx import Presentation
    from pptx.util import Inches

    body = "A bicycle has wheels."
    notes = "Only the speaker reads these words."
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    slide.shapes.add_textbox(0, 0, Inches(6), Inches(1)).text = body
    slide.notes_slide.notes_text_frame.text = notes
    data = io.BytesIO()
    deck.save(data)
    course = get_course_service().create(name="Slide details")
    service = CourseMaterialService(reconcile=False)
    material = service.import_material(
        course.id, filename="mixed.pptx", data=data.getvalue(), background=False
    )
    url = f"/api/courses/{course.id}/materials/{material.id}/pages"
    assert client.get(url).json()["pages"][0]["body_chars"] == len(body)
    detail = client.get(f"{url}/1").json()["page"]
    assert detail["body_chars"] == len(body)
    assert detail["text"] == f"{body}\n{notes}"

    (slide_page,) = service.get_pages(course.id, material.id)
    legacy = replace(slide_page, body_chars=None)
    monkeypatch.setattr(CourseMaterialService, "_read_pages", lambda self, material: [legacy])
    assert client.get(f"{url}/1").json()["page"] == detail
    assert legacy.body_chars is None
