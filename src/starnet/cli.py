from __future__ import annotations

import json
import subprocess
from pathlib import Path

import typer

from .doctor import audit_host
from .errors import StarNetError
from .io import load_document
from .runtime import run_live
from .service import compile_artifacts, dry_run_summary
from .validation import validate_scenario

app = typer.Typer(no_args_is_help=True, pretty_exceptions_enable=False, help="StarNet experiment controller")


@app.command()
def doctor() -> None:
    """Read-only readiness audit for live Containerlab experiments."""
    result = audit_host()
    typer.echo(json.dumps(result, indent=2, sort_keys=True))
    if not result["ready"]:
        raise typer.Exit(2)


@app.command()
def validate(scenario: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True)) -> None:
    """Validate a YAML/JSON scenario against schema and semantic rules."""
    try:
        validate_scenario(load_document(scenario))
    except (StarNetError, ValueError) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from error
    typer.echo(f"valid: {scenario}")


@app.command("compile")
def compile_command(
    scenario: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    output: Path = typer.Option(Path("generated/compiled"), "--output", "-o"),
) -> None:
    """Compile a scenario into deterministic topology, address and route artifacts."""
    try:
        artifacts = compile_artifacts(scenario, output)
    except (StarNetError, ValueError) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from error
    for name in ("trace_path", "topology_path", "address_plan_path", "route_plan_path"):
        typer.echo(str(artifacts[name]))


@app.command()
def run(
    scenario: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True),
    dry_run: bool = typer.Option(False, "--dry-run", help="Compile without host changes."),
    live: bool = typer.Option(False, "--live", help="Explicitly permit Docker/network namespace changes."),
    output: Path = typer.Option(Path("generated/run"), "--output", "-o"),
    metrics_port: int = typer.Option(9108, "--metrics-port", min=1, max=65535),
    keep_lab: bool = typer.Option(False, "--keep-lab", help="Keep Containerlab nodes after the run."),
) -> None:
    """Compile a scenario and either inspect or execute it."""
    if dry_run == live:
        typer.echo("choose exactly one of --dry-run or --live", err=True)
        raise typer.Exit(2)
    try:
        artifacts = compile_artifacts(scenario, output)
    except (StarNetError, ValueError, OSError) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(2) from error
    if dry_run:
        typer.echo(json.dumps(dry_run_summary(artifacts), indent=2, sort_keys=True))
        return
    readiness = audit_host()
    if not readiness["ready"]:
        typer.echo(json.dumps(readiness, indent=2, sort_keys=True), err=True)
        raise typer.Exit(2)
    try:
        report = run_live(
            artifacts, output, metrics_port=metrics_port, keep_lab=keep_lab
        )
    except (StarNetError, OSError, subprocess.SubprocessError) as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(3) from error
    typer.echo(str(output / "report.json"))
    if not report["assertions_passed"]:
        raise typer.Exit(4)


if __name__ == "__main__":
    app()
