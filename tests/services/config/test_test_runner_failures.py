"""G3-BUG-03: settings model-test failures never expose raw provider payloads."""

from __future__ import annotations

from deeptutor.services.config.test_runner import (
    ConfigTestRunner,
    TestRun,
    classify_test_failure,
)
from deeptutor.services.llm.exceptions import LLMAuthenticationError, LLMTimeoutError

RAW_AUTH_DICT = (
    "[custom] Error: {'message': 'Incorrect API key provided.', "
    "'type': 'invalid_request_error', 'code': 'invalid_api_key'}"
)


def test_raw_provider_auth_dictionary_is_mapped_to_a_stable_code_and_sentence() -> None:
    summary, code = classify_test_failure(RuntimeError(RAW_AUTH_DICT))
    assert code == "auth_failed"
    assert "credentials" in summary
    assert "Incorrect API key" not in summary
    assert "invalid_request_error" not in summary


def test_typed_and_text_errors_map_to_the_chat_error_codes() -> None:
    assert classify_test_failure(LLMAuthenticationError("bad key"))[1] == "auth_failed"
    assert classify_test_failure(LLMTimeoutError("slow"))[1] == "timeout"
    assert classify_test_failure(RuntimeError("HTTP 404 model not found"))[1] == "model_not_found"
    assert (
        classify_test_failure(RuntimeError("Error code: 503 - unavailable"))[1]
        == "provider_unavailable"
    )
    assert classify_test_failure(RuntimeError("HTTP 429 rate limit exceeded"))[1] == "rate_limited"
    assert classify_test_failure(RuntimeError("exceeded your current quota"))[1] == "quota_exceeded"


def test_a_failed_run_emits_only_the_sanitised_message_and_error_code(monkeypatch) -> None:
    runner = ConfigTestRunner()
    run = TestRun(id="run-1", service="llm")

    async def fail(run_arg, catalog):
        raise RuntimeError(RAW_AUTH_DICT)

    monkeypatch.setattr(runner, "_test_llm", fail)
    runner._run_sync(run, {})

    failed = [event for event in run.events if event["type"] == "failed"]
    assert len(failed) == 1
    assert failed[0]["error_code"] == "auth_failed"
    assert "credentials" in failed[0]["message"]
    assert "Incorrect API key" not in failed[0]["message"]
    assert "invalid_request_error" not in failed[0]["message"]
    assert run.status == "failed"
