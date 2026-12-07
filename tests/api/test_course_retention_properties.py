"""Course removal preserves the original, its references and independent courses."""

from __future__ import annotations

import asyncio
from contextlib import contextmanager
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from fastapi import FastAPI
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
import pytest

from deeptutor.api.routers import course_materials as material_routes
from deeptutor.api.routers import courses as course_routes
from deeptutor.services import course_materials
from deeptutor.services.course_materials import CourseMaterialService
from deeptutor.services.courses import CourseService
from deeptutor.services.learning_data import LearningDataService, material_tombstoned
from deeptutor.services.session.sqlite_store import SQLiteSessionStore

name = st.text(alphabet="生物材料里程AbcMoné99", min_size=1, max_size=12)
reference = st.integers(min_value=1, max_value=99999)


@contextmanager
def workspace():
    with TemporaryDirectory() as directory, pytest.MonkeyPatch.context() as patch:
        root = Path(directory)
        courses = CourseService(root=root / "courses")
        materials = CourseMaterialService(root=root / "course-materials")
        sessions = SQLiteSessionStore(db_path=root / "sessions.sqlite")
        patch.setattr(material_routes, "get_course_service", lambda: courses)
        patch.setattr(material_routes, "get_course_material_service", lambda: materials)
        patch.setattr(course_routes, "get_course_service", lambda: courses)
        patch.setattr(course_routes, "get_session_store", lambda: sessions)
        patch.setattr(course_materials, "get_course_material_service", lambda: materials)
        app = FastAPI()
        app.include_router(material_routes.router, prefix="/api/courses")
        app.include_router(course_routes.router, prefix="/api/courses")
        with TestClient(app) as client:
            yield client, materials, sessions, root


def make_course(client, title):
    response = client.post("/api/courses", json={"name": title})
    assert response.status_code == 200, response.text
    return response.json()["course"]["id"]


def upload(client, course, filename, content):
    url = f"/api/courses/{course}/materials"
    response = client.post(url, files={"file": (filename, content, "text/plain")})
    assert response.status_code == 200, response.text
    detail = url + "/" + response.json()["material"]["id"]
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        material = client.get(detail).json()["material"]
        if material["status"] == "ready":
            return detail, material
        assert material["status"] in {"queued", "parsing"}, material["status"]
        time.sleep(0.01)
    raise AssertionError("The synthetic text did not finish parsing.")


@settings(max_examples=18, deadline=None)
@given(title=name, stem=name, page_ref=reference)
def test_p1_06_recover_original_and_its_citations_after_reopen(title, stem, page_ref):
    content = (
        f"Orbital transfer uses marker {page_ref} to verify the recorded study reference.".encode()
    )
    with workspace() as (client, materials, _, _):
        course = make_course(client, title)
        peer = make_course(client, title + "附")
        detail, material = upload(client, course, stem + ".txt", content)
        other, _ = upload(client, peer, stem + ".txt", content)
        material_id = material["id"]
        base = f"/api/courses/{course}"
        removed = base + "/materials/removed"
        query = {"question": "Orbital transfer"}
        passage = client.post(base + "/search", json=query).json()["passages"][0]
        citation = base + "/points/" + passage["point_id"] + "/evidence"
        params = {"version": material["version"]}
        evidence = client.get(citation, params=params).json()
        assert evidence["quote"] == passage["quote"]
        assert client.get(detail + "/original", params=params).content == content

        assert client.delete(detail).json() == {"deleted": material_id}
        assert client.delete(detail).json() == {"deleted": material_id}
        assert (
            client.get(detail).status_code == client.get(citation, params=params).status_code == 404
        )
        assert client.get(detail + "/original", params=params).status_code == 404
        assert client.post(base + "/search", json=query).json()["passages"] == []
        assert [row["id"] for row in client.get(removed).json()["items"]] == [material_id]
        assert client.get(f"/api/courses/{peer}/materials/removed").json()["items"] == []
        assert (
            client.get(other + "/original", params={"version": material["version"]}).content
            == content
        )
        reopened = CourseMaterialService(root=materials.root)
        assert [row.id for row in reopened.list_removed_materials(course)] == [material_id]

        for _ in range(2):
            restored = client.post(detail + "/restore")
            assert restored.status_code == 200, restored.text
            assert restored.json()["material"] == material
        assert client.get(removed).json()["items"] == []
        assert client.get(detail + "/original", params=params).content == content
        assert client.get(citation, params=params).json() == evidence


