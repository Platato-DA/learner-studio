# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Course API and course-state aggregation tests."""

from __future__ import annotations

import importlib
import json

import pytest

pytest.importorskip("fastapi")

FastAPI = pytest.importorskip("fastapi").FastAPI
TestClient = pytest.importorskip("fastapi.testclient").TestClient

courses_router_module = importlib.import_module("deeptutor.api.routers.courses")
courses_service_module = importlib.import_module("deeptutor.services.courses")
courses_router = courses_router_module.router

from deeptutor.services.courses import COURSE_RESOURCE_KINDS, CourseService


class _FailingSubsystem:
    def __getattr__(self, _name: str):
        raise RuntimeError("subsystem unavailable")


def _build_app() -> FastAPI:
    app = FastAPI()
    app.include_router(courses_router, prefix="/api/courses")
    return app


@pytest.fixture
def course_service(tmp_path, monkeypatch) -> CourseService:
    service = CourseService(root=tmp_path / "courses")
    monkeypatch.setattr(courses_router_module, "get_course_service", lambda: service)
    monkeypatch.setattr(courses_service_module, "get_course_service", lambda: service)
    return service


@pytest.fixture
def failing_subsystems(monkeypatch) -> None:
    monkeypatch.setattr(
        "deeptutor.multi_user.knowledge_access.current_kb_manager",
        lambda: _FailingSubsystem(),
    )
    monkeypatch.setattr(
        "deeptutor.book.storage.get_book_storage",
        lambda: _FailingSubsystem(),
    )
    monkeypatch.setattr(
        "deeptutor.services.notebook.service.get_notebook_manager",
        lambda: _FailingSubsystem(),
    )
    monkeypatch.setattr(
        "deeptutor.learning.service.LearningService",
        lambda: _FailingSubsystem(),
    )
    monkeypatch.setattr(
        "deeptutor.reading.catalog_store.ReadingCatalogStore",
        lambda: _FailingSubsystem(),
    )
    monkeypatch.setattr(
        "deeptutor.services.partners.get_partner_manager",
        lambda: _FailingSubsystem(),
    )
    monkeypatch.setattr(
        "deeptutor.services.session.get_session_store",
        lambda: _FailingSubsystem(),
    )
    monkeypatch.setattr(
        "deeptutor.services.session.get_sqlite_session_store",
        lambda: _FailingSubsystem(),
    )


def _create_course(client: TestClient, **overrides) -> dict:
    payload = {"name": "Calculus", "description": "Limits and derivatives"} | overrides
    response = client.post("/api/courses", json=payload)
    assert response.status_code == 200
    return response.json()["course"]


def test_learning_space_goal_fields_and_legacy_course_defaults(
    course_service: CourseService,
) -> None:
    course_service.root.mkdir()
    course_service.index_file.write_text('{"courses":[{"id":"course_previous","name":"Calculus"}]}')
    with TestClient(_build_app()) as client:
        legacy = client.get("/api/courses").json()["courses"][0]
        assert (legacy["kind"], legacy["subject_family"], legacy["goal"]) == (
            "course",
            "general",
            None,
        )
        study = _create_course(
            client,
            name="法考民法",
            description="",
            kind="goal",
            goal={
                "description": "  掌握合同法基本规则  ",
                "deadline": "2027-02-15",
                "weekly_minutes": 300,
            },
        )
        assert study["kind"] == "goal"
        assert study["subject_family"] == "humanities"
        assert study["goal"] == {
            "description": "掌握合同法基本规则",
            "deadline": "2027-02-15",
            "weekly_minutes": 300,
        }
        updated = client.patch(f"/api/courses/{study['id']}", json={"subject_family": "general"})
        assert updated.status_code == 200
        assert updated.json()["course"]["goal"] == study["goal"]
        reloaded = CourseService(root=course_service.root).get(study["id"])
        assert reloaded.subject_family == "general"
        assert reloaded.goal.weekly_minutes == 300


