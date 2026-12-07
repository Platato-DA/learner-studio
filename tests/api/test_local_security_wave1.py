# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
from __future__ import annotations

import json

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from pydantic import BaseModel

from deeptutor.api.main import sanitize_error_payload, validation_error_handler
from deeptutor.services.config.model_catalog import ModelCatalogService


def test_model_catalog_encrypts_api_keys_at_rest(tmp_path):
    settings = tmp_path / "data/user/settings"
    service = ModelCatalogService.get_instance(settings / "model_catalog.json")
    catalog = service.load()
    catalog["services"]["llm"]["profiles"] = [
        {
            "id": "profile-a",
            "name": "A",
            "binding": "openai",
            "api_key": "sk-wave1-secret-probe-99999",
            "base_url": "http://127.0.0.1/v1",
            "models": [],
        }
    ]

    service.save(catalog)

    raw = (settings / "model_catalog.json").read_text(encoding="utf-8")
    assert "sk-wave1-secret-probe-99999" not in raw
    assert "enc:v1:" in raw
    assert (
        service.load()["services"]["llm"]["profiles"][0]["api_key"] == "sk-wave1-secret-probe-99999"
    )


def test_model_catalog_encryption_is_namespaced_by_runtime_home(tmp_path):
    catalogs = []
    raws = []
    for name in ("home-a", "home-b"):
        settings = tmp_path / name / "data/user/settings"
        service = ModelCatalogService.get_instance(settings / "model_catalog.json")
        catalog = service.load()
        catalog["services"]["llm"]["profiles"] = [
            {"id": "p", "name": "A", "binding": "openai", "api_key": "same-secret", "models": []}
        ]
        catalogs.append(service.save(catalog))
        raws.append((settings / "model_catalog.json").read_text(encoding="utf-8"))
    assert raws[0] != raws[1]
    assert "same-secret" not in raws[0] + raws[1]


def test_validation_error_sanitizer_removes_secret_inputs():
    payload = [
        {
            "loc": ["body", "profile", "api_key"],
            "msg": "bad key",
            "input": "sk-wave1-secret-probe-99999",
            "ctx": {"authorization": "sk-wave1-secret-probe-99999"},
        }
    ]

    sanitized = sanitize_error_payload(payload)

    assert "sk-wave1-secret-probe-99999" not in json.dumps(sanitized)
    assert sanitized[0]["input"] == "***"
    assert sanitized[0]["ctx"]["authorization"] == "***"


def test_fastapi_422_handler_does_not_echo_secret_input():
    class Payload(BaseModel):
        api_key: str
        count: int

    app = FastAPI()
    app.add_exception_handler(RequestValidationError, validation_error_handler)

    @app.post("/x")
    async def x(payload: Payload):
        return {"ok": True}

    response = TestClient(app).post(
        "/x",
        json={"api_key": "sk-wave1-secret-probe-99999", "count": "not-an-int"},
    )

    assert response.status_code == 422
    assert "sk-wave1-secret-probe-99999" not in response.text
