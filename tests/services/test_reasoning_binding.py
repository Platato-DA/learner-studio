"""Coordinates belong to the current stored page in the active account."""

import hashlib

import pytest

from deeptutor.multi_user import paths
from deeptutor.multi_user.models import CurrentUser, UserScope
from deeptutor.services.course_materials import CourseMaterialService, MaterialConflictError
from deeptutor.services.courses import CourseNotFoundError, get_course_service
from deeptutor.services.reasoning_labs import binding
from deeptutor.services.reasoning_labs.preview import preview_reasoning_lab
from deeptutor.services.workspace import get_content_workspace_service
from deeptutor.services.workspace.context import workspace_context


def _sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_half_open_coordinates_preserve_combining_marks_as_written():
    text = "上句。🔎不把e\u0301改成别的字。下句。"
    original = "e\u0301"
    start = text.index(original)
    assert binding.cloze_parts(text, start, start + 2, _sha(original)) == (
        "🔎不把",
        original,
        "改成别的字。",
    )
    with pytest.raises(binding.BindingConflict):
        binding.cloze_parts(text, start, start + 2, _sha("é"))
    with pytest.raises(binding.BindingConflict):
        binding.cloze_parts(text, start + 1, start + 3, _sha(original))


@pytest.mark.parametrize("start,end", [(-1, 1), (1, 1), (3, 2), (2, 99), (1, 6)])
def test_bad_range_or_cross_sentence(start, end):
    text = "First. Second."
    with pytest.raises(binding.InvalidLabRequest):
        binding.cloze_parts(text, start, end, _sha(text[start:end]))


def test_limit_applies_to_whole_sentence_in_code_points():
    valid = "🚲" * 278 + "甲。"
    assert binding.cloze_parts(valid, 278, 279, _sha("甲"))[1] == "甲"
    with pytest.raises(binding.InvalidLabRequest):
        binding.cloze_parts("乙" + valid, 279, 280, _sha("甲"))


@pytest.fixture
def request_data(initialized_agent_settings):
    return _text_request("note.txt")


def _text_request(filename):
    course = get_course_service().create(name="Synthetic")
    service = CourseMaterialService(reconcile=False)
    material = service.import_material(
        course.id,
        filename=filename,
        data=b"A bicycle has wheels. No other facts.",
        background=False,
    )
    return {
        "request_id": "a",
        "run_id": "run",
        "rev": 1,
        "locale": "en",
        "op": "prepare",
        "change": "cloze",
        "rule": None,
        "origin": {
            "kind": "page",
            "course_id": course.id,
            "material_id": material.id,
            "version": material.version,
            "page": 1,
            "start": 2,
            "end": 9,
            "quote_digest": _sha("bicycle"),
        },
    }


@pytest.mark.parametrize("filename", ["note.md", "note.markdown", "note.TXT"])
def test_text_previews_use_blocks(initialized_agent_settings, filename):
    request = _text_request(filename)
    assert binding.verified_page(request["origin"]).page_kind == "block"


def test_page_text_race_after_original_read_is_a_conflict(request_data, monkeypatch):
    read = CourseMaterialService.page_text
    original = CourseMaterialService.read_original
    verified = []

    def capture(self, *args, version):
        verified.append(version)
        return original(self, *args, version=version)

    def race(self, *args):
        result = read(self, *args)
        if verified:
            result["page"]["text"] += " A new paragraph."
        return result

    monkeypatch.setattr(CourseMaterialService, "page_text", race)
    monkeypatch.setattr(CourseMaterialService, "read_original", capture)
    with pytest.raises(binding.BindingConflict):
        preview_reasoning_lab(**request_data)
    assert verified == [request_data["origin"]["version"]]


def test_page_reextraction_invalidates_reveal_even_if_word_matches(request_data, monkeypatch):
    prepared = preview_reasoning_lab(**request_data)
    read = CourseMaterialService.page_text

    def changed(self, *args):
        result = read(self, *args)
        result["page"]["text"] += " New OCR."
        return result

    monkeypatch.setattr(CourseMaterialService, "page_text", changed)
    with pytest.raises(binding.BindingConflict):
        preview_reasoning_lab(
            **{**request_data, "op": "reveal", "binding_ref": prepared["binding_ref"]}
        )


def test_original_bytes_are_rechecked(request_data):
    service = CourseMaterialService(reconcile=False)
    origin = request_data["origin"]
    material = service.get_material(origin["course_id"], origin["material_id"])
    service._validated_original_file(material).write_bytes(b"Replaced synthetic original.")
    with pytest.raises(MaterialConflictError):
        preview_reasoning_lab(**request_data)