@pytest.mark.parametrize(
    "goal, status",
    [
        (None, 400),
        ({"description": "   "}, 400),
        ({"description": "Learn statistics", "deadline": "2027-02-30"}, 400),
        ({"description": "Learn statistics", "weekly_minutes": True}, 422),
        ({"description": "Learn statistics", "weekly_minutes": 10081}, 422),
    ],
)
def test_invalid_goals_are_rejected_without_saving(
    course_service: CourseService, goal, status
) -> None:
    with TestClient(_build_app()) as client:
        created = client.post(
            "/api/courses", json={"name": "Statistics", "kind": "goal", "goal": goal}
        )
        assert created.status_code == status
    assert course_service.list_courses() == []


def test_roadmap_proposal_is_read_only_and_confirmation_replays_safely(
    course_service, monkeypatch
) -> None:
    from deeptutor.services import goal_roadmap

    model_calls = []

    async def suggest(**kwargs):
        model_calls.append(kwargs)
        return '```json\n{"units":[{"title":"Represent variables","topics":["Identify a variable"]}]}\n```'

    monkeypatch.setattr(goal_roadmap, "complete", suggest)
    with TestClient(_build_app()) as client:
        course = _create_course(
            client,
            kind="goal",
            goal={"description": "Learn distributions", "weekly_minutes": 120},
            instructions="Private instruction outside the goal record",
        )
        base = f"/api/courses/{course['id']}"
        draft = client.post(f"{base}/roadmap/proposal", json={"language": "en"})
        assert draft.status_code == 200
        proposal = draft.json()
        assert proposal["units"][0]["source"] == "ai_suggestion"
        assert len(model_calls) == 1
        assert model_calls[0]["max_retries"] == 0
        prompt = json.loads(model_calls[0]["prompt"])
        assert prompt["weekly_minutes"] == 120
        assert prompt["goal"] == "Learn distributions"
        assert "Private instruction" not in model_calls[0]["prompt"]
        assert course_service.get(course["id"]).syllabus == []

        confirmation = {
            "confirmed": False,
            "revision": proposal["revision"],
            "units": [
                {"title": "Identify variables", "topics": ["Distinguish discrete and continuous"]}
            ],
        }
        assert client.post(f"{base}/roadmap/confirm", json=confirmation).status_code == 422
        assert course_service.get(course["id"]).syllabus == []

        confirmation["confirmed"] = True
        saved = client.post(f"{base}/roadmap/confirm", json=confirmation)
        assert saved.status_code == 200
        first = saved.json()["course"]["syllabus"][0]
        assert (first["title"], first["source"], first["covered"]) == (
            "Identify variables",
            "ai_suggestion",
            False,
        )
        assert (
            client.patch(f"{base}/syllabus/{first['id']}", json={"covered": True}).status_code
            == 200
        )
        replay = client.post(f"{base}/roadmap/confirm", json=confirmation)
        assert replay.status_code == 200
        assert replay.json()["course"]["syllabus"] == [{**first, "covered": True}]
        assert len(model_calls) == 1

        changed = client.post(
            f"{base}/roadmap/confirm", json={**confirmation, "units": [{"title": "Stale draft"}]}
        )
        assert changed.status_code == 409
        assert course_service.get(course["id"]).syllabus[0].title == "Identify variables"

        official = client.put(
            f"{base}/syllabus",
            json={"units": [{"title": "Official outline", "source": "imported"}]},
        )
        assert official.status_code == 200
        assert official.json()["course"]["syllabus"][0]["source"] == "imported"


def test_roadmap_does_not_fall_back_to_an_admin_model(course_service, monkeypatch) -> None:
    from types import SimpleNamespace

    from deeptutor.services import goal_roadmap

    monkeypatch.setattr(goal_roadmap, "get_current_user", lambda: SimpleNamespace(is_admin=False))
    monkeypatch.setattr(goal_roadmap, "assert_learning_surface", lambda _surface: None)
    monkeypatch.setattr(goal_roadmap, "apply_learning_policy", lambda payload: payload)
    monkeypatch.setattr(
        goal_roadmap, "allowed_llm_options", lambda: {"active": None, "options": []}
    )

    def fail_on_call(*_args):
        pytest.fail("A learner without an assigned model must not reach the global model")

    monkeypatch.setattr(goal_roadmap, "activate_llm_selection", fail_on_call)
    with TestClient(_build_app()) as client:
        study = _create_course(client, kind="goal", goal={"description": "Learn distributions"})
        response = client.post(f"/api/courses/{study['id']}/roadmap/proposal", json={})
        assert response.status_code == 503
        assert "Set up a model" in response.json()["detail"]
        assert course_service.get(study["id"]).syllabus == []


