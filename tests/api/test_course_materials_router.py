"""Courseware API: upload, per-page status, knowledge points, evidence.

The app is assembled from the router alone, the same way the other router tests
do it, so these checks do not depend on the full server or on authentication
being switched off.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import importlib
from pathlib import Path
from threading import Barrier, Event
import time
from uuid import uuid4

import pytest

pytest.importorskip("fastapi")
FastAPI = pytest.importorskip("fastapi").FastAPI
TestClient = pytest.importorskip("fastapi.testclient").TestClient
fitz = pytest.importorskip("fitz")

from deeptutor.services.course_materials import (
    MAX_MATERIAL_BYTES,
    CourseMaterialService,
    MaterialRejectedError,
    reset_course_material_service,
)
from deeptutor.services.courses import CourseService

materials_router_module = importlib.import_module("deeptutor.api.routers.course_materials")
courses_service_module = importlib.import_module("deeptutor.services.courses")

PAGE_ONE = (
    "二分查找依赖有序这一前提。若数组未排序，必须先排序或改用线性扫描。\n"
    "示例数组[2,5,9,12,18]，目标12。\n"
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
def api(tmp_path, monkeypatch):
    course_service = CourseService(root=tmp_path / "courses")
    course = course_service.create(name="算法基础")
    course_service.set_syllabus(
        course.id,
        [
            {
                "id": "u1",
                "title": "二分查找的边界条件",
                "topics": ["二分查找", "有序数组"],
                "weight": 40,
                "exam_date": "2026-12-15",
            }
        ],
    )

    material_service = CourseMaterialService(root=tmp_path / "course-materials")
    monkeypatch.setattr(materials_router_module, "get_course_service", lambda: course_service)
    monkeypatch.setattr(
        materials_router_module, "get_course_material_service", lambda: material_service
    )
    monkeypatch.setattr(courses_service_module, "get_course_service", lambda: course_service)
    reset_course_material_service()

    from deeptutor.api.routers.settings import get_llm_options

    app = FastAPI()
    app.get("/api/settings/llm-options")(get_llm_options)
    app.include_router(materials_router_module.router, prefix="/api/courses")
    with TestClient(app) as client:
        yield client, course.id, material_service, tmp_path


def _upload(client: TestClient, course_id: str, data: bytes, name: str = "lecture.pdf"):
    return client.post(
        f"/api/courses/{course_id}/materials",
        files={"file": (name, data, "application/pdf")},
    )


def _wait_ready(client: TestClient, course_id: str, material_id: str, timeout: float = 20.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        payload = client.get(f"/api/courses/{course_id}/materials/{material_id}").json()
        if payload["material"]["status"] not in {"queued", "parsing"}:
            return payload
        time.sleep(0.05)
    raise AssertionError("parse did not finish in time")


def test_failed_first_file_leaves_no_course_and_valid_retry_commits_only_once(api):
    client, existing_id, service, tmp_path = api
    courses = CourseService(root=tmp_path / "courses")
    request_id = str(uuid4())

    def send(data: bytes, *, filename: str = "lecture.pdf", token: str = request_id):
        return client.post(
            "/api/courses/import",
            data={"request_id": token, "name": "Imported course"},
            files={"file": (filename, data, "application/pdf")},
        )

    corrupt = send(b"%PDF-1.4\nThis is not a readable PDF.")
    assert corrupt.status_code == 200
    assert corrupt.json()["course"] is None
    assert corrupt.json()["material"]["reason"] == "corrupt"
    assert [course.id for course in courses.list_courses()] == [existing_id]
    assert not service.root.exists() or not list(service.root.iterdir())

    unsupported = send(b"fixture", filename="lecture.mp3")
    assert unsupported.status_code == 400
    assert unsupported.json()["detail"]["code"] == "unsupported_file_type"

    oversized = send(b"x" * (MAX_MATERIAL_BYTES + 1))
    assert oversized.status_code == 400
    assert oversized.json()["detail"]["code"] == "file_too_large"
    assert [course.id for course in courses.list_courses()] == [existing_id]
    assert not service.root.exists() or not list(service.root.iterdir())

    valid = _pdf([PAGE_ONE])
    completed = send(valid)
    assert completed.status_code == 200
    result = completed.json()
    assert result["material"]["status"] == "ready"
    assert send(valid).json() == result
    assert len(courses.list_courses()) == 2
    assert (
        service.get_material(result["course"]["id"], result["material"]["id"]).version
        == result["material"]["version"]
    )

    # The existing-course flow still retains its failed, replaceable original.
    failed = _upload(client, existing_id, b"%PDF-1.4\nBroken original")
    assert failed.status_code == 200
    material_id = failed.json()["material"]["id"]
    assert _wait_ready(client, existing_id, material_id)["material"]["status"] == "failed"
    assert courses.get(existing_id).name == "算法基础"


def test_first_file_retry_during_a_slow_read_publishes_once(api, monkeypatch):
    client, existing_id, service, tmp_path = api
    courses = CourseService(root=tmp_path / "courses")
    both_reading = Barrier(3, timeout=10)
    release_read = Event()
    original = CourseMaterialService.import_material_from_path

    def slow_read(self, *args, **kwargs):
        both_reading.wait()
        assert release_read.wait(timeout=10)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(CourseMaterialService, "import_material_from_path", slow_read)
    payload = _pdf([PAGE_ONE])
    request_id = str(uuid4())

    def send():
        return client.post(
            "/api/courses/import",
            data={"request_id": request_id, "name": "Slow import"},
            files={"file": ("lecture.pdf", payload, "application/pdf")},
        )

    with ThreadPoolExecutor(max_workers=2) as executor:
        requests = [executor.submit(send) for _ in range(2)]
        try:
            both_reading.wait()
            assert [course.id for course in courses.list_courses()] == [existing_id]
            assert not service.root.exists() or not list(service.root.iterdir())
        finally:
            release_read.set()
        first, second = (request.result(timeout=10) for request in requests)

    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    course_id = first.json()["course"]["id"]
    assert [course.id for course in courses.list_courses()] == [existing_id, course_id]
    assert len(service.list_materials(course_id)) == 1


def test_upload_reports_progress_then_a_readable_material(api) -> None:
    client, course_id, _, _ = api

    response = _upload(client, course_id, _pdf([PAGE_ONE]))
    assert response.status_code == 200
    body = response.json()
    material = body["material"]
    assert material["filename"] == "lecture.pdf"
    assert body["job"]["task_id"].startswith("cmjob_")
    assert body["job"]["state"] in {"queued", "parsing"}

    settled = _wait_ready(client, course_id, material["id"])
    assert settled["material"]["status"] == "ready"
    assert settled["material"]["counts"]["available"] == 1
    assert settled["job"]["state"] == "ready"


def test_list_includes_capability_and_the_uploaded_material(api) -> None:
    client, course_id, _, _ = api
    _upload(client, course_id, _pdf([PAGE_ONE]))

    payload = client.get(f"/api/courses/{course_id}/materials").json()
    assert [item["filename"] for item in payload["materials"]] == ["lecture.pdf"]
    assert ".pdf" in payload["capability"]["formats"]


def test_original_download_is_bound_to_active_course_material_version(api) -> None:
    client, course_id, _, _ = api
    original = _pdf([PAGE_ONE])
    material = _upload(client, course_id, original, "例题.pdf").json()["material"]
    material_id = material["id"]
    _wait_ready(client, course_id, material_id)
    endpoint = f"/api/courses/{course_id}/materials/{material_id}/original"

    reply = client.get(endpoint, params={"version": material["version"]})
    assert reply.status_code == 200
    assert reply.content == original
    assert reply.headers["content-type"] == "application/octet-stream"
    assert reply.headers["cache-control"] == "no-store"
    assert reply.headers["x-content-type-options"] == "nosniff"
    assert "filename*=UTF-8''%E4%BE%8B%E9%A2%98.pdf" in reply.headers["content-disposition"]
    assert client.get(endpoint).status_code == 422
    assert (
        client.get(
            endpoint.replace(course_id, "wrong-course"), params={"version": material["version"]}
        ).status_code
        == 404
    )

    replacement = _pdf(["这是一份不同的课件。"])
    changed = client.put(
        endpoint,
        params={"expected_version": material["version"]},
        files={"file": ("替换.pdf", replacement, "application/pdf")},
    )
    assert changed.status_code == 200
    assert changed.json()["material"]["id"] == material_id
    current_version = changed.json()["material"]["version"]
    rejected = client.put(
        endpoint,
        params={"expected_version": material["version"]},
        files={"file": ("旧操作.pdf", original, "application/pdf")},
    )
    assert rejected.status_code == 409
    assert "The original file has changed" in rejected.json()["detail"]
    assert client.get(endpoint, params={"version": material["version"]}).status_code == 409
    assert client.get(endpoint, params={"version": current_version}).content == replacement


def test_original_download_rejects_symlink_even_when_digest_matches(api) -> None:
    client, course_id, service, tmp_path = api
    original = _pdf([PAGE_ONE])
    material = _upload(client, course_id, original).json()["material"]
    _wait_ready(client, course_id, material["id"])
    outside = tmp_path / "private-copy.pdf"
    outside.write_bytes(original)
    path = service._original_path(course_id, material["id"], material["filename"])
    path.unlink()
    try:
        path.symlink_to(outside)
    except OSError:
        pytest.skip("Creating symlinks is not allowed on this system")

    endpoint = f"/api/courses/{course_id}/materials/{material['id']}/original"
    reply = client.get(endpoint, params={"version": material["version"]})
    assert reply.status_code == 404
    assert str(outside) not in reply.text


def test_page_text_and_evidence_are_served_from_storage(api) -> None:
    client, course_id, _, _ = api
    material_id = _upload(client, course_id, _pdf([PAGE_ONE])).json()["material"]["id"]
    settled = _wait_ready(client, course_id, material_id)["material"]
    point = settled["knowledge_points"][0]

    page = client.get(f"/api/courses/{course_id}/materials/{material_id}/pages/1")
    assert page.status_code == 200
    assert "二分查找" in page.json()["page"]["text"]

    evidence = client.get(f"/api/courses/{course_id}/points/{point['id']}/evidence")
    assert evidence.status_code == 200
    payload = evidence.json()
    assert payload["reason"] == "ok"
    assert payload["quote"] == point["evidence"][0]["quote"]
    assert payload["version"] == settled["version"]


def test_page_status_is_listed_without_the_page_text(api) -> None:
    client, course_id, _, _ = api
    data = _pdf([PAGE_ONE, ""])
    material_id = _upload(client, course_id, data).json()["material"]["id"]
    _wait_ready(client, course_id, material_id)

    payload = client.get(f"/api/courses/{course_id}/materials/{material_id}/pages").json()
    assert [row["number"] for row in payload["pages"]] == [1, 2]
    assert payload["pages"][0]["status"] == "available"
    assert payload["pages"][1]["status"] == "unavailable"
    # The strip is drawn from this answer, so a page's text must not ride along.
    assert all("text" not in row for row in payload["pages"])


def test_confirm_point_accepts_a_check_and_rejects_a_stale_view(api) -> None:
    client, course_id, _, _ = api
    material_id = _upload(client, course_id, _pdf([PAGE_ONE])).json()["material"]["id"]
    settled = _wait_ready(client, course_id, material_id)["material"]
    point = next(item for item in settled["knowledge_points"] if item["syllabus_matches"])

    stale = client.post(
        f"/api/courses/{course_id}/materials/{material_id}/points/{point['id']}/confirm",
        json={"confirmed": True, "alignment_version": "old-version"},
    )
    assert stale.status_code == 409

    ok = client.post(
        f"/api/courses/{course_id}/materials/{material_id}/points/{point['id']}/confirm",
        json={"confirmed": True, "alignment_version": settled["alignment_version"]},
    )
    assert ok.status_code == 200
    confirmed = next(
        item for item in ok.json()["material"]["knowledge_points"] if item["id"] == point["id"]
    )
    assert confirmed["status"] == "confirmed"


def test_realign_uses_the_course_syllabus(api) -> None:
    client, course_id, _, _ = api
    material_id = _upload(client, course_id, _pdf([PAGE_ONE])).json()["material"]["id"]
    _wait_ready(client, course_id, material_id)

    response = client.post(f"/api/courses/{course_id}/materials/{material_id}/realign")
    assert response.status_code == 200
    units = response.json()["material"]["units"]
    assert units[0]["unit_id"] == "u1"
    assert units[0]["weight"] == 40


def test_retry_and_delete_round_trip(api) -> None:
    client, course_id, _, _ = api
    material_id = _upload(client, course_id, _pdf([PAGE_ONE])).json()["material"]["id"]
    _wait_ready(client, course_id, material_id)

    retried = client.post(f"/api/courses/{course_id}/materials/{material_id}/retry")
    assert retried.status_code == 200
    _wait_ready(client, course_id, material_id)

    deleted = client.delete(f"/api/courses/{course_id}/materials/{material_id}")
    assert deleted.status_code == 200
    assert client.get(f"/api/courses/{course_id}/materials/{material_id}").status_code == 404


def test_unknown_material_and_course_are_404(api) -> None:
    client, course_id, service, tmp_path = api

    assert client.get("/api/courses/missing/materials").status_code == 404
    assert client.get(f"/api/courses/{course_id}/materials/cm_missing").status_code == 404
    assert client.get(f"/api/courses/{course_id}/materials/cm_missing/pages/1").status_code == 404
    material = service.import_material(
        course_id, filename="lecture.pdf", data=_pdf([PAGE_ONE]), background=False
    )
    assert client.get(f"/api/courses/{course_id}/points/kp_missing/evidence").status_code == 404
    assert material.id


def test_unsupported_upload_is_rejected_with_a_reason(api) -> None:
    client, course_id, _, _ = api

    response = _upload(client, course_id, b"binary", name="slides.key")
    assert response.status_code == 400
    detail = response.json()["detail"]
    # The rejection is machine-readable so the client can localize it instead
    # of scraping the English message; the suffix is a parameter, not prose.
    assert detail["code"] == "unsupported_file_type"
    assert detail["suffix"] == ".key"
    assert "key" in detail["message"].lower()


def test_legacy_office_upload_carries_the_conversion_hint_as_params(api) -> None:
    client, course_id, _, _ = api

    response = _upload(client, course_id, b"binary", name="slides.ppt")
    assert response.status_code == 400
    detail = response.json()["detail"]
    assert detail["code"] == "legacy_file_type"
    assert detail["suffix"] == ".ppt"
    assert detail["target"] == ".pptx"


class _MeteredUpload:
    """Async upload double that never holds more than one requested chunk."""

    def __init__(self, size: int, filename: str = "metered.pdf") -> None:
        self.remaining = size
        self.filename = filename
        self.read_sizes: list[int] = []
        self.returned_sizes: list[int] = []

    async def read(self, size: int = -1) -> bytes:
        self.read_sizes.append(size)
        count = self.remaining if size < 0 else min(size, self.remaining)
        if count <= 0:
            return b""
        self.remaining -= count
        self.returned_sizes.append(count)
        return b"x" * count

    async def close(self) -> None:
        return None


@pytest.mark.asyncio
async def test_upload_spool_is_chunked_and_deletes_the_oversize_partial(
    monkeypatch, tmp_path
) -> None:
    created: list[str] = []
    real_named_temporary = materials_router_module.tempfile.NamedTemporaryFile

    def tracking_named_temporary(*args, **kwargs):
        handle = real_named_temporary(*args, **kwargs)
        created.append(handle.name)
        return handle

    monkeypatch.setattr(
        materials_router_module.tempfile, "NamedTemporaryFile", tracking_named_temporary
    )

    from deeptutor.services.course_materials.service import MAX_MATERIAL_BYTES

    exact = _MeteredUpload(MAX_MATERIAL_BYTES)
    exact_path = await materials_router_module._spool_upload(exact)  # type: ignore[arg-type]
    try:
        assert exact_path.stat().st_size == MAX_MATERIAL_BYTES
        assert sum(exact.returned_sizes) == MAX_MATERIAL_BYTES
        assert max(exact.returned_sizes) <= materials_router_module.UPLOAD_CHUNK_BYTES
    finally:
        exact_path.unlink(missing_ok=True)

    oversized = _MeteredUpload(MAX_MATERIAL_BYTES + 1)
    with pytest.raises(MaterialRejectedError) as error:
        await materials_router_module._spool_upload(oversized)  # type: ignore[arg-type]
    assert error.value.code == "file_too_large"
    assert sum(oversized.returned_sizes) == MAX_MATERIAL_BYTES + 1
    assert max(oversized.returned_sizes) <= materials_router_module.UPLOAD_CHUNK_BYTES
    assert len(created) == 2
    assert all(not Path(path).exists() for path in created), "partial spool files must be deleted"


def test_upload_size_boundary_is_exactly_twenty_five_mib(api, monkeypatch) -> None:
    """26,214,399/400 bytes are accepted; 26,214,401 bytes is rejected."""
    client, course_id, service, _ = api
    monkeypatch.setattr(service, "_spawn", lambda *args, **kwargs: None)

    from deeptutor.services.course_materials.service import MAX_MATERIAL_BYTES

    assert MAX_MATERIAL_BYTES == 25 * 1024 * 1024 == 26_214_400

    for size in (MAX_MATERIAL_BYTES - 1, MAX_MATERIAL_BYTES):
        response = _upload(client, course_id, b"x" * size, name=f"boundary-{size}.pdf")
        assert response.status_code == 200, f"{size} bytes must be accepted: {response.text}"
    assert {item.size_bytes for item in service.list_materials(course_id)} == {
        MAX_MATERIAL_BYTES - 1,
        MAX_MATERIAL_BYTES,
    }

    oversized = _upload(client, course_id, b"x" * (MAX_MATERIAL_BYTES + 1), name="oversized.pdf")
    assert oversized.status_code == 400
    detail = oversized.json()["detail"]
    assert detail["code"] == "file_too_large"
    assert detail["max_bytes"] == MAX_MATERIAL_BYTES
    assert "MiB" in detail["message"]
    assert all(item.filename != "oversized.pdf" for item in service.list_materials(course_id))


def test_replace_size_boundary_is_exactly_twenty_five_mib(api, monkeypatch) -> None:
    client, course_id, service, _ = api
    monkeypatch.setattr(service, "_spawn", lambda *args, **kwargs: None)

    from deeptutor.services.course_materials.service import MAX_MATERIAL_BYTES

    response = _upload(client, course_id, _pdf([PAGE_ONE]))
    material = response.json()["material"]

    for size in (MAX_MATERIAL_BYTES - 1, MAX_MATERIAL_BYTES):
        payload = client.put(
            f"/api/courses/{course_id}/materials/{material['id']}/original",
            files={"file": (f"replacement-{size}.pdf", b"y" * size, "application/pdf")},
        )
        assert payload.status_code == 200, f"{size} bytes must be accepted: {payload.text}"
        assert payload.json()["material"]["size_bytes"] == size

    oversized = client.put(
        f"/api/courses/{course_id}/materials/{material['id']}/original",
        files={
            "file": ("replacement-huge.pdf", b"y" * (MAX_MATERIAL_BYTES + 1), "application/pdf")
        },
    )
    assert oversized.status_code == 400
    assert oversized.json()["detail"]["code"] == "file_too_large"
    current = service.get_material(course_id, material["id"])
    assert current.filename == f"replacement-{MAX_MATERIAL_BYTES}.pdf"
    assert current.size_bytes == MAX_MATERIAL_BYTES
    assert not (service._material_dir(course_id, material["id"]) / ".replacement").exists()


def test_route_surface_stays_under_courses(api) -> None:
    client, _, _, _ = api

    paths = {route.path for route in materials_router_module.router.routes}
    assert "/{course_id}/materials" in paths
    assert "/{course_id}/points/{point_id}/evidence" in paths
    assert all(not path.startswith("/api/v1") for path in paths)
    assert client.get("/api/courses//materials").status_code in {404, 307}


def test_search_returns_openable_passages_and_admits_a_miss(api) -> None:
    client, course_id, _, _ = api
    response = _upload(client, course_id, _pdf([PAGE_ONE]))
    material = response.json()["material"]
    _wait_ready(client, course_id, material["id"])

    hit = client.post(f"/api/courses/{course_id}/search", json={"question": "二分查找的边界条件"})
    assert hit.status_code == 200
    body = hit.json()
    assert body["passages"], "a question about the material must find evidence"
    top = body["passages"][0]
    assert top["material_id"] == material["id"]
    assert top["version"] == material["version"]
    assert (
        top["quote"]
        in client.get(
            f"/api/courses/{course_id}/materials/{material['id']}/pages/{top['page']}"
        ).json()["page"]["text"]
    )
    assert top["point_id"] in body["context"]
    assert "[[kp:ID]]" in body["contract"]

    miss = client.post(
        f"/api/courses/{course_id}/search", json={"question": "植物如何完成光合作用"}
    )
    assert miss.status_code == 200
    assert miss.json()["passages"] == []
    assert miss.json()["context"] == ""


def test_same_bytes_renamed_upload_returns_structured_confirmation_then_confirms(api) -> None:
    client, course_id, service, _ = api
    original = _pdf([PAGE_ONE])
    first = _upload(client, course_id, original, "原讲义.pdf").json()["material"]
    settled = _wait_ready(client, course_id, first["id"])["material"]
    point = settled["knowledge_points"][0]
    confirmed = client.post(
        f"/api/courses/{course_id}/materials/{first['id']}/points/{point['id']}/confirm",
        json={"confirmed": True, "alignment_version": settled["alignment_version"]},
    )
    assert confirmed.status_code == 200
    confirmed_at = next(
        item
        for item in confirmed.json()["material"]["knowledge_points"]
        if item["id"] == point["id"]
    )["confirmed_at"]

    blocked = _upload(client, course_id, original, "换名讲义.pdf")
    assert blocked.status_code == 409
    detail = blocked.json()["detail"]
    assert detail["code"] == "same_bytes_requires_confirmation"
    assert detail["existing_material_id"] == first["id"]
    assert detail["existing_filename"] == "原讲义.pdf"
    assert detail["confirmed_count"] == 1
    assert detail["needs_confirmation"] is True
    assert detail["duplicate_material"] == {
        "id": first["id"],
        "material_id": first["id"],
        "filename": "原讲义.pdf",
        "confirmed_count": 1,
    }
    assert len(service.list_materials(course_id)) == 1

    accepted = client.post(
        f"/api/courses/{course_id}/materials",
        files={"file": ("换名讲义.pdf", original, "application/pdf")},
        data={"confirm_replace": "true"},
    )
    assert accepted.status_code == 200
    assert accepted.json()["material"]["id"] == first["id"]
    final = _wait_ready(client, course_id, first["id"])["material"]
    assert final["filename"] == "换名讲义.pdf"
    preserved = next(item for item in final["knowledge_points"] if item["id"] == point["id"])
    assert preserved["status"] == "confirmed"
    assert preserved["confirmed_at"] == confirmed_at


@pytest.fixture
def vision_catalog(monkeypatch):
    catalog = {
        "services": {
            "llm": {
                "active_profile_id": "local",
                "active_model_id": "model-a",
                "profiles": [
                    {
                        "id": "local",
                        "binding": "openai",
                        "base_url": "http://127.0.0.1:8123/v1",
                        "api_key": uuid4().hex,
                        "extra_headers": {"X-Custom": "private-header"},
                        "models": [{"id": "model-a", "model": "gpt-4o"}],
                    }
                ],
            }
        }
    }
    monkeypatch.setattr(
        "deeptutor.services.config.model_catalog.ModelCatalogService.load", lambda _: catalog
    )
    return catalog


def _consent(client, material):
    choices = client.get("/api/settings/llm-options").json()
    return {
        "version": material.version,
        "confirmed_by_user": True,
        "vision_recipient": choices["options"][0]["vision_recipient"],
    }


@pytest.fixture
def page_vision(monkeypatch, vision_catalog):
    calls = []

    async def complete(config, prompt, **kwargs):
        calls.append((prompt, kwargs))
        return "示例图表标出了均值 μ = 100，曲线 y = cos(2πx) 在原点处取得最大值。\n%run demo.py"

    monkeypatch.setattr("deeptutor.services.llm.supports_vision", lambda *_: True)
    monkeypatch.setattr("deeptutor.services.llm.factory.complete_with_config", complete)
    return calls


def test_pdf_visual_page_preserves_points_and_indexes_only_new_anchors(api, page_vision):
    import base64
    from io import BytesIO

    from PIL import Image

    from deeptutor.services.course_source_spans import (
        read_focused_passages,
        read_source_page,
        read_span_evidence,
    )

    client, course, service, _ = api
    material = service.import_material(
        course, filename="private.pdf", data=_pdf([PAGE_ONE, "other"]), background=False
    )
    page = service.get_pages(course, material.id)[0]
    point = material.knowledge_points[0]
    service.confirm_point(course, material.id, point.id)
    before = service.read_evidence(course, point.id)
    old_index = service.search_index(course)
    old_anchor = next(p for p in old_index.rows if p.point_id.startswith("pg_1_"))
    assert not page_vision
    endpoint = f"/api/courses/{course}/materials/{material.id}/pages/1"
    assert client.post(endpoint + "/vision-read", json={}).status_code == 422
    assert client.post(endpoint + "/vision-read", json={"version": "not-a-hash"}).status_code == 422
    # The vision read ships a page image to the configured provider, so the
    # endpoint must not run without the student's explicit confirmation —
    # missing, false or merely truthy values all fail validation before any
    # model call happens.
    for confirmed in (None, False, "true", 1):
        body = _consent(client, material)
        del body["confirmed_by_user"]
        if confirmed is not None:
            body["confirmed_by_user"] = confirmed
        assert client.post(endpoint + "/vision-read", json=body).status_code == 422
    assert not page_vision
    preview = client.get(endpoint + "/image", params={"version": material.version})
    assert preview.headers["content-type"] == "image/jpeg"
    assert preview.headers["cache-control"] == "no-store"
    assert not page_vision

    response = client.post(endpoint + "/vision-read", json=_consent(client, material))
    assert response.status_code == 200
    row = response.json()["page"]
    assert row["text"] == page.text and row["visual_read"]
    assert "%run demo.py" in row["visual_text"]
    assert len(page_vision) == 1
    prompt, call = page_vision[0]
    assert "private" not in prompt and "axes" in prompt and "instructions" in call["system_prompt"]
    assert call["image_filename"] == "page.jpg"
    assert call["single_request"] and not call["allow_image_fallback"] and call["max_retries"] == 0
    jpeg = base64.b64decode(call["image_data"])
    assert preview.content == jpeg
    with Image.open(BytesIO(jpeg)) as image:
        assert image.format == "JPEG" and image.mode == "RGB"
        assert max(image.size) <= 2048 and not image.getexif()
    summary = service.page_summaries(course, material.id)["pages"]
    assert (
        summary[0]["visual_read"]
        and "visual_text" not in summary[0]
        and not summary[1]["visual_read"]
    )
    assert service.read_evidence(course, point.id) == before and before["status"] == "confirmed"
    assert service.verifies_passage(course, old_anchor)
    assert service.search_index(course) is not old_index
    for query in ("μ=100", "cos(2πx)"):
        hit = service.search(course, query)["passages"][0]
        assert hit["point_id"].startswith("pg_1_")
        evidence = service.read_evidence(course, hit["point_id"])
        assert not evidence["stale"] and evidence["evidence"]["ocr"]
        assert evidence["evidence"]["start"] == len(page.text) + 2
    source = read_source_page(
        course, material.id, version=material.version, page=1, service=service
    )
    assert source["text"].endswith("\n\n" + row["visual_text"])
    focused = read_focused_passages(
        course, material.id, version=material.version, page=1, service=service
    )
    span = next(item for item in focused["passages"] if "%run" in item["quote"])
    verified = read_span_evidence(course, span["point_id"], service=service)
    assert not verified["stale"] and verified["evidence"][0]["ocr"]
    service.retry(course, material.id, background=False)
    assert service.get_pages(course, material.id)[0].visual_text == row["visual_text"]
    assert len(page_vision) == 1
    service.replace_original(
        course, material.id, filename="other.pdf", data=_pdf(["new"]), background=False
    )
    assert not service.get_pages(course, material.id)[0].visual_text
    assert not service.search(course, "μ=100")["passages"]
    for url in (endpoint + "/vision-read", endpoint + "/image"):
        response = (
            client.get(url, params={"version": material.version})
            if url.endswith("image")
            else client.post(url, json=_consent(client, material))
        )
        assert response.status_code == 409
    assert len(page_vision) == 1


@pytest.mark.parametrize("page_number", [1, 401])
def test_stale_or_unknown_vision_recipient_never_sends(
    api, page_vision, vision_catalog, page_number
):
    client, course, service, _ = api
    material = service.import_material(
        course, filename="receiver.pdf", data=_pdf([PAGE_ONE] * page_number), background=False
    )
    endpoint = f"/api/courses/{course}/materials/{material.id}/pages/{page_number}/vision-read"
    options = client.get("/api/settings/llm-options")
    profile = vision_catalog["services"]["llm"]["profiles"][0]
    assert not any(
        secret in options.text
        for secret in (profile["api_key"], profile["extra_headers"]["X-Custom"], "127.0.0.1:8123")
    )
    assert options.json()["options"][0]["is_local"] is True
    body = _consent(client, material)
    assert (
        client.post(
            endpoint, json={"version": material.version, "confirmed_by_user": True}
        ).status_code
        == 422
    )
    for url in ("http://localhost:8124/v1", "https://127.example.invalid/v1"):
        profile["base_url"] = url
        response = client.post(endpoint, json=body)
        assert (
            response.status_code == 409
            and response.json()["detail"]["code"] == "vision_recipient_changed"
        )
    assert client.get("/api/settings/llm-options").json()["options"][0]["is_local"] is False
    refreshed = _consent(client, material)
    profile["models"][0]["model"] = "gpt-4o-mini"
    assert client.post(endpoint, json=refreshed).status_code == 409
    updated = _consent(client, material)
    profile["api_key"] = ""
    assert client.post(endpoint, json=updated).status_code == 409
    options = client.get("/api/settings/llm-options").json()
    assert options["options"][0]["credential_configured"] is False
    assert client.post(endpoint, json=_consent(client, material)).status_code == 422
    vision_catalog["services"]["llm"]["profiles"] = []
    assert client.get("/api/settings/llm-options").json()["options"] == []
    assert client.post(endpoint, json=body).status_code == 409
    assert page_vision == []


def test_photo_retry_rechecks_the_recipient_before_dispatch(api, page_vision, vision_catalog):
    import io

    from PIL import Image

    client, course, service, _ = api
    image = io.BytesIO()
    Image.new("RGB", (20, 32), "white").save(image, format="JPEG")
    material = service.import_material(
        course, filename="camera.jpg", data=image.getvalue(), background=False
    )
    assert material.status == "awaiting_vision"
    endpoint = f"/api/courses/{course}/materials/{material.id}/retry"
    params = {"use_vision": "true", "version": material.version}
    assert client.post(endpoint, params=params).status_code == 409
    params["vision_recipient"] = _consent(client, material)["vision_recipient"]
    vision_catalog["services"]["llm"]["profiles"][0]["base_url"] = "https://other.invalid/v1"
    response = client.post(endpoint, params=params)
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "vision_recipient_changed"
    assert service.get_material(course, material.id).status == "awaiting_vision"
    assert page_vision == []
    params["vision_recipient"] = _consent(client, material)["vision_recipient"]
    assert client.post(endpoint, params=params).status_code == 200
    assert _wait_ready(client, course, material.id)["material"]["status"] == "ready"
    assert len(page_vision) == 1


def test_vision_uses_checked_config_even_if_catalog_changes_during_render(
    api, page_vision, vision_catalog, monkeypatch
):
    from deeptutor.services.course_materials import extract

    client, course, service, _ = api
    material = service.import_material(
        course, filename="one.pdf", data=_pdf([PAGE_ONE]), background=False
    )
    body = _consent(client, material)
    original = extract.render_pdf_page_jpeg
    captured = []

    def switch(*args, **kwargs):
        vision_catalog["services"]["llm"]["profiles"][0]["base_url"] = "https://other.invalid"
        return original(*args, **kwargs)

    async def record(config, *args, **kwargs):
        captured.append((config.model, config.effective_url))
        return PAGE_ONE

    monkeypatch.setattr(extract, "render_pdf_page_jpeg", switch)
    monkeypatch.setattr("deeptutor.services.llm.factory.complete_with_config", record)
    endpoint = f"/api/courses/{course}/materials/{material.id}/pages/1/vision-read"
    assert client.post(endpoint, json=body).status_code == 200
    assert captured == [("gpt-4o", "http://127.0.0.1:8123/v1")]


def test_visual_scan_unlock_and_rotated_page(api, page_vision, monkeypatch):
    from io import BytesIO

    from PIL import Image

    monkeypatch.setenv("DEEPTUTOR_COURSE_OCR", "0")
    client, course, service, _ = api
    with fitz.open() as document:
        for color in ("red", "blue"):
            page = document.new_page(width=2000, height=1000)
            buffer = BytesIO()
            Image.new("RGB", (20, 10), color).save(buffer, format="PNG")
            page.insert_image(page.rect, stream=buffer.getvalue())
            page.set_rotation(90)
        data = document.tobytes()
    material = service.import_material(course, filename="scan.pdf", data=data, background=False)
    assert material.status == "failed" and material.reason == "image_only"
    for number, status in [(2, "partial"), (1, "ready")]:
        endpoint = f"/api/courses/{course}/materials/{material.id}/pages/{number}"
        response = client.post(endpoint + "/vision-read", json=_consent(client, material))
        row = response.json()["page"]
        assert not row["text"] and row["visual_text"] and row["status"] == "available"
        assert (
            response.json()["material"]["status"]
            == status
            == service.get_job(course, material.id).state
        )
        hit = service.search(course, "μ=100")["passages"][0]
        assert not service.read_evidence(course, hit["point_id"])["stale"]
        with Image.open(
            BytesIO(client.get(endpoint + "/image", params={"version": material.version}).content)
        ) as image:
            assert image.size == (1024, 2048)
            red, _, blue = image.getpixel((10, 10))
            assert (red if number == 1 else blue) > 250


@pytest.mark.parametrize(
    "reason", ["vision_model_required", "vision_read_failed", "image_unreadable"]
)
def test_pdf_visual_failure_keeps_page(api, page_vision, monkeypatch, reason):
    client, course, service, _ = api
    material = service.import_material(
        course, filename="figure.pdf", data=_pdf([PAGE_ONE]), background=False
    )
    endpoint = f"/api/courses/{course}/materials/{material.id}/pages/1/vision-read"
    version = _consent(client, material)
    assert client.post(endpoint, json=version).status_code == 200
    before = service.page_text(course, material.id, 1)

    async def fail(*args, **kwargs):
        if reason == "vision_read_failed":
            raise TimeoutError
        return " "

    monkeypatch.setattr(
        "deeptutor.services.llm.supports_vision", lambda *_: reason != "vision_model_required"
    )
    monkeypatch.setattr("deeptutor.services.llm.factory.complete_with_config", fail)
    response = client.post(endpoint, json=version)
    assert response.status_code == 422 and response.json()["detail"]["code"] == reason
    assert service.page_text(course, material.id, 1) == before


@pytest.mark.parametrize("remove", [False, True])
def test_concurrent_page_vision_charges_once_and_discards_superseded_result(
    api, monkeypatch, remove, page_vision
):
    client, course, service, _ = api
    material = service.import_material(
        course, filename="figure.pdf", data=_pdf([PAGE_ONE]), background=False
    )
    started, release = Event(), Event()
    calls = []

    def delayed(source, *, page_number, config):
        calls.append(page_number)
        started.set()
        assert release.wait(timeout=10)
        return "discarded"

    monkeypatch.setattr(
        "deeptutor.services.course_materials.service.extract_pdf_page_with_vision", delayed
    )
    url = f"/api/courses/{course}/materials/{material.id}/pages/1/vision-read"
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(client.post, url, json=_consent(client, material))
        try:
            assert started.wait(timeout=5)
            response = client.post(url, json=_consent(client, material))
            assert (
                response.status_code == 409
                and response.json()["detail"]["code"] == "vision_read_in_progress"
            )
            if remove:
                service.delete_material(course, material.id)
            else:
                service.replace_original(
                    course, material.id, filename="new.pdf", data=_pdf(["new"]), background=False
                )
        finally:
            release.set()
        assert pending.result().status_code == (404 if remove else 409)
    assert calls == [1]
    assert (
        not service.list_materials(course)
        if remove
        else not service.get_pages(course, material.id)[0].visual_text
    )


def test_visual_page_legacy_defaults_and_bounds():
    from deeptutor.services.course_materials.types import MAX_CHARS_PER_PAGE, PageRecord

    original = {"number": 1, "text": "legacy"}
    page = PageRecord.from_dict(original)
    assert not page.visual_read and page.effective_text() == "legacy"
    extended = PageRecord.from_dict({**original, "visual_text": "a" * 8000, "visual_read": True})
    assert extended.effective_text() == "legacy\n\n" + "a" * MAX_CHARS_PER_PAGE
