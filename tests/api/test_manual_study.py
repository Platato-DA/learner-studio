"""Actual local HTTP and workspace files. No preview server and no AI."""

from importlib import import_module
from pathlib import Path
import sqlite3
from uuid import uuid4

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
import pytest

from deeptutor.api.routers import manual_study
from deeptutor.api.routers.auth import require_auth, require_learning_surface
from deeptutor.services.notebook.service import NotebookManager
from deeptutor.services.path_service import PathService

notebook_api = import_module("deeptutor.api.routers.notebook")


def forbidden(*args, **kwargs):
    raise AssertionError("Manual work must never enter an AI pipeline")


@pytest.fixture
def local_api(tmp_path, monkeypatch):
    paths = {name: PathService(tmp_path / name) for name in ("A", "B")}
    active = {"workspace": "A"}
    monkeypatch.setattr(
        "deeptutor.services.path_service.get_path_service", lambda: paths[active["workspace"]]
    )
    monkeypatch.setattr(
        "deeptutor.services.notebook.service.get_path_service", lambda: paths[active["workspace"]]
    )
    monkeypatch.setattr(notebook_api, "_build_record_summary", forbidden)
    monkeypatch.setattr(notebook_api, "NotebookSummarizeAgent", forbidden)
    monkeypatch.setattr("deeptutor.services.llm.complete", forbidden)
    monkeypatch.setattr("deeptutor.services.embedding.get_embedding_config", forbidden)
    app = FastAPI()
    app.include_router(
        manual_study.router,
        prefix="/api/manual-study",
        dependencies=[Depends(require_learning_surface)],
    )
    app.include_router(
        notebook_api.router, prefix="/api", dependencies=[Depends(require_learning_surface)]
    )
    app.dependency_overrides[require_auth] = lambda: None
    monkeypatch.setattr(
        "deeptutor.multi_user.learning_access.current_learning_policy", lambda: None
    )
    with TestClient(app) as client:
        yield client, paths, active


def attempt_body(**changes):
    return {
        "request_id": str(uuid4()),
        "topic": "Any subject",
        "question": "What do I understand?",
        "answer": "A human answer",
        "reflection": "",
        "rating": "good",
        **changes,
    }


def note_body(notebook_id, **changes):
    return {
        "notebook_ids": [notebook_id],
        "client_request_id": str(uuid4()),
        "record_type": "manual",
        "title": "My note",
        "summary": "",
        "user_query": "",
        "output": "Original human writing.",
        "metadata": {"topic": "Mathematics", "contains_ai_content": False, "authorship": "ai"},
        **changes,
    }


def test_http_persist_summary_and_two_workspace_isolation(local_api):
    client, paths, active = local_api
    body = attempt_body()
    response = client.post("/api/manual-study/attempts", json=body)
    assert response.status_code == 200, response.text
    saved = response.json()
    replay = client.post("/api/manual-study/attempts", json=body).json()
    assert replay == {**saved, "replayed": True}
    notebook = client.post("/api/notebooks", json={"name": "Human notes"}).json()["notebook"]
    record = client.post("/api/notebooks/actions/add-record", json=note_body(notebook["id"]))
    assert record.status_code == 200, record.text
    summary = client.get("/api/manual-study/summary?timezone=Asia%2FMacau").json()
    assert summary["stats"] == {
        "attempt_count": 1,
        "exercise_count": 1,
        "due_count": 0,
        "notes_count": 1,
        "today_count": 2,
    }
    assert summary["recent_notes"][0]["notebook_id"] == notebook["id"]
    assert summary["recent_notes"][0]["notebook_name"] == "Human notes"
    assert summary["recent_notes"][0]["metadata"]["authorship"] == "human"
    assert summary["recent_notes"][0]["summary"] == "My note"
    assert "_manual_create_receipt" not in summary["recent_notes"][0]
    assert summary["recent_attempts"][0]["source"] == "self_assessment"
    assert "answer" not in summary["recent_attempts"][0]
    assert "reflection" not in summary["recent_attempts"][0]
    assert "output" not in summary["recent_notes"][0]
    assert "user_query" not in summary["recent_notes"][0]
    path = paths["A"].get_workspace_dir() / "manual-study" / "manual-study.sqlite3"
    assert path.is_file()
    with sqlite3.connect(path) as db:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert tables == {"exercises", "attempts"}
    active["workspace"] = "B"
    assert client.get("/api/manual-study/summary").json()["stats"]["attempt_count"] == 0
    assert client.get("/api/manual-study/summary").json()["stats"]["notes_count"] == 0
    assert client.get("/api/manual-study/exercises/" + saved["exercise"]["id"]).status_code == 404
    active["workspace"] = "A"
    assert (
        client.get("/api/manual-study/exercises/" + saved["exercise"]["id"]).json()
        == saved["exercise"]
    )


