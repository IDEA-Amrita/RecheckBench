"""The simulated-user grid and parameter sweeps (issue #14)."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

from recheckbench.core.config import PolicySpec, RunConfig, UserGrid
from recheckbench.core.params import freeze_params
from recheckbench.core.policy_api import Resolution
from recheckbench.harness.config_file import check_config
from recheckbench.harness.output import RECORDS_FILE, write_run
from recheckbench.harness.runner import expand, run_benchmark

REPO_ROOT = Path(__file__).parents[1]
SYNTHETIC = REPO_ROOT / "tests" / "data" / "synthetic_fixtures"
LIMITS = (7, 30, 90, 180, 365)


class StubAgePolicy:
    """Stands in for member C's Age Threshold policy: it only carries the limit."""

    name = "age_threshold"

    def __init__(self, params) -> None:
        self.params = params

    def decide(self, context):
        return Resolution(use_stored=True)


STUBS = {"age_threshold": StubAgePolicy}


def sweep(limits=LIMITS, **changes) -> RunConfig:
    values: dict = {
        "policies": tuple(
            PolicySpec(name="age_threshold", params=freeze_params({"limit": n})) for n in limits
        ),
        "master_seed": 7,
        "replicates": 2,
        "cost_model_file": "placeholder",
        "fixtures_path": str(SYNTHETIC),
    }
    return RunConfig(**(values | changes))


def test_the_default_grid_is_the_nine_specified_user_settings():
    cells = UserGrid().cells()
    assert [(c.response_p, c.accuracy) for c in cells] == [
        (p, a) for p in (0.5, 0.75, 1.0) for a in (0.6, 0.8, 1.0)
    ]


def test_each_sweep_value_is_its_own_operating_point():
    combinations = expand(sweep(), ["S-901", "S-900"])
    assert len(combinations) == 5 * 9 * 2 * 2
    assert {dict(c.spec.params)["limit"] for c in combinations} == set(LIMITS)
    assert len({(c.user.response_p, c.user.accuracy) for c in combinations}) == 9


def test_the_order_does_not_depend_on_the_order_of_config_entries():
    shuffled = sweep(
        (90, 7, 365, 30, 180),
        user=UserGrid(response_probabilities=(1.0, 0.5, 0.75), accuracies=(1.0, 0.6, 0.8)),
    )
    assert expand(shuffled, ["S-901", "S-900"]) == expand(sweep(), ["S-900", "S-901"])


def test_shuffled_entries_give_the_same_run_id_and_records(tmp_path):
    for folder, config in (("a", sweep()), ("b", sweep(tuple(reversed(LIMITS))))):
        write_run(tmp_path / folder, config, run_benchmark(config, policies=STUBS))
    assert (tmp_path / "a" / RECORDS_FILE).read_bytes() == (
        tmp_path / "b" / RECORDS_FILE
    ).read_bytes()


def test_records_carry_the_swept_parameter():
    records = run_benchmark(sweep(), policies=STUBS).records
    assert {r.policy_params for r in records} == {f'{{"limit":{n}}}' for n in LIMITS}


def test_the_commented_out_sweep_in_the_default_config_is_valid(monkeypatch):
    monkeypatch.chdir(REPO_ROOT)
    text = (REPO_ROOT / "configs" / "default_run.toml").read_text(encoding="utf-8")
    uncommented = re.sub(r"^# (?=\[\[policies\]\]|name = |params = )", "", text, flags=re.MULTILINE)
    config = RunConfig.from_mapping(tomllib.loads(uncommented))
    check_config(config)
    limits = [dict(s.params)["limit"] for s in config.policies if s.name == "age_threshold"]
    assert limits == list(LIMITS)