@pytest.mark.parametrize(
    ("overrides", "state"),
    [
        ({"ocr": True, "ocr_confidence": 0.1}, "source_only"),
        ({"text": "", "visual_text": "A bicycle has wheels."}, "source_only"),
        ({"text": "A bicycle is a bicycle."}, "needs_binding"),
    ],
)
def test_uncertain_or_repeated_words_offer_no_answer(request_data, monkeypatch, overrides, state):
    read = CourseMaterialService.page_text

    def uncertain(self, *args):
        result = read(self, *args)
        result["page"].update(overrides)
        return result

    monkeypatch.setattr(CourseMaterialService, "page_text", uncertain)
    receipt = preview_reasoning_lab(**request_data)
    assert receipt["state"] == state
    assert "comparison" not in receipt and "view" not in receipt
    assert "source" in receipt["allowed"]


@pytest.mark.parametrize(
    "text, word, reason",
    [
        ("氧气不燃烧。", "不", "negation_selected"),
        ("氧气不能燃烧。", "不能燃烧", "negation_selected"),
        ("鲸不是鱼。", "不是", "negation_selected"),
        ("鲸并非鱼。", "并非", "negation_selected"),
        ("行人不得通行。", "不得", "negation_selected"),
        ("此处无信号。", "无", "negation_selected"),
        ("此为非金属。", "非", "negation_selected"),
        ("Do NOT enter.", "NOT enter", "negation_selected"),
        ("Never run indoors.", "Never", "negation_selected"),
        ("Neither route is safe.", "Neither", "negation_selected"),
        ("Travel without luggage.", "without", "negation_selected"),
        ("If all students have badges", "badges", "incomplete_sentence"),
        ("Only students with badges can\nNext sentence.", "badges", "incomplete_sentence"),
        ("上一句。只有佩证的学生才能\n下一句。", "佩证", "incomplete_sentence"),
        ("只有佩证的学生", "佩证", "incomplete_sentence"),
        ("如果天气晴朗，", "天气", "incomplete_sentence"),
        ("气体。", "气体", "incomplete_sentence"),
        ("原句包含原句。", "原句", "repeated_answer"),
        ("A notebook has pages", "notebook", None),
        ("非常重要的条件是佩证。", "非常", None),
        ("只有佩证的学生才能入内", "佩证", None),
        ("No smoking.", "smoking", None),
        ("平衡很重要。骑行需要平衡。", "平衡", None),
    ],
)
def test_cloze_checks_only_the_selected_sentence(request_data, monkeypatch, text, word, reason):
    page = binding.PageSource(text, "page", _sha(text), True)
    monkeypatch.setattr("deeptutor.services.reasoning_labs.preview.verified_page", lambda _: page)
    start = text.index(word)
    request_data["origin"].update(start=start, end=start + len(word), quote_digest=_sha(word))
    result = preview_reasoning_lab(**request_data)
    if reason is None:
        assert result["state"] == "await_prediction"
        assert result["view"]["left"] + word + result["view"]["right"] in text
    else:
        assert result["state"] == "needs_binding"
        assert result["reason_code"] == reason
        assert {"source", "reselect"} <= set(result["allowed"])
        assert "comparison" not in result and "view" not in result


def test_another_account_or_workspace_cannot_reuse_coordinates(request_data, tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "SYSTEM_ROOT", tmp_path / "system")
    account = CurrentUser("other", "other", "user", UserScope("user", "other", tmp_path / "other"))
    with paths.user_context(account), pytest.raises(CourseNotFoundError):
        preview_reasoning_lab(**request_data)
    service = get_content_workspace_service()
    workspace_id = service.create_workspace("Second")["workspace_id"]
    with workspace_context(workspace_id), pytest.raises(CourseNotFoundError):
        preview_reasoning_lab(**request_data)
    service.update_workspace(workspace_id, archived=True)
    with workspace_context(workspace_id), pytest.raises(PermissionError):
        preview_reasoning_lab(**request_data)


def test_permission_revocation_during_read_refuses_response(request_data, monkeypatch):
    grants = iter([True, False])

    def check(_material_id):
        if not next(grants):
            raise PermissionError

    monkeypatch.setattr(binding, "assert_learning_material", check)
    with pytest.raises(PermissionError):
        preview_reasoning_lab(**request_data)
