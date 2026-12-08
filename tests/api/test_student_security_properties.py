"""Offline, shrinking input domains for Learner Studio's public boundaries."""

from __future__ import annotations

import asyncio
import base64
from concurrent.futures import ThreadPoolExecutor
import ipaddress
import json
from pathlib import Path
import tempfile
from unittest.mock import patch
from urllib.parse import urljoin, urlsplit

from fastapi import Depends, FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
import httpx
from hypothesis import given, settings
from hypothesis import strategies as st
import pytest

from deeptutor.agents.question.mimic_source import decode_exam_pdf, parsed_exam_directory
from deeptutor.api.main import sanitize_error_payload, validation_error_handler
from deeptutor.api.routers import auth
from deeptutor.api.utils.http_headers import file_headers
from deeptutor.multi_user.session_handoff import SessionHandoffStore
from deeptutor.services import local_auth
from deeptutor.services.config.model_catalog import ModelCatalogService
from deeptutor.services.config.runtime_settings import RuntimeSettingsService
from deeptutor.services.config.secret_store import decrypt_secret
from deeptutor.services.storage.attachment_store import LocalDiskAttachmentStore
from deeptutor.tools import web_fetch


@given(st.one_of(st.text(), st.text().map(lambda text: "/" + text)))
def test_p3_bootstrap_destinations_resolve_to_the_app(value):
    target = auth._bootstrap_destination(value)
    origin = "http://studio.example:8000"
    assert urlsplit(urljoin(origin, target)).netloc == urlsplit(origin).netloc
    assert target.startswith("/") and not target.startswith("//")
    assert "\\" not in target
    assert all(ord(char) >= 32 and ord(char) != 127 for char in target)


@given(st.integers(min_value=2, max_value=12))
@settings(deadline=None)
def test_p3_bootstrap_issues_one_session_per_launch(parallel):
    with tempfile.TemporaryDirectory() as home:
        root = Path(home)
        with patch.object(local_auth, "_user_file", side_effect=lambda name: root / name):
            value = local_auth.rotate_local_bootstrap_token()
            with ThreadPoolExecutor(max_workers=parallel) as pool:
                results = list(
                    pool.map(local_auth.consume_local_bootstrap_token, [value] * parallel)
                )
            assert sum(results) == 1
            assert not (root / local_auth._BOOTSTRAP_TOKEN_NAME).exists()
            assert not local_auth.consume_local_bootstrap_token(value)


@given(st.sampled_from(["a", "文", "🙂"]), st.integers(min_value=1, max_value=100))
@settings(deadline=None)
def test_p3_password_limit_uses_utf8_bytes_and_does_not_echo_input(character, count):
    password = character * count
    app = FastAPI()
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    app.include_router(auth.router)
    with patch.object(auth, "AUTH_ENABLED", False), TestClient(app) as client:
        response = client.post("/login", json={"username": "student", "password": password})
    if len(password.encode()) <= 72:
        assert response.status_code == 200
    else:
        assert response.status_code == 422
        assert password not in response.text


@given(st.sampled_from(["POST", "PUT", "PATCH", "DELETE"]), st.text(max_size=48))
@settings(deadline=None)
def test_p3_anonymous_writes_do_not_reach_the_handler(method, value):
    app = FastAPI()

    @app.api_route("/work", methods=[method], dependencies=[Depends(auth.require_auth)])
    async def write():
        pytest.fail("Anonymous write executed")

    with patch.object(auth, "AUTH_ENABLED", False), TestClient(app) as client:
        assert client.request(method, "/work", json={"title": value}).status_code == 401


@given(st.lists(st.integers(min_value=0, max_value=9), min_size=12, max_size=32))
@settings(max_examples=14, deadline=None)
def test_p3_login_window_matches_the_rolling_minute_oracle(gaps):
    with tempfile.TemporaryDirectory() as home:
        path = Path(home) / "auth.sqlite3"
        workers = [SessionHandoffStore(path), SessionHandoffStore(path)]
        admitted = []
        now = 0
        for index, gap in enumerate(gaps):
            now += gap
            admitted = [stamp for stamp in admitted if stamp > now - 60]
            expected = 0 if len(admitted) < 10 else admitted[0] + 60 - now
            assert workers[index % 2].reserve_login_attempt("student", now=now) == expected
            if not expected:
                admitted.append(now)


