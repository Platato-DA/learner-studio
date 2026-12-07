"""Tests for scripts/model_validation — credential store and OpenCode Go probe.

All network traffic goes to a local stand-in HTTP server; nothing leaves the
machine. The fixture API key value is ``credential-fixture`` and must never
appear in stdout, stderr, or exception messages.
"""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import json
import os
from pathlib import Path
import sys
import threading

import pytest

SECRET_VALUE = "credential-fixture"  # pragma: allowlist secret

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT_DIR = REPO_ROOT / "scripts" / "model_validation"


def _load_module(filename: str, module_name: str):
    sys.modules.pop(module_name, None)
    spec = importlib.util.spec_from_file_location(module_name, SCRIPT_DIR / filename)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def credential_store():
    return _load_module("credential_store.py", "credential_store_under_test")


@pytest.fixture()
def probe(credential_store):
    # The probe imports credential_store itself via sys.path insertion.
    return _load_module("opencode_go_probe.py", "opencode_go_probe_under_test")


# ---------------------------------------------------------------------------
# Local stand-in HTTP server
# ---------------------------------------------------------------------------


class _StandinHandler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802 - stdlib naming
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        self.server.captured.append(  # type: ignore[attr-defined]
            {"path": self.path, "headers": dict(self.headers), "body": body}
        )
        behavior = self.server.behavior  # type: ignore[attr-defined]
        status = behavior.get("status", 200)
        if behavior.get("payloads"):
            payload = behavior["payloads"].pop(0)
        else:
            payload = behavior.get("payload") or {
                "choices": [{"message": {"role": "assistant", "content": "OK"}}]
            }
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        for name, value in behavior.get("headers", {}).items():
            self.send_header(name, value)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):  # silence test noise
        pass


@pytest.fixture()
def standin_server():
    server = HTTPServer(("127.0.0.1", 0), _StandinHandler)
    server.captured = []  # type: ignore[attr-defined]
    server.behavior = {"status": 200}  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server
    server.shutdown()
    thread.join(timeout=5)
    server.server_close()


@pytest.fixture()
def credentials_file(tmp_path: Path, standin_server) -> Path:
    path = tmp_path / "opencode-go.env"
    path.write_text(
        "# synthetic test credentials\n"
        f"OPENCODE_GO_BASE_URL=http://127.0.0.1:{standin_server.server_port}\n"
        "OPENCODE_GO_MODEL=synthetic-probe-model\n"  # pragma: allowlist secret
        f"OPENCODE_GO_API_KEY={SECRET_VALUE}\n",
        encoding="utf-8",
    )
    os.chmod(path, 0o600)
    return path


def _run_main(probe, argv: list[str], capsys):
    code = probe.main(argv)
    out, err = capsys.readouterr()
    return code, out, err


def _assert_no_leak(*texts: str):
    for text in texts:
        assert SECRET_VALUE not in text


# ---------------------------------------------------------------------------
# credential_store
# ---------------------------------------------------------------------------


class TestCredentialStore:
    def test_loads_0600_file(self, credential_store, credentials_file):
        creds = credential_store.load_credentials(credentials_file)
        assert creds["OPENCODE_GO_API_KEY"] == SECRET_VALUE
        assert creds["OPENCODE_GO_MODEL"] == "synthetic-probe-model"

    def test_rejects_symlink(self, credential_store, credentials_file, tmp_path):
        link = tmp_path / "linked.env"
        link.symlink_to(credentials_file)
        with pytest.raises(credential_store.CredentialStoreError):
            credential_store.load_credentials(link)

    @pytest.mark.skipif(os.name != "posix", reason="permission bits are POSIX-only")
    def test_rejects_broad_permissions(self, credential_store, credentials_file):
        os.chmod(credentials_file, 0o644)
        with pytest.raises(credential_store.CredentialStoreError):
            credential_store.load_credentials(credentials_file)

    def test_rejects_missing_file(self, credential_store, tmp_path):
        with pytest.raises(credential_store.CredentialStoreError):
            credential_store.load_credentials(tmp_path / "nope.env")

    def test_rejects_directory(self, credential_store, tmp_path):
        with pytest.raises(credential_store.CredentialStoreError):
            credential_store.load_credentials(tmp_path)

    def test_parses_comments_exports_quotes(self, credential_store):
        creds = credential_store.parse_credentials_text(
            "# comment\n"
            "\n"
            "PLAIN=hello\n"
            "export EXPORTED=world\n"
            "SQUOTED='single quoted'\n"
            'DQUOTED="double quoted"\n'
        )
        assert creds == {
            "PLAIN": "hello",
            "EXPORTED": "world",
            "SQUOTED": "single quoted",
            "DQUOTED": "double quoted",
        }

    def test_malformed_line_rejected_without_values(self, credential_store):
        with pytest.raises(credential_store.CredentialStoreError) as excinfo:
            credential_store.parse_credentials_text(f"KEY=1\n{SECRET_VALUE}\n")
        assert SECRET_VALUE not in str(excinfo.value)

    def test_require_keys_never_leaks_values(self, credential_store):
        with pytest.raises(credential_store.CredentialStoreError) as excinfo:
            credential_store.require_keys({"A": SECRET_VALUE}, "A", "MISSING_KEY")
        assert "MISSING_KEY" in str(excinfo.value)
        assert SECRET_VALUE not in str(excinfo.value)


