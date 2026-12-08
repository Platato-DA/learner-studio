# Modified for Learner Studio (upstream DeepTutor v1.6.15); see NOTICE and MODIFICATIONS.md.
"""Setup diagnostics for the DeepTutor CLI."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

from rich.table import Table
import typer

from deeptutor.services.doctor import (
    DoctorReport,
    run_diagnostics,
    run_runtime_diagnostics,
)

from .common import console


def _render_rich(report: DoctorReport) -> None:
    table = Table(title="Learner Studio setup diagnostics")
    table.add_column("Status", no_wrap=True)
    table.add_column("Check")
    table.add_column("Details")
    for check in report.checks:
        if check.status == "pass":
            status = "[green]PASS[/green]"
        elif check.status == "fail" and not check.required:
            status = "[yellow]WARN[/yellow]"
        elif check.status == "fail":
            status = "[red]FAIL[/red]"
        else:
            status = "[dim]SKIP[/dim]"
        table.add_row(status, check.label, check.detail)
    console.print(table)
    if report.ok:
        console.print("[green]Required checks passed.[/green]")
    else:
        console.print("[red]One or more required checks failed.[/red]")
        if any(
            check.required and check.status == "fail" and check.key.startswith("llm")
            for check in report.checks
        ):
            console.print(
                "Open Settings → Models to configure answers. Examples and study planning work offline."
            )


def register(app: typer.Typer) -> None:
    @app.command("doctor")
    def doctor(
        target: str | None = typer.Argument(
            None,
            help="Optional diagnostic target; use 'runtime' for v2 coordination/storage.",
        ),
        home: Path | None = typer.Option(None, "--home", help="Runtime workspace root."),
        online: bool = typer.Option(
            False,
            "--online",
            help="Send a small request to the configured model provider.",
        ),
        fmt: str = typer.Option(
            "rich",
            "--format",
            "-f",
            help="Output format: rich | json.",
        ),
    ) -> None:
        """Check whether Learner Studio is ready to start a session."""
        if fmt not in {"rich", "json"}:
            raise typer.BadParameter("must be 'rich' or 'json'", param_hint="--format")

        if target not in {None, "runtime"}:
            raise typer.BadParameter("must be 'runtime'", param_hint="target")
        from .runtime_logging import configure_runtime_logging

        try:
            configure_runtime_logging(home)
        except ValueError as exc:
            raise typer.BadParameter(str(exc), param_hint="--home") from exc
        report = asyncio.run(
            run_runtime_diagnostics() if target == "runtime" else run_diagnostics(online=online)
        )
        if fmt == "json":
            console.print_json(json.dumps(report.to_dict()))
        else:
            _render_rich(report)
        if not report.ok:
            raise typer.Exit(code=1)


__all__ = ["register"]