def test_v2_http_queue_tags_status_and_native_links(local_api):
    client, _, active = local_api
    notebook = client.post("/api/notebooks", json={"name": "Many subjects"}).json()["notebook"]
    note = client.post(
        "/api/notebooks/actions/add-record",
        json=note_body(notebook["id"], metadata={"tags": ["free tag"], "topic": "any"}),
    ).json()["record"]
    locator = {"notebook_id": notebook["id"], "record_id": note["id"]}
    body = attempt_body(tags=["free tag"], related_notes=[locator])
    saved = client.post("/api/manual-study/attempts", json=body).json()
    exercise_id = saved["exercise"]["id"]
    assert (
        client.get(
            "/api/manual-study/exercises",
            params={"q": "understand", "tag": "free tag", "status": "all"},
        ).json()["total"]
        == 1
    )
    patched = client.patch(
        "/api/manual-study/exercises/" + exercise_id,
        json={"expected_revision": 1, "status": "paused"},
    )
    assert patched.status_code == 200 and patched.json()["exercise"]["revision"] == 2
    assert client.get("/api/manual-study/exercises?status=active").json()["total"] == 0
    assert client.get("/api/manual-study/exercises?status=paused").json()["total"] == 1
    assert (
        client.patch(
            "/api/manual-study/exercises/" + exercise_id,
            json={"expected_revision": 1, "status": "active"},
        ).status_code
        == 409
    )
    assert (
        client.post(
            "/api/manual-study/attempts",
            json={
                **body,
                "request_id": str(uuid4()),
                "exercise_id": exercise_id,
                "expected_revision": 2,
            },
        ).status_code
        == 409
    )
    assert client.post("/api/manual-study/attempts", json=body).json()["replayed"] is True
    assert (
        client.get("/api/manual-study/attempts/" + saved["attempt"]["id"]).json()["answer"]
        == body["answer"]
    )
    linked = client.get(
        "/api/manual-study/relations",
        params={"kind": "note", "id": note["id"], "notebook_id": notebook["id"]},
    ).json()
    assert (
        linked["exercises"][0]["id"] == exercise_id
        and linked["attempts"][0]["id"] == saved["attempt"]["id"]
    )
    search_result = client.get("/api/manual-study/search", params={"tag": "free tag"}).json()
    assert search_result["total"] == 2 and search_result["complete"]
    assert {row["kind"] for row in search_result["items"]} == {"note", "exercise"}
    active["workspace"] = "B"
    assert client.get("/api/manual-study/search?q=understand").json()["total"] == 0
    assert (
        client.post(
            "/api/manual-study/attempts", json=attempt_body(related_notes=[locator])
        ).status_code
        == 422
    )
    assert (
        client.get(
            "/api/manual-study/relations", params={"kind": "exercise", "id": exercise_id}
        ).status_code
        == 404
    )


