# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
import asyncio
from contextlib import asynccontextmanager
import logging
import sys

from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse

from deeptutor.api.local_access import LocalAccessMiddleware, local_browser_origins
from deeptutor.api.security_guard import install_security_guard
from deeptutor.logging import configure_logging
from deeptutor.services.config import (
    ensure_runtime_settings_files,
    export_runtime_settings_to_env,
    load_auth_settings,
    load_system_settings,
)
from deeptutor.services.config.origins import normalize_origins
from deeptutor.services.local_auth import load_or_create_local_admin_token
from deeptutor.services.path_service import get_path_service

ensure_runtime_settings_files()
# Local single-user mode still has a credential boundary: create the per-home
# bearer secret before the first request so loopback browsers can exchange a
# one-time bootstrap and unauthenticated curls fail closed.
load_or_create_local_admin_token()
export_runtime_settings_to_env(overwrite=True)
configure_logging()
logger = logging.getLogger(__name__)


class _SuppressWsNoise(logging.Filter):
    """Suppress noisy uvicorn logs for WebSocket connection churn."""

    _SUPPRESSED = ("connection open", "connection closed")

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        return not any(f in msg for f in self._SUPPRESSED)


logging.getLogger("uvicorn.error").addFilter(_SuppressWsNoise())

CONFIG_DRIFT_ERROR_TEMPLATE = (
    "Configuration Drift Detected: Capability tool references {drift} are not "
    "registered in the runtime tool registry. Register the missing tools or "
    "remove the stale tool names from the capability manifests."
)


def validate_tool_consistency():
    """
    Validate that capability manifests only reference tools that are actually
    registered in the runtime ``ToolRegistry``.
    """
    try:
        from deeptutor.runtime.registry.capability_registry import get_capability_registry
        from deeptutor.runtime.registry.tool_registry import get_tool_registry

        capability_registry = get_capability_registry()
        tool_registry = get_tool_registry()
        available_tools = set(tool_registry.list_tools())

        referenced_tools = set()
        for manifest in capability_registry.get_manifests():
            referenced_tools.update(manifest.get("tools_used", []) or [])

        drift = referenced_tools - available_tools
        if drift:
            raise RuntimeError(CONFIG_DRIFT_ERROR_TEMPLATE.format(drift=drift))
    except RuntimeError:
        logger.exception("Configuration validation failed")
        raise
    except Exception:
        logger.exception("Failed to load configuration for validation")
        raise


def _build_cors_settings() -> dict[str, object]:
    """Allow only local origins in single-user mode."""
    system_settings = load_system_settings()
    auth_settings = load_auth_settings()
    frontend_port = int(system_settings["frontend_port"])
    extra_origins = normalize_origins(
        [system_settings["cors_origin"], system_settings["cors_origins"]]
    )
    if not auth_settings["enabled"]:
        return {
            "allow_origins": local_browser_origins(
                (frontend_port, int(system_settings["backend_port"])), extra_origins
            ),
            "mode": "local",
        }

    origins = dict.fromkeys(
        [
            f"http://localhost:{frontend_port}",
            f"http://127.0.0.1:{frontend_port}",
            "http://localhost:3000",
            "http://127.0.0.1:3000",
            *extra_origins,
        ]
    )
    return {
        "allow_origins": list(origins),
        "mode": "explicit",
    }


