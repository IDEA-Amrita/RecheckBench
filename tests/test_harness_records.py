"""One record per combination: none missing, none duplicated (issue #14)."""

from __future__ import annotations

import csv
import itertools
from collections import Counter
from pathlib import Path

import pytest

from recheckbench.core.config import PolicySpec, RunConfig
from recheckbench.core.params import freeze_params
from recheckbench.core.policy_api import Resolution
from recheckbench.harness.errors import HarnessError
from recheckbench.harness.output import RECORDS_FILE, write_run
from recheckbench.harness.runner import check_complete, run_benchmark

SYNTHETIC = Path(__file__).parent / "data" / "synthetic_fixtures"
SCENARIO_IDS = ("S-900", "S-901")
KEY_COLUMNS = (
    "policy",
    "policy_params",
    "user_response_p",
    "user_accuracy",
    "scenario_id",
    "replicate",
)


class Stub:
    def __init__(self, name, params) -> None:
        self.name, self.params = name, params

    def decide(self, context):
        return Resolution(use_stored=True)


STUBS = {
    "always_trust": lambda params: Stub("always_trust", params),
    "age_threshold": lambda params: Stub("age_threshold", params),
}

CONFIG = RunConfig(
    policies=(
        PolicySpec(name="always_trust"),
        PolicySpec(name="age_threshold", params=freeze_params({"limit": 7})),
        PolicySpec(name="age_threshold", params=freeze_params({"limit": 180})),
    ),
    master_seed=7,
    replicates=3,
    cost_model_file="placeholder",
    fixtures_path=str(SYNTHETIC),
)


def expected_keys() -> set[tuple[str, ...]]:
    """Built from the configuration alone, without the harness's own expansion."""
    points = [
        ("always_trust", "{}"),
        ("age_threshold", '{"limit":7}'),
        ("age_threshold", '{"limit":180}'),
    ]
    return {
        (name, params, f"{p:.4f}", f"{a:.4f}", scenario_id, str(replicate))
        for (name, params), p, a, scenario_id, replicate in itertools.product(
            points,
            CONFIG.user.response_probabilities,
            CONFIG.user.accuracies,
            SCENARIO_IDS,
            range(CONFIG.replicates),
        )
    }


def test_records_csv_has_exactly_one_row_per_combination(tmp_path):
    write_run(tmp_path, CONFIG, run_benchmark(CONFIG, policies=STUBS))
    with (tmp_path / RECORDS_FILE).open(encoding="utf-8", newline="") as handle:
        keys = [tuple(row[c] for c in KEY_COLUMNS) for row in csv.DictReader(handle)]

    duplicates = [key for key, count in Counter(keys).items() if count > 1]
    assert not duplicates, f"duplicate keys: {duplicates[:5]}"
    assert set(keys) - expected_keys() == set(), "unexpected combinations"
    assert expected_keys() - set(keys) == set(), "missing combinations"
    assert len(keys) == 3 * 9 * 2 * 3


def test_a_policy_that_never_asks_still_runs_in_every_user_cell():
    records = run_benchmark(CONFIG, policies=STUBS).records
    cells = {(r.user_response_p, r.user_accuracy) for r in records if r.policy == "always_trust"}
    assert len(cells) == 9
    assert all(record.user_independent for record in records)


def test_a_duplicate_record_is_reported_with_its_key():
    records = run_benchmark(CONFIG, policies=STUBS).records
    with pytest.raises(HarnessError, match=r"1 duplicate record key.*'S-900', 0"):
        check_complete(CONFIG, len(SCENARIO_IDS), (*records[1:], records[0], records[0]))


def test_a_missing_record_is_reported():
    records = run_benchmark(CONFIG, policies=STUBS).records
    with pytest.raises(HarnessError, match="expected 162 records, got 161"):
        check_complete(CONFIG, len(SCENARIO_IDS), records[1:])