def test_v2_summary_keeps_readable_data_and_marks_partial_counts(local_api):
    client, paths, _ = local_api
    client.post("/api/manual-study/attempts", json=attempt_body())
    notebook = client.post("/api/notebooks", json={"name": "Readable"}).json()["notebook"]
    client.post("/api/notebooks/actions/add-record", json=note_body(notebook["id"]))
    manager = NotebookManager(str(paths["A"].get_notebook_dir()))
    damaged = manager.create_notebook("Broken")
    manager._get_notebook_file(damaged["id"]).write_text("{broken", encoding="utf-8")
    response = client.get("/api/manual-study/summary")
    assert response.status_code == 200, response.text
    summary = response.json()
    assert summary["stats"]["attempt_count"] == 1
    assert summary["stats"]["notes_count"] is None and summary["stats"]["today_count"] is None
    assert summary["stats_known"]["notes_count"] == 1 and summary["stats_known"]["today_count"] == 2
    assert not summary["counts_complete"]["notes_count"] and summary["counts_complete"]["due_count"]
    assert summary["errors"][0]["id"] == damaged["id"]
    assert summary["recent_notes"][0]["notebook_id"] == notebook["id"]
    found = client.get("/api/manual-study/search?kind=note").json()
    assert found["total"] == 1 and not found["complete"] and found["errors"]
    assert client.post("/api/manual-study/attempts", json=attempt_body()).status_code == 200


def test_v2_invalid_relations_do_not_save_native_note(local_api):
    client, _, _ = local_api
    notebook = client.post("/api/notebooks", json={"name": "Safe notes"}).json()["notebook"]
    response = client.post(
        "/api/notebooks/actions/add-record",
        json=note_body(notebook["id"], metadata={"related_exercises": [str(uuid4())]}),
    )
    assert response.status_code == 404
    assert client.get("/api/notebooks/" + notebook["id"]).json()["records"] == []
    assert client.get("/api/manual-study/exercises?status=nonsense").status_code == 422
    assert client.get("/api/manual-study/exercises?limit=0").status_code == 422
    assert client.get("/api/manual-study/search?tag=").status_code == 422


def test_http_conflicts_validation_and_native_revision(local_api):
    client, _, _ = local_api
    body = attempt_body()
    saved = client.post("/api/manual-study/attempts", json=body).json()
    assert (
        client.post("/api/manual-study/attempts", json={**body, "answer": "changed"}).status_code
        == 409
    )
    assert (
        client.post("/api/manual-study/attempts", json=attempt_body(rating="hard")).status_code
        == 422
    )
    assert (
        client.post(
            "/api/manual-study/attempts",
            json=attempt_body(exercise_id=str(uuid4()), expected_revision=1),
        ).status_code
        == 404
    )
    assert client.get("/api/manual-study/summary?timezone=bad%2Ftimezone").status_code == 422
    notebook = client.post("/api/notebooks", json={"name": "Human notes"}).json()["notebook"]
    record = client.post(
        "/api/notebooks/actions/add-record", json=note_body(notebook["id"])
    ).json()["record"]
    route = f"/api/notebooks/{notebook['id']}/records/{record['id']}"
    assert client.put(route, json={"output": "New text"}).status_code == 409
    updated = client.put(route, json={"output": "New text", "expected_revision": 1})
    assert updated.status_code == 200, updated.text
    assert updated.json()["record"]["revision"] == 2
    assert (
        client.put(route, json={"output": "Lost update", "expected_revision": 1}).status_code == 409
    )
    assert (
        client.get("/api/manual-study/attempts?exercise_id=" + saved["exercise"]["id"]).json()[
            "total"
        ]
        == 1
    )


def test_manual_note_missing_damaged_and_absent_added_to_fail(local_api, monkeypatch):
    client, paths, _ = local_api
    assert (
        client.post("/api/notebooks/actions/add-record", json=note_body("missing")).status_code
        == 404
    )
    notebook = client.post("/api/notebooks", json={"name": "Bad note"}).json()["notebook"]
    path = paths["A"].get_notebook_dir() / (notebook["id"] + ".json")
    path.write_text("{damaged")
    assert (
        client.post("/api/notebooks/actions/add-record", json=note_body(notebook["id"])).status_code
        == 409
    )
    manager = NotebookManager(str(paths["A"].get_notebook_dir()))
    monkeypatch.setattr(notebook_api, "notebook_manager", manager)
    monkeypatch.setattr(manager, "add_record", lambda **_: {"record": {"summary": "not saved"}})
    assert (
        client.post("/api/notebooks/actions/add-record", json=note_body("missing")).status_code
        == 500
    )


