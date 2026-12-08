"""The export endpoint hands back a file, not a promise of one."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")

from pathlib import Path
from urllib.parse import unquote

from fastapi import FastAPI
from fastapi.testclient import TestClient

from deeptutor.api.routers import review_pack as review_pack_router
from deeptutor.services import review_pack

MATERIALS = Path(__file__).resolve().parents[2] / "evaluation" / "materials"

PACK = {
    "pack_version": "review-pack-v1",
    "course_id": "course_1",
    "course_name": "Linear structures",
    "exported_at": "2026-11-08T10:00:00+08:00",
    "timezone": "CST",
    "materials": [
        {
            "material_id": "cm_1",
            "filename": "stem-a.pdf",
            "version": "a" * 64,
            "page_kind": "page",
            "status": "ready",
            "page_count": 2,
            "coverage": "2 readable",
        }
    ],
    "points": [
        {
            "point_id": "kp_1",
            "title": "Binary search needs sorted input",
            "summary": "sorted first",
            "material_id": "cm_1",
            "filename": "stem-a.pdf",
            "version": "a" * 64,
            "page": 1,
            "page_kind": "page",
            "unit_title": "Bounds",
            "weight": 40.0,
            "mastery": None,
            "status": "confirmed",
            "stale": False,
            "quote": "二分查找依赖有序这一前提。",
            "reason": "ok",
        }
    ],
    "attempts": [],
    "mistakes": [],
    "sprint": {
        "uncovered_units": [{"unit_id": "u1", "title": "Graphs", "weight": 60.0, "exam_date": ""}],
        "weak_points": [],
        "diagnosis_points": [],
        "today_practice": [],
        "unweighted_points": 0,
        "notes": [],
    },
    "counts": {
        "materials": 1,
        "points": 1,
        "attempts": 0,
        "mistakes": 0,
        "stale_points": 0,
    },
}


@pytest.fixture()
def client(monkeypatch, local_admin_token):
    app = FastAPI()
    app.include_router(review_pack_router.router, prefix="/api/learner")
    seen: list[str] = []

    def fake_build(course_id: str):
        seen.append(course_id)
        if course_id == "missing":
            from deeptutor.services.courses import CourseNotFoundError

            raise CourseNotFoundError(course_id)
        return PACK

    monkeypatch.setattr(review_pack_router, "build_pack", fake_build)
    return TestClient(app, cookies={"dt_token": local_admin_token}), seen


def test_the_preview_counts_the_range_before_anything_is_downloaded(client):
    api, seen = client
    body = api.get("/api/learner/review-pack/course_1").json()
    assert body["counts"] == PACK["counts"]
    assert body["materials"][0]["filename"] == "stem-a.pdf"
    assert body["sprint"]["uncovered_units"][0]["title"] == "Graphs"
    assert body["formats"] == ["md", "csv"]
    assert seen == ["course_1"]


def test_the_markdown_pack_downloads_as_a_file(client):
    api, _seen = client
    response = api.get("/api/learner/review-pack/course_1/download")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    assert (
        'filename="Linear structures-review-2026-11-08.md"'
        in response.headers["content-disposition"]
    )
    assert "Binary search needs sorted input" in response.text
    assert "a" * 12 in response.text


def test_the_csv_pack_carries_the_same_evidence_identity(client):
    api, _seen = client
    response = api.get("/api/learner/review-pack/course_1/download?format=csv")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert response.text.splitlines()[0].startswith("point_id,title")


@pytest.mark.parametrize("fmt", ["md", "csv"])
def test_a_download_preserves_a_chinese_course_name(client, monkeypatch, fmt):
    api, _seen = client
    monkeypatch.setattr(
        review_pack_router, "build_pack", lambda _course_id: {**PACK, "course_name": "算法基础"}
    )

    response = api.get(f"/api/learner/review-pack/course_1/download?format={fmt}")

    assert response.status_code == 200
    fallback, encoded = response.headers["content-disposition"].split("; filename*=UTF-8''")
    assert fallback.startswith('attachment; filename="') and fallback.isascii()
    assert unquote(encoded) == f"算法基础-review-2026-11-08.{fmt}"


def test_an_unknown_format_is_refused_and_an_unknown_course_is_404(client):
    api, _seen = client
    assert api.get("/api/learner/review-pack/course_1/download?format=zip").status_code == 400
    assert api.get("/api/learner/review-pack/missing").status_code == 404


def test_the_pack_routes_do_not_use_a_retired_prefix():
    paths = [route.path for route in review_pack_router.router.routes]
    assert all(path.startswith("/review-pack/") for path in paths)
