"""Humanities analysis error mapping: schema failures are 422, service failures stay 5xx."""

from __future__ import annotations

import importlib

import pytest

pytest.importorskip("fastapi")
TestClient = pytest.importorskip("fastapi.testclient").TestClient

from fastapi import FastAPI  # noqa: E402
from pydantic import BaseModel, ValidationError  # noqa: E402

from deeptutor.services.llm.exceptions import LLMError  # noqa: E402

router_module = importlib.import_module("deeptutor.api.routers.course_materials")

PATH = "/api/courses/reading-space/humanities/analysis"
BODY = {
    "mode": "argument",
    "material_id": "material-1",
    "version": "a" * 64,
    "page": 1,
}


@pytest.fixture()
def client() -> TestClient:
    app = FastAPI()
    app.include_router(router_module.router, prefix="/api/courses")
    return TestClient(app)


def _schema_validation_error() -> ValidationError:
    class Probe(BaseModel):
        count: int

    try:
        Probe.model_validate({"count": "not-an-int"})
    except ValidationError as exc:
        return exc
    raise AssertionError("probe should fail validation")


def test_analysis_schema_failure_is_a_student_readable_422(client, monkeypatch) -> None:
    validation_error = _schema_validation_error()

    async def broken(*args, **kwargs):
        raise validation_error

    monkeypatch.setattr(router_module, "analyze_source", broken)

    response = client.post(PATH, json=BODY)

    assert response.status_code == 422
    assert response.json()["detail"] == (
        "The model response did not match the study-card format. Try again."
    )
    assert "ValidationError" not in response.text
    assert "not-an-int" not in response.text


def test_analysis_llm_failure_stays_502_without_internal_details(client, monkeypatch) -> None:
    async def broken(*args, **kwargs):
        raise LLMError("provider exploded", details={"api_key": "secret-value"})

    monkeypatch.setattr(router_module, "analyze_source", broken)

    response = client.post(PATH, json=BODY)

    assert response.status_code == 502
    assert (
        response.json()["detail"] == "The study model could not complete the analysis. Try again."
    )
    assert "provider exploded" not in response.text
    assert "secret-value" not in response.text