def test_attach_and_detach_resource_round_trip(course_service: CourseService) -> None:
    with TestClient(_build_app()) as client:
        course = _create_course(client)
        attached = client.post(
            f"/api/courses/{course['id']}/resources",
            json={"kind": "book", "ref_id": "book-1", "label": "Analysis I"},
        )

        assert attached.status_code == 200
        resource = attached.json()["resource"]
        assert resource["kind"] == "book"
        assert resource["ref_id"] == "book-1"
        assert resource["label"] == "Analysis I"

        listing = client.get("/api/courses").json()["courses"]
        assert listing[0]["resources"] == [resource]

        detached = client.delete(f"/api/courses/{course['id']}/resources/{resource['id']}")
        assert detached.status_code == 200
        assert detached.json() == {"deleted": True}
        assert client.get("/api/courses").json()["courses"][0]["resources"] == []

        missing = client.delete(f"/api/courses/{course['id']}/resources/{resource['id']}")
        assert missing.status_code == 404


def test_duplicate_resource_attach_is_idempotent(course_service: CourseService) -> None:
    with TestClient(_build_app()) as client:
        course = _create_course(client)
        url = f"/api/courses/{course['id']}/resources"
        payload = {"kind": "notebook", "ref_id": "nb-1", "label": "Problem notes"}

        first = client.post(url, json=payload)
        second = client.post(url, json=payload)

        assert first.status_code == second.status_code == 200
        assert first.json()["resource"]["id"] == second.json()["resource"]["id"]
        stored = client.get("/api/courses").json()["courses"][0]["resources"]
        assert len(stored) == 1


def test_unknown_resource_kind_returns_400(course_service: CourseService) -> None:
    with TestClient(_build_app()) as client:
        course = _create_course(client)
        response = client.post(
            f"/api/courses/{course['id']}/resources",
            json={"kind": "video_library", "ref_id": "videos"},
        )

    assert response.status_code == 400
    assert response.json()["detail"] == "Unknown resource kind"


def test_missing_course_returns_404(course_service: CourseService) -> None:
    with TestClient(_build_app()) as client:
        attach = client.post(
            "/api/courses/course_missing/resources",
            json={"kind": "book", "ref_id": "book-1"},
        )
        detach = client.delete("/api/courses/course_missing/resources/resource_missing")
        state = client.get("/api/courses/course_missing/state")

    assert attach.status_code == 404
    assert detach.status_code == 404
    assert state.status_code == 404


def test_state_degrades_when_every_subsystem_fails(
    course_service: CourseService,
    failing_subsystems: None,
) -> None:
    with TestClient(_build_app()) as client:
        course = _create_course(client, instructions="Use epsilon-delta proofs.")
        for kind in COURSE_RESOURCE_KINDS:
            attached = client.post(
                f"/api/courses/{course['id']}/resources",
                json={"kind": kind, "ref_id": f"missing-{kind}"},
            )
            assert attached.status_code == 200
        response = client.get(f"/api/courses/{course['id']}/state")

    assert response.status_code == 200
    state = response.json()
    assert state["course"]["instructions"] == "Use epsilon-delta proofs."
    assert len(state["resources"]) == len(COURSE_RESOURCE_KINDS)
    assert all(resource["available"] is False for resource in state["resources"])
    assert all(resource["detail"] == {} for resource in state["resources"])
    assert state["sessions"] == {"active": 0, "archived": 0, "recent": []}
    assert state["mastery"] == {"paths": []}
    assert state["question_bank"] == {
        "total": 0,
        "wrong": 0,
        "weak_categories": [],
    }
    assert state["syllabus"] == {
        "total": 0,
        "covered": 0,
        "next": None,
        "units": [],
    }
    assert state["reading"] == {"workspaces": []}


