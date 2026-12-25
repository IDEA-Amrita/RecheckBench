"""The harness and ``recheckbench run`` (component C-06)."""

from __future__ import annotations

import csv
import os
import shutil
import subprocess
import sys
from collections import Counter
from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import pytest
from typer.testing import CliRunner

from recheckbench.cli import app
from recheckbench.core.config import PolicySpec, RunConfig, UserGrid
from recheckbench.core.loaded import LoadedScenario
from recheckbench.core.params import ParamValue
from recheckbench.core.policy_api import (
    PolicyContext,
    Resolution,
    UserReply,
    VerifyResult,
)
from recheckbench.core.records import EPISODE_COLUMNS, EventKind, EventRecord
from recheckbench.environment import VerificationEnvironment
from recheckbench.harness import adapters
from recheckbench.harness.errors import HarnessError
from recheckbench.harness.fixtures import fixtures_digest, load_scenarios
from recheckbench.harness.output import RECORDS_FILE, write_run
from recheckbench.harness.runner import POLICIES, run_benchmark

REPO_ROOT = Path(__file__).parents[1]
SYNTHETIC = REPO_ROOT / "tests" / "data" / "synthetic_fixtures"
TEST_CONFIG = "tests/data/run_configs/test_data.toml"
RUN_FILES = ("config.json", "records.csv", "summary.csv")
CELLS = 9

cli = CliRunner()


@pytest.fixture(autouse=True)
def _from_repo_root(monkeypatch):
    monkeypatch.chdir(REPO_ROOT)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def config(policy: str = "always_trust", **changes) -> RunConfig:
    values: dict = {
        "policies": (PolicySpec(name=policy),),
        "master_seed": 7,
        "replicates": 2,
        "cost_model_file": "placeholder",
        "fixtures_path": str(SYNTHETIC),
    }
    return RunConfig(**(values | changes))


class StubPolicy:
    """A test policy whose behaviour is one function of the context."""

    def __init__(self, name: str, decide) -> None:
        self.name = name
        self.params: Mapping[str, ParamValue] = {}
        self._decide = decide

    def decide(self, context: PolicyContext) -> Resolution:
        return self._decide(context)


def registry(name: str, decide):
    return {name: lambda params: StubPolicy(name, decide)}


# ----------------------------------------------- end to end on the real fixtures


def test_run_end_to_end_on_the_real_fixtures_with_always_trust(tmp_path, monkeypatch):
    seed_calls = []
    monkeypatch.setattr(adapters, "episode_seed", lambda *key: seed_calls.append(key))

    result = cli.invoke(app, ["run", "--out", str(tmp_path / "out")])

    assert result.exit_code == 0, result.output
    assert seed_calls == []  # Always Trust never needs a simulated user
    rows = read_csv(tmp_path / "out" / "records.csv")
    per_scenario = Counter(row["scenario_id"] for row in rows)
    assert per_scenario["S-001"] == per_scenario["S-002"] == CELLS * 20
    assert {row["resolution_use_stored"] for row in rows} == {"true"}
    truth = {row["scenario_id"]: row["truth_still_valid"] for row in rows}
    assert (truth["S-001"], truth["S-002"]) == ("true", "false")
    (summary,) = read_csv(tmp_path / "out" / "summary.csv")
    assert summary["stale_use_rate"] == "1.0000"  # Always Trust uses every stale fact
    assert int(summary["stale_total"]) == 20 * sum(v == "false" for v in truth.values())


def test_run_works_end_to_end_while_the_seed_function_is_missing(tmp_path):
    result = cli.invoke(app, ["run", "--out", str(tmp_path / "out")])
    assert result.exit_code == 0, result.output


def test_records_have_the_approved_columns_and_no_carriage_returns(tmp_path):
    result = cli.invoke(app, ["run", "--config", TEST_CONFIG, "--out", str(tmp_path)])
    assert result.exit_code == 0, result.output
    header = (tmp_path / "records.csv").read_bytes().split(b"\n")[0]
    assert header.decode() == ",".join(EPISODE_COLUMNS)
    for name in RUN_FILES:
        assert b"\r" not in (tmp_path / name).read_bytes()
    row = read_csv(tmp_path / "records.csv")[0]
    assert (row["user_response_p"], row["user_accuracy"]) == ("0.5000", "0.6000")


# --------------------------------------------------------------- reproducibility


def test_two_cli_runs_give_byte_identical_files(tmp_path):
    for folder in ("a", "b"):
        result = cli.invoke(app, ["run", "--config", TEST_CONFIG, "--out", str(tmp_path / folder)])
        assert result.exit_code == 0, result.output
    for name in RUN_FILES:
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()