@given(
    stem=st.text(max_size=45),
    suffix=st.sampled_from(
        ["TXT", "pdf", "MD", "png", "html", "htm", "sVg", "XHTML", "xml", "js", "css"]
    ),
    mime=st.sampled_from(
        [
            "image/png",
            "application/pdf",
            "text/html",
            "image/svg+xml",
            "text/xml",
            "application/javascript",
            "text/css",
        ]
    ),
    force_download=st.booleans(),
)
def test_p4_user_files_have_an_opaque_sandbox_and_safe_disposition(
    stem, suffix, mime, force_download
):
    headers = file_headers(stem + "." + suffix, mime, download=force_download)
    assert headers["X-Content-Type-Options"] == "nosniff"
    directives = [p.strip() for p in headers["Content-Security-Policy"].split(";")]
    assert "sandbox" in directives
    assert "default-src 'none'" in directives
    assert all("allow-scripts" not in directive for directive in directives)
    active = suffix.lower() in {"html", "htm", "svg", "xhtml", "xml", "js", "css"} or mime in {
        "text/html",
        "image/svg+xml",
        "text/xml",
        "application/javascript",
        "text/css",
    }
    if active:
        assert headers["Content-Type"] == "application/octet-stream"
    disposition = "attachment" if active or force_download else "inline"
    assert headers["Content-Disposition"].startswith(disposition + ";")
    assert all(32 <= ord(char) < 127 for char in headers["Content-Disposition"])


@given(st.ip_addresses())
def test_p5_numeric_destinations_only_admit_public_addresses(address):
    normalized = getattr(address, "ipv4_mapped", None) or address
    ordinary_public = (
        normalized.is_global
        and not normalized.is_multicast
        and not normalized.is_reserved
        and not getattr(normalized, "sixtofour", None)
        and not getattr(normalized, "teredo", None)
    )
    if ordinary_public:
        assert asyncio.run(web_fetch._public_addresses(str(address), 443)) == [str(address)]
    else:
        with pytest.raises(httpx.ConnectError):
            asyncio.run(web_fetch._public_addresses(str(address), 443))


@given(st.text(alphabet=st.characters(blacklist_categories=("Cs",)), max_size=44))
@settings(deadline=None)
def test_p5_successful_file_resolutions_stay_in_the_selected_namespace(value):
    with tempfile.TemporaryDirectory() as home:
        root = Path(home)
        exams = root / "papers"
        (exams / "notes").mkdir(parents=True)
        (exams / "notes" / "lesson.md").write_text("example")
        store = LocalDiskAttachmentStore(root / "attachments")
        session = "session"
        path = store._safe_join(session, value)
        if path is not None:
            assert path.parent == (store.root / session).resolve()
        for candidate in (value, "notes"):
            try:
                directory = parsed_exam_directory(exams, candidate)
            except (OSError, ValueError):
                continue
            assert exams.resolve() in directory.parents
            assert directory.is_dir()


@given(
    names=st.lists(
        st.from_regex(r"[a-z][a-z]{0,8}", fullmatch=True),
        min_size=2,
        max_size=5,
        unique=True,
    ),
    address=st.integers(min_value=1, max_value=240),
)
@settings(max_examples=20, deadline=None)
def test_p5_every_public_redirect_keeps_its_own_tls_authority(names, address):
    async def run():
        hosts = [f"{name}.example" for name in names]
        numeric = str(ipaddress.IPv4Address(f"8.8.4.{address}"))
        resolutions = []
        dials = []

        async def resolve(host, _port, **_kwargs):
            resolutions.append(host)
            return [(2, 1, 6, "", (numeric, 443))]

        async def send(_transport, request):
            dials.append(
                (request.url.host, request.headers["host"], request.extensions["sni_hostname"])
            )
            if len(dials) < len(hosts):
                return httpx.Response(
                    302, headers={"Location": f"https://{hosts[len(dials)]}/next"}
                )
            return httpx.Response(200, text="Finished")

        with (
            patch.object(asyncio.get_running_loop(), "getaddrinfo", side_effect=resolve),
            patch.object(httpx.AsyncHTTPTransport, "handle_async_request", send),
        ):
            outcome = await web_fetch.fetch_url_as_markdown(f"https://{hosts[0]}/start")
        assert outcome.ok and outcome.url == f"https://{hosts[-1]}/next"
        assert resolutions == hosts
        assert dials == [(numeric, host, host) for host in hosts]

    asyncio.run(run())


