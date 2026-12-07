# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""CLI entry point for the standalone ``deeptutor-cli`` package."""

from __future__ import annotations

import hashlib
from pathlib import Path
import shutil
import sys
from typing import Any

import typer

from deeptutor.__version__ import __version__
from deeptutor.runtime.mode import RunMode, set_mode

from .chat import register as register_chat
from .common import build_turn_request, console, maybe_run
from .config_cmd import register as register_config
from .doctor import register as register_doctor
from .init_cmd import register as register_init
from .kb import register as register_kb
from .memory import register as register_memory
from .notebook import register as register_notebook
from .provider_cmd import register as register_provider
from .runtime_logging import configure_runtime_logging
from .session_cmd import register as register_session
from .skill import register as register_skill
from .workspace_cmd import register as register_workspace

set_mode(RunMode.CLI)

app = typer.Typer(
    name="learner-studio",
    help=(
        "Learner Studio command line. "
        "License: AGPL-3.0-only. Built on DeepTutor v1.6.15 (Apache-2.0). "
        "Run learner-studio source to copy this version's Corresponding Source."
    ),
    no_args_is_help=True,
    add_completion=False,
)

chat_app = typer.Typer(help="Interactive chat REPL.")
kb_app = typer.Typer(help="Manage knowledge bases.")
skill_app = typer.Typer(help="Manage skills and install from hubs (ClawHub, …).")
memory_app = typer.Typer(help="View and manage lightweight memory.")
config_app = typer.Typer(help="Inspect and apply configuration.")
session_app = typer.Typer(help="Manage shared sessions.")
notebook_app = typer.Typer(help="Manage notebooks and imported markdown records.")
provider_app = typer.Typer(help="Manage provider OAuth login.")
workspace_app = typer.Typer(help="Manage the user content workspace.")

app.add_typer(chat_app, name="chat")
app.add_typer(kb_app, name="kb")
app.add_typer(skill_app, name="skill")
app.add_typer(skill_app, name="skills")  # alias: `deeptutor skills …`
app.add_typer(memory_app, name="memory")
app.add_typer(config_app, name="config")
app.add_typer(session_app, name="session")
app.add_typer(notebook_app, name="notebook")
app.add_typer(provider_app, name="provider")
app.add_typer(workspace_app, name="workspace")

register_chat(chat_app)
register_kb(kb_app)
register_skill(skill_app)
register_memory(memory_app)
register_config(config_app)
register_session(session_app)
register_notebook(notebook_app)
register_provider(provider_app)
register_workspace(workspace_app)
register_doctor(app)
register_init(app)


_HOME_SCOPED_COMMANDS = {"config", "doctor", "init", "source", "start", "status", "stop"}


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"learner-studio {__version__}")
        raise typer.Exit()


@app.callback()
def app_callback(
    ctx: typer.Context,
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        callback=_version_callback,
        is_eager=True,
        help="Show the Learner Studio version and exit.",
    ),
) -> None:
    """Learner Studio command line."""

    if ctx.invoked_subcommand not in _HOME_SCOPED_COMMANDS:
        configure_runtime_logging()


@app.command("source")
def copy_corresponding_source(
    output: Path | None = typer.Option(None, "--output", "-o", help="Path for the source archive."),
) -> None:
    """Copy the installed build's Corresponding Source and print its SHA-256."""
    from deeptutor.runtime.corresponding_source import corresponding_source

    source = corresponding_source()
    if source is None:
        typer.echo(
            "No bundled source archive is available. In a source checkout, use its files.", err=True
        )
        raise typer.Exit(1)
    archive, receipt = source
    destination = output or Path(f"learner-studio-{receipt['version']}-source.tar.gz")
    try:
        with archive.open("rb") as original:
            if hashlib.file_digest(original, "sha256").hexdigest() != receipt["sha256"]:
                typer.echo("The bundled source archive failed its SHA-256 check.", err=True)
                raise typer.Exit(1)
            original.seek(0)
            with destination.open("xb") as copy:
                try:
                    shutil.copyfileobj(original, copy)
                except OSError:
                    destination.unlink()
                    raise
    except OSError as exc:
        typer.echo(f"Could not copy the source archive: {exc.strerror}", err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"{receipt['sha256']}  {destination}")


@app.command("run")
def run_capability(
    capability: str = typer.Argument(
        ...,
        help=(
            "Capability name (e.g. chat, deep_solve, deep_question, "
            "immersive_reading, course_study, visualize, mastery_path)."
        ),
    ),
    message: str = typer.Argument(..., help="Message to send."),
    session: str | None = typer.Option(None, "--session", help="Existing session id."),
    workspace: str | None = typer.Option(
        None, "--workspace", help="Registered workspace id; omit for default."
    ),
    tool: list[str] = typer.Option([], "--tool", "-t", help="Enabled tool(s)."),
    kb: list[str] = typer.Option([], "--kb", help="Knowledge base name."),
    notebook_ref: list[str] = typer.Option([], "--notebook-ref", help="Notebook references."),
    history_ref: list[str] = typer.Option([], "--history-ref", help="Referenced session ids."),
    language: str = typer.Option("en", "--language", "-l", help="Response language."),
    config: list[str] = typer.Option([], "--config", help="Capability config key=value."),
    config_json: str | None = typer.Option(
        None, "--config-json", help="Capability config as JSON."
    ),
    fmt: str = typer.Option("rich", "--format", "-f", help="Output format: rich | json."),
) -> None:
    """Run any capability in a single turn (agent-first entry point)."""
    from deeptutor.app import DeepTutorApp

    from .common import run_turn_and_render

    request = build_turn_request(
        content=message,
        capability=capability,
        session_id=session,
        tools=tool,
        knowledge_bases=kb,
        language=language,
        config_items=config,
        config_json=config_json,
        notebook_refs=notebook_ref,
        history_refs=history_ref,
    )
    client = DeepTutorApp(workspace_id=workspace) if workspace is not None else DeepTutorApp()
    maybe_run(run_turn_and_render(app=client, request=request, fmt=fmt))