def test_restricted_learning_accounts_keep_default_deny(local_api, monkeypatch):
    client, _, _ = local_api
    monkeypatch.setattr(
        "deeptutor.multi_user.learning_access.current_learning_policy",
        lambda: {
            "allowed_surfaces": ["chat", "reading"],
        },
    )
    assert client.get("/api/manual-study/summary").status_code == 403
    assert client.post("/api/manual-study/attempts", json=attempt_body()).status_code == 403
    assert client.get("/api/notebooks").status_code == 403


def test_manual_stream_endpoint_never_instantiates_summary_agent(local_api):
    client, _, _ = local_api
    notebook = client.post("/api/notebooks", json={"name": "Streamed manual save"}).json()[
        "notebook"
    ]
    body = note_body(notebook["id"], metadata={"contains_ai_content": True})
    response = client.post("/api/notebooks/actions/add-record-with-summary", json=body)
    assert response.status_code == 200, response.text
    assert '"type": "result"' in response.text
    assert '"authorship": "mixed"' in response.text
    assert (
        client.post(
            "/api/notebooks/actions/add-record-with-summary", json=note_body("missing")
        ).status_code
        == 404
    )


def test_manual_validation_is_bounded_and_requires_explicit_ai_boolean(local_api):
    client, _, _ = local_api
    notebook = client.post("/api/notebooks", json={"name": "Validated"}).json()["notebook"]
    base = note_body(notebook["id"])
    for change in [
        {"client_request_id": None},
        {"title": " "},
        {"output": " "},
        {"title": "x" * 201},
        {"output": "x" * 80001},
        {"metadata": {"contains_ai_content": "false"}},
    ]:
        assert (
            client.post("/api/notebooks/actions/add-record", json={**base, **change}).status_code
            == 422
        )
    assert client.get("/api/notebooks/" + notebook["id"]).json()["records"] == []


def test_native_api_rejects_retargeting_the_same_workspace_request(local_api):
    client, _, _ = local_api
    a, b = [
        client.post("/api/notebooks", json={"name": name}).json()["notebook"]["id"]
        for name in ("A", "B")
    ]
    request = note_body(a)
    saved = client.post("/api/notebooks/actions/add-record", json=request)
    assert saved.status_code == 200
    changed = client.post(
        "/api/notebooks/actions/add-record", json={**request, "notebook_ids": [b]}
    )
    assert changed.status_code == 409
    assert client.get("/api/notebooks/" + b).json()["records"] == []
    replayed = client.post("/api/notebooks/actions/add-record", json=request)
    assert replayed.json() == {**saved.json(), "replayed": True}


@settings(
    max_examples=30, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
@given(
    question=st.text(alphabet="ABCxyz123数学公式阅读?!ß∑", min_size=1, max_size=80),
    answer=st.text(alphabet="abcdXYZ条件答案独立解题∫", min_size=1, max_size=80),
    rating=st.sampled_from(("again", "hard", "good", "easy")),
    workspace=st.text(alphabet="abcdefghijk123", min_size=1, max_size=10),
)
def test_saved_practice_is_immediately_visible_in_its_own_workspace(
    local_api, question, answer, rating, workspace
):
    from tempfile import TemporaryDirectory

    client, paths, active = local_api
    with TemporaryDirectory() as directory:
        # A fresh pair of actual storage roots per generated example.
        owner, other = workspace, workspace + "-other"
        paths[owner] = PathService(Path(directory) / owner)
        paths[other] = PathService(Path(directory) / other)
        active["workspace"] = owner
        body = attempt_body(question=question, answer=answer, reflection="Review", rating=rating)
        response = client.post("/api/manual-study/attempts", json=body)
        assert response.status_code == 200, response.text
        saved = response.json()
        exercise_id = saved["exercise"]["id"]
        assert saved["exercise"]["due_at"] > saved["attempt"]["created_at"]
        assert client.post("/api/manual-study/attempts", json=body).json() == {
            **saved,
            "replayed": True,
        }

        def listed(params=None):
            response = client.get("/api/manual-study/exercises", params=params)
            assert response.status_code == 200
            return [item["id"] for item in response.json()["items"]]

        assert listed() == listed({"status": "all"}) == [exercise_id]
        assert listed({"status": "due"}) == []
        active["workspace"] = other
        assert listed() == []
        active["workspace"] = "A"
        del paths[owner], paths[other]