@settings(max_examples=16, deadline=None)
@given(title=name, stem=name, annotation=reference, purge=st.booleans())
def test_p1_11_course_archive_and_explicit_removal_preserve_other_references(
    title, stem, annotation, purge
):
    raw = f"Anchor {annotation} records this course's specimen.".encode()
    with workspace() as (client, materials, sessions, _):
        course = make_course(client, title)
        peer = make_course(client, title + "同")
        detail, material = upload(client, course, stem + ".txt", raw)
        other, _ = upload(client, peer, stem + ".txt", raw)
        endpoint = "/api/courses/" + course
        original = materials.course_directory(course) / material["id"] / "original.txt"
        references = []
        for identity in (course, peer):
            session = asyncio.run(sessions.create_session(title=stem + str(annotation)))
            session_id = session["session_id"]
            asyncio.run(sessions.update_session_preferences(session_id, {"course_id": identity}))
            references.append(session_id)
        for status in ("archived", "active"):
            assert (
                client.patch(endpoint, json={"status": status}).json()["course"]["status"] == status
            )
            assert original.read_bytes() == raw
            assert (
                client.get(detail + "/original", params={"version": material["version"]}).content
                == raw
            )
        assert client.delete(detail).status_code == 200
        original = original.parent.parent / ".removed" / material["id"] / "original.txt"
        response = client.delete(endpoint, params={"delete_materials": "true"} if purge else {})
        assert response.status_code == 200, response.text
        receipt = response.json()["materials"]
        assert receipt["action"] == ("deleted" if purge else "preserved")
        assert receipt["count"] == 1
        assert Path(receipt["path"]) == materials.course_directory(course)
        assert original.exists() is not purge
        if not purge:
            assert original.read_bytes() == raw
        assert course not in [row["id"] for row in client.get("/api/courses").json()["courses"]]
        assert (
            client.get(other + "/original", params={"version": material["version"]}).content == raw
        )
        assert not asyncio.run(sessions.get_session(references[0]))["preferences"].get("course_id")
        assert asyncio.run(sessions.get_session(references[1]))["preferences"]["course_id"] == peer


def test_account_erasure_includes_recoverable_originals_pages_and_knowledge_points():
    with workspace() as (client, materials, _, root):
        course = make_course(client, "Origin")
        data = b"Binary search requires an ordered array for meaningful interval comparisons."
        detail, material = upload(client, course, "lecture.txt", data)
        points = material["knowledge_points"]
        assert points
        assert client.delete(detail).status_code == 200
        privacy = LearningDataService(
            root, courses_service=CourseService(root=root / "courses"), materials_service=materials
        )
        counts = {surface["key"]: surface for surface in privacy.inventory()["surfaces"]}
        assert counts["course_materials"]["count"] == 1
        assert counts["course_materials"]["detail"]["pages"] == 1
        assert counts["knowledge_points"]["count"] == len(points)
        # Old releases also included every material ID in a points-only
        # receipt. Reopening an existing workspace must respect its scope.
        legacy = root / "learning-data" / "tombstone-legacy.json"
        legacy.parent.mkdir(exist_ok=True)
        legacy.write_text(
            json.dumps(
                {"scope": ["knowledge_points"], "material_keys": [course + ":" + material["id"]]}
            )
        )
        assert not material_tombstoned(course, material["id"], root)
        privacy.delete_learning_data(confirm="delete", scope=["knowledge_points"])
        assert (
            client.get(f"/api/courses/{course}/materials/removed").json()["items"][0][
                "knowledge_points"
            ]
            == []
        )
        privacy.delete_learning_data(confirm="delete", scope=["course_materials"])
        assert material_tombstoned(course, material["id"], root)
        assert not materials.course_directory(course).exists()
        assert client.post(detail + "/restore").status_code == 404


def test_an_interrupted_index_update_is_repaired_by_the_same_removal(tmp_path, monkeypatch):
    store = CourseMaterialService(root=tmp_path / "course-materials")
    material = store.import_material(
        "course", filename="lesson.txt", data=b"Sample notes.", background=False
    )

    def interrupted(*_args):
        raise OSError("Simulated interrupted save")

    with monkeypatch.context() as patch:
        patch.setattr(store, "_dump", interrupted)
        with pytest.raises(OSError):
            store.delete_material("course", material.id)

    reopened = CourseMaterialService(root=store.root)
    reopened.delete_material("course", material.id)
    assert reopened.has_empty_inventory("course")
    assert [row.id for row in reopened.list_removed_materials("course")] == [material.id]
    restored = reopened.restore_material("course", material.id)
    assert (
        reopened.read_original("course", restored.id, version=restored.version)[1]
        == b"Sample notes."
    )
