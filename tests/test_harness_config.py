"""Run configuration files (I-5): the default run, and every kind of bad value."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from recheckbench.cli import app
from recheckbench.core.config import PolicySpec, UserGrid
from recheckbench.harness.config_file import load_config
from recheckbench.harness.errors import HarnessError

REPO_ROOT = Path(__file__).parents[1]
DEFAULT_CONFIG = REPO_ROOT / "configs" / "default_run.toml"

cli = CliRunner()

GOOD = """\
master_seed = 1
replicates = 2
cost_model_file = "placeholder"
fixtures_path = "tests/data/synthetic_fixtures"

[user]
response_probabilities = [0.5, 1.0]
accuracies = [0.8]

[[policies]]
name = "always_trust"

[[policies]]
name = "age_threshold"
params = { limit = 30 }
"""


@pytest.fixture(autouse=True)
def _from_repo_root(monkeypatch):
    monkeypatch.chdir(REPO_ROOT)


def write(tmp_path: Path, text: str, name: str = "run.toml") -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def test_the_default_configuration_is_the_standard_run():
    config = load_config(DEFAULT_CONFIG)
    assert config.policies[0] == PolicySpec(name="always_trust")
    assert config.user == UserGrid()
    assert len(config.user.cells()) == 9
    assert config.replicates == 20
    assert config.cost_model_file == "placeholder"
    assert config.fixtures_path == "recheckbench/fixtures"


def test_a_good_configuration_loads(tmp_path):
    config = load_config(write(tmp_path, GOOD))
    assert [spec.name for spec in config.policies] == ["always_trust", "age_threshold"]


def test_fixtures_path_defaults_to_the_packaged_tree(tmp_path):
    text = GOOD.replace('fixtures_path = "tests/data/synthetic_fixtures"\n', "")
    assert load_config(write(tmp_path, text)).fixtures_path == "recheckbench/fixtures"


def test_a_sweep_repeats_a_name_with_different_params(tmp_path):
    text = GOOD + '\n[[policies]]\nname = "age_threshold"\nparams = { limit = 90 }\n'
    assert len(load_config(write(tmp_path, text)).policies) == 3


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ("limit = 30", "limit = -1", "limit must be a whole number of days, 0 or more"),
        ("limit = 30", "limit = 30.5", "limit must be a whole number"),
        ("limit = 30", "limit = true", "limit must be a whole number"),
        ("params = { limit = 30 }", "", "takes exactly one parameter, limit"),
        ("limit = 30", "limit = 30, extra = 1", "takes exactly one parameter, limit"),
        ('name = "always_trust"', 'name = "always_trust"\nparams = { x = 1 }', "no parameters"),
        ("[0.5, 1.0]", "[0.5, 1.5]", "response_probabilities"),
        ("[0.8]", "[-0.1]", "accuracies"),
        ("[0.8]", "[0.80001]", "more than 4 decimals"),
        ("[0.5, 1.0]", "[]", "response_probabilities: must not be empty"),
        ("[0.8]", "[]", "accuracies: must not be empty"),
        ("replicates = 2", "replicates = 0", "replicates"),
        ("master_seed = 1", "master_seed = -1", "master_seed"),
        ("master_seed = 1\n", "", "missing key 'master_seed'"),
        ("master_seed = 1", "master_seed = 1\nsurprise = 1", "unknown keys"),
        ('"tests/data/synthetic_fixtures"', '"no/such/folder"', "no scenarios/ folder"),
        ('"placeholder"', '"configs/nope.toml"', "does not exist"),
        ('"placeholder"', '"pyproject.toml"', "not defined yet"),
        ("master_seed = 1", "master_seed = ", "cannot be parsed"),
    ],
)
def test_a_bad_value_is_rejected_with_a_clear_error(tmp_path, old, new, message):
    assert old in GOOD
    path = write(tmp_path, GOOD.replace(old, new, 1))
    with pytest.raises(HarnessError, match=message) as error:
        load_config(path)
    assert str(path) in str(error.value)


def test_an_empty_policy_list_is_rejected(tmp_path):
    text = GOOD.split("[[policies]]")[0].replace("replicates = 2", "replicates = 2\npolicies = []")
    with pytest.raises(HarnessError, match="policies: must not be empty"):
        load_config(write(tmp_path, text))


def test_a_repeated_operating_point_is_rejected(tmp_path):
    text = GOOD + '\n[[policies]]\nname = "age_threshold"\nparams = { limit = 30 }\n'
    with pytest.raises(HarnessError, match="duplicate"):
        load_config(write(tmp_path, text))


def test_a_missing_config_file_is_rejected(tmp_path):
    with pytest.raises(HarnessError, match="config file not found"):
        load_config(tmp_path / "nope.toml")


def test_the_command_line_reports_a_bad_value_and_writes_nothing(tmp_path):
    path = write(tmp_path, GOOD.replace("limit = 30", "limit = -1"))
    result = cli.invoke(app, ["run", "--config", str(path), "--out", str(tmp_path / "out")])
    assert result.exit_code == 1
    assert "limit must be" in result.output
    assert not (tmp_path / "out").exists()


def test_a_saved_config_json_reproduces_the_run(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    config = "tests/data/run_configs/test_data.toml"
    assert cli.invoke(app, ["run", "--config", config, "--out", str(first)]).exit_code == 0
    again = ["run", "--config", str(first / "config.json"), "--out", str(second)]
    assert cli.invoke(app, again).exit_code == 0
    for name in ("config.json", "records.csv", "summary.csv"):
        assert (first / name).read_bytes() == (second / name).read_bytes()
