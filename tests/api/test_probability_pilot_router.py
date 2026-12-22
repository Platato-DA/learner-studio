"""HTTP tests for the additive probability pilot router and its auth surface."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib
import time

import pytest

pytest.importorskip("fastapi")
FastAPI = pytest.importorskip("fastapi").FastAPI
TestClient = pytest.importorskip("fastapi.testclient").TestClient
fitz = pytest.importorskip("fitz")

from deeptutor.api.routers.auth import (
    _LEARNER_READING_WORKFLOW_ROUTES,
    _learning_surface_for_path,
    require_learning_surface,
)
from deeptutor.services.course_materials import CourseMaterialService
from deeptutor.services.courses import CourseService
from deeptutor.services.probability_pilot import (
    ENV_FLAG,
    ProbabilityPilotStore,
)
from deeptutor.services.sample_course import SampleSpaceService

materials_router_module = importlib.import_module("deeptutor.api.routers.course_materials")
pilot_router_module = importlib.import_module("deeptutor.api.routers.probability_pilot")
courses_service_module = importlib.import_module("deeptutor.services.courses")

T0 = datetime(2026, 12, 15, 8, 0, tzinfo=timezone.utc)

ROUTES = (
    ("GET", "/status"),
    ("POST", "/start"),
    ("POST", "/answer"),
    ("POST", "/reveal"),
    ("POST", "/draft"),
    ("POST", "/advance"),
    ("POST", "/dispute"),
    ("POST", "/dispute/resolve"),
    ("POST", "/clear"),
)


def _route_template(suffix: str) -> str:
    return "/api/learner/courses/{course_id}/probability-pilot" + suffix


def _pdf(pages: list[tuple[str, list[str]]]) -> bytes:
    document = fitz.open()
    try:
        for title, lines in pages:
            page = document.new_page()
            page.insert_text((72, 96), title, fontsize=16)
            y = 136.0
            for line in lines:
                page.insert_text((72, y), line, fontsize=10)
                y += 20.0
        return document.tobytes()
    finally:
        document.close()


HANDOUT_V1 = _pdf(
    [
        (
            "Conditional Probability Handout",
            [
                "Conditional probability narrows the denominator to the given condition.",
                "Given a club member, P(ball) = 10/16 = 5/8.",
                "Given excellent homework, P(English) = 8/12 = 2/3.",
            ],
        ),
        (
            "Independence",
            [
                "Independent events satisfy the product rule.",
                "Mutually exclusive events are not independent.",
            ],
        ),
    ]
)

HANDOUT_V2 = _pdf(
    [
        (
            "Conditional Probability Handout v2",
            [
                "Conditional probability narrows the denominator to the given condition.",
                "Given a club member, P(ball) = 10/16 = 5/8 (second edition).",
            ],
        )
    ]
)


class Clock:
    def __init__(self) -> None:
        self.current = T0

    def __call__(self) -> datetime:
        return self.current

    def advance(self, **kwargs) -> None:
        self.current = self.current + timedelta(**kwargs)


@pytest.fixture()
def api(tmp_path, monkeypatch):
    monkeypatch.setenv(ENV_FLAG, "1")
    workspace = tmp_path / "workspace"
    courses = CourseService(root=workspace / "courses")
    materials = CourseMaterialService(root=workspace / "course-materials")
    samples = SampleSpaceService(courses, materials)
    clock = Clock()
    store = ProbabilityPilotStore(
        root=workspace / "probability-pilot",
        materials=materials,
        courses=courses,
        sample_spaces=samples,
        now=clock,
    )
    course = courses.create(name="HTTP 概率讲义", subject_family="stem")

    monkeypatch.setattr(materials_router_module, "get_course_service", lambda: courses)
    monkeypatch.setattr(materials_router_module, "get_course_material_service", lambda: materials)
    monkeypatch.setattr(courses_service_module, "get_course_service", lambda: courses)
    monkeypatch.setattr(pilot_router_module, "get_probability_pilot_store", lambda: store)
    # The course-materials upload authenticates through its own surface; this
    # isolated app exercises only the two routers, not account login.
    monkeypatch.setattr(
        materials_router_module, "require_learning_surface", lambda: None, raising=False
    )

    app = FastAPI()
    app.include_router(materials_router_module.router, prefix="/api/courses")
    app.include_router(pilot_router_module.router, prefix="/api/learner")
    app.dependency_overrides[require_learning_surface] = lambda: None
    with TestClient(app) as client:
        yield {
            "client": client,
            "store": store,
            "courses": courses,
            "materials": materials,
            "clock": clock,
            "workspace": workspace,
            "course_id": course.id,
        }


def _upload(
    client: TestClient, course_id: str, data: bytes, filename: str = "probability-handout.pdf"
):
    return client.post(
        f"/api/courses/{course_id}/materials",
        files={"file": (filename, data, "application/pdf")},
    )


def _wait_material_ready(
    client: TestClient, course_id: str, material_id: str, timeout: float = 20.0
) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        payload = client.get(f"/api/courses/{course_id}/materials/{material_id}").json()
        material = payload["material"]
        if material["status"] not in {"queued", "parsing"}:
            return material
        time.sleep(0.05)
    raise AssertionError("material parsing did not finish")


# ---------------------------------------------------------------------------
# Auth surface and feature switch
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(("method", "suffix"), ROUTES)
def test_new_routes_are_in_the_reading_workflow_allowlist(method: str, suffix: str):
    route = _route_template(suffix)
    path = f"/api/learner/courses/course_abc/probability-pilot{suffix}"
    assert (method, route) in _LEARNER_READING_WORKFLOW_ROUTES
    assert _learning_surface_for_path(path, method, route_path=route) == "reading"
    # Without the resolved template, prefix matching must not admit it.
    assert _learning_surface_for_path(path, method) == ""
    # Wrong method or an extra path segment stays denied.
    wrong_method = "GET" if method == "POST" else "POST"
    assert _learning_surface_for_path(path, wrong_method, route_path=route) == ""
    assert _learning_surface_for_path(f"{path}/extra", method, route_path=f"{route}/extra") == ""


def test_pilot_router_mounts_every_allowlisted_route(api):
    app_routes = {
        (method, route.path)
        for route in pilot_router_module.router.routes
        for method in route.methods
    }
    expected = {
        (method, f"/courses/{{course_id}}/probability-pilot{suffix}") for method, suffix in ROUTES
    }
    assert app_routes == expected
    # Every template appears under the /api/learner prefix in the allowlist.
    for method, suffix in ROUTES:
        assert (method, _route_template(suffix)) in _LEARNER_READING_WORKFLOW_ROUTES


def test_disabled_switch_makes_every_route_404_without_writing_pilot_state(api, monkeypatch):
    client = api["client"]
    course_id = api["course_id"]
    upload = _upload(client, course_id, HANDOUT_V1)
    assert upload.status_code == 200
    material = upload.json()["material"]
    _wait_material_ready(client, course_id, material["id"])
    pilot_dir = api["store"].root
    assert not pilot_dir.exists()

    monkeypatch.setenv(ENV_FLAG, "0")
    status = client.get(f"/api/learner/courses/{course_id}/probability-pilot/status")
    assert status.status_code == 404
    assert status.json()["detail"] == "probability_pilot_disabled"
    assert (
        client.post(
            f"/api/learner/courses/{course_id}/probability-pilot/start", json={}
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/learner/courses/{course_id}/probability-pilot/answer",
            json={
                "concept_id": "conditional_denominator",
                "round_id": "r",
                "item_id": "c1-g1-first",
                "answer": "B",
            },
        ).status_code
        == 404
    )
    assert not pilot_dir.exists()


# ---------------------------------------------------------------------------
# Real upload → pilot flow over HTTP
# ---------------------------------------------------------------------------


def _label(active, prefix):
    return next(c["label"] for c in active["item"]["choices"] if c["text"].startswith(prefix))


def test_real_upload_then_pilot_flow_with_stale_delete_clear_and_replay(api):
    client = api["client"]
    course_id = api["course_id"]
    base = f"/api/learner/courses/{course_id}/probability-pilot"

    assert (
        client.get("/api/learner/courses/course_missing/probability-pilot/status").status_code
        == 404
    )
    invalid = client.post(f"{base}/start", json={"concept_id": "unknown-concept"})
    assert invalid.status_code == 400
    assert invalid.json()["detail"] == "invalid_concept"
    # No material yet: status is available=false and start is refused.
    no_material = client.get(f"{base}/status")
    assert no_material.status_code == 200
    assert no_material.json()["available"] is False
    assert no_material.json()["reason"] == "no_readable_material"
    assert client.post(f"{base}/start", json={}).status_code == 409

    # Real upload through the existing course-materials API.
    upload = _upload(client, course_id, HANDOUT_V1)
    assert upload.status_code == 200
    uploaded = upload.json()["material"]
    material = _wait_material_ready(client, course_id, uploaded["id"])
    assert material["status"] == "ready"
    assert material["page_count"] == 2
    material_id = material["id"]
    version = material["version"]

    status = client.get(f"{base}/status")
    assert status.status_code == 200
    payload = status.json()
    assert payload["mode"] == "material"
    assert payload["available"] is True
    assert payload["material"]["id"] == material_id
    assert payload["material"]["version"] == version
    assert payload["active"] is None
    assert payload["history"] == []
    assert len(payload["concepts"]) == 2

    started = client.post(f"{base}/start", json={"concept_id": "conditional_denominator"})
    assert started.status_code == 200
    active = started.json()["active"]
    round_id = active["round_id"]
    assert active["stage"] == "diagnostic"
    assert active["item"]["id"] == "c1-g1-first"
    assert active["item"]["answer"] is None
    assert active["item"]["answer_revealed"] is False
    assert active["material_id"] == material_id
    assert active["material_version"] == version
    assert active["citation"]["reason"] == "answer_withheld"
    assert active["citation"]["quote"] is None
    wrong_label = _label(active, "10/40")

    # Draft persists and comes back on reload/status.
    draft = client.post(
        f"{base}/draft",
        json={
            "concept_id": "conditional_denominator",
            "round_id": round_id,
            "item_id": "c1-g1-first",
            "draft": "草稿：16 名社团成员中 10 人打球",
        },
    )
    assert draft.status_code == 200
    assert draft.json()["saved"] is True
    assert client.get(f"{base}/status").json()["active"]["draft"].startswith("草稿：")

    # Wrong first answer asks the scope follow-up and keeps the key hidden.
    first = client.post(
        f"{base}/answer",
        json={
            "concept_id": "conditional_denominator",
            "round_id": round_id,
            "item_id": "c1-g1-first",
            "answer": wrong_label,
            "attempt_id": "http-first",
            "material_id": material_id,
            "version": version,
        },
    )
    assert first.status_code == 200
    first_payload = first.json()
    assert first_payload["replayed"] is False
    assert first_payload["attempt"]["verdict"] == "incorrect"
    assert first_payload["active"]["stage"] == "followup"
    assert first_payload["active"]["item"]["id"] == "c1-g1-followup"
    assert first_payload["active"]["draft"] == ""
    assert first_payload["active"]["feedback"]["answer_withheld"] is True

    # Replaying the same attempt id is idempotent (no double write).
    replay = client.post(
        f"{base}/answer",
        json={
            "concept_id": "conditional_denominator",
            "round_id": round_id,
            "item_id": "c1-g1-first",
            "answer": wrong_label,
            "attempt_id": "http-first",
        },
    )
    assert replay.status_code == 200
    assert replay.json()["replayed"] is True
    assert len(replay.json()["history"]) == 1
    assert replay.json()["attempt"]["attempt_id"] == "http-first"

    # Revealing on the follow-up records help before submission.
    hint = client.post(
        f"{base}/reveal",
        json={
            "concept_id": "conditional_denominator",
            "round_id": round_id,
            "item_id": "c1-g1-followup",
            "mode": "hint",
            "material_id": material_id,
            "version": version,
        },
    )
    assert hint.status_code == 200
    assert hint.json()["active"]["hint_mode"] == "hint"
    assert hint.json()["revealed"]["hint"]
    followup = client.post(
        f"{base}/answer",
        json={
            "concept_id": "conditional_denominator",
            "round_id": round_id,
            "item_id": "c1-g1-followup",
            "answer": _label(first_payload["active"], "从社团成员"),
            "attempt_id": "http-followup",
        },
    )
    assert followup.status_code == 200
    assert followup.json()["attempt"]["assisted"] is True
    assert followup.json()["attempt"]["cause"] == "unverified"
    assert followup.json()["active"]["stage"] == "explain"
    explanation = followup.json()["active"]["explanation"]
    assert explanation["cause"] == "unverified"
    assert explanation["cause_label"] == "未确定"
    citation = followup.json()["history"][0]["citation"]
    assert citation["status"] == "verified"
    assert citation["material_id"] == material_id
    assert citation["version"] == version
    assert citation["page"] == 1
    page = client.get(
        f"/api/courses/{course_id}/materials/{material_id}/pages/{citation['page']}"
    ).json()
    assert page["version"] == version
    assert citation["quote"] in page["page"]["text"]
    assert explanation["citation"]["status"] == "verified"
    assert explanation["citation"]["quote"] in page["page"]["text"]

    # Explanation done → new independent question; answers hidden.
    advance = client.post(
        f"{base}/advance",
        json={
            "concept_id": "conditional_denominator",
            "round_id": round_id,
            "action": "explain_done",
        },
    )
    assert advance.status_code == 200
    new_active = advance.json()["active"]
    assert new_active["stage"] == "new"
    new_item = new_active["item"]["id"]
    assert new_item == "c1-g1-new"
    assert new_active["item"]["answer"] is None

    solved = client.post(
        f"{base}/answer",
        json={
            "concept_id": "conditional_denominator",
            "round_id": round_id,
            "item_id": new_item,
            "answer": _label(new_active, "8/12"),
            "attempt_id": "http-new",
            "material_id": material_id,
            "version": version,
        },
    )
    assert solved.status_code == 200
    solved_payload = solved.json()
    assert solved_payload["attempt"]["status"] == "independent_complete"
    assert solved_payload["attempt"]["assisted"] is False
    assert solved_payload["active"]["stage"] == "waiting_delayed"
    assert solved_payload["delayed"]["eligible"] is False
    assert solved_payload["delayed"]["unlock_at"] == "2026-12-16T08:00:00+00:00"
    assert solved_payload["delayed"]["remaining_seconds"] == 86400

    # Delayed retest stays locked until the injected clock reaches 24 hours.
    locked = client.post(
        f"{base}/advance",
        json={
            "concept_id": "conditional_denominator",
            "round_id": round_id,
            "action": "delayed",
        },
    )
    assert locked.status_code == 409
    locked_detail = locked.json()["detail"]
    assert locked_detail["code"] == "delayed_locked"
    assert locked_detail["unlock_at"] == "2026-12-16T08:00:00+00:00"
    assert locked_detail["remaining_seconds"] == 86400

    # Simulated "next day" with the injected clock, not the system clock.
    api["clock"].advance(hours=24)
    unlocked = client.get(f"{base}/status").json()
    assert unlocked["delayed"]["eligible"] is True
    assert unlocked["delayed"]["remaining_seconds"] == 0
    delayed = client.post(
        f"{base}/advance",
        json={
            "concept_id": "conditional_denominator",
            "round_id": round_id,
            "action": "delayed",
        },
    )
    assert delayed.status_code == 200
    delayed_active = delayed.json()["active"]
    assert delayed_active["stage"] == "delayed"
    assert delayed_active["item"]["id"] == "c1-g1-delayed"
    retained = client.post(
        f"{base}/answer",
        json={
            "concept_id": "conditional_denominator",
            "round_id": round_id,
            "item_id": "c1-g1-delayed",
            "answer": _label(delayed_active, "15/20"),
            "attempt_id": "http-delayed",
            "material_id": material_id,
            "version": version,
        },
    )
    assert retained.status_code == 200
    assert retained.json()["attempt"]["status"] == "delayed_retained"
    assert retained.json()["delayed"]["passed"] is True

    # Dispute the retained judgement, revoke it, and redo the item.
    dispute = client.post(
        f"{base}/dispute",
        json={
            "concept_id": "conditional_denominator",
            "round_id": round_id,
            "item_id": "c1-g1-delayed",
            "attempt_id": "http-delayed",
            "note": "想核对条件方向",
        },
    )
    assert dispute.status_code == 200
    assert dispute.json()["dispute_attempt"]["status"] == "disputed"
    assert dispute.json()["delayed"]["passed"] is False
    revoked = client.post(
        f"{base}/dispute/resolve",
        json={
            "concept_id": "conditional_denominator",
            "round_id": round_id,
            "item_id": "c1-g1-delayed",
            "attempt_id": "http-delayed",
            "action": "revoke",
        },
    )
    assert revoked.status_code == 200
    assert revoked.json()["resolved_attempt"]["status"] == "revoked"
    assert revoked.json()["active"]["stage"] == "delayed"
    assert revoked.json()["active"]["can_answer"] is True
    assert revoked.json()["history"][-1]["status"] == "revoked"
    redo = client.post(
        f"{base}/answer",
        json={
            "concept_id": "conditional_denominator",
            "round_id": round_id,
            "item_id": "c1-g1-delayed",
            "answer": _label(delayed_active, "15/20"),
            "attempt_id": "http-delayed-redo",
            "material_id": material_id,
            "version": version,
        },
    )
    assert redo.status_code == 200
    assert redo.json()["attempt"]["status"] == "correction"
    assert redo.json()["delayed"]["passed"] is False
    redo_replay = client.post(
        f"{base}/answer",
        json={
            "concept_id": "conditional_denominator",
            "round_id": round_id,
            "item_id": "c1-g1-delayed",
            "answer": _label(delayed_active, "15/20"),
            "attempt_id": "http-delayed-redo",
        },
    )
    assert redo_replay.status_code == 200
    assert redo_replay.json()["replayed"] is True
    assert len(redo_replay.json()["history"]) == len(redo.json()["history"])
    # Once answered, help cannot be added retroactively.
    late_reveal = client.post(
        f"{base}/reveal",
        json={
            "concept_id": "conditional_denominator",
            "round_id": round_id,
            "item_id": "c1-g1-delayed",
            "mode": "answer",
        },
    )
    assert late_reveal.status_code == 409
    assert late_reveal.json()["detail"] == "already_answered"

    # Clear needs confirmation, then removes records and tombstones the round.
    assert client.post(f"{base}/clear", json={}).status_code == 400
    assert (
        client.post(f"{base}/clear", json={"confirm": False}).json()["detail"] == "confirm_required"
    )
    cleared = client.post(
        f"{base}/clear",
        json={"concept_id": "conditional_denominator", "confirm": True},
    )
    assert cleared.status_code == 200
    assert cleared.json()["cleared"] is True
    assert round_id in cleared.json()["round_ids"]
    empty = client.get(f"{base}/status").json()
    assert empty["active"] is None
    assert empty["history"] == []
    retired = client.post(
        f"{base}/answer",
        json={
            "concept_id": "conditional_denominator",
            "round_id": round_id,
            "item_id": "c1-g1-new",
            "answer": "B",
        },
    )
    assert retired.status_code == 409
    assert retired.json()["detail"] == "retired_round"

    # Fresh round → replace file version over HTTP → stale notice, then new round.
    fresh = client.post(
        f"{base}/start",
        json={"concept_id": "conditional_denominator", "new_round": True},
    )
    assert fresh.status_code == 200
    fresh_active = fresh.json()["active"]
    fresh_round = fresh_active["round_id"]
    assert fresh_round != round_id
    assert fresh_active["citation"]["version"] == version
    assert fresh_active["citation"]["reason"] == "answer_withheld"
    assert fresh_active["citation"]["quote"] is None

    replaced = client.put(
        f"/api/courses/{course_id}/materials/{material_id}/original",
        files={"file": ("probability-handout.pdf", HANDOUT_V2, "application/pdf")},
    )
    assert replaced.status_code == 200
    replaced_material = _wait_material_ready(client, course_id, material_id)
    new_version = replaced_material["version"]
    assert new_version != version
    stale_status = client.get(f"{base}/status").json()
    stale_active = stale_status["active"]
    assert stale_active["round_id"] == fresh_round
    assert stale_active["stale"] is True
    assert stale_active["stale_reason"] == "material_changed"
    assert stale_active["citation"]["status"] == "stale"
    assert stale_active["citation"]["quote"] is None
    assert stale_active["citation"]["page"] is None
    assert stale_active["can_answer"] is False
    assert stale_active["actions"] == []
    stale_answer = client.post(
        f"{base}/answer",
        json={
            "concept_id": "conditional_denominator",
            "round_id": fresh_round,
            "item_id": "c1-g1-first",
            "answer": "B",
            "material_id": material_id,
            "version": version,
        },
    )
    assert stale_answer.status_code == 409
    assert stale_answer.json()["detail"] == "stale_version"
    newer = client.post(
        f"{base}/start",
        json={"concept_id": "conditional_denominator", "new_round": False},
    )
    assert newer.status_code == 200
    newer_active = newer.json()["active"]
    assert newer_active["round_id"] != fresh_round
    assert newer_active["material_version"] == new_version
    assert newer_active["stale"] is False
    reveal = client.post(
        f"{base}/reveal",
        json={
            "concept_id": "conditional_denominator",
            "round_id": newer_active["round_id"],
            "item_id": newer_active["item"]["id"],
            "mode": "answer",
        },
    )
    assert reveal.status_code == 200
    newer_active = reveal.json()["active"]
    assert newer_active["citation"]["status"] == "verified"
    assert newer_active["citation"]["version"] == new_version
    assert "second edition" in newer_active["citation"]["quote"]

    # Delete the source: no quote is shown, records survive until cleared.
    deleted = client.delete(f"/api/courses/{course_id}/materials/{material_id}")
    assert deleted.status_code == 200
    deleted_status = client.get(f"{base}/status").json()
    assert deleted_status["material"] is None
    assert deleted_status["active"]["stale"] is True
    assert deleted_status["active"]["stale_reason"] == "source_deleted"
    assert deleted_status["active"]["citation"]["status"] == "unavailable"
    assert deleted_status["active"]["citation"]["reason"] == "source_deleted"
    assert deleted_status["active"]["citation"]["quote"] is None
    assert deleted_status["active"]["can_answer"] is False
    blocked = client.post(
        f"{base}/answer",
        json={
            "concept_id": "conditional_denominator",
            "round_id": newer_active["round_id"],
            "item_id": "c1-g1-first",
            "answer": "B",
            "material_id": material_id,
            "version": new_version,
        },
    )
    assert blocked.status_code == 409
    assert blocked.json()["detail"] == "source_deleted"
    pilot_doc = api["store"].root / course_id / "conditional_denominator.json"
    assert pilot_doc.exists()
    assert api["store"].root.is_relative_to(api["workspace"])
    final_clear = client.post(f"{base}/clear", json={"confirm": True})
    assert final_clear.status_code == 200
    assert not pilot_doc.exists()
    assert (
        client.post(
            f"{base}/answer",
            json={
                "concept_id": "conditional_denominator",
                "round_id": newer_active["round_id"],
                "item_id": "c1-g1-first",
                "answer": "B",
            },
        ).status_code
        == 409
    )


@pytest.mark.parametrize(
    ("name", "description"),
    [
        ("合同法基础", ""),
        ("English Linguistics II", "This is a syntax seminar, not a probability course."),
        ("合同法案例研读", "只读判例，不涉及概率论。"),
        ("English Research Paper", ""),
        ("非概率论课程", "概率论基础"),
        ("Not a probability course", "Probability theory"),
    ],
)
def test_non_probability_course_status_returns_404_not_a_pilot_payload(
    api, name, description
) -> None:
    client = api["client"]
    other = api["courses"].create(
        name=name, description=description, instructions="概率论基础", subject_family="general"
    )
    assert _upload(client, other.id, HANDOUT_V1, "lecture.pdf").status_code == 200
    response = client.get(f"/api/learner/courses/{other.id}/probability-pilot/status")
    assert response.status_code == 404
    assert response.json()["detail"] == "probability_pilot_not_eligible"
    start = client.post(f"/api/learner/courses/{other.id}/probability-pilot/start", json={})
    assert start.status_code == 404
    assert start.json()["detail"] == "probability_pilot_not_eligible"
