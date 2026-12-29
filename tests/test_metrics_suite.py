"""Hand-calculated tests for M2, M3, M4 metrics, CSV output, and M1 compatibility."""

from __future__ import annotations

import csv
import random
from pathlib import Path

import pytest

from recheckbench.core.enums import ProbeStatus, ProbeType
from recheckbench.core.errors import ContractError
from recheckbench.core.params import canonical_params
from recheckbench.core.records import EpisodeRecord, EventKind, EventRecord
from recheckbench.core.scenario import Category, VerificationType
from recheckbench.metrics import (
    INTERRUPTION_COLUMNS,
    STALE_USE_COLUMNS,
    UNDEFINED_RATE,
    UNNECESSARY_VERIFICATION_COLUMNS,
    VERIFICATION_COST_COLUMNS,
    InterruptionRow,
    UnnecessaryVerificationRow,
    VerificationCostRow,
    compute_interruptions,
    compute_stale_use,
    compute_unnecessary_verification,
    compute_verification_cost,
    is_unnecessary_verification,
    verify_call_count,
    write_interruptions_csv,
    write_stale_use_csv,
    write_unnecessary_verification_csv,
    write_verification_cost_csv,
)

USER_GRID = [(p, a) for p in (0.5, 0.75, 1.0) for a in (0.6, 0.8, 1.0)]


def _age_event(seq: int, days: int = 14, cost: float = 0.0) -> EventRecord:
    return EventRecord(
        seq=seq,
        kind=EventKind.PROBE,
        probe_type=ProbeType.AGE,
        age_value=days,
        modeled_cost=cost,
    )


def _hash_event(
    seq: int,
    status: ProbeStatus = ProbeStatus.CHANGED,
    cost: float = 0.2,
) -> EventRecord:
    return EventRecord(
        seq=seq,
        kind=EventKind.PROBE,
        probe_type=ProbeType.HASH_RAW,
        probe_status=status,
        modeled_cost=cost,
    )


def _version_event(
    seq: int,
    status: ProbeStatus = ProbeStatus.UNCHANGED,
    cost: float = 0.5,
) -> EventRecord:
    return EventRecord(
        seq=seq,
        kind=EventKind.PROBE,
        probe_type=ProbeType.VERSION,
        probe_status=status,
        modeled_cost=cost,
    )


def _verify_event(
    seq: int,
    *,
    still_valid: bool,
    vtype: VerificationType = VerificationType.REREAD_REGION,
    cost: float = 5.0,
) -> EventRecord:
    return EventRecord(
        seq=seq,
        kind=EventKind.VERIFY,
        verification_type=vtype,
        returned_still_valid=still_valid,
        modeled_cost=cost,
    )


