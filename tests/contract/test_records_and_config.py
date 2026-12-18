"""I-4 event/episode records and I-5 ``RunConfig``."""

from __future__ import annotations

import dataclasses
import json
import tomllib

import pytest

from contract.reference_parse import SYNTHETIC_SCENARIO, load_reference
from recheckbench.core.config import (
    DEFAULT_ACCURACIES,
    DEFAULT_RESPONSE_PROBABILITIES,
    PolicySpec,
    RunConfig,
    UserConfig,
    UserGrid,
)
from recheckbench.core.enums import ProbeStatus, ProbeType
from recheckbench.core.errors import ContractError
from recheckbench.core.params import canonical_params, freeze_params
from recheckbench.core.policy_api import Resolution
from recheckbench.core.records import (
    EPISODE_COLUMNS,
    EPISODE_KEY_COLUMNS,
    EVENT_COLUMNS,
    EVENTS_TABLE_COLUMNS,
    SUMMARY_COLUMNS,
    EpisodeRecord,
    EpisodeTrace,
    EventKind,
    EventRecord,
    EventSummary,
)
from recheckbench.core.scenario import Category, VerificationType

# ------------------------------------------------------------------------ events


def probe_age(seq=0, value=90, cost=0.0):
    return EventRecord(
        seq=seq, kind=EventKind.PROBE, probe_type=ProbeType.AGE, age_value=value, modeled_cost=cost
    )


def probe_hash(seq=0, status=ProbeStatus.CHANGED, cost=0.1):
    return EventRecord(
        seq=seq,
        kind=EventKind.PROBE,
        probe_type=ProbeType.HASH_RAW,
        probe_status=status,
        modeled_cost=cost,
    )


def verify(seq=0, answer=True, cost=5.0, kind=VerificationType.REREAD_REGION):
    return EventRecord(
        seq=seq,
        kind=EventKind.VERIFY,
        verification_type=kind,
        returned_still_valid=answer,
        modeled_cost=cost,
    )


def ask(seq=0, answered=True, says_valid=True):
    return EventRecord(
        seq=seq,
        kind=EventKind.ASK,
        user_answered=answered,
        user_says_valid=says_valid if answered else None,
        modeled_cost=0.0,
    )


def test_each_event_kind_constructs():
    assert probe_age().probe_type is ProbeType.AGE
    assert probe_hash().probe_status is ProbeStatus.CHANGED
    assert verify().returned_still_valid is True
    assert ask().user_says_valid is True
    assert ask(answered=False).user_says_valid is None


@pytest.mark.parametrize(
    "build",
    [
        lambda: EventRecord(seq=0, kind=EventKind.PROBE, modeled_cost=0),  # no probe type
        lambda: EventRecord(seq=0, kind=EventKind.PROBE, probe_type=ProbeType.AGE, modeled_cost=0),
        lambda: EventRecord(
            seq=0, kind=EventKind.PROBE, probe_type=ProbeType.HASH_RAW, modeled_cost=0
        ),  # no status
        lambda: EventRecord(  # a hash probe must not carry an age
            seq=0,
            kind=EventKind.PROBE,
            probe_type=ProbeType.HASH_RAW,
            probe_status=ProbeStatus.CHANGED,
            age_value=1,
            modeled_cost=0,
        ),
        lambda: EventRecord(seq=0, kind=EventKind.VERIFY, modeled_cost=1),
        lambda: EventRecord(  # a verification must not carry a probe type
            seq=0,
            kind=EventKind.VERIFY,
            verification_type=VerificationType.RUN_TESTS,
            returned_still_valid=True,
            probe_type=ProbeType.AGE,
            modeled_cost=1,
        ),
        lambda: EventRecord(seq=0, kind=EventKind.ASK, modeled_cost=0),
        lambda: EventRecord(seq=0, kind=EventKind.ASK, user_answered=True, modeled_cost=0),
        lambda: EventRecord(
            seq=0, kind=EventKind.ASK, user_answered=False, user_says_valid=True, modeled_cost=0
        ),
        lambda: EventRecord(  # questions are counted, not costed
            seq=0, kind=EventKind.ASK, user_answered=True, user_says_valid=True, modeled_cost=1
        ),
        lambda: probe_age(seq=-1),
        lambda: probe_age(cost=-1),
        lambda: probe_age(cost=float("nan")),
        lambda: EventRecord(seq=0, kind="probe", modeled_cost=0),
    ],
)
def test_invalid_events_are_rejected(build):
    with pytest.raises(ContractError):
        build()