def test_resource_candidates_literal_route_and_empty_fallbacks(
    course_service: CourseService,
    failing_subsystems: None,
) -> None:
    with TestClient(_build_app()) as client:
        response = client.get("/api/courses/resource-candidates")

    assert response.status_code == 200
    candidates = response.json()["candidates"]
    assert set(candidates) == set(COURSE_RESOURCE_KINDS)
    assert all(rows == [] for rows in candidates.values())


def test_create_and_patch_course_learning_defaults(course_service: CourseService) -> None:
    with TestClient(_build_app()) as client:
        course = _create_course(client, instructions="Show every algebra step.")
        response = client.patch(
            f"/api/courses/{course['id']}",
            json={
                "instructions": "Prefer geometric intuition.",
                "default_capability": "deep_solve",
                "default_persona": "socratic",
            },
        )

    assert response.status_code == 200
    updated = response.json()["course"]
    assert updated["name"] == "Calculus"
    assert updated["instructions"] == "Prefer geometric intuition."
    assert updated["default_capability"] == "deep_solve"
    assert updated["default_persona"] == "socratic"


def test_archive_round_trip_keeps_course_in_listing(course_service: CourseService) -> None:
    with TestClient(_build_app()) as client:
        course = _create_course(client)
        _create_course(client, name="Linear Algebra")
        before = client.get("/api/courses").json()["courses"]
        before_ids = {item["id"] for item in before}

        archived_response = client.patch(
            f"/api/courses/{course['id']}",
            json={"status": "archived"},
        )
        archived = archived_response.json()["course"]
        during = client.get("/api/courses").json()["courses"]

        restored_response = client.patch(
            f"/api/courses/{course['id']}",
            json={"status": "active"},
        )
        restored = restored_response.json()["course"]
        after = client.get("/api/courses").json()["courses"]

    assert archived_response.status_code == 200
    assert archived["status"] == "archived"
    assert archived["archived_at"]
    assert len(during) == len(before)
    assert {item["id"] for item in during} == before_ids
    assert restored_response.status_code == 200
    assert restored["status"] == "active"
    assert not restored["archived_at"]
    assert len(after) == len(before)
    assert {item["id"] for item in after} == before_ids


def test_invalid_course_status_returns_400(course_service: CourseService) -> None:
    with TestClient(_build_app()) as client:
        course = _create_course(client)
        response = client.patch(
            f"/api/courses/{course['id']}",
            json={"status": "finished"},
        )

    assert response.status_code == 400
    assert "Unknown course status" in response.json()["detail"]


def test_put_syllabus_replaces_drops_blanks_and_renumbers(
    course_service: CourseService,
) -> None:
    with TestClient(_build_app()) as client:
        course = _create_course(client)
        url = f"/api/courses/{course['id']}/syllabus"
        initial = client.put(
            url,
            json={"units": [{"title": "Limits"}, {"title": "Derivatives"}]},
        )
        replacement = client.put(
            url,
            json={
                "units": [
                    {"title": "   ", "topics": ["dropped"]},
                    {"title": "Integrals", "topics": ["Riemann sums"]},
                    {"title": "Series"},
                ]
            },
        )

    assert initial.status_code == 200
    assert replacement.status_code == 200
    units = replacement.json()["course"]["syllabus"]
    assert [unit["title"] for unit in units] == ["Integrals", "Series"]
    assert [unit["position"] for unit in units] == [0, 1]
    assert all(unit["title"] not in {"Limits", "Derivatives"} for unit in units)


def test_put_syllabus_preserves_covered_for_existing_id(
    course_service: CourseService,
) -> None:
    with TestClient(_build_app()) as client:
        course = _create_course(client)
        syllabus_url = f"/api/courses/{course['id']}/syllabus"
        created = client.put(syllabus_url, json={"units": [{"title": "Limits"}]})
        unit_id = created.json()["course"]["syllabus"][0]["id"]
        toggled = client.patch(
            f"{syllabus_url}/{unit_id}",
            json={"covered": True},
        )
        replaced = client.put(
            syllabus_url,
            json={
                "units": [
                    {
                        "id": unit_id,
                        "title": "Limits and continuity",
                        "covered": False,
                    }
                ]
            },
        )

    assert toggled.status_code == 200
    assert replaced.status_code == 200
    unit = replaced.json()["course"]["syllabus"][0]
    assert unit["id"] == unit_id
    assert unit["covered"] is True


