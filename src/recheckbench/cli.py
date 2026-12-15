"""Command-line entry point.

Only ``--version`` and ``--help`` are implemented. The ``run``, ``validate`` and
``report`` subcommands are placeholders that fail clearly until the scenario
loader, policy interface and result-record format are approved and available.
"""

from __future__ import annotations

import typer

from recheckbench import __version__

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
    typer.echo(
        f"'{command}' is not available yet: it needs the approved scenario, "
        "policy and result-record interfaces.",
        err=True,
    )
    raise typer.Exit(code=1)


@app.command()
def run() -> None:
    """Run the benchmark (not yet available)."""
    _not_available("run")


@app.command()
def validate() -> None:
    """Validate the scenario suite (not yet available)."""
    _not_available("validate")


@app.command()
def report() -> None:
    """Generate the report (not yet available)."""
    _not_available("report")