def test_event_is_immutable_and_has_stable_columns():
    event = verify()
    with pytest.raises(dataclasses.FrozenInstanceError):
        event.seq = 5
    assert EVENT_COLUMNS == tuple(f.name for f in dataclasses.fields(EventRecord))
    row = event.to_row()
    assert list(row) == list(EVENT_COLUMNS)
    assert row["kind"] == "verify"
    assert row["verification_type"] == "reread_region"
    assert row["probe_type"] is None  # unset stays None (blank in CSV)


# ------------------------------------------------------------------------- traces

USER = UserConfig(response_p=0.75, accuracy=0.8)


def make_trace(events, *, use_stored=True, user=USER, scenario_id="S-900", params=None):
    return EpisodeTrace(
        policy="test_policy",
        policy_params=freeze_params(params or {"limit": 30}),
        scenario_id=scenario_id,
        replicate=0,
        resolution=Resolution(use_stored=use_stored),
        events=tuple(events),
        user=user,
    )


def test_trace_requires_events_in_call_order():
    assert make_trace([probe_age(0), verify(1)]).events[1].seq == 1
    with pytest.raises(ContractError, match="seq"):
        make_trace([probe_age(1), verify(0)])
    with pytest.raises(ContractError, match="seq"):
        make_trace([probe_age(0), verify(0)])


def test_trace_rejects_bad_members():
    with pytest.raises(ContractError):
        EpisodeTrace(
            policy="p",
            policy_params=(),
            scenario_id="S-900",
            replicate=0,
            resolution=True,
            events=(),
            user=USER,
        )
    with pytest.raises(ContractError):
        make_trace([], scenario_id="harmless-001")
    with pytest.raises(ContractError):
        make_trace([probe_age(0), "verify"])


def test_every_episode_has_a_user_because_ask_user_is_common_to_all_policies():
    with pytest.raises(ContractError, match="user"):
        make_trace([], user=None)
    with pytest.raises(TypeError):
        EpisodeTrace(  # no default: the field is required
            policy="p",
            policy_params=(),
            scenario_id="S-900",
            replicate=0,
            resolution=Resolution(use_stored=True),
            events=(),
        )


# ------------------------------------------------------------------- scoring record

EVENTS = [
    probe_age(0, cost=0.0),
    probe_hash(1, ProbeStatus.CHANGED, cost=0.2),
    ask(2, answered=True, says_valid=False),  # wrong: the fact is valid
    ask(3, answered=False),  # timeout
    ask(4, answered=True, says_valid=True),  # right
    verify(5, answer=True, cost=7.5),
    verify(6, answer=True, cost=7.5),
]


def finalize(events=EVENTS, **trace_options):
    loaded = load_reference(SYNTHETIC_SCENARIO)  # truth: still valid
    return EpisodeRecord.finalize(
        make_trace(events, **trace_options), loaded, run_id="run-1", fixtures_digest="digest-1"
    )


def test_finalize_attaches_hidden_metadata_and_truth_only_now():
    record = finalize()
    assert record.run_id == "run-1"
    assert record.policy == "test_policy"
    assert record.policy_params == '{"limit":30}'
    assert (record.user_response_p, record.user_accuracy) == (0.75, 0.8)
    assert record.scenario_id == "S-900"
    assert record.category is Category.HARMLESS_CHANGE
    assert record.source_group == "synthetic-contract"
    assert record.truth_still_valid is True
    assert record.resolution_use_stored is True
    assert record.fixtures_digest == "digest-1"
    assert record.schema_version == 1
    assert record.events == tuple(EVENTS)  # the canonical history travels with the record


def test_aggregates_are_derived_from_the_events():
    summary = finalize().summary
    assert (summary.n_probe_age, summary.n_probe_hash_raw) == (1, 1)
    assert summary.n_probe_version == 0
    assert summary.n_verify_reread_region == 2
    assert (summary.n_verify_check_dependency, summary.n_verify_run_tests) == (0, 0)
    assert summary.modeled_cost_probe == pytest.approx(0.2)
    assert summary.modeled_cost_verify == pytest.approx(15.0)
    assert (summary.asked, summary.answered, summary.timed_out) == (3, 2, 1)
    assert summary.user_answer_correct == 1  # incorrect answers = answered - correct = 1