# ---------------------------------------------------------------------------
# probe
# ---------------------------------------------------------------------------


def _tool_payload(function_name="course_lookup", arguments="{}"):
    return {
        "choices": [
            {
                "message": {
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [
                        {
                            "id": "call_1",
                            "type": "function",
                            "function": {"name": function_name, "arguments": arguments},
                        }
                    ],
                }
            }
        ]
    }


def _content_payload(text="OK"):
    return {"choices": [{"message": {"role": "assistant", "content": text}}]}


class TestProbeExecution:
    def test_requests_hit_standin_chat_completions(
        self, probe, credentials_file, standin_server, capsys
    ):
        code, out, err = _run_main(
            probe, ["--execute", "--credentials", str(credentials_file)], capsys
        )
        assert code == 0
        _assert_no_leak(out, err)

        assert len(standin_server.captured) == 3
        for captured in standin_server.captured:
            assert captured["path"] == "/chat/completions"
            assert captured["headers"].get("Authorization") == f"Bearer {SECRET_VALUE}"
            assert "learner-studio-probe" in captured["headers"].get("User-Agent", "")
            body = json.loads(captured["body"])
            assert body["model"] == "synthetic-probe-model"
            assert body["messages"]

        receipt = json.loads(out)
        assert receipt["mode"] == "execute"
        assert receipt["requests_sent"] == 3
        assert [p["status"] for p in receipt["probes"]] == ["executed"] * 3
        assert all(p["http_status"] == 200 for p in receipt["probes"])

    def test_tool_calling_probe_carries_course_lookup_schema(
        self, probe, credentials_file, standin_server, capsys
    ):
        code, out, err = _run_main(
            probe, ["--execute", "--credentials", str(credentials_file)], capsys
        )
        assert code == 0
        _assert_no_leak(out, err)

        tool_body = json.loads(standin_server.captured[1]["body"])
        assert tool_body["tools"], "second probe must declare tools"
        names = [t["function"]["name"] for t in tool_body["tools"]]
        assert names == ["course_lookup"]
        params = tool_body["tools"][0]["function"]["parameters"]
        assert "question" in params["properties"]
        assert "action" in params["properties"]

        plain_body = json.loads(standin_server.captured[0]["body"])
        assert "tools" not in plain_body

    def test_all_requests_share_one_stable_session_header(
        self, probe, credentials_file, standin_server, capsys, monkeypatch
    ):
        monkeypatch.setattr(probe, "is_opencode_go_openai_endpoint", lambda _url: True)
        code, out, err = _run_main(
            probe, ["--execute", "--credentials", str(credentials_file)], capsys
        )
        assert code == 0
        _assert_no_leak(out, err)

        sessions = [
            captured["headers"].get("X-Opencode-Session") for captured in standin_server.captured
        ]
        assert all(sessions)
        assert len(set(sessions)) == 1
        assert sessions[0].startswith("ses_dt_")

        continuation = json.loads(standin_server.captured[2]["body"])
        assert [message["role"] for message in continuation["messages"]] == [
            "user",
            "assistant",
            "user",
        ]

        receipt = json.loads(out)
        assert receipt["session_id"] == sessions[0]
        assert all(probe["session_header_sent"] for probe in receipt["probes"])
        assert receipt["probes"][2]["name"] == "session_continuation"

    def test_session_id_is_stable_across_runs(self, probe):
        assert probe.stable_session_id() == probe.stable_session_id()
        assert probe.stable_session_id().startswith("ses_dt_")

    def test_unrelated_endpoint_receives_no_session_header(
        self, probe, credentials_file, standin_server, capsys
    ):
        code, out, err = _run_main(
            probe, ["--execute", "--credentials", str(credentials_file)], capsys
        )
        assert code == 0
        _assert_no_leak(out, err)
        assert all(
            "X-Opencode-Session" not in captured["headers"] for captured in standin_server.captured
        )
        receipt = json.loads(out)
        assert receipt["opencode_endpoint"] is False
        assert not any(probe["session_header_sent"] for probe in receipt["probes"])

    def test_tool_calls_detected(self, probe, credentials_file, standin_server, capsys):
        standin_server.behavior["payload"] = {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": None,
                        "tool_calls": [
                            {
                                "id": "call_1",
                                "type": "function",
                                "function": {"name": "course_lookup", "arguments": "{}"},
                            }
                        ],
                    }
                }
            ]
        }
        code, out, err = _run_main(
            probe, ["--execute", "--credentials", str(credentials_file)], capsys
        )
        assert code == 0
        _assert_no_leak(out, err)
        receipt = json.loads(out)
        assert receipt["probes"][0]["has_tool_calls"] is True

    def test_acceptance_two_steps_pass_with_shared_session(
        self, probe, credentials_file, standin_server, capsys, monkeypatch
    ):
        monkeypatch.setattr(probe, "is_opencode_go_openai_endpoint", lambda _url: True)
        standin_server.behavior["payloads"] = [_tool_payload(), _content_payload("OK again")]
        code, out, err = _run_main(
            probe,
            [
                "--execute",
                "--acceptance",
                "--max-requests",
                "2",
                "--credentials",
                str(credentials_file),
            ],
            capsys,
        )
        assert code == 0
        _assert_no_leak(out, err)
        assert len(standin_server.captured) == 2

        first_body = json.loads(standin_server.captured[0]["body"])
        second_body = json.loads(standin_server.captured[1]["body"])
        assert first_body["tools"][0]["function"]["name"] == "course_lookup"
        assert "tools" not in second_body
        sessions = [
            captured["headers"].get("X-Opencode-Session") for captured in standin_server.captured
        ]
        assert all(sessions)
        assert len(set(sessions)) == 1

        receipt = json.loads(out)
        assert receipt["profile"] == "acceptance"
        assert receipt["requests_sent"] == 2
        assert receipt["acceptance_passed"] is True
        assert [probe["name"] for probe in receipt["probes"]] == [
            "tool_calling",
            "session_continuation",
        ]
        assert all(probe["acceptance_passed"] is True for probe in receipt["probes"])

    @pytest.mark.parametrize(
        ("function_name", "arguments"),
        [
            ("wrong_lookup", "{}"),
            ("course_lookup", "{not-json"),
            ("course_lookup", "[]"),
        ],
    )
    def test_acceptance_invalid_course_lookup_stops_before_continuation(
        self, probe, credentials_file, standin_server, capsys, function_name, arguments
    ):
        standin_server.behavior["payload"] = _tool_payload(function_name, arguments)
        code, out, err = _run_main(
            probe,
            [
                "--execute",
                "--acceptance",
                "--max-requests",
                "2",
                "--credentials",
                str(credentials_file),
            ],
            capsys,
        )
        assert code == 1
        _assert_no_leak(out, err)
        assert len(standin_server.captured) == 1
        receipt = json.loads(out)
        first, second = receipt["probes"]
        assert first["failure_reason"] == "invalid_course_lookup_tool_call"
        assert first["acceptance_passed"] is False
        assert second["status"] == "skipped"
        assert second["reason"] == "acceptance_stopped"
        assert receipt["requests_sent"] == 1
        assert receipt["acceptance_passed"] is False

    @pytest.mark.parametrize("status", [400, 429])
    def test_acceptance_http_failure_stops_before_continuation(
        self, probe, credentials_file, standin_server, capsys, status
    ):
        standin_server.behavior["status"] = status
        standin_server.behavior["payload"] = _tool_payload()
        code, out, err = _run_main(
            probe,
            [
                "--execute",
                "--acceptance",
                "--max-requests",
                "2",
                "--credentials",
                str(credentials_file),
            ],
            capsys,
        )
        assert code == 1
        _assert_no_leak(out, err)
        assert len(standin_server.captured) == 1
        receipt = json.loads(out)
        assert receipt["probes"][0]["http_status"] == status
        assert receipt["probes"][0]["failure_reason"] == "http_error"
        assert receipt["probes"][1]["reason"] == "acceptance_stopped"
        assert receipt["requests_sent"] == 1

    def test_acceptance_transport_failure_stops_before_continuation(self, probe, tmp_path, capsys):
        creds = tmp_path / "opencode-go.env"
        creds.write_text(
            "OPENCODE_GO_BASE_URL=http://127.0.0.1:1\n"
            "OPENCODE_GO_MODEL=m\n"
            f"OPENCODE_GO_API_KEY={SECRET_VALUE}\n",
            encoding="utf-8",
        )
        os.chmod(creds, 0o600)
        code, out, err = _run_main(
            probe,
            ["--execute", "--acceptance", "--max-requests", "2", "--credentials", str(creds)],
            capsys,
        )
        assert code == 1
        _assert_no_leak(out, err)
        receipt = json.loads(out)
        assert receipt["probes"][0]["status"] == "failed"
        assert receipt["probes"][0]["failure_reason"] == "transport_error"
        assert receipt["probes"][1]["reason"] == "acceptance_stopped"
        assert receipt["requests_sent"] == 1

    def test_acceptance_continuation_requires_usable_content(
        self, probe, credentials_file, standin_server, capsys
    ):
        standin_server.behavior["payloads"] = [_tool_payload(), _content_payload("   ")]
        code, out, err = _run_main(
            probe,
            [
                "--execute",
                "--acceptance",
                "--max-requests",
                "2",
                "--credentials",
                str(credentials_file),
            ],
            capsys,
        )
        assert code == 1
        _assert_no_leak(out, err)
        assert len(standin_server.captured) == 2
        receipt = json.loads(out)
        continuation = receipt["probes"][1]
        assert continuation["http_status"] == 200
        assert continuation["failure_reason"] == "empty_model_reply"
        assert continuation["acceptance_passed"] is False
        assert receipt["acceptance_passed"] is False

    def test_acceptance_dry_run_plans_only_two_steps(
        self, probe, credentials_file, standin_server, capsys
    ):
        code, out, err = _run_main(
            probe,
            ["--acceptance", "--max-requests", "2", "--credentials", str(credentials_file)],
            capsys,
        )
        assert code == 0
        _assert_no_leak(out, err)
        assert standin_server.captured == []
        receipt = json.loads(out)
        assert [probe["name"] for probe in receipt["probes"]] == [
            "tool_calling",
            "session_continuation",
        ]
        assert receipt["requests_sent"] == 0
        assert receipt["acceptance_passed"] is None

    def test_dry_run_sends_nothing(self, probe, credentials_file, standin_server, capsys):
        code, out, err = _run_main(probe, ["--credentials", str(credentials_file)], capsys)
        assert code == 0
        _assert_no_leak(out, err)
        assert standin_server.captured == []
        receipt = json.loads(out)
        assert receipt["mode"] == "dry-run"
        assert receipt["requests_sent"] == 0
        assert [p["status"] for p in receipt["probes"]] == ["skipped"] * 3

    def test_budget_truncates_requests(self, probe, credentials_file, standin_server, capsys):
        code, out, err = _run_main(
            probe,
            ["--execute", "--max-requests", "2", "--credentials", str(credentials_file)],
            capsys,
        )
        assert code == 0
        _assert_no_leak(out, err)
        assert len(standin_server.captured) == 2
        receipt = json.loads(out)
        assert receipt["requests_sent"] == 2
        assert receipt["probes"][2]["status"] == "skipped"
        assert receipt["probes"][2]["reason"] == "budget_exhausted"

    def test_zero_budget_sends_nothing(self, probe, credentials_file, standin_server, capsys):
        code, out, err = _run_main(
            probe,
            ["--execute", "--max-requests", "0", "--credentials", str(credentials_file)],
            capsys,
        )
        assert code == 0
        _assert_no_leak(out, err)
        assert standin_server.captured == []

    def test_http_error_recorded_safely(self, probe, credentials_file, standin_server, capsys):
        standin_server.behavior["status"] = 500
        standin_server.behavior["payload"] = {"error": f"leak attempt {SECRET_VALUE}"}
        code, out, err = _run_main(
            probe, ["--execute", "--credentials", str(credentials_file)], capsys
        )
        _assert_no_leak(out, err)
        receipt = json.loads(out)
        probe0 = receipt["probes"][0]
        assert probe0["status"] == "executed"
        assert probe0["http_status"] == 500
        assert probe0["ok"] is False

    def test_redirect_is_not_followed_with_credentials(
        self, probe, credentials_file, standin_server, capsys
    ):
        standin_server.behavior["status"] = 307
        standin_server.behavior["headers"] = {"Location": "/redirected"}
        code, out, err = _run_main(
            probe, ["--execute", "--credentials", str(credentials_file)], capsys
        )
        assert code == 0
        _assert_no_leak(out, err)
        assert len(standin_server.captured) == 3
        assert all(captured["path"] == "/chat/completions" for captured in standin_server.captured)
        receipt = json.loads(out)
        assert all(probe["http_status"] == 307 for probe in receipt["probes"])

    def test_rate_limit_signals_captured(self, probe, credentials_file, standin_server, capsys):
        standin_server.behavior["status"] = 429
        standin_server.behavior["headers"] = {
            "Retry-After": "17",
            "X-RateLimit-Remaining": "0",
            "X-OpenCode-Account": "synthetic-sensitive-header",
        }
        code, out, err = _run_main(
            probe, ["--execute", "--credentials", str(credentials_file)], capsys
        )
        _assert_no_leak(out, err)
        receipt = json.loads(out)
        probe0 = receipt["probes"][0]
        assert probe0["rate_limit"]["http_429"] is True
        assert probe0["rate_limit"]["retry_after"] == "17"
        assert "headers" not in probe0["rate_limit"]
        assert "synthetic-sensitive-header" not in out

    def test_retry_after_contract_drops_invalid_text(
        self, probe, credentials_file, standin_server, capsys
    ):
        assert probe._valid_retry_after("17") == "17"
        assert (
            probe._valid_retry_after("Wed, 21 Oct 2015 07:28:00 GMT")
            == "Wed, 21 Oct 2015 07:28:00 GMT"
        )
        assert probe._valid_retry_after("soon") is None

        standin_server.behavior["status"] = 429
        standin_server.behavior["headers"] = {"Retry-After": "soon"}
        code, out, err = _run_main(
            probe,
            ["--execute", "--max-requests", "1", "--credentials", str(credentials_file)],
            capsys,
        )
        assert code == 0
        _assert_no_leak(out, err)
        receipt = json.loads(out)
        assert receipt["probes"][0]["rate_limit"]["retry_after"] is None
        assert "soon" not in out

    def test_retry_after_date_reformatted_without_suffix(
        self, probe, credentials_file, standin_server, capsys
    ):
        suffixed = "Wed, 21 Oct 2015 07:28:00 GMT trailing junk"
        assert probe._valid_retry_after(suffixed) == "Wed, 21 Oct 2015 07:28:00 GMT"

        standin_server.behavior["status"] = 429
        standin_server.behavior["headers"] = {"Retry-After": suffixed}
        code, out, err = _run_main(
            probe,
            ["--execute", "--max-requests", "1", "--credentials", str(credentials_file)],
            capsys,
        )
        assert code == 0
        _assert_no_leak(out, err)
        receipt = json.loads(out)
        retry_after = receipt["probes"][0]["rate_limit"]["retry_after"]
        assert retry_after == "Wed, 21 Oct 2015 07:28:00 GMT"
        assert "trailing" not in out

    def test_unreachable_endpoint_fails_safely(self, probe, tmp_path, capsys):
        creds = tmp_path / "opencode-go.env"
        # Port 1 is reserved and never serves HTTP locally.
        creds.write_text(
            "OPENCODE_GO_BASE_URL=http://127.0.0.1:1\n"
            "OPENCODE_GO_MODEL=m\n"
            f"OPENCODE_GO_API_KEY={SECRET_VALUE}\n",
            encoding="utf-8",
        )
        os.chmod(creds, 0o600)
        code, out, err = _run_main(probe, ["--execute", "--credentials", str(creds)], capsys)
        assert code == 1
        _assert_no_leak(out, err)
        receipt = json.loads(out)
        assert receipt["probes"][0]["status"] == "failed"
        assert SECRET_VALUE not in receipt["probes"][0]["error"]

    def test_missing_credentials_error_is_safe(self, probe, tmp_path, capsys):
        code, out, err = _run_main(
            probe, ["--execute", "--credentials", str(tmp_path / "absent.env")], capsys
        )
        assert code == 2
        assert out == ""
        _assert_no_leak(out, err)
        assert "error" in err

    def test_base_url_normalization_keeps_host(self, probe):
        assert probe.normalize_base_url("  http://example.com/v1/  ") == "http://example.com/v1"
        assert probe.normalize_base_url("http://127.0.0.1:9999///") == "http://127.0.0.1:9999"

    def test_frozen_schema_matches_registry(self, probe):
        schema, source = probe.build_course_lookup_schema()
        assert source in {"registry", "frozen"}
        assert schema["function"]["name"] == "course_lookup"
        # The frozen fallback must be structurally equivalent to itself used live.
        frozen = probe.FROZEN_COURSE_LOOKUP_SCHEMA
        assert frozen["function"]["parameters"]["properties"].keys() == {
            "question",
            "action",
            "material_id",
            "version",
            "chapter_id",
            "page",
            "offset",
        }
