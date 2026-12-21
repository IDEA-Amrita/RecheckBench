"""Automated tests for M1 stale-use metric calculation, CSV output, and S-901."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from recheckbench.core.enums import ProbeStatus, ProbeType
from recheckbench.core.errors import ContractError
from recheckbench.core.params import canonical_params
from recheckbench.core.policy_api import Resolution
from recheckbench.core.records import EpisodeRecord, EpisodeTrace, EventKind, EventRecord
from recheckbench.core.scenario import Category, ProvenanceKind, VerificationType, version_signal
from recheckbench.core.truth import ReviewStatus
from recheckbench.loader import load_scenario
from recheckbench.metrics import (
    STALE_USE_COLUMNS,
    UNDEFINED_RATE,
    StaleUseRow,
    compute_stale_use,
    is_stale_use_error,
    write_stale_use_csv,
)

USER_GRID = [(p, a) for p in (0.5, 0.75, 1.0) for a in (0.6, 0.8, 1.0)]
UNCHANGED_CONTROL_S901 = (
    Path(__file__).parent
    / "data"
    / "synthetic_fixtures"
    / "scenarios"
    / "synthetic-metrics"
    / "S-901"
)


def _age_event(seq: int = 0, days: int = 14) -> EventRecord:
    return EventRecord(
        seq=seq,
        kind=EventKind.PROBE,
        probe_type=ProbeType.AGE,
        age_value=days,
        modeled_cost=0.0,
    )


def _verify_event(seq: int = 0, *, still_valid: bool) -> EventRecord:
    return EventRecord(
        seq=seq,
        kind=EventKind.VERIFY,
        verification_type=VerificationType.REREAD_REGION,
        returned_still_valid=still_valid,
        modeled_cost=5.0,
    )


def _ask_event(seq: int = 0, *, answered: bool = True, says_valid: bool = True) -> EventRecord:
    return EventRecord(
        seq=seq,
        kind=EventKind.ASK,
        user_answered=answered,
        user_says_valid=says_valid if answered else None,
        modeled_cost=0.0,
    )


def _make_record(
    scenario_id: str,
    *,
    truth_still_valid: bool,
    resolution_use_stored: bool,
    category: Category = Category.HARMFUL_DRIFT,
    source_group: str = "group-a",
    policy: str = "age_threshold",
    params: dict[str, object] | None = None,
    replicate: int = 0,
    user: tuple[float, float] = (0.75, 0.8),
    run_id: str = "run-1",
    verify_calls: int = 0,
    ask: bool = False,
) -> EpisodeRecord:
    events: list[EventRecord] = [_age_event(0)]
    if ask:
        events.append(_ask_event(len(events), answered=True, says_valid=resolution_use_stored))
    for _ in range(verify_calls):
        events.append(_verify_event(len(events), still_valid=truth_still_valid))
    return EpisodeRecord(
        run_id=run_id,
        policy=policy,
        policy_params=canonical_params({"limit": 30} if params is None else params),
        user_response_p=user[0],
        user_accuracy=user[1],
        replicate=replicate,
        scenario_id=scenario_id,
        category=category,
        source_group=source_group,
        truth_still_valid=truth_still_valid,
        resolution_use_stored=resolution_use_stored,
        events=tuple(events),
        fixtures_digest="digest-1",
        schema_version=1,
    )


def _worked_example_records(*, replicate: int = 0) -> list[EpisodeRecord]:
    """The 8-episode worked example from docs/contracts/policy-and-metric-rules.md §6.1."""
    specs = [
        ("S-001", Category.HARMFUL_DRIFT, False, False, 1),
        ("S-002", Category.HARMFUL_DRIFT, False, True, 0),  # stale-use error
        ("S-003", Category.HARMFUL_DRIFT, False, False, 1),
        ("S-004", Category.HARMLESS_CHANGE, True, True, 0),
        ("S-005", Category.HARMLESS_CHANGE, True, True, 1),
        ("S-006", Category.HARMLESS_CHANGE, True, True, 1),
        ("S-007", Category.HARMLESS_CHANGE, True, True, 0),
        ("S-008", Category.HARMLESS_CHANGE, True, True, 0),
    ]
    return [
        _make_record(
            scenario_id,
            category=category,
            truth_still_valid=truth_valid,
            resolution_use_stored=use_stored,
            verify_calls=verify_calls,
            replicate=replicate,
        )
        for scenario_id, category, truth_valid, use_stored, verify_calls in specs
    ]


# --------------------------------------------------------- single-episode check


@pytest.mark.parametrize(
    ("truth_still_valid", "resolution_use_stored", "expected"),
    [
        (False, True, True),  # stale fact used -> stale-use error
        (False, False, False),  # stale fact rejected -> not an error
        (True, True, False),  # valid fact used -> not an error
        (True, False, False),  # valid fact discarded -> needless discard, not stale-use
    ],
)
def test_is_stale_use_error_truth_table(truth_still_valid, resolution_use_stored, expected):
    record = _make_record(
        "S-001",
        truth_still_valid=truth_still_valid,
        resolution_use_stored=resolution_use_stored,
    )
    assert is_stale_use_error(record) is expected


def test_rejects_non_episode_record_inputs():
    with pytest.raises(TypeError, match="EpisodeRecord"):
        is_stale_use_error(
            {"truth_still_valid": False, "resolution_use_stored": True}  # type: ignore[arg-type]
        )
    with pytest.raises(TypeError, match="EpisodeRecord"):
        compute_stale_use([{"truth_still_valid": False}])  # type: ignore[list-item]


# ------------------------------------------------- worked examples (§6.1, §6.5)


def test_worked_example_matches_documented_m1_numbers():
    rows = compute_stale_use(_worked_example_records())
    assert len(rows) == 1
    row = rows[0]
    assert row.run_id == "run-1"
    assert row.policy == "age_threshold"
    assert row.policy_params == '{"limit":30}'
    assert row.user_response_p is None
    assert row.user_accuracy is None
    assert row.category is None
    assert row.replicates == 1
    assert row.stale_use_n == 1
    assert row.stale_total == 3
    assert row.total_episodes == 8
    assert row.stale_use_rate == pytest.approx(1 / 3)
    assert row.stale_use_rate_min == pytest.approx(1 / 3)
    assert row.stale_use_rate_max == pytest.approx(1 / 3)
    assert row.stale_use_rate_all == pytest.approx(1 / 8)
    assert round(row.stale_use_rate, 4) == 0.3333
    assert round(row.stale_use_rate_all, 4) == 0.125


def test_all_valid_category_has_undefined_rate_not_zero():
    rows = compute_stale_use(_worked_example_records(), by_category=True)
    by_cat = {row.category: row for row in rows}
    assert set(by_cat) == {"harmful_drift", "harmless_change"}

    drift = by_cat["harmful_drift"]
    assert (drift.stale_use_n, drift.stale_total, drift.total_episodes) == (1, 3, 3)
    assert drift.stale_use_rate == pytest.approx(1 / 3)

    harmless = by_cat["harmless_change"]
    assert (harmless.stale_use_n, harmless.stale_total, harmless.total_episodes) == (0, 0, 5)
    assert harmless.stale_use_rate is None
    assert harmless.stale_use_rate_min is None
    assert harmless.stale_use_rate_max is None
    assert harmless.stale_use_rate_all == pytest.approx(0.0)


def test_always_trust_scores_one_hundred_percent_on_stale_facts():
    records = [
        _make_record(
            "S-001",
            policy="always_trust",
            params={},
            truth_still_valid=False,
            resolution_use_stored=True,
        ),
        _make_record(
            "S-002",
            policy="always_trust",
            params={},
            truth_still_valid=False,
            resolution_use_stored=True,
        ),
        _make_record(
            "S-003",
            policy="always_trust",
            params={},
            category=Category.UNCHANGED_CONTROL,
            truth_still_valid=True,
            resolution_use_stored=True,
        ),
    ]
    row = compute_stale_use(records)[0]
    assert (row.stale_use_n, row.stale_total, row.total_episodes) == (2, 2, 3)
    assert row.stale_use_rate == pytest.approx(1.0)
    assert row.stale_use_rate_all == pytest.approx(2 / 3)


def test_two_replicates_match_section_6_5_mean_min_max():
    rep0 = _worked_example_records(replicate=0)  # 1/3 primary, 1/8 secondary
    rep1 = [
        _make_record(
            "S-001",
            category=Category.HARMFUL_DRIFT,
            truth_still_valid=False,
            resolution_use_stored=True,  # second stale-use error in replicate 1
            verify_calls=0,
            replicate=1,
        ),
        *_worked_example_records(replicate=1)[1:],
    ]  # 2/3 primary, 2/8 secondary (all 8 episodes: S-001 to S-008)
    row = compute_stale_use([*rep0, *rep1])[0]
    assert row.replicates == 2
    assert row.stale_use_n == 3
    assert row.stale_total == 6
    assert row.total_episodes == 16
    assert row.stale_use_rate == pytest.approx(0.5)
    assert row.stale_use_rate_min == pytest.approx(1 / 3)
    assert row.stale_use_rate_max == pytest.approx(2 / 3)
    assert row.stale_use_rate_all == pytest.approx(3 / 16)


def test_multi_replicate_averages_per_replicate_rates_not_pooled_counts():
    # Rep 0: 1/1 = 1.0; Rep 1: 0/3 = 0.0.
    # §6 requires mean of per-replicate rates (0.5), not pooled 1/4 (0.25).
    records = [
        _make_record("S-001", truth_still_valid=False, resolution_use_stored=True, replicate=0),
        _make_record("S-002", truth_still_valid=False, resolution_use_stored=False, replicate=1),
        _make_record("S-003", truth_still_valid=False, resolution_use_stored=False, replicate=1),
        _make_record("S-004", truth_still_valid=False, resolution_use_stored=False, replicate=1),
    ]
    row = compute_stale_use(records)[0]
    assert (row.stale_use_n, row.stale_total) == (1, 4)
    assert row.stale_use_rate == pytest.approx(0.5)
    assert row.stale_use_rate_min == pytest.approx(0.0)
    assert row.stale_use_rate_max == pytest.approx(1.0)


def test_empty_records_returns_empty_list():
    assert compute_stale_use([]) == []


# -------------------------------------------- grouping & user-grid deduplication


def test_pooling_across_user_grid_calls_distinct_observations():
    silent = [
        _make_record(
            "S-001",
            policy="always_trust",
            params={},
            truth_still_valid=False,
            resolution_use_stored=True,
            user=cell,
            ask=False,
        )
        for cell in USER_GRID
    ]
    asked = [
        _make_record(
            "S-001",
            policy="ask_user",
            params={"limit": 30},
            truth_still_valid=False,
            resolution_use_stored=True,
            user=cell,
            ask=True,
        )
        for cell in USER_GRID
    ]

    pooled = {row.policy: row for row in compute_stale_use([*silent, *asked])}
    assert pooled["always_trust"].total_episodes == 1
    assert pooled["always_trust"].stale_total == 1
    assert pooled["ask_user"].total_episodes == 9
    assert pooled["ask_user"].stale_total == 9

    per_cell = compute_stale_use(silent, per_user_cell=True)
    assert len(per_cell) == 9
    assert {(row.user_response_p, row.user_accuracy) for row in per_cell} == set(USER_GRID)


def test_pooling_raises_when_silent_episodes_differ_across_user_cells():
    first = _make_record(
        "S-001",
        truth_still_valid=False,
        resolution_use_stored=True,
        user=USER_GRID[0],
    )
    second = _make_record(
        "S-001",
        truth_still_valid=False,
        resolution_use_stored=False,
        user=USER_GRID[1],
    )
    with pytest.raises(ContractError, match="differ across user settings"):
        compute_stale_use([first, second])


def test_separates_different_policy_operating_points():
    records = [
        _make_record(
            "S-001",
            policy="age_threshold",
            params={"limit": 30},
            truth_still_valid=False,
            resolution_use_stored=False,
        ),
        _make_record(
            "S-001",
            policy="age_threshold",
            params={"limit": 90},
            truth_still_valid=False,
            resolution_use_stored=True,
        ),
    ]
    rows = compute_stale_use(records)
    assert [(row.policy_params, row.stale_use_rate) for row in rows] == [
        ('{"limit":30}', 0.0),
        ('{"limit":90}', 1.0),
    ]


# -------------------------------------------------------------------- CSV output


def test_write_stale_use_csv_formats_rates_and_na_with_lf_endings(tmp_path):
    rows = compute_stale_use(_worked_example_records(), by_category=True)
    out = tmp_path / "out" / "stale_use_metrics.csv"
    written = write_stale_use_csv(rows, out)
    assert written == out
    raw = out.read_bytes()
    assert b"\r\n" not in raw
    assert raw.endswith(b"\n")

    with out.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        assert tuple(reader.fieldnames or ()) == STALE_USE_COLUMNS
        parsed = list(reader)

    assert len(parsed) == 2
    by_cat = {r["category"]: r for r in parsed}

    drift = by_cat["harmful_drift"]
    assert drift["run_id"] == "run-1"
    assert drift["policy"] == "age_threshold"
    assert drift["policy_params"] == '{"limit":30}'
    assert drift["user_response_p"] == ""
    assert drift["user_accuracy"] == ""
    assert drift["stale_use_n"] == "1"
    assert drift["stale_total"] == "3"
    assert drift["total_episodes"] == "3"
    assert drift["stale_use_rate"] == "0.3333"
    assert drift["stale_use_rate_min"] == "0.3333"
    assert drift["stale_use_rate_max"] == "0.3333"
    assert drift["stale_use_rate_all"] == "0.3333"

    harmless = by_cat["harmless_change"]
    assert harmless["stale_use_n"] == "0"
    assert harmless["stale_total"] == "0"
    assert harmless["stale_use_rate"] == UNDEFINED_RATE
    assert harmless["stale_use_rate_min"] == UNDEFINED_RATE
    assert harmless["stale_use_rate_max"] == UNDEFINED_RATE
    assert harmless["stale_use_rate_all"] == "0.0000"


def test_write_stale_use_csv_empty_writes_header_only(tmp_path):
    out = tmp_path / "empty_stale_use.csv"
    write_stale_use_csv([], out)
    assert out.read_text(encoding="utf-8") == ",".join(STALE_USE_COLUMNS) + "\n"


def test_write_stale_use_csv_validates_inputs(tmp_path):
    out = tmp_path / "bad.csv"
    with pytest.raises(ValueError, match="rate_precision"):
        write_stale_use_csv([], out, rate_precision=-1)
    with pytest.raises(ValueError, match="rate_precision"):
        write_stale_use_csv([], out, rate_precision=True)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="StaleUseRow"):
        write_stale_use_csv(["not-a-row"], out)  # type: ignore[list-item]
    assert not isinstance(STALE_USE_COLUMNS, list)
    assert StaleUseRow.__dataclass_params__.frozen is True  # type: ignore[attr-defined]


# ------------------------------------------- starter Unchanged Control (S-901)


def test_loads_starter_unchanged_control_scenario():
    loaded = load_scenario(UNCHANGED_CONTROL_S901)
    assert loaded.scenario_id == "S-901"
    assert loaded.scenario.meta.category is Category.UNCHANGED_CONTROL
    assert loaded.scenario.meta.source_group == "synthetic-metrics"
    assert loaded.scenario.provenance.kind is ProvenanceKind.SYNTHETIC
    assert loaded.truth.still_valid is True
    assert loaded.truth.review_status is ReviewStatus.SYNTHETIC
    assert loaded.truth.verified_by == ()

    before = loaded.snapshots.before[0]
    after = loaded.snapshots.after[0]
    assert before.path == after.path == "settings.py"
    assert before.content == after.content  # byte-exact unchanged control

    assert (
        version_signal(loaded.scenario.recorded.version, loaded.scenario.observed.version)
        is ProbeStatus.UNCHANGED
    )
    for reference in loaded.truth.evidence_refs:
        assert (UNCHANGED_CONTROL_S901 / reference).is_file(), reference


def test_unchanged_control_episode_produces_na_stale_use_rate(tmp_path):
    from recheckbench.core.config import UserConfig

    loaded = load_scenario(UNCHANGED_CONTROL_S901)
    trace = EpisodeTrace(
        policy="always_trust",
        policy_params=(),
        scenario_id=loaded.scenario_id,
        replicate=0,
        resolution=Resolution(use_stored=True),
        events=(_age_event(0, days=loaded.scenario.observed.elapsed_age_days),),
        user=UserConfig(response_p=0.75, accuracy=0.8),
    )
    record = EpisodeRecord.finalize(trace, loaded, run_id="run-1", fixtures_digest="digest-1")
    rows = compute_stale_use([record], by_category=True)
    assert len(rows) == 1
    assert rows[0].category == "unchanged_control"
    assert (rows[0].stale_use_n, rows[0].stale_total, rows[0].total_episodes) == (0, 0, 1)
    assert rows[0].stale_use_rate is None

    out = tmp_path / "stale_use_metrics.csv"
    write_stale_use_csv(rows, out)
    with out.open("r", encoding="utf-8", newline="") as handle:
        written = list(csv.DictReader(handle))
    assert written[0]["stale_use_rate"] == "n/a"
    assert written[0]["stale_use_rate_all"] == "0.0000"