@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Application lifecycle management
    Gracefully handle startup and shutdown events, avoid CancelledError
    """
    # Execute on startup
    logger.info("Application startup")
    app.state.ready = False

    # Validate configuration consistency
    validate_tool_consistency()

    # Build one process-level dependency graph.  Every adapter resolves turns
    # through this container, so a WebSocket cannot accidentally construct a
    # second store/runtime for the same authenticated scope.
    from deeptutor.app.container import get_application_container

    application_container = getattr(app.state, "application_container", None)
    if application_container is None:
        application_container = get_application_container()
        app.state.application_container = application_container
    await application_container.start()
    from deeptutor.api.utils.progress_broadcaster import ProgressBroadcaster
    from deeptutor.api.utils.task_log_stream import get_task_stream_manager
    from deeptutor.knowledge.progress_events import install_progress_ports

    install_progress_ports(
        broadcast=ProgressBroadcaster.get_instance().broadcast,
        emit_task_event=get_task_stream_manager().emit,
    )
    migration_reports = await application_container.run_startup_data_migrations()
    legacy_reports = migration_reports["legacy_chat"]
    migrated_reports = [report for report in legacy_reports if report.get("source_hash")]
    if migrated_reports:
        logger.info(
            "Legacy chat migration complete: imported=%s skipped=%s archived=%s",
            sum(int(report.get("imported") or 0) for report in migrated_reports),
            sum(int(report.get("skipped") or 0) for report in migrated_reports),
            [report.get("archived_to", "") for report in migrated_reports],
        )
    workspace_migrated = sum(
        int(report.get("migrated") or 0) for report in migration_reports["workspace_preferences"]
    )
    if workspace_migrated:
        logger.info(
            "Workspace session migration complete: migrated=%s scopes=%s",
            workspace_migrated,
            len(migration_reports["workspace_preferences"]),
        )

    try:
        from deeptutor.learning.assessment import reconcile_linked_assessments

        recovered, failed = await reconcile_linked_assessments()
        if recovered or failed:
            logger.info("Linked assessment recovery: recovered=%s failed=%s", recovered, failed)
    except Exception:
        logger.exception("Failed to reconcile linked assessments at startup")

    # Initialize LLM client early so OPENAI_* env vars are available before
    # any downstream provider integrations start.
    try:
        from deeptutor.services.llm import get_llm_client

        llm_client = get_llm_client()
        logger.info(f"LLM client initialized: model={llm_client.config.model}")
    except Exception as e:
        logger.warning(f"Failed to initialize LLM client at startup: {e}")

    try:
        from deeptutor.events.event_bus import get_event_bus

        event_bus = get_event_bus()
        await event_bus.start()
        logger.info("EventBus started")
    except Exception as e:
        logger.warning(f"Failed to start EventBus: {e}")

    async def _start_cron() -> None:
        from deeptutor.services.cron import get_cron_service

        await get_cron_service().start()

    async def _stop_cron() -> None:
        from deeptutor.services.cron import get_cron_service

        await get_cron_service().stop()

    async def _start_github_sync() -> None:
        from deeptutor.services.github_source.sync_service import get_sync_service

        await get_sync_service().start()

    async def _stop_github_sync() -> None:
        from deeptutor.services.github_source.sync_service import get_sync_service

        await get_sync_service().stop()

    async def _start_web_source_sync() -> None:
        from deeptutor.services.web_source.scheduler import (
            start_web_source_sync_scheduler,
        )

        await start_web_source_sync_scheduler()

    async def _stop_web_source_sync() -> None:
        from deeptutor.services.web_source.scheduler import (
            stop_web_source_sync_scheduler,
        )

        await stop_web_source_sync_scheduler()

    from deeptutor.runtime.coordination import BackgroundCommandKind

    async def _handle_background_command(command) -> None:
        kind = str(command.kind)
        if kind == BackgroundCommandKind.CRON_RELOAD:
            from deeptutor.services.cron import get_cron_service

            get_cron_service().reload()
            return

        raise ValueError(f"Unknown background command kind: {kind}")

    cron_service = None
    try:
        from deeptutor.services.cron import get_cron_service

        cron_service = get_cron_service()
        loop = asyncio.get_running_loop()

        def _notify_cron_change() -> None:
            task = loop.create_task(
                application_container.coordinator.submit_background_command(
                    BackgroundCommandKind.CRON_RELOAD
                )
            )
            task.add_done_callback(
                lambda completed: completed.exception() if not completed.cancelled() else None
            )

        cron_service.change_notifier = _notify_cron_change
    except Exception:
        logger.exception("Failed to configure cron change notifications")

    from deeptutor.runtime.background_leader import BackgroundLeaderSupervisor

    background_supervisor = BackgroundLeaderSupervisor(
        application_container.coordinator,
        application_container.worker_id,
        start_callbacks=[
            _start_cron,
            _start_github_sync,
            _start_web_source_sync,
        ],
        stop_callbacks=[
            _stop_cron,
            _stop_github_sync,
            _stop_web_source_sync,
        ],
        recovery_callback=application_container.recover_once,
        control_callback=_handle_background_command,
        renew_interval_seconds=application_container.settings.renew_interval_seconds,
        recovery_interval_seconds=application_container.settings.recovery_interval_seconds,
    )
    app.state.background_supervisor = background_supervisor
    await background_supervisor.start()

    # Ping PocketBase if configured — logs a warning (not an error) if unreachable
    try:
        from deeptutor.services.pocketbase_client import ping_pocketbase

        await ping_pocketbase()
    except Exception as e:
        logger.warning(f"PocketBase startup check failed: {e}")

    # Migrate any v1 memory files (PROFILE.md / SOUL.md / SUMMARY.md) into a
    # backup folder so the v2 three-layer subsystem starts clean.
    try:
        from deeptutor.services.memory import (
            migrate_partner_surface_if_needed,
            migrate_v1_if_needed,
        )
        from deeptutor.services.path_service import get_path_service

        get_path_service().migrate_legacy_memory_markdown()
        backup = migrate_v1_if_needed()
        if backup is not None:
            logger.info("v1 memory archived to %s", backup)
        # Rename the legacy ``tutorbot`` memory surface (footnote refs, L2
        # doc, snapshot/trace dirs, L3 meta keys) to ``partner``.
        migrate_partner_surface_if_needed()
    except Exception as e:
        logger.warning(f"v1 memory migration failed: {e}")

    app.state.ready = True
    yield

    # Execute on shutdown
    app.state.ready = False
    logger.info("Application shutdown")

    install_progress_ports(broadcast=None, emit_task_event=None)

    try:
        await background_supervisor.close()
        logger.info("Leader-owned background services stopped")
    except Exception as e:
        logger.warning(f"Failed to stop background leader: {e}")

    try:
        await application_container.close()
        logger.info("Application container closed")
    except Exception as e:
        logger.warning(f"Failed to close application container: {e}")

    # Close MCP server connections. Each one owns an AsyncExitStack inside its
    # own task, so they must be torn down here rather than left to interpreter
    # exit (stdio servers would otherwise leak child processes).
    try:
        from deeptutor.services.mcp import get_mcp_manager

        await get_mcp_manager().shutdown()
        logger.info("MCP connections closed")
    except Exception as e:
        logger.warning(f"Failed to close MCP connections: {e}")

    # Close pooled LLM SDK clients so their keep-alive sockets and transports
    # are released deterministically instead of waiting for interpreter GC.
    try:
        from deeptutor.services.llm.provider_factory import close_runtime_provider_pool

        await close_runtime_provider_pool()
        logger.info("LLM provider pool closed")
    except Exception as e:
        logger.warning(f"Failed to close LLM provider pool: {e}")

    try:
        from deeptutor.runtime.agentic.client import close_agentic_client_pool

        await close_agentic_client_pool()
        logger.info("Agentic LLM client pool closed")
    except Exception as e:
        logger.warning(f"Failed to close agentic LLM client pool: {e}")

    # Stop EventBus
    try:
        from deeptutor.events.event_bus import get_event_bus

        event_bus = get_event_bus()
        await event_bus.stop()
        logger.info("EventBus stopped")
    except Exception as e:
        logger.warning(f"Failed to stop EventBus: {e}")


from deeptutor.services.workspace.activity import WorkspaceActivityMiddleware

app = FastAPI(
    title="learner studio API",
    version="1.0.0",
    lifespan=lifespan,
    # Disable automatic trailing slash redirects to prevent protocol downgrade issues
    # when deployed behind HTTPS reverse proxies (e.g., nginx).
    # Without this, FastAPI's 307 redirects may change HTTPS to HTTP.
    # See: https://github.com/HKUDS/DeepTutor/issues/112
    redirect_slashes=False,
)
app.add_middleware(WorkspaceActivityMiddleware)


_SENSITIVE_ERROR_KEY_HINTS = ("api_key", "apikey", "secret", "token", "password", "authorization")
_SECRET_VALUE_PREFIXES = (
    "sk-",
    "sk_live_",
    "sk-proj-",
    "xox",
    "ghp_",
    "github_pat_",
    "hf_",
    "AIza",
    "ya29.",
)


def _looks_like_secret(value: str) -> bool:
    text = value.strip()
    return len(text) >= 8 and any(text.startswith(prefix) for prefix in _SECRET_VALUE_PREFIXES)


def sanitize_error_payload(value, key: str = ""):
    """Recursively remove credential material from machine-readable error bodies."""
    sensitive_key = any(hint in key.lower() for hint in _SENSITIVE_ERROR_KEY_HINTS)
    if sensitive_key or key == "input":
        # Validation inputs may be a password string, a nested body or binary data.
        return "***"
    if isinstance(value, dict):
        cleaned = {str(k): sanitize_error_payload(v, str(k)) for k, v in value.items()}
        location = value.get("loc", ())
        if isinstance(location, (list, tuple)) and any(
            hint in str(part).lower() for part in location for hint in _SENSITIVE_ERROR_KEY_HINTS
        ):
            if cleaned.get("msg") not in (
                "Value error, Password must be at most 72 UTF-8 bytes",
                "Value error, Password must be at least 8 characters",
            ):
                cleaned["msg"] = "Invalid credential value."
            if isinstance(cleaned.get("ctx"), dict):
                cleaned["ctx"] = dict.fromkeys(cleaned["ctx"], "***")
        return cleaned
    if isinstance(value, list):
        return [sanitize_error_payload(item, key) for item in value]
    if isinstance(value, tuple):
        return [sanitize_error_payload(item, key) for item in value]
    if isinstance(value, str) and _looks_like_secret(value):
        return "***"
    return value


from deeptutor.services.config.model_catalog import CredentialDestinationError


@app.exception_handler(CredentialDestinationError)
async def credential_destination_error(request: Request, exc: CredentialDestinationError):
    return JSONResponse(
        status_code=400, content={"detail": "Re-enter credentials for the new destination."}
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError):
    """FastAPI echoes the offending input in 422s; credentials must never round-trip."""
    return JSONResponse(
        status_code=422, content={"detail": jsonable_encoder(sanitize_error_payload(exc.errors()))}
    )


@app.middleware("http")
async def json_error_boundary(request: Request, call_next):
    """Catch-all so 500s always return JSON, never Starlette's plain-text body.

    Registered as a middleware rather than an ``@app.exception_handler``: a
    handler for ``Exception`` is installed on Starlette's outermost
    ``ServerErrorMiddleware``, so its response skips every middleware added
    here — the 500 would carry no CORS headers (a cross-origin caller sees an
    opaque CORS failure instead of this body) and would never reach the access
    log below. Registered *before* ``CORSMiddleware``, this boundary sits
    inside it, so the response travels back out through the normal stack.
    """
    try:
        return await call_next(request)
    except Exception as exc:
        # Provider errors can contain raw credentials, response bodies and URLs.
        # Keep the registered route and failing code location for diagnosis.
        trace = exc.__traceback__
        while trace is not None and trace.tb_next is not None:
            trace = trace.tb_next
        logger.error(
            "Unhandled %s on %s %s in %s line %s",
            type(exc).__name__,
            request.method,
            getattr(request.scope.get("route"), "path", "<unmatched>"),
            trace.tb_frame.f_code.co_name if trace else "<unknown>",
            trace.tb_lineno if trace else 0,
        )
        return JSONResponse(
            status_code=500,
            content={
                "detail": "Internal server error",
                "type": type(exc).__name__,
            },
        )


from deeptutor.api.routers.auth import AuthenticateWritesBeforeBody  # noqa: E402

app.add_middleware(AuthenticateWritesBeforeBody)

# Optional fastapi-guard screening (off unless security_guard.enabled). Added
# before the access log and CORS middlewares below: Starlette makes the last-added
# middleware outermost, so CORS stays outside the guard (429/403 carry CORS
# headers) and the access log sees what the guard rejects.
install_security_guard(app)

# Access logging is funneled through this one middleware. uvicorn's own
# per-request access log is disabled on every launch path (run_server.py via
# access_log=False; the launcher and Docker via `--no-access-log`), so routine
# 200s — the chatty frontend polling of /settings, /tools, /knowledge-bases,
# etc. — never reach the logs. Only non-200s are surfaced, since those are the
# ones worth seeing.
#
# The `deeptutor.access` logger gets its own INFO stdout handler rather than
# leaning on the root handlers: the root console handler runs at the global log
# level (WARNING by default), which would swallow these INFO access lines.
# propagate=False keeps them from also printing through root if the global
# level is ever lowered to INFO/DEBUG.
_access_logger = logging.getLogger("deeptutor.access")
if not any(getattr(h, "_deeptutor_access_handler", False) for h in _access_logger.handlers):
    _access_handler = logging.StreamHandler(sys.stdout)
    _access_handler.setLevel(logging.INFO)
    _access_handler.setFormatter(logging.Formatter("%(message)s"))
    _access_handler._deeptutor_access_handler = True  # type: ignore[attr-defined]
    _access_logger.addHandler(_access_handler)
    _access_logger.setLevel(logging.INFO)
    _access_logger.propagate = False


@app.middleware("http")
async def selective_access_log(request, call_next):
    response = await call_next(request)
    # An expired app login must not strand provider credentials in a callback URL.
    # Authentication still runs normally; only its failure presentation changes.
    if (
        request.url.path == "/api/video-learning/invidious/account/callback"
        and response.status_code in {401, 403}
    ):
        response = RedirectResponse(
            "/reading?account=authorization_login_required",
            status_code=303,
            headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        )
    if response.status_code != 200:
        route = request.scope.get("route")
        # Pre-body authentication and request screening can deny a preview
        # before its NoStoreAPIRoute runs.
        if route is None and request.url.path == "/api/reasoning-labs/preview":
            response.headers["Cache-Control"] = "no-store"
        _access_logger.info(
            '%s - "%s %s HTTP/%s" %d',
            request.client.host if request.client else "-",
            request.method,
            getattr(route, "path", None) or request.url.path,
            request.scope.get("http_version", "1.1"),
            response.status_code,
        )
    return response


_cors_settings = _build_cors_settings()
logger.info(
    "CORS configured: mode=%s allow_origins=%s",
    _cors_settings["mode"],
    _cors_settings["allow_origins"],
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_settings["allow_origins"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
if _cors_settings["mode"] == "local":
    app.add_middleware(LocalAccessMiddleware, origins=_cors_settings["allow_origins"])

# Initialize user directories on startup
try:
    from deeptutor.services.setup import init_user_directories

    init_user_directories()
except Exception:
    # Fallback: just create the main directory if it doesn't exist
    user_dir = get_path_service().get_public_outputs_root()
    if not user_dir.exists():
        user_dir.mkdir(parents=True)

# Import routers only after runtime settings are initialized.
# Some router modules load YAML settings at import time.
from deeptutor.api.routers import (
    attachments,
    auth,
    capabilities,
    capabilities_settings,
    course_materials,
    course_practice,
    course_work,
    courses,
    dashboard,
    file_preview,
    imports,
    knowledge,
    learner_doubts,
    learner_reflection,
    learner_today,
    learning_data,
    learning_journal,
    manual_study,
    memory,
    notebook,
    outputs,
    personas,
    practice,
    probability_pilot,
    question_notebook,
    reading,
    reading_extensions,
    reasoning_labs,
    review_pack,
    sample_course,
    sessions,
    settings,
    skills,
    study_backup,
    study_library,
    study_pages,
    study_plan,
    system,
    task_board,
    unified_ws,
    voice,
    workspace,
    writing_workbench,
)
from deeptutor.api.routers import (
    tools as tools_router,
)
from deeptutor.api.routers.file_library import router as file_library_router  # noqa: E402

# Auth router is public — login/logout/register/status require no token
app.include_router(auth.router, prefix="/api/auth", tags=["auth"])
app.include_router(outputs.router, prefix="/files/outputs", tags=["outputs"])
app.include_router(
    workspace.files_router,
    prefix="/files/workspace-items",
    tags=["workspace"],
)

# Private routes require either the local launch session or a signed-in account.
from deeptutor.api.routers.auth import (  # noqa: E402
    require_auth,
    require_learning_surface,
)

_auth = [Depends(require_learning_surface)]
app.include_router(knowledge.router, prefix="/api", tags=["knowledge-bases"], dependencies=_auth)
app.include_router(
    file_preview.router,
    prefix="/api/file-preview",
    tags=["file-preview"],
    dependencies=[Depends(require_auth)],
)
app.include_router(imports.router, prefix="/api/imports", tags=["imports"], dependencies=_auth)
app.include_router(
    dashboard.router, prefix="/api/dashboard", tags=["dashboard"], dependencies=_auth
)
app.include_router(
    file_library_router,
    prefix="/files/library",
    tags=["library"],
    dependencies=_auth,
)
app.include_router(knowledge.ws_router, prefix="/ws", tags=["knowledge-bases"])
app.include_router(notebook.router, prefix="/api", tags=["notebooks"], dependencies=_auth)
app.include_router(
    manual_study.router, prefix="/api/manual-study", tags=["manual-study"], dependencies=_auth
)
app.include_router(
    study_backup.router, prefix="/api/study-backup", tags=["study-backup"], dependencies=_auth
)
app.include_router(
    task_board.router, prefix="/api/task-board", tags=["task-board"], dependencies=_auth
)
app.include_router(reading.router, prefix="/api/reading", tags=["reading"], dependencies=_auth)
app.include_router(
    reading_extensions.router,
    prefix="/api/reading",
    tags=["reading-extensions"],
    dependencies=_auth,
)
app.include_router(memory.router, prefix="/api/memory", tags=["memory"], dependencies=_auth)
app.include_router(
    learning_journal.router,
    prefix="/api/learning-journal",
    tags=["learning-journal"],
    dependencies=_auth,
)
app.include_router(
    capabilities_settings.router,
    prefix="/api/capabilities",
    tags=["capabilities"],
    dependencies=_auth,
)
app.include_router(
    capabilities.router,
    prefix="/api/capabilities",
    tags=["capabilities"],
    dependencies=_auth,
)
app.include_router(sessions.router, prefix="/api/sessions", tags=["sessions"], dependencies=_auth)
app.include_router(courses.router, prefix="/api/courses", tags=["courses"], dependencies=_auth)
app.include_router(
    reasoning_labs.router, prefix="/api", tags=["reasoning-labs"], dependencies=_auth
)
app.include_router(
    course_materials.router,
    prefix="/api/courses",
    tags=["course-materials"],
    dependencies=_auth,
)
app.include_router(
    study_library.router,
    prefix="/api/study-libraries",
    tags=["study-libraries"],
    dependencies=_auth,
)
app.include_router(
    learner_today.router,
    prefix="/api/learner",
    tags=["learner-today"],
    dependencies=_auth,
)
app.include_router(learner_doubts.router, prefix="/api/learner", tags=["learner-doubts"])
app.include_router(learner_reflection.router, prefix="/api/learner", tags=["learner-reflection"])
app.include_router(study_pages.router, prefix="/api/learner/study-pages", tags=["study-pages"])
app.include_router(
    sample_course.router,
    prefix="/api/learner",
    tags=["learner-sample"],
    dependencies=_auth,
)
app.include_router(
    review_pack.router,
    prefix="/api/learner",
    tags=["review-pack"],
    dependencies=_auth,
)
app.include_router(
    learning_data.router,
    prefix="/api/learner",
    tags=["learning-data"],
    dependencies=_auth,
)
app.include_router(
    course_practice.router,
    prefix="/api",
    tags=["course-practice"],
    dependencies=_auth,
)
app.include_router(
    probability_pilot.router,
    prefix="/api/learner",
    tags=["probability-pilot"],
    dependencies=_auth,
)
app.include_router(
    study_plan.router,
    prefix="/api/learner",
    tags=["study-plan"],
    dependencies=_auth,
)
app.include_router(
    course_work.router,
    prefix="/api/learner",
    tags=["course-work"],
    dependencies=_auth,
)
app.include_router(
    writing_workbench.router,
    prefix="/api/writing-workbench",
    tags=["writing-workbench"],
    dependencies=_auth,
)
app.include_router(
    question_notebook.router,
    prefix="/api/question-notebook",
    tags=["question-notebook"],
    dependencies=_auth,
)
app.include_router(
    practice.router,
    prefix="/api/question-notebook/practice",
    tags=["practice"],
    dependencies=_auth,
)
# Public UI-settings read (auth pages bootstrap the interface language
# before a session exists, so GET /api/settings/ui must not be gated
# by _auth). Mounted first so the path resolves here, not on the gated
# settings router below.
app.include_router(
    settings.public_router,
    prefix="/api/settings",
    tags=["settings"],
)
app.include_router(settings.router, prefix="/api/settings", tags=["settings"], dependencies=_auth)
app.include_router(
    workspace.settings_router,
    prefix="/api/settings/workspace",
    tags=["workspace-settings"],
    dependencies=_auth,
)
app.include_router(skills.router, prefix="/api/skills", tags=["skills"], dependencies=_auth)
app.include_router(personas.router, prefix="/api", tags=["personas"], dependencies=_auth)
app.include_router(tools_router.router, prefix="/api/tools", tags=["tools"], dependencies=_auth)
app.include_router(system.router, prefix="/api/system", tags=["system"], dependencies=_auth)
app.include_router(voice.router, prefix="/api/voice", tags=["voice"], dependencies=_auth)
app.include_router(
    attachments.router,
    prefix="/files/attachments",
    tags=["attachments"],
    dependencies=_auth,
)


# Unified WebSocket endpoint — auth is checked inside the handler (WebSockets
# cannot use FastAPI dependencies in the standard way)
app.include_router(unified_ws.router, tags=["unified-ws"])


@app.get("/")
async def root():
    return {"message": "Welcome to learner studio API"}


@app.get("/health")
async def health(request: Request):
    return await health_ready(request)


@app.get("/health/live")
async def health_live():
    return {"status": "alive"}


@app.get("/health/ready")
async def health_ready(request: Request):
    if not bool(getattr(request.app.state, "ready", False)):
        return JSONResponse(status_code=503, content={"status": "not_ready"})
    container = getattr(request.app.state, "application_container", None)
    if container is None or not await container.coordinator.health():
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "reason": "coordination_unavailable"},
        )
    return {"status": "ready"}


if __name__ == "__main__":
    from deeptutor.api.run_server import main as run_server_main

    run_server_main()
