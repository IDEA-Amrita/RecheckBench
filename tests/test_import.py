import re

from typer.testing import CliRunner

import recheckbench
from recheckbench.cli import app

runner = CliRunner()


def test_version_string():
    assert re.fullmatch(r"\d+\.\d+\.\d+", recheckbench.__version__)


def test_help_exits_zero():
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "run" in result.output


def test_version_flag():
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert recheckbench.__version__ in result.output


def test_unimplemented_commands_fail_clearly():
    for command in ("run", "validate", "report"):
        result = runner.invoke(app, [command])
        assert result.exit_code == 1