def test_the_record_has_no_independent_count_fields():
    """Counts cannot disagree with the events: they are not stored, only derived."""
    stored = {f.name for f in dataclasses.fields(EpisodeRecord)}
    assert not (stored & set(SUMMARY_COLUMNS))
    assert "events" in stored
    assert {f.name for f in dataclasses.fields(EventSummary)} == set(SUMMARY_COLUMNS)


def test_summary_follows_the_events_when_they_change():
    record = finalize()
    shorter = dataclasses.replace(record, events=record.events[:5])
    assert shorter.summary.n_verify_reread_region == 0
    assert shorter.summary.asked == 3 and shorter.summary.modeled_cost_verify == 0
    assert shorter.to_row()["n_verify_reread_region"] == 0
    assert record.to_row()["n_verify_reread_region"] == 2


def test_summary_counts_a_policy_that_never_asks():
    summary = finalize([probe_age(0)]).summary
    assert (summary.asked, summary.answered, summary.timed_out, summary.user_answer_correct) == (
        0,
        0,
        0,
        0,
    )
    assert summary.modeled_cost_verify == 0


def test_user_answer_correctness_depends_on_the_truth():
    events = [ask(0, answered=True, says_valid=True)]
    right = EventSummary.from_events(events, truth_still_valid=True)
    wrong = EventSummary.from_events(events, truth_still_valid=False)
    assert (right.user_answer_correct, wrong.user_answer_correct) == (1, 0)


def test_finalize_rejects_a_trace_for_another_scenario():
    with pytest.raises(ContractError, match="scenario_id"):
        finalize([], scenario_id="S-901")


def test_finalize_rejects_a_verification_of_an_undeclared_type():
    with pytest.raises(ContractError, match="declared type"):
        finalize([verify(0, kind=VerificationType.RUN_TESTS)])


def test_a_verification_must_return_the_truth_tc02():
    with pytest.raises(ContractError, match="did not return the truth"):
        finalize([verify(0, answer=False)])  # S-900 is valid


def test_episode_columns_match_the_design_document_table():
    """doc 04, section 9.1."""
    design = {
        "run_id", "policy", "policy_params", "user_response_p", "user_accuracy", "replicate",
        "scenario_id", "category", "source_group", "truth_still_valid", "resolution_use_stored",
        "modeled_cost_probe", "modeled_cost_verify", "asked", "answered", "timed_out",
        "user_answer_correct", "fixtures_digest", "schema_version",
        "user_independent",  # derived; the one column beyond doc 04, section 9.1 (ADR R-7)
    } | {f"n_probe_{p.value}" for p in ProbeType} | {f"n_verify_{v.value}" for v in VerificationType}  # fmt: skip
    assert set(EPISODE_COLUMNS) == design
    assert len(set(EPISODE_COLUMNS)) == len(EPISODE_COLUMNS)


def test_row_columns_are_exactly_episode_columns_in_order():
    row = finalize().to_row()
    assert list(row) == list(EPISODE_COLUMNS)
    assert list(finalize([]).to_row()) == list(EPISODE_COLUMNS)


def test_episode_row_uses_plain_values_and_no_composite_score():
    row = finalize().to_row()
    assert row["category"] == "harmless_change" and type(row["category"]) is str
    assert row["asked"] == 3 and row["user_answer_correct"] == 1
    assert "events" not in row  # events go to their own table
    assert not any("score" in column for column in EPISODE_COLUMNS)  # AG-04
    json.dumps(row)  # serialisable as-is


def test_events_table_rows_carry_the_episode_key_in_call_order():
    record = finalize()
    rows = record.event_rows()
    assert [row["seq"] for row in rows] == list(range(len(EVENTS)))
    assert all(list(row) == list(EVENTS_TABLE_COLUMNS) for row in rows)
    assert set(EPISODE_KEY_COLUMNS) <= set(EPISODE_COLUMNS)
    assert {row["scenario_id"] for row in rows} == {"S-900"}
    assert rows[5]["kind"] == "verify" and rows[5]["returned_still_valid"] is True
    # Counting the events table reproduces the summary: it is the same history.
    assert sum(1 for row in rows if row["kind"] == "verify") == (
        record.summary.n_verify_reread_region
    )
    assert sum(1 for row in rows if row["kind"] == "ask") == record.summary.asked