def test_hash_randomisation_does_not_change_the_output(tmp_path):
    for seed in ("1", "2"):
        subprocess.run(
            [sys.executable, "-m", "recheckbench", "run"]
            + ["--config", TEST_CONFIG, "--out", str(tmp_path / seed)],
            check=True,
            capture_output=True,
            env=os.environ | {"PYTHONHASHSEED": seed},
        )
    for name in RUN_FILES:
        assert (tmp_path / "1" / name).read_bytes() == (tmp_path / "2" / name).read_bytes()


def test_fixtures_digest_follows_bytes_and_ignores_pycache(tmp_path):
    root = Path(shutil.copytree(SYNTHETIC, tmp_path / "fixtures"))
    original = fixtures_digest(root)
    assert original == fixtures_digest(SYNTHETIC)

    cache = next(root.glob("scenarios/*/*/before")) / "__pycache__"
    cache.mkdir()
    (cache / "x.pyc").write_bytes(b"compiled")
    assert fixtures_digest(root) == original

    snapshot = next(path for path in sorted(root.glob("scenarios/*/*/after/*")) if path.is_file())
    snapshot.write_bytes(snapshot.read_bytes() + b"#\n")
    assert fixtures_digest(root) != original


def test_run_id_follows_config_content(tmp_path):
    first = run_benchmark(config())
    assert run_benchmark(config()).run_id == first.run_id
    assert run_benchmark(config(master_seed=8)).run_id != first.run_id


def test_scenarios_are_loaded_in_id_order():
    assert [item.scenario_id for item in load_scenarios(SYNTHETIC)] == ["S-900", "S-901"]


# ------------------------------------------------------------------- failing runs


def run_into(folder: Path, *flags: str):
    return cli.invoke(app, ["run", "--config", TEST_CONFIG, "--out", str(folder), *flags])


def contents(folder: Path) -> dict[str, bytes | None]:
    """Every item below ``folder`` with its bytes; a subfolder maps to None."""
    return {
        path.relative_to(folder).as_posix(): None if path.is_dir() else path.read_bytes()
        for path in folder.rglob("*")
    }


@pytest.mark.parametrize("old_files", [RUN_FILES, ("summary.csv",)])
def test_the_files_of_an_earlier_run_are_replaced_only_with_force(tmp_path, old_files):
    fresh, used = tmp_path / "fresh", tmp_path / "used"
    assert run_into(fresh).exit_code == 0
    used.mkdir()
    for name in old_files:
        (used / name).write_bytes(b"old\n")

    refused = run_into(used)
    assert refused.exit_code == 1
    assert "--force" in refused.output
    assert contents(used) == {name: b"old\n" for name in old_files}

    assert run_into(used, "--force").exit_code == 0
    assert contents(used) == contents(fresh)


@pytest.mark.parametrize("extra", ["keep.txt", "events.csv", "plots/", "records.csv/"])
def test_anything_else_in_the_output_folder_is_refused_even_with_force(tmp_path, extra):
    path = tmp_path / extra.rstrip("/")
    if extra.endswith("/"):
        path.mkdir()
    else:
        path.write_bytes(b"mine\n")
    (tmp_path / "summary.csv").write_bytes(b"old\n")
    before = contents(tmp_path)

    for flags in ((), ("--force",)):
        result = run_into(tmp_path, *flags)
        assert result.exit_code == 1
        assert f"a run does not write: {path.name};" in result.output
        assert contents(tmp_path) == before


def test_a_failing_run_with_force_keeps_the_earlier_files(tmp_path, monkeypatch):
    def broken(context):
        raise ValueError("boom")

    assert run_into(tmp_path).exit_code == 0
    before = contents(tmp_path)
    monkeypatch.setitem(POLICIES, "always_trust", lambda params: StubPolicy("always_trust", broken))
    assert run_into(tmp_path, "--force").exit_code == 1
    assert contents(tmp_path) == before


def test_missing_config_file_is_a_clear_error(tmp_path):
    result = cli.invoke(app, ["run", "--config", "nope.toml", "--out", str(tmp_path / "out")])
    assert result.exit_code == 1
    assert "config file not found" in result.output
    assert not (tmp_path / "out").exists()


def test_unknown_policy_stops_before_any_episode():
    with pytest.raises(HarnessError, match="policy not implemented: age_threshold"):
        run_benchmark(config("age_threshold"))


