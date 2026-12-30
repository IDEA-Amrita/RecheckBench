"""Command-line entry point.

``run`` executes the benchmark and ``validate`` checks the scenarios. ``report`` is a
placeholder that fails clearly until reporting exists.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

import typer

from recheckbench import __version__
from recheckbench.core.errors import ContractError
from recheckbench.core.truth import ReviewStatus
from recheckbench.harness.config_file import load_config
from recheckbench.harness.errors import HarnessError
from recheckbench.harness.fixtures import PACKAGED_FIXTURES, resolve_fixtures_path
from recheckbench.harness.output import check_output_dir, write_run
from recheckbench.harness.runner import run_benchmark
from recheckbench.validator import validate_tree

DEFAULT_CONFIG = Path("configs/default_run.toml")
DEFAULT_OUTPUT = Path("runs/default")

app = typer.Typer(
    name="recheckbench",
    help="Benchmark re-verification policies for stored facts in AI coding agents.",
    no_args_is_help=True,
    add_completion=False,
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"recheckbench {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show the version and exit.",
    ),
) -> None:
    """RecheckBench command-line interface."""


def _not_available(command: str) -> None:
    typer.echo(f"'{command}' is not available yet.", err=True)
    raise typer.Exit(code=1)


@app.command()
def run(
    config: Annotated[Path, typer.Option(help="Run configuration (TOML).")] = DEFAULT_CONFIG,
    out: Annotated[Path, typer.Option(help="Folder for the run files.")] = DEFAULT_OUTPUT,
    force: Annotated[
        bool, typer.Option("--force", help="Replace the files of an earlier run.")
    ] = False,
) -> None:
    """Run the benchmark and write records.csv, config.json and summary.csv."""
    try:
        run_config = load_config(config)
        check_output_dir(out, force=force)
        result = run_benchmark(run_config)
        write_run(out, run_config, result)
    except (HarnessError, ContractError, OSError) as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(code=1) from None
    typer.echo(f"run {result.run_id}: {len(result.records)} records written to {out.as_posix()}")


@app.command()
def validate(
    fixtures: Annotated[
        str, typer.Option(help="Fixtures folder (the one holding scenarios/).")
    ] = PACKAGED_FIXTURES,
    require_approved: Annotated[
        bool,
        typer.Option("--require-approved", help="Freeze gate: approved, with two reviewers."),
    ] = False,
) -> None:
    """Check every scenario against the validator rules."""
    try:
        scenarios = validate_tree(
            resolve_fixtures_path(fixtures), require_approved=require_approved
        )
    except (ContractError, OSError) as error:
        typer.echo(f"error: {error}", err=True)
        raise typer.Exit(code=1) from None
    waiting = [
        item.scenario_id
        for item in scenarios
        if item.truth.review_status in (ReviewStatus.DRAFT, ReviewStatus.TRUTH_PROPOSED)
    ]
    typer.echo(f"{len(scenarios)} scenarios passed")
    if waiting:
        typer.echo(f"waiting for a second reviewer: {', '.join(waiting)}")


@app.command()
def report() -> None:
    """Generate the report (not yet available)."""
    _not_available("report")