@app.command()
def start(
    home: Path | None = typer.Option(None, "--home", help="Runtime workspace root."),
    dev: bool = typer.Option(
        False,
        "--dev",
        help="Use the Next.js development server for frontend work.",
    ),
    detach: bool = typer.Option(
        False,
        "--detach",
        help="Run outside the current console; stop later with `learner-studio stop`.",
    ),
    host: str = typer.Option(
        "127.0.0.1",
        "--host",
        help="Loopback bind address for the local backend and frontend.",
    ),
    port: int | None = typer.Option(
        None,
        "--port",
        "-p",
        help="Frontend port. When omitted, conflicts may move upward automatically.",
    ),
    open_browser: bool = typer.Option(
        True,
        "--open-browser/--no-browser",
        help="Open the frontend automatically after startup.",
    ),
    desktop: bool = typer.Option(
        False,
        "--desktop",
        help="Run the production app for an embedded desktop shell.",
    ),
    ready_file: Path | None = typer.Option(
        None,
        "--ready-file",
        help="Atomically write the desktop readiness payload to this path.",
    ),
) -> None:
    """Launch backend + frontend together. Source installs default to production."""
    from deeptutor.runtime.launcher import start as start_web

    kwargs: dict[str, Any] = {
        "home": home,
        "dev": dev,
        "detach": detach,
        "open_browser": open_browser,
        "host": host,
        "port": port,
    }
    # Keep the long-standing positional/keyword call shape unchanged for the
    # default CLI path; desktop options are opt-in additions.
    if desktop:
        kwargs["desktop"] = True
    if ready_file is not None:
        kwargs["ready_file"] = ready_file
    start_web(**kwargs)


@app.command()
def status(
    home: Path | None = typer.Option(None, "--home", help="Runtime workspace root."),
) -> None:
    """Show whether the local application launcher is running."""
    from deeptutor.runtime.launcher import launcher_status

    try:
        configure_runtime_logging(home)
        typer.echo(launcher_status(home))
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--home") from exc


@app.command()
def stop(
    home: Path | None = typer.Option(None, "--home", help="Runtime workspace root."),
) -> None:
    """Stop a Learner Studio launcher started with ``--detach``."""
    from deeptutor.runtime.launcher import stop as stop_web

    try:
        configure_runtime_logging(home)
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--home") from exc
    if not stop_web(home=home):
        raise typer.Exit(code=1)


@app.command()
def serve(
    host: str = typer.Option("127.0.0.1", help="Bind address."),
    port: int | None = typer.Option(None, help="Port number."),
    reload: bool = typer.Option(False, help="Enable auto-reload for development."),
) -> None:
    """Start the Learner Studio API server."""
    import asyncio

    set_mode(RunMode.SERVER)
    if port is None:
        from deeptutor.services.setup import get_backend_port

        port = get_backend_port()

    # Windows: uvicorn defaults to SelectorEventLoop which does not support
    # asyncio.create_subprocess_exec.  Switch to ProactorEventLoop so that
    # child-process APIs (used by Math Animator renderer, etc.) work correctly.
    if sys.platform == "win32":
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

    try:
        import uvicorn
    except ImportError:
        console.print(
            "[bold red]Error:[/] API server dependencies not installed.\n"
            "For the full Learner Studio package, follow docs-for-user/INSTALL-MACOS.md "
            "on Apple Silicon or CONTRIBUTING.md for source development."
        )
        raise typer.Exit(code=1)

    from deeptutor.services.config import (
        HTTP_KEEP_ALIVE_TIMEOUT,
        get_ws_max_size,
        load_auth_settings,
        load_system_settings,
    )

    if not load_auth_settings()["enabled"]:
        if host == "localhost":
            host = "127.0.0.1"
        if host not in {"127.0.0.1", "::1"}:
            console.print("[bold red]Error:[/] Local mode requires a loopback bind address.")
            raise typer.Exit(code=2)

    backend_workers = max(1, int(load_system_settings().get("backend_workers") or 1))
    if reload and backend_workers > 1:
        console.print("[bold red]Error:[/] --reload cannot be used when backend_workers > 1.")
        raise typer.Exit(code=2)

    # ws_max_size tracks the configured chat-attachment total so base64
    # uploads fit in one WS frame (uvicorn defaults to 16MB).
    uvicorn.run(
        "deeptutor.api.main:app",
        host=host,
        port=port,
        reload=reload,
        workers=backend_workers,
        reload_excludes=["web/*", "data/*"] if reload else None,
        # Keep request.client tied to the actual peer; XFF is client-controlled
        # unless the deployment explicitly provides a trusted proxy.
        proxy_headers=False,
        access_log=False,
        ws_max_size=get_ws_max_size(),
        timeout_keep_alive=HTTP_KEEP_ALIVE_TIMEOUT,
    )


def main() -> None:
    app()


if __name__ == "__main__":
    main()