@given(
    st.sampled_from(["unit-secret-", "enc:v1:", "test with spaces "]),
    st.text(alphabet=st.characters(exclude_categories=("Cs",)), min_size=20, max_size=40),
)
@settings(max_examples=18, deadline=None)
def test_p12_catalog_secrets_round_trip_only_in_their_own_home(prefix, body):
    sample = prefix + body
    with tempfile.TemporaryDirectory() as home:
        root = Path(home)
        ciphertexts = []
        for directory in ["first", "second"]:
            data = root / directory / "data"
            local = data / "user" / "settings" / "model_catalog.json"
            catalog = ModelCatalogService(local)
            config = catalog.load()
            profile = {
                "id": "study",
                "name": "Study",
                "binding": "openai",
                "api_key": sample,
                "models": [],
            }
            config["services"]["llm"]["profiles"] = [profile]
            catalog.save(config)
            original = local.read_text()
            assert sample not in original
            ciphertexts.append(json.loads(original)["services"]["llm"]["profiles"][0]["api_key"])
            assert catalog.load()["services"]["llm"]["profiles"][0]["api_key"] == sample
        with pytest.raises(ValueError):
            decrypt_secret(ciphertexts[0], root=root / "second" / "data")
        assert ciphertexts[0] != ciphertexts[1]
    detail = sanitize_error_payload(
        [{"loc": ["body", "api_key"], "input": sample, "ctx": {"api_key": sample}}]
    )
    assert sample not in json.dumps(detail)


@pytest.mark.parametrize("auth_enabled", [False, True])
def test_p3_normal_anonymous_course_writes_return_401_through_the_installed_stack(
    monkeypatch, auth_enabled
):
    from deeptutor.api.main import app
    from deeptutor.api.routers import courses

    monkeypatch.setattr(auth, "AUTH_ENABLED", auth_enabled)
    source = "http://127.0.0.1:8001"
    actions = [
        ("POST", "/api/courses", {"name": "Practice"}),
        ("PATCH", "/api/courses/practice", {"name": "Practice"}),
        ("PUT", "/api/courses/practice/syllabus", {"units": []}),
        ("DELETE", "/api/courses/practice/resources/notes", None),
    ]
    with patch.object(courses, "get_course_service") as service:
        client = TestClient(app, base_url=source, client=("127.0.0.1", 50000))
        try:
            for headers in ({}, {"Origin": source}):
                for method, path, body in actions:
                    response = client.request(method, path, headers=headers, json=body)
                    assert response.status_code == 401, (method, path, response.status_code)
                    assert response.headers["WWW-Authenticate"] == "Bearer"
        finally:
            client.close()
        service.assert_not_called()


def test_p3_every_registered_write_has_auth_or_a_public_auth_workflow():
    from deeptutor.api.main import app

    def dependencies(node):
        if node is None:
            return set()
        return {node.call}.union(*(dependencies(child) for child in node.dependencies))

    public = set()
    for router in app.routes:
        contexts = getattr(router, "effective_route_contexts", lambda: [router])()
        for route in contexts:
            for method in getattr(route, "methods", None) or ():
                if method not in {"PATCH", "POST", "PUT", "DELETE"}:
                    continue
                if auth.require_auth in dependencies(getattr(route, "dependant", None)):
                    assert route.path.startswith(("/api/", "/files/"))
                else:
                    public.add((method, route.path))
    assert public == {
        ("POST", "/api/auth/login"),
        ("POST", "/api/auth/device-login"),
        ("POST", "/api/auth/logout"),
        ("POST", "/api/auth/register"),
        ("POST", "/api/auth/session-handoff/exchange"),
        ("POST", "/api/auth/session-handoff/complete"),
    }