def test_patch_syllabus_unit_toggles_and_unknown_is_404(
    course_service: CourseService,
) -> None:
    with TestClient(_build_app()) as client:
        course = _create_course(client)
        syllabus_url = f"/api/courses/{course['id']}/syllabus"
        created = client.put(syllabus_url, json={"units": [{"title": "Limits"}]})
        unit_id = created.json()["course"]["syllabus"][0]["id"]

        covered = client.patch(f"{syllabus_url}/{unit_id}", json={"covered": True})
        uncovered = client.patch(f"{syllabus_url}/{unit_id}", json={"covered": False})
        missing = client.patch(f"{syllabus_url}/unit_missing", json={"covered": True})

    assert covered.status_code == 200
    assert covered.json()["unit"]["covered"] is True
    assert uncovered.status_code == 200
    assert uncovered.json()["unit"]["covered"] is False
    assert missing.status_code == 404
    assert missing.json()["detail"] == "Syllabus unit not found"


def test_state_reports_syllabus_progress_and_next_unit(
    course_service: CourseService,
    failing_subsystems: None,
) -> None:
    with TestClient(_build_app()) as client:
        course = _create_course(client)
        syllabus_url = f"/api/courses/{course['id']}/syllabus"
        created = client.put(
            syllabus_url,
            json={
                "units": [
                    {"title": "Limits", "topics": ["Continuity"]},
                    {"title": "Derivatives", "topics": ["Chain rule"]},
                ]
            },
        )
        units = created.json()["course"]["syllabus"]
        client.patch(f"{syllabus_url}/{units[0]['id']}", json={"covered": True})
        response = client.get(f"/api/courses/{course['id']}/state")

    assert response.status_code == 200
    syllabus = response.json()["syllabus"]
    assert syllabus["total"] == 2
    assert syllabus["covered"] == 1
    assert syllabus["next"] == {
        "id": units[1]["id"],
        "title": "Derivatives",
        "position": 1,
    }
    assert [unit["covered"] for unit in syllabus["units"]] == [True, False]
    assert [unit["wrong_questions"] for unit in syllabus["units"]] == [0, 0]


def test_syllabus_wrong_questions_use_bidirectional_substring_matching(
    course_service: CourseService,
    failing_subsystems: None,
    monkeypatch,
) -> None:
    from deeptutor.services import courses_state

    async def question_bank_state(_session_ids: set[str]) -> dict:
        return {
            "total": 12,
            "wrong": 9,
            "weak_categories": [
                {"name": "LINEAR ALGEBRA", "wrong": 3},
                {"name": "Differential Equations", "wrong": 4},
                {"name": "Geometry", "wrong": 2},
            ],
        }

    monkeypatch.setattr(courses_state, "_question_bank_state", question_bank_state)

    with TestClient(_build_app()) as client:
        course = _create_course(client)
        client.put(
            f"/api/courses/{course['id']}/syllabus",
            json={
                "units": [
                    {"title": "Vectors", "topics": ["algebra"]},
                    {
                        "title": "ODEs",
                        "topics": ["Differential Equations for Engineers"],
                    },
                    {"title": "Limits", "topics": ["Calculus"]},
                ]
            },
        )
        response = client.get(f"/api/courses/{course['id']}/state")

    assert response.status_code == 200
    assert [unit["wrong_questions"] for unit in response.json()["syllabus"]["units"]] == [
        3,
        4,
        0,
    ]