def _ask_event(
    seq: int,
    *,
    answered: bool = True,
    says_valid: bool = True,
) -> EventRecord:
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
    events: list[EventRecord],
    category: Category = Category.HARMFUL_DRIFT,
    policy: str = "content_hash",
    params: dict[str, object] | None = None,
    replicate: int = 0,
    user: tuple[float, float] = (0.75, 0.8),
    run_id: str = "run-1",
    source_group: str = "group-a",
) -> EpisodeRecord:
    return EpisodeRecord(
        run_id=run_id,
        policy=policy,
        policy_params=canonical_params({} if params is None else params),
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


def _worked_8_episodes(*, replicate: int = 0) -> list[EpisodeRecord]:
    """Exact 8-episode worked example from docs/contracts/policy-and-metric-rules.md §6.

    Each episode makes one age probe (0.0 ms) and one hash probe (0.2 ms);
    reread_region verifications cost 5.0 ms each.
    """
    specs = [
        ("S-001", Category.HARMFUL_DRIFT, False, False, 1),
        ("S-002", Category.HARMFUL_DRIFT, False, True, 0),
        ("S-003", Category.HARMFUL_DRIFT, False, False, 1),
        ("S-004", Category.HARMLESS_CHANGE, True, True, 0),
        ("S-005", Category.HARMLESS_CHANGE, True, True, 1),
        ("S-006", Category.HARMLESS_CHANGE, True, True, 1),
        ("S-007", Category.HARMLESS_CHANGE, True, True, 0),
        ("S-008", Category.HARMLESS_CHANGE, True, True, 0),
    ]
    records: list[EpisodeRecord] = []
    for scenario_id, category, valid, use_stored, verifies in specs:
        events: list[EventRecord] = [_age_event(0, cost=0.0), _hash_event(1, cost=0.2)]
        for _ in range(verifies):
            events.append(_verify_event(len(events), still_valid=valid, cost=5.0))
        records.append(
            _make_record(
                scenario_id,
                category=category,
                truth_still_valid=valid,
                resolution_use_stored=use_stored,
                events=events,
                replicate=replicate,
            )
        )
    return records


def _worked_m4_episodes(*, user: tuple[float, float] = (0.75, 0.8)) -> list[EpisodeRecord]:
    """Exact 4-scenario M4 worked example from docs/contracts/policy-and-metric-rules.md §6.4."""
    return [
        # S-A: asked, answered correctly (truth=True, says_valid=True)
        _make_record(
            "S-001",
            policy="ask_user",
            params={"limit": 30},
            category=Category.HARMLESS_CHANGE,
            truth_still_valid=True,
            resolution_use_stored=True,
            events=[_age_event(0), _ask_event(1, answered=True, says_valid=True)],
            user=user,
        ),
        # S-B: asked, answered wrongly (truth=False, says_valid=True)
        _make_record(
            "S-002",
            policy="ask_user",
            params={"limit": 30},
            category=Category.HARMFUL_DRIFT,
            truth_still_valid=False,
            resolution_use_stored=True,
            events=[_age_event(0), _ask_event(1, answered=True, says_valid=True)],
            user=user,
        ),
        # S-C: asked, timed out -> verify() fallback (counts in M2 if valid!)
        _make_record(
            "S-003",
            policy="ask_user",
            params={"limit": 30},
            category=Category.HARMLESS_CHANGE,
            truth_still_valid=True,
            resolution_use_stored=True,
            events=[
                _age_event(0),
                _ask_event(1, answered=False),
                _verify_event(2, still_valid=True, cost=5.0),
            ],
            user=user,
        ),
        # S-D: not asked
        _make_record(
            "S-004",
            policy="ask_user",
            params={"limit": 30},
            category=Category.UNCHANGED_CONTROL,
            truth_still_valid=True,
            resolution_use_stored=True,
            events=[_age_event(0)],
            user=user,
        ),
    ]


# ------------------------------------------- M2: Unnecessary Verification Rate


def test_m2_worked_example_matches_section_6_2():
    rows = compute_unnecessary_verification(_worked_8_episodes())
    assert len(rows) == 1
    row = rows[0]
    assert row.unnecessary_verify_n == 2
    assert row.valid_total == 5
    assert row.unnecessary_verify_calls == 2
    assert row.total_verify_calls == 4
    assert row.total_episodes == 8
    assert row.unnecessary_verification_rate == pytest.approx(2 / 5)
    assert row.unnecessary_verification_rate_min == pytest.approx(2 / 5)
    assert row.unnecessary_verification_rate_max == pytest.approx(2 / 5)
    assert row.unnecessary_verify_share == pytest.approx(2 / 4)


def test_m2_handles_timeout_verify_probes_only_and_multiple_verify_calls():
    timeout_valid = _make_record(
        "S-001",
        category=Category.HARMLESS_CHANGE,
        truth_still_valid=True,
        resolution_use_stored=True,
        events=[
            _age_event(0),
            _ask_event(1, answered=False),
            _verify_event(2, still_valid=True),
        ],
    )
    probes_only_valid = _make_record(
        "S-002",
        category=Category.HARMLESS_CHANGE,
        truth_still_valid=True,
        resolution_use_stored=True,
        events=[_age_event(0), _hash_event(1), _version_event(2)],
    )
    multi_verify_stale = _make_record(
        "S-003",
        category=Category.HARMFUL_DRIFT,
        truth_still_valid=False,
        resolution_use_stored=False,
        events=[
            _verify_event(0, still_valid=False),
            _verify_event(1, still_valid=False, cost=5.0),
        ],
    )
    assert verify_call_count(timeout_valid) == 1
    assert is_unnecessary_verification(timeout_valid) is True
    assert verify_call_count(probes_only_valid) == 0
    assert is_unnecessary_verification(probes_only_valid) is False
    assert verify_call_count(multi_verify_stale) == 2
    assert is_unnecessary_verification(multi_verify_stale) is False

    row = compute_unnecessary_verification(
        [timeout_valid, probes_only_valid, multi_verify_stale]
    )[0]
    assert (row.unnecessary_verify_n, row.valid_total) == (1, 2)
    assert (row.unnecessary_verify_calls, row.total_verify_calls) == (1, 3)
    assert row.unnecessary_verification_rate == pytest.approx(0.5)
    assert row.unnecessary_verify_share == pytest.approx(1 / 3)


def test_m2_empty_denominators_and_csv(tmp_path: Path):
    rows = compute_unnecessary_verification(_worked_8_episodes(), by_category=True)
    out = tmp_path / "m2.csv"
    write_unnecessary_verification_csv(rows, out)
    raw = out.read_bytes()
    assert b"\r\n" not in raw and raw.endswith(b"\n")
    with out.open("r", encoding="utf-8", newline="") as handle:
        by_cat = {r["category"]: r for r in csv.DictReader(handle)}

    drift = by_cat["harmful_drift"]
    assert drift["valid_total"] == "0"
    assert drift["unnecessary_verification_rate"] == UNDEFINED_RATE
    assert drift["unnecessary_verification_rate_min"] == UNDEFINED_RATE
    assert drift["unnecessary_verification_rate_max"] == UNDEFINED_RATE
    assert drift["unnecessary_verify_share"] == "0.0000"

    harmless = by_cat["harmless_change"]
    assert harmless["unnecessary_verification_rate"] == "0.4000"
    assert harmless["unnecessary_verify_share"] == "1.0000"

    # Zero verifications total -> primary rate 0.0000, secondary share n/a
    no_verify = _make_record(
        "S-001",
        category=Category.UNCHANGED_CONTROL,
        truth_still_valid=True,
        resolution_use_stored=True,
        events=[_age_event(0)],
    )
    nv_row = compute_unnecessary_verification([no_verify])[0]
    assert nv_row.unnecessary_verification_rate == pytest.approx(0.0)
    assert nv_row.unnecessary_verify_share is None


def test_m2_averages_per_replicate_rates_not_pooled_counts():
    # Rep 0: 1/1 = 1.0; Rep 1: 0/3 = 0.0 -> mean 0.5 (not pooled 1/4 = 0.25).
    records = [
        _make_record(
            "S-001",
            category=Category.HARMLESS_CHANGE,
            truth_still_valid=True,
            resolution_use_stored=True,
            events=[_verify_event(0, still_valid=True)],
            replicate=0,
        ),
        *[
            _make_record(
                f"S-00{i}",
                category=Category.HARMLESS_CHANGE,
                truth_still_valid=True,
                resolution_use_stored=True,
                events=[_age_event(0)],
                replicate=1,
            )
            for i in (1, 2, 3)
        ],
    ]
    row = compute_unnecessary_verification(records)[0]
    assert (row.unnecessary_verify_n, row.valid_total) == (1, 4)
    assert row.unnecessary_verification_rate == pytest.approx(0.5)
    assert row.unnecessary_verification_rate_min == pytest.approx(0.0)
    assert row.unnecessary_verification_rate_max == pytest.approx(1.0)


# ------------------------------------------------------- M3: Verification Cost


def test_m3_worked_example_matches_section_6_3(tmp_path: Path):
    rows = compute_verification_cost(_worked_8_episodes())
    assert len(rows) == 1
    row = rows[0]
    assert row.n_probe_age == 8
    assert row.n_probe_hash_raw == 8
    assert row.n_probe_version == 0
    assert row.n_verify_reread_region == 4
    assert row.n_verify_check_dependency == 0
    assert row.n_verify_run_tests == 0
    assert row.modeled_cost_probe == pytest.approx(1.6)
    assert row.modeled_cost_verify == pytest.approx(20.0)
    assert row.cost_verify_reread_region == pytest.approx(20.0)
    assert row.cost_verify_check_dependency == pytest.approx(0.0)
    assert row.cost_verify_run_tests == pytest.approx(0.0)
    assert row.total_cost == pytest.approx(21.6)
    assert row.mean_cost_per_scenario == pytest.approx(2.7)

    out = tmp_path / "m3.csv"
    write_verification_cost_csv(rows, out)
    with out.open("r", encoding="utf-8", newline="") as handle:
        written = next(iter(csv.DictReader(handle)))
    assert written["modeled_cost_probe"] == "1.6000"
    assert written["modeled_cost_verify"] == "20.0000"
    assert written["total_cost"] == "21.6000"
    assert written["mean_cost_per_scenario"] == "2.7000"


def test_m3_breaks_down_multiple_verification_types_and_zero_cost_ask():
    records = [
        _make_record(
            "S-001",
            truth_still_valid=False,
            resolution_use_stored=False,
            events=[
                _age_event(0, cost=0.0),
                _version_event(1, cost=0.5),
                _verify_event(
                    2,
                    still_valid=False,
                    vtype=VerificationType.CHECK_DEPENDENCY,
                    cost=12.5,
                ),
            ],
        ),
        _make_record(
            "S-002",
            category=Category.HARMLESS_CHANGE,
            truth_still_valid=True,
            resolution_use_stored=True,
            events=[
                _ask_event(0, answered=False),
                _verify_event(
                    1,
                    still_valid=True,
                    vtype=VerificationType.RUN_TESTS,
                    cost=100.0,
                ),
            ],
        ),
    ]
    row = compute_verification_cost(records)[0]
    assert (row.n_probe_age, row.n_probe_version) == (1, 1)
    assert (row.n_verify_reread_region, row.n_verify_check_dependency, row.n_verify_run_tests) == (
        0,
        1,
        1,
    )
    assert row.cost_verify_reread_region == pytest.approx(0.0)
    assert row.cost_verify_check_dependency == pytest.approx(12.5)
    assert row.cost_verify_run_tests == pytest.approx(100.0)
    assert row.modeled_cost_probe == pytest.approx(0.5)
    assert row.modeled_cost_verify == pytest.approx(112.5)
    assert row.total_cost == pytest.approx(113.0)
    assert row.mean_cost_per_scenario == pytest.approx(56.5)


def test_m3_zero_check_policy_writes_zero_not_na(tmp_path: Path):
    records = [
        _make_record(
            f"S-00{i}",
            policy="always_trust",
            truth_still_valid=True,
            resolution_use_stored=True,
            events=[],
        )
        for i in (1, 2)
    ]
    rows = compute_verification_cost(records)
    assert rows[0].total_cost == pytest.approx(0.0)
    assert rows[0].mean_cost_per_scenario == pytest.approx(0.0)
    out = tmp_path / "m3_zero.csv"
    write_verification_cost_csv(rows, out)
    text = out.read_text(encoding="utf-8")
    assert UNDEFINED_RATE not in text
    with out.open("r", encoding="utf-8", newline="") as handle:
        written = next(iter(csv.DictReader(handle)))
    assert written["total_cost"] == "0.0000"
    assert written["mean_cost_per_scenario"] == "0.0000"


def test_m3_two_replicates_sum_counts_and_keep_mean_per_scenario():
    rows = compute_verification_cost([*_worked_8_episodes(replicate=0), *_worked_8_episodes(replicate=1)])
    row = rows[0]
    assert row.replicates == 2
    assert row.total_episodes == 16
    assert row.n_probe_hash_raw == 16
    assert row.n_verify_reread_region == 8
    assert row.total_cost == pytest.approx(43.2)
    assert row.mean_cost_per_scenario == pytest.approx(2.7)


# ------------------------------------------------------- M4: User Interruptions


def test_m4_worked_example_matches_section_6_4(tmp_path: Path):
    rows = compute_interruptions(_worked_m4_episodes())
    assert len(rows) == 1
    row = rows[0]
    assert (row.user_response_p, row.user_accuracy) == (0.75, 0.8)
    assert row.total_episodes == 4
    assert row.asked == 3
    assert row.answered == 2
    assert row.timed_out == 1
    assert row.user_answer_correct == 1
    assert row.incorrect_answers == 1
    assert row.asked_rate == pytest.approx(0.75)
    assert row.incorrect_rate == pytest.approx(0.5)

    out = tmp_path / "m4.csv"
    write_interruptions_csv(rows, out)
    with out.open("r", encoding="utf-8", newline="") as handle:
        written = next(iter(csv.DictReader(handle)))
    assert written["asked_rate"] == "0.7500"
    assert written["incorrect_rate"] == "0.5000"


def test_m4_never_asking_and_timeout_only_have_na_incorrect_rate(tmp_path: Path):
    silent = [
        _make_record(
            "S-001",
            policy="always_trust",
            truth_still_valid=True,
            resolution_use_stored=True,
            events=[],
            user=cell,
        )
        for cell in USER_GRID
    ]
    rows = compute_interruptions(silent)  # default per_user_cell=True
    assert len(rows) == 9
    for row in rows:
        assert (row.asked, row.answered, row.timed_out, row.incorrect_answers) == (0, 0, 0, 0)
        assert row.asked_rate == pytest.approx(0.0)
        assert row.incorrect_rate is None

    pooled = compute_interruptions(silent, per_user_cell=False)
    assert len(pooled) == 1
    assert pooled[0].total_episodes == 1  # deduplicated from 9

    timeout_only = _make_record(
        "S-002",
        policy="ask_user",
        truth_still_valid=True,
        resolution_use_stored=True,
        events=[_ask_event(0, answered=False), _verify_event(1, still_valid=True)],
    )
    t_row = compute_interruptions([timeout_only])[0]
    assert (t_row.asked, t_row.answered, t_row.timed_out) == (1, 0, 1)
    assert t_row.asked_rate == pytest.approx(1.0)
    assert t_row.incorrect_rate is None

    out = tmp_path / "m4_na.csv"
    write_interruptions_csv([t_row], out)
    with out.open("r", encoding="utf-8", newline="") as handle:
        written = next(iter(csv.DictReader(handle)))
    assert written["asked_rate"] == "1.0000"
    assert written["incorrect_rate"] == UNDEFINED_RATE


# ------------------------------------ Cross-cutting, Deduplication, Compatibility


def test_pooled_views_deduplicate_user_independent_episodes_across_grid():
    silent = [
        _make_record(
            "S-001",
            policy="always_trust",
            truth_still_valid=False,
            resolution_use_stored=True,
            events=[_age_event(0)],
            user=cell,
        )
        for cell in USER_GRID
    ]
    assert compute_stale_use(silent)[0].total_episodes == 1
    assert compute_unnecessary_verification(silent)[0].total_episodes == 1
    assert compute_verification_cost(silent)[0].total_episodes == 1
    assert compute_interruptions(silent, per_user_cell=False)[0].total_episodes == 1

    # Conflicting silent observations across cells must raise ContractError.
    broken = [
        silent[0],
        _make_record(
            "S-001",
            policy="always_trust",
            truth_still_valid=False,
            resolution_use_stored=False,
            events=[_age_event(0)],
            user=USER_GRID[1],
        ),
    ]
    with pytest.raises(ContractError, match="differ across user settings"):
        compute_unnecessary_verification(broken)
    with pytest.raises(ContractError, match="differ across user settings"):
        compute_verification_cost(broken)
    with pytest.raises(ContractError, match="differ across user settings"):
        compute_interruptions(broken, per_user_cell=False)


def test_all_csv_outputs_are_deterministic_and_sorted(tmp_path: Path):
    records = [*_worked_8_episodes(), *_worked_m4_episodes()]
    shuffled = records[:]
    random.Random(42).shuffle(shuffled)

    for stem, compute, writer in (
        ("m1", compute_stale_use, write_stale_use_csv),
        ("m2", compute_unnecessary_verification, write_unnecessary_verification_csv),
        ("m3", compute_verification_cost, write_verification_cost_csv),
        ("m4", compute_interruptions, write_interruptions_csv),
    ):
        p1 = writer(compute(records), tmp_path / f"{stem}_a.csv")
        p2 = writer(compute(shuffled), tmp_path / f"{stem}_b.csv")
        b1, b2 = p1.read_bytes(), p2.read_bytes()
        assert b1 == b2
        assert b"\r\n" not in b1 and b1.endswith(b"\n")


def test_empty_inputs_and_validation(tmp_path: Path):
    assert compute_unnecessary_verification([]) == []
    assert compute_verification_cost([]) == []
    assert compute_interruptions([]) == []

    for cols, writer, fname in (
        (UNNECESSARY_VERIFICATION_COLUMNS, write_unnecessary_verification_csv, "m2.csv"),
        (VERIFICATION_COST_COLUMNS, write_verification_cost_csv, "m3.csv"),
        (INTERRUPTION_COLUMNS, write_interruptions_csv, "m4.csv"),
    ):
        out = tmp_path / fname
        writer([], out)
        assert out.read_text(encoding="utf-8") == ",".join(cols) + "\n"

    with pytest.raises(TypeError, match="UnnecessaryVerificationRow"):
        write_unnecessary_verification_csv(["bad"], tmp_path / "x.csv")  # type: ignore[list-item]
    with pytest.raises(TypeError, match="VerificationCostRow"):
        write_verification_cost_csv(["bad"], tmp_path / "x.csv")  # type: ignore[list-item]
    with pytest.raises(TypeError, match="InterruptionRow"):
        write_interruptions_csv(["bad"], tmp_path / "x.csv")  # type: ignore[list-item]
    with pytest.raises(ValueError, match="precision"):
        write_verification_cost_csv([], tmp_path / "x.csv", precision=-1)
    with pytest.raises(ValueError, match="rate_precision"):
        write_unnecessary_verification_csv([], tmp_path / "x.csv", rate_precision=True)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="rate_precision"):
        write_interruptions_csv([], tmp_path / "x.csv", rate_precision=-2)

    assert UnnecessaryVerificationRow.__dataclass_params__.frozen is True  # type: ignore[attr-defined]
    assert VerificationCostRow.__dataclass_params__.frozen is True  # type: ignore[attr-defined]
    assert InterruptionRow.__dataclass_params__.frozen is True  # type: ignore[attr-defined]


def test_no_combined_score_column_exists_anywhere():
    all_columns = (
        *STALE_USE_COLUMNS,
        *UNNECESSARY_VERIFICATION_COLUMNS,
        *VERIFICATION_COST_COLUMNS,
        *INTERRUPTION_COLUMNS,
    )
    for col in all_columns:
        lower = col.lower()
        assert "score" not in lower, col
        assert "composite" not in lower, col
        assert "weighted" not in lower, col