@given(
    source=st.sampled_from(
        ["attachment", "output", "reading_raw", "reading_media", "knowledge", "pinned_knowledge"]
    ),
    suffix=st.sampled_from([".html", ".svg", ".pdf", ".txt"]),
)
@settings(deadline=None)
def test_p4_file_handlers_apply_the_shared_policy(source, suffix):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock

    from deeptutor.api.routers import attachments, knowledge, outputs, reading

    async def run(target):
        if source == "attachment":
            with patch.object(
                attachments, "resolve_authorized_attachment", AsyncMock(return_value=target)
            ):
                return await attachments.get_attachment("chat", "attachment", target.name)
        if source == "output":
            with (
                patch.object(outputs, "_request_path_service"),
                patch.object(outputs, "_resolve_output", return_value=target),
            ):
                return await outputs.read_output(target.name)
        if source in {"reading_raw", "reading_media"}:
            library = SimpleNamespace(
                manifest=lambda _material: SimpleNamespace(
                    filename=target.name, mime="application/octet-stream"
                ),
                raw_path=lambda _material: target,
                media_path=lambda _material, _name: target,
                media_items=lambda _material: [
                    {"name": target.name, "mime": "application/octet-stream"}
                ],
            )
            with patch.object(reading, "_store", return_value=library):
                if source == "reading_raw":
                    return await reading.get_raw("example")
                return await reading.get_material_media("example", target.name)
        with (
            patch.object(knowledge, "_resolve_kb_raw_file_or_404", return_value=target),
            patch.object(
                knowledge, "_versioned_original_or_409", AsyncMock(return_value=b"lesson")
            ),
        ):
            return await knowledge.serve_kb_raw_file(
                "course", target.name, "digest" if source == "pinned_knowledge" else ""
            )

    with tempfile.TemporaryDirectory() as home:
        target = Path(home) / ("lesson" + suffix)
        target.write_bytes(b"lesson")
        response = asyncio.run(run(target))
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["content-security-policy"].startswith("sandbox;")
    assert response.headers["content-disposition"].split(";")[0] == (
        "attachment" if suffix in {".html", ".svg"} else "inline"
    )


@given(st.sampled_from(["sample-", "enc:v1:"]), st.uuids())
@settings(max_examples=12, deadline=None)
def test_p12_retained_settings_migrate_legacy_credentials_and_reopen(prefix, identifier):
    sample = prefix + str(identifier)
    with tempfile.TemporaryDirectory() as home:
        root = Path(home)
        service = RuntimeSettingsService(root / "a" / "data" / "user" / "settings", process_env={})
        service.settings_dir.mkdir(parents=True)
        service.path_for("mineru").write_text(json.dumps({"api_token": [sample, sample]}))
        service.path_for("ima").write_text(json.dumps({"client_id": "student", "api_key": sample}))
        service.path_for("pageindex").write_text(json.dumps({"api_key": sample}))
        service.path_for("lightrag_server").write_text(json.dumps({"api_key": sample}))
        service.path_for("integrations").write_text(
            json.dumps(
                {"pocketbase_admin_password": sample, "turn_coordination": {"redis_url": sample}}
            )
        )
        service.ensure_defaults()
        assert not service.path_for("mineru").exists()
        assert service.load_mineru()["api_token"] == [sample, sample]
        service.save_document_parsing({"engines": {"docling": {"api_token": sample}}})
        service.save_mineru({"api_token": [sample, sample]})
        reopened = RuntimeSettingsService(service.settings_dir, process_env={})
        engines = reopened.load_document_parsing()["engines"]
        assert engines["docling"]["api_token"] == sample
        assert engines["mineru"]["api_token"] == [sample, sample]
        assert reopened.load_ima()["client_id"] == "student"
        for method in [reopened.load_ima, reopened.load_pageindex, reopened.load_lightrag_server]:
            assert method()["api_key"] == sample
        integration = reopened.load_integrations()
        assert integration["pocketbase_admin_password"] == sample
        assert integration["turn_coordination"]["redis_url"] == sample
        for filename in ["document_parsing", "ima", "pageindex", "lightrag_server", "integrations"]:
            persisted = service.path_for(filename).read_text()
            assert sample not in persisted and "enc:v1:" in persisted
        other = RuntimeSettingsService(root / "b" / "data" / "user" / "settings", process_env={})
        other.settings_dir.mkdir(parents=True)
        encrypted = service.path_for("ima").read_bytes()
        other.path_for("ima").write_bytes(encrypted)
        with pytest.raises(ValueError, match="cannot be decrypted"):
            other.load_ima()
        assert other.path_for("ima").read_bytes() == encrypted