def test_summary_columns_cover_every_probe_and_verification_type():
    for probe in ProbeType:  # adding a type must add a column
        assert f"n_probe_{probe.value}" in SUMMARY_COLUMNS
    for kind in VerificationType:
        assert f"n_verify_{kind.value}" in SUMMARY_COLUMNS


def test_episode_record_invariants():
    good = finalize()
    for change in (
        {"user_response_p": 1.5},
        {"category": "harmless_change"},
        {"truth_still_valid": 1},
        {"run_id": ""},
        {"events": ("verify",)},
        {"events": (probe_age(1),)},
        {"schema_version": 7},
    ):
        with pytest.raises(ContractError):
            dataclasses.replace(good, **change)
    with pytest.raises(dataclasses.FrozenInstanceError):
        good.category = Category.HARMFUL_DRIFT
    with pytest.raises(TypeError):
        dataclasses.replace(good, asked=5)  # no such field: counts are derived


# ----------------------------------------------------------------------- parameters


def test_canonical_params_is_stable_sorted_and_compact():
    assert canonical_params({}) == "{}"
    assert canonical_params({"b": 1, "a": 0.5, "c": True, "d": "x"}) == (
        '{"a":0.5,"b":1,"c":true,"d":"x"}'
    )
    assert canonical_params({"b": 1, "a": 2}) == canonical_params({"a": 2, "b": 1})
    assert canonical_params(freeze_params({"limit": 30})) == '{"limit":30}'
    assert canonical_params({"limit": 30}) != canonical_params({"limit": 30.5})


def test_params_are_frozen_sorted_pairs():
    frozen = freeze_params({"b": 1, "a": 2})
    assert frozen == (("a", 2), ("b", 1))
    assert isinstance(frozen, tuple)


@pytest.mark.parametrize(
    "bad",
    [
        {"a": None},
        {"a": [1]},
        {"a": {"b": 1}},
        {"a": float("nan")},
        {"a": float("inf")},
        {"": 1},
        {1: 1},
    ],
)
def test_params_reject_unsupported_values(bad):
    with pytest.raises(ContractError):
        freeze_params(bad)


# --------------------------------------------------------------------------- config


def make_config(**over):
    values = {
        "policies": (
            PolicySpec(name="always_trust"),
            PolicySpec(name="age_threshold", params=freeze_params({"limit": 30})),
            PolicySpec(name="ask_user", params=freeze_params({"limit": 30})),
        ),
        "master_seed": 20260107,
        "replicates": 5,
        "cost_model_file": "configs/cost_model.toml",
        "fixtures_path": "src/recheckbench/fixtures",
    }
    return RunConfig(**{**values, **over})


def test_run_config_constructs_with_prd_user_grid_by_default():
    config = make_config()
    assert config.user.response_probabilities == DEFAULT_RESPONSE_PROBABILITIES == (0.5, 0.75, 1.0)
    assert config.user.accuracies == DEFAULT_ACCURACIES == (0.6, 0.8, 1.0)
    cells = config.user.cells()
    assert len(cells) == 9
    assert cells[0] == UserConfig(response_p=0.5, accuracy=0.6)
    assert cells[-1] == UserConfig(response_p=1.0, accuracy=1.0)
    assert cells == config.user.cells()  # fixed order


def test_run_config_has_no_defaults_for_seed_and_replicates():
    fields = {f.name: f for f in dataclasses.fields(RunConfig)}
    for name in ("policies", "master_seed", "replicates", "cost_model_file", "fixtures_path"):
        assert fields[name].default is dataclasses.MISSING
        assert fields[name].default_factory is dataclasses.MISSING


def test_run_config_is_immutable():
    config = make_config()
    with pytest.raises(dataclasses.FrozenInstanceError):
        config.replicates = 9
    assert isinstance(config.policies, tuple)
    assert isinstance(config.policies[1].params, tuple)


def test_run_config_mapping_round_trip_through_json_and_toml():
    config = make_config(user=UserGrid(response_probabilities=(1.0,), accuracies=(0.6, 1.0)))
    mapping = config.to_mapping()
    assert RunConfig.from_mapping(mapping) == config
    assert RunConfig.from_mapping(json.loads(json.dumps(mapping))) == config

    toml_text = """
master_seed = 7
replicates = 3
cost_model_file = "configs/cost_model.toml"
fixtures_path = "fixtures"

[user]
response_probabilities = [0.5, 1.0]
accuracies = [1.0]

[[policies]]
name = "always_trust"

[[policies]]
name = "age_threshold"
params = { limit = 30 }

[[policies]]
name = "ask_user"
params = { limit = 30, fallback = "verify" }
"""
    parsed = RunConfig.from_mapping(tomllib.loads(toml_text))
    assert [spec.name for spec in parsed.policies] == ["always_trust", "age_threshold", "ask_user"]
    assert dict(parsed.policies[2].params) == {"fallback": "verify", "limit": 30}
    assert parsed.user.response_probabilities == (0.5, 1.0)
    assert RunConfig.from_mapping(parsed.to_mapping()) == parsed


