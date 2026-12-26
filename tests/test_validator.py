"""Each validator rule rejects a deliberately broken copy of a good scenario."""

import json
import shutil
from pathlib import Path

import pytest
from typer.testing import CliRunner

from recheckbench.cli import app
from recheckbench.core.errors import ContractError
from recheckbench.validator import build_checksums, validate_scenario, validate_tree

FIXTURES = Path(__file__).parents[1] / "src" / "recheckbench" / "fixtures"
GOOD = FIXTURES / "scenarios" / "werkzeug" / "S-006"


@pytest.fixture
def tree(tmp_path):
    shutil.copytree(GOOD, tmp_path / "scenarios" / "werkzeug" / "S-006")
    return tmp_path


@pytest.fixture
def scenario(tree):
    return tree / "scenarios" / "werkzeug" / "S-006"


def rewrite(directory, name, old, new):
    path = directory / name
    data = path.read_bytes()
    assert old.encode() in data, f"test setup: {old!r} not in {name}"
    path.write_bytes(data.replace(old.encode(), new.encode(), 1))


def rejects(directory, rule, message="", **options):
    with pytest.raises(ContractError) as error:
        validate_scenario(directory, **options)
    text = str(error.value)
    assert f"S-006 [{rule}]" in text, text
    assert message in text, text


def test_the_packaged_scenarios_pass():
    ids = [item.scenario_id for item in validate_tree(FIXTURES)]
    assert {"S-001", "S-002", "S-004", "S-005", "S-006", "S-007"} <= set(ids)


@pytest.mark.parametrize(
    ("name", "old", "new", "rule"),
    [
        ("scenario.toml", "[fact]", "[fact]\nextra = 1", "schema"),
        ("scenario.toml", "[fact]", "[fact]\nstill_valid = false", "truth-separation"),
        ("scenario.toml", '"BSD-3-Clause"', '"GPL-3.0-only"', "license"),
        ("scenario.toml", '"BSD-3-Clause"', '"ISC"', "license"),
        ("scenario.toml", "Copyright 2007 ", "", "license"),
        ("scenario.toml", "source_url", "# source_url", "provenance"),
        ("truth.toml", 'status = "truth_proposed"', 'status = "truth_reviewed"', "second-reviewer"),
        ("truth.toml", "verified_by = []", 'verified_by = ["Kaviyaa2511"]', "second-reviewer"),
        ("truth.toml", '"evidence/commit.txt"', '"evidence/gone.txt"', "provenance"),
    ],
)
def test_broken_field_is_rejected(scenario, name, old, new, rule):
    rewrite(scenario, name, old, new)
    rejects(scenario, rule)


def test_missing_truth_file(scenario):
    (scenario / "truth.toml").unlink()
    rejects(scenario, "truth-separation")


def test_truth_file_inside_a_snapshot_folder(scenario):
    shutil.copy(scenario / "truth.toml", scenario / "before" / "truth.toml")
    rejects(scenario, "truth-separation")


def test_missing_licence_text(scenario):
    (scenario / "evidence" / "LICENSE").unlink()
    rejects(scenario, "license")


def test_converted_line_endings(scenario):
    path = scenario / "after" / "security.py"
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    rejects(scenario, "byte-exact", "after/security.py")


def test_wrong_folder_name(tree, scenario):
    moved = shutil.move(scenario, tree / "scenarios" / "werkzeug" / "S-008")
    with pytest.raises(ContractError, match=r"S-008 \[layout\]"):
        validate_scenario(moved)


def test_every_broken_rule_is_listed(scenario):
    rewrite(scenario, "scenario.toml", '"BSD-3-Clause"', '"ISC"')
    rewrite(scenario, "truth.toml", 'status = "truth_proposed"', 'status = "approved"')
    with pytest.raises(ContractError) as error:
        validate_scenario(scenario)
    assert "[license]" in str(error.value)
    assert "[second-reviewer]" in str(error.value)


def test_release_gate_needs_two_reviewers(scenario):
    rejects(scenario, "second-reviewer", "two reviewers", require_approved=True)
    rewrite(scenario, "truth.toml", 'status = "truth_proposed"', 'status = "approved"')
    rewrite(scenario, "truth.toml", "verified_by = []", 'verified_by = ["A"]')
    validate_scenario(scenario)
    rejects(scenario, "second-reviewer", require_approved=True)
    rewrite(scenario, "truth.toml", '["A"]', '["A", "B"]')
    validate_scenario(scenario, require_approved=True)


def test_fifth_scenario_from_one_package(tree, scenario):
    for number in range(11, 15):
        copy = shutil.copytree(scenario, scenario.parent / f"S-0{number}")
        for name in ("scenario.toml", "truth.toml"):
            rewrite(copy, name, "S-006", f"S-0{number}")
    with pytest.raises(ContractError, match=r"S-006.*\[package-cap\].*'werkzeug' has 5"):
        validate_tree(tree)


def test_manifest_catches_a_changed_byte(tree, scenario):
    (tree / "manifest.json").write_text(json.dumps({"files": build_checksums(tree)}))
    validate_tree(tree)
    with (scenario / "after" / "security.py").open("ab") as handle:
        handle.write(b" ")
    with pytest.raises(ContractError, match=r"S-006 \[byte-exact\].*after/security.py"):
        validate_tree(tree)


def test_cli_validate(tree, scenario):
    runner = CliRunner()
    good = runner.invoke(app, ["validate", "--fixtures", str(tree)])
    assert good.exit_code == 0
    assert "waiting for a second reviewer: S-006" in good.output
    bad = runner.invoke(app, ["validate", "--fixtures", str(tree), "--require-approved"])
    assert bad.exit_code == 1