@given(st.uuids())
@settings(max_examples=10, deadline=None)
def test_p12_provider_exception_diagnostics_exclude_untrusted_values(identifier):
    from unittest.mock import AsyncMock

    from fastapi import HTTPException
    from starlette.requests import Request

    from deeptutor.api import main
    from deeptutor.api.routers import settings as api_settings
    from deeptutor.services.llm import factory

    sample = "sample-error-" + str(identifier)
    request = Request({"type": "http", "method": "GET", "path": "/" + sample, "headers": []})
    with patch.object(main.logger, "error") as log:
        reply = asyncio.run(
            main.json_error_boundary(request, AsyncMock(side_effect=RuntimeError(sample)))
        )
        assert reply.status_code == 500 and sample.encode() not in reply.body
        assert (
            log.called
            and sample not in str(log.call_args)
            and "exc_info" not in log.call_args.kwargs
        )
    with (
        patch.object(factory, "fetch_models", AsyncMock(side_effect=RuntimeError(sample))),
        patch.object(api_settings.logger, "warning") as log,
        pytest.raises(HTTPException) as caught,
    ):
        asyncio.run(
            api_settings.fetch_models_from_provider(
                api_settings.FetchModelsPayload(
                    binding="custom", base_url="https://study.example", api_key=sample
                )
            )
        )
    assert caught.value.status_code == 502 and sample not in caught.value.detail
    assert (
        log.called and sample not in str(log.call_args) and "exc_info" not in log.call_args.kwargs
    )


@given(st.binary(max_size=80), st.integers(min_value=1, max_value=96))
def test_p5_pdf_reader_checks_the_encoded_budget_before_decoding(content, limit):
    payload = b"%PDF-1.7 " + content
    encoded = base64.b64encode(payload).decode("ascii")
    with patch(
        "deeptutor.agents.question.mimic_source.base64.b64decode", wraps=base64.b64decode
    ) as decoder:
        if len(payload) <= limit:
            assert decode_exam_pdf(encoded, limit) == payload
        else:
            with pytest.raises(ValueError):
                decode_exam_pdf(encoded, limit)
        if len(encoded) > 4 * ((limit + 2) // 3):
            decoder.assert_not_called()


@given(
    st.sampled_from(["POST", "PUT", "PATCH", "DELETE"]),
    st.sampled_from(["/api/settings/fetch-models", "/files/library/"]),
    st.binary(max_size=96),
)
@settings(deadline=None)
def test_p3_anonymous_write_gate_precedes_body_parsing(method, path, body):
    from unittest.mock import AsyncMock

    from deeptutor.api.main import app

    downstream = AsyncMock()
    receive = AsyncMock(return_value={"type": "http.request", "body": body})
    send = AsyncMock()
    scope = {
        "type": "http",
        "method": method,
        "path": path,
        "headers": [(b"content-type", b"application/json")],
    }
    asyncio.run(auth.AuthenticateWritesBeforeBody(downstream)(scope, receive, send))
    assert send.await_args_list[0].args[0]["status"] == 401
    receive.assert_not_awaited()
    downstream.assert_not_awaited()
    assert auth.AuthenticateWritesBeforeBody in [entry.cls for entry in app.user_middleware]


@given(
    st.sampled_from(
        [
            "application/ecmascript",
            "application/javascript",
            "application/x-ecmascript",
            "application/x-javascript",
            "text/ecmascript",
            "text/javascript",
            "text/jscript",
            "text/livescript",
            "text/x-ecmascript",
            "text/x-javascript",
            *(f"text/javascript1.{n}" for n in range(6)),
        ]
    ),
    st.booleans(),
    st.sampled_from(["", "; charset=UTF-8"]),
)
def test_p4_all_html_script_mime_types_are_inert_even_with_a_passive_filename(
    mime, uppercase, charset
):
    headers = file_headers("lesson.txt", (mime.upper() if uppercase else mime) + charset)
    assert headers["Content-Type"] == "application/octet-stream"
    assert headers["Content-Disposition"].startswith("attachment;")


@given(st.ip_addresses(v=4))
def test_p5_numeric_destinations_with_an_interface_scope_are_rejected(address):
    mapped = ipaddress.IPv6Address(f"::ffff:{address}%1")
    assert web_fetch._is_disallowed_ip(mapped)