@pytest.mark.parametrize(
    "change",
    [
        {"policies": ()},
        {"policies": (PolicySpec(name="a"), PolicySpec(name="a"))},  # duplicate operating point
        {"policies": ("always_trust",)},
        {"policies": "always_trust"},
        {"master_seed": -1},
        {"master_seed": 1.5},
        {"master_seed": True},
        {"replicates": 0},
        {"replicates": "5"},
        {"cost_model_file": ""},
        {"fixtures_path": None},
        {"user": {"response_probabilities": (0.5,)}},
        {"schema_version": 2},
    ],
)
def test_invalid_run_configs_are_rejected(change):
    with pytest.raises(ContractError):
        make_config(**change)


@pytest.mark.parametrize(
    "build",
    [
        lambda: UserConfig(response_p=1.1, accuracy=0.5),
        lambda: UserConfig(response_p=0.5, accuracy=-0.1),
        lambda: UserConfig(response_p="0.5", accuracy=0.5),
        lambda: UserGrid(response_probabilities=()),
        lambda: UserGrid(accuracies=(0.5, 0.5)),
        lambda: UserGrid(accuracies=(2.0,)),
        lambda: UserGrid(response_probabilities="0.5"),
        lambda: PolicySpec(name="Age Threshold"),
        lambda: PolicySpec(name=""),
        lambda: PolicySpec(name="p", params={"x": None}),
    ],
)
def test_invalid_user_and_policy_settings_are_rejected(build):
    with pytest.raises(ContractError):
        build()


def test_there_is_no_per_policy_user_setting():
    """Decision 7: ask_user() is common; the user simulation is global (RunConfig.user)."""
    assert {f.name for f in dataclasses.fields(PolicySpec)} == {"name", "params"}
    with pytest.raises(TypeError):
        PolicySpec(name="ask_user", uses_user=True)
    with pytest.raises(ContractError):
        RunConfig.from_mapping(
            {
                "policies": [{"name": "ask_user", "uses_user": True}],
                "master_seed": 1,
                "replicates": 1,
                "cost_model_file": "c",
                "fixtures_path": "f",
            }
        )
    assert "uses_user" not in make_config().to_mapping()["policies"][0]


def test_policy_spec_accepts_a_plain_mapping_and_freezes_it():
    spec = PolicySpec(name="age_threshold", params={"limit": 30, "a": 1})
    assert spec.params == (("a", 1), ("limit", 30))


@pytest.mark.parametrize(
    "mapping",
    [
        {},  # missing every required key
        {
            "policies": [],
            "master_seed": 1,
            "replicates": 1,
            "cost_model_file": "c",
            "fixtures_path": "f",
        },
        {
            "policies": [{"name": "p"}],
            "master_seed": 1,
            "replicates": 1,
            "cost_model_file": "c",
            "fixtures_path": "f",
            "typo_key": 1,
        },
        {
            "policies": [{"name": "p", "paramz": {}}],
            "master_seed": 1,
            "replicates": 1,
            "cost_model_file": "c",
            "fixtures_path": "f",
        },
        {
            "policies": [{"params": {}}],
            "master_seed": 1,
            "replicates": 1,
            "cost_model_file": "c",
            "fixtures_path": "f",
        },
        {
            "policies": "p",
            "master_seed": 1,
            "replicates": 1,
            "cost_model_file": "c",
            "fixtures_path": "f",
        },
        {
            "policies": [{"name": "p"}],
            "master_seed": 1,
            "replicates": 1,
            "cost_model_file": "c",
            "fixtures_path": "f",
            "user": {"response_probabilities": [0.5], "extra": 1},
        },
    ],
)
def test_from_mapping_rejects_unknown_missing_and_malformed_keys(mapping):
    with pytest.raises(ContractError):
        RunConfig.from_mapping(mapping)