def test_legacy_six_field_courses_json_still_loads(course_service: CourseService) -> None:
    course_service.root.mkdir(parents=True, exist_ok=True)
    course_service.index_file.write_text(
        json.dumps(
            {
                "courses": [
                    {
                        "id": "course_legacy",
                        "name": "Legacy physics",
                        "description": "Six-field folder",
                        "color": "#3F6F8F",
                        "created_at": 10.0,
                        "updated_at": 20.0,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    with TestClient(_build_app()) as client:
        response = client.get("/api/courses")

    assert response.status_code == 200
    course = response.json()["courses"][0]
    assert course["id"] == "course_legacy"
    assert course["instructions"] == ""
    assert course["agent_notes"] == ""
    assert course["default_capability"] == ""
    assert course["default_persona"] == ""
    assert course["resources"] == []


def test_put_syllabus_preserves_metadata_for_existing_id(
    course_service: CourseService,
    monkeypatch,
) -> None:
    """A rewrite that omits weight/exam_date/source keeps the stored values."""
    monkeypatch.setattr(courses_router_module, "_realign_materials", lambda _course: None)
    with TestClient(_build_app()) as client:
        course = _create_course(client)
        syllabus_url = f"/api/courses/{course['id']}/syllabus"
        created = client.put(
            syllabus_url,
            json={
                "units": [
                    {
                        "title": "Limits",
                        "weight": 40,
                        "exam_date": "2026-12-15",
                        "source": "imported",
                    }
                ]
            },
        )
        unit_id = created.json()["course"]["syllabus"][0]["id"]
        replaced = client.put(
            syllabus_url,
            json={"units": [{"id": unit_id, "title": "Limits", "topics": ["eps"]}]},
        )

    assert replaced.status_code == 200
    unit = replaced.json()["course"]["syllabus"][0]
    assert unit["weight"] == 40
    assert unit["exam_date"] == "2026-12-15"
    assert unit["source"] == "imported"


def test_put_syllabus_explicit_null_and_empty_clear_metadata(
    course_service: CourseService,
    monkeypatch,
) -> None:
    """`weight: null` and `exam_date: ""` are sent, so they clear — absent keeps."""
    monkeypatch.setattr(courses_router_module, "_realign_materials", lambda _course: None)
    with TestClient(_build_app()) as client:
        course = _create_course(client)
        syllabus_url = f"/api/courses/{course['id']}/syllabus"
        created = client.put(
            syllabus_url,
            json={
                "units": [
                    {
                        "title": "Limits",
                        "weight": 40,
                        "exam_date": "2026-12-15",
                        "source": "imported",
                    }
                ]
            },
        )
        unit_id = created.json()["course"]["syllabus"][0]["id"]
        replaced = client.put(
            syllabus_url,
            json={
                "units": [
                    {
                        "id": unit_id,
                        "title": "Limits",
                        "weight": None,
                        "exam_date": "",
                        "source": "manual",
                    }
                ]
            },
        )

    assert replaced.status_code == 200
    unit = replaced.json()["course"]["syllabus"][0]
    assert unit["weight"] is None
    assert unit["exam_date"] == ""
    assert unit["source"] == "manual"


def test_put_syllabus_realigns_every_material(
    course_service: CourseService,
    monkeypatch,
) -> None:
    """After a save, each stored material re-runs point↔unit matching."""
    import deeptutor.services.course_materials as course_materials

    materials = [
        type("M", (), {"id": "mat-1"})(),
        type("M", (), {"id": "mat-2"})(),
    ]
    calls: list[tuple[str, str, list]] = []

    class _Materials:
        def list_materials(self, course_id: str):
            return materials

        def realign(self, course_id, material_id, units):
            calls.append((course_id, material_id, units))
            if material_id == "mat-1":
                raise course_materials.MaterialConflictError("no pages")
            return object()

    monkeypatch.setattr(course_materials, "get_course_material_service", lambda: _Materials())

    with TestClient(_build_app()) as client:
        course = _create_course(client)
        response = client.put(
            f"/api/courses/{course['id']}/syllabus",
            json={"units": [{"title": "Limits"}]},
        )

    assert response.status_code == 200
    assert [call[1] for call in calls] == ["mat-1", "mat-2"]
    assert calls[0][0] == course["id"]
    assert calls[0][2] == response.json()["course"]["syllabus"]


def test_put_syllabus_survives_realign_errors(
    course_service: CourseService,
    monkeypatch,
) -> None:
    """A material that blows up inside realign never fails the syllabus save."""
    import deeptutor.services.course_materials as course_materials

    class _Materials:
        def list_materials(self, course_id: str):
            return [type("M", (), {"id": "mat-bad"})()]

        def realign(self, course_id, material_id, units):
            raise RuntimeError("pages unreadable")

    monkeypatch.setattr(course_materials, "get_course_material_service", lambda: _Materials())

    with TestClient(_build_app()) as client:
        course = _create_course(client)
        response = client.put(
            f"/api/courses/{course['id']}/syllabus",
            json={"units": [{"title": "Limits"}]},
        )

    assert response.status_code == 200
    assert response.json()["course"]["syllabus"][0]["title"] == "Limits"


def test_glossary_endpoints_round_trip(
    course_service: CourseService,
    monkeypatch,
) -> None:
    """GET derives from materials; PUT stores a translation keyed by term."""
    from deeptutor.services.course_glossary import CourseGlossaryService
    import deeptutor.services.course_materials as course_materials

    monkeypatch.setattr(
        course_materials,
        "get_course_material_service",
        lambda: type("S", (), {"list_materials": lambda self, _cid: []})(),
    )
    monkeypatch.setattr(
        "deeptutor.services.course_glossary.get_course_glossary_service",
        lambda: CourseGlossaryService(root=course_service.root / "gloss"),
    )

    with TestClient(_build_app()) as client:
        course = _create_course(client)
        empty = client.get(f"/api/courses/{course['id']}/glossary")
        assert empty.status_code == 200
        assert empty.json()["entries"] == []

        saved = client.put(
            f"/api/courses/{course['id']}/glossary",
            json={"term": "gradient", "translation": "梯度"},
        )
        assert saved.status_code == 200
        entries = saved.json()["entries"]
        assert len(entries) == 1
        assert entries[0]["term"] == "gradient"
        assert entries[0]["origin"] == "suggested"
        assert entries[0]["translations"][0]["text"] == "梯度"

        removed = client.put(
            f"/api/courses/{course['id']}/glossary",
            json={"term": "gradient", "translation": ""},
        )
        assert removed.status_code == 200
        assert removed.json()["entries"] == []

        missing = client.get("/api/courses/course_missing/glossary")
        assert missing.status_code == 404


class _EmptySessionStore:
    def __init__(self) -> None:
        self.updates: list[tuple[str, dict[str, object]]] = []

    async def update_session_preferences(self, session_id: str, updates: dict[str, object]) -> bool:
        self.updates.append((session_id, updates))
        return True


def test_delete_course_preserves_materials_by_default_and_deletes_only_when_requested(
    course_service: CourseService,
    tmp_path,
    monkeypatch,
) -> None:
    import deeptutor.services.course_materials as course_materials_module

    class MaterialStub:
        def __init__(self) -> None:
            self.deleted: list[str] = []

        def list_materials(self, course_id: str):
            return [object()] if course_id else []

        def list_removed_materials(self, course_id: str):
            return []

        def course_directory(self, course_id: str):
            return tmp_path / "course-materials" / course_id

        def delete_course_materials(self, course_id: str):
            self.deleted.append(course_id)
            directory = self.course_directory(course_id)
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "lecture.pdf").write_bytes(b"pdf")
            return {"deleted": 1, "path": str(directory)}

    async def no_sessions(_store):
        return []

    materials = MaterialStub()
    store = _EmptySessionStore()
    monkeypatch.setattr(course_materials_module, "get_course_material_service", lambda: materials)
    monkeypatch.setattr(courses_router_module, "get_session_store", lambda: store)
    monkeypatch.setattr(courses_router_module, "list_all_sessions_snapshot", no_sessions)

    with TestClient(_build_app()) as client:
        legacy = _create_course(client, name="Legacy client course")
        preserved = client.delete(f"/api/courses/{legacy['id']}")
        assert preserved.status_code == 200
        assert preserved.json()["materials"]["action"] == "preserved"
        assert materials.deleted == []

        explicit = _create_course(client, name="Explicit deletion")
        deleted = client.delete(f"/api/courses/{explicit['id']}?delete_materials=true")
        assert deleted.status_code == 200
        assert deleted.json()["materials"] == {
            "action": "deleted",
            "count": 1,
            "path": str(tmp_path / "course-materials" / explicit["id"]),
        }
        assert materials.deleted == [explicit["id"]]
        assert client.get("/api/courses").json()["courses"] == []