def test_a_failing_policy_fails_the_run_and_writes_nothing(tmp_path, monkeypatch):
    def broken(context):
        raise ValueError("boom")

    monkeypatch.setitem(POLICIES, "always_trust", lambda params: StubPolicy("always_trust", broken))
    result = cli.invoke(app, ["run", "--config", TEST_CONFIG, "--out", str(tmp_path / "out")])
    assert result.exit_code == 1
    assert "always_trust {} failed on S-900, replicate 0: ValueError: boom" in result.output
    assert not (tmp_path / "out").exists()


# ----------------------------------------------- what a policy is given, and seeds


class AskingContext(VerificationEnvironment):
    """Stands in for C's environment plus B's user: asking needs the seed."""

    def __init__(self, loaded: LoadedScenario, seed) -> None:
        super().__init__(loaded)
        self._seed = seed
        self._log: list[EventRecord] = []

    @property
    def events(self):
        return tuple(self._log)

    def verify(self) -> VerifyResult:
        answer = self._loaded.truth.still_valid
        self._log.append(
            EventRecord(
                seq=len(self._log),
                kind=EventKind.VERIFY,
                modeled_cost=0.0,
                verification_type=self._loaded.scenario.meta.verification_type,
                returned_still_valid=answer,
            )
        )
        return VerifyResult(still_valid=answer)

    def ask_user(self) -> UserReply:
        self._seed()
        self._seed()
        self._log.append(
            EventRecord(
                seq=len(self._log), kind=EventKind.ASK, modeled_cost=0.0, user_answered=False
            )
        )
        return UserReply(answered=False)


def asking_factory(loaded, user, seed):
    return AskingContext(loaded, seed)


def test_the_seed_depends_only_on_master_seed_scenario_and_replicate():
    calls = []

    def stub_seed(master_seed: int, scenario_id: str, replicate: int) -> int:
        calls.append((master_seed, scenario_id, replicate))
        return 1

    def ask(context):
        context.ask_user()
        return Resolution(use_stored=True)

    result = run_benchmark(
        config("asker"),
        policies=registry("asker", ask),
        context_factory=asking_factory,
        seed_fn=stub_seed,
    )
    assert len(calls) == len(result.records) == CELLS * 2 * 2  # once per episode that asked
    assert Counter(calls) == {
        (7, scenario_id, replicate): CELLS
        for scenario_id in ("S-900", "S-901")
        for replicate in (0, 1)
    }


def test_no_seed_is_requested_when_no_policy_asks():
    def stub_seed(*key):
        raise AssertionError("the seed must not be requested")

    result = run_benchmark(config(), context_factory=asking_factory, seed_fn=stub_seed)
    assert len(result.records) == CELLS * 2 * 2


def test_event_records_reach_the_csv(tmp_path):
    def verify(context):
        return Resolution(use_stored=context.verify().still_valid)

    run_config = config("verifier", user=UserGrid(response_probabilities=(1.0,), accuracies=(1.0,)))
    result = run_benchmark(
        run_config, policies=registry("verifier", verify), context_factory=asking_factory
    )
    write_run(tmp_path, run_config, result)
    rows = read_csv(tmp_path / RECORDS_FILE)
    assert len(rows) == 2 * 2
    assert {row["n_verify_reread_region"] for row in rows} == {"1"}


@pytest.mark.xfail(
    raises=HarnessError,
    strict=False,
    reason="F1 (member C): the environment logs strings, not EventRecord objects",
)
def test_the_real_environment_records_a_verifying_policy():
    def verify(context):
        return Resolution(use_stored=context.verify().still_valid)

    result = run_benchmark(config("verifier"), policies=registry("verifier", verify))
    assert all(record.summary.n_verify_reread_region == 1 for record in result.records)


def test_the_policy_gets_only_the_context():
    seen = []

    def look(context):
        seen.append(context)
        return Resolution(use_stored=True)

    run_benchmark(config("looker"), policies=registry("looker", look))
    assert all(type(context) is VerificationEnvironment for context in seen)
    assert len(set(map(id, seen))) == len(seen)  # one context per episode


def test_truth_is_taken_from_the_scenario_after_the_episode(monkeypatch):
    real = load_scenarios(SYNTHETIC)
    stale = tuple(replace(item, truth=replace(item.truth, still_valid=False)) for item in real)
    monkeypatch.setattr("recheckbench.harness.runner.load_scenarios", lambda root: stale)
    result = run_benchmark(config())
    assert {record.truth_still_valid for record in result.records} == {False}
    assert {record.resolution_use_stored for record in result.records} == {True}
