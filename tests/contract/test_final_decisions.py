"""Contract tests for the final decisions (ADR 0001, round 3).

Q-13 AST deferred, Q-12 four distinct statuses, age in completed 24-hour periods with
UTC timestamps, exact version comparison, exact TOML keys, deterministic costs, global
user simulation without double counting, and the dataset composition rules.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from contract.reference_parse import (
    SYNTHETIC_SCENARIO,
    check_scenario_keys,
    load_reference,
    parse_scenario,
    parse_truth,
    read_toml,
)
from contract.test_scenario_schema import (
    make_fact,
    make_meta,
    make_real_provenance,
    make_truth,
)
from recheckbench.core import enums, policy_api
from recheckbench.core._validation import check_toml_keys
from recheckbench.core.config import RunConfig, UserConfig
from recheckbench.core.constants import (
    SCENARIO_TOML_TABLES,
    SCENARIO_TOML_TOP,
    TRUTH_TOML_KEYS,
)
from recheckbench.core.enums import ProbeStatus, ProbeType
from recheckbench.core.errors import ContractError
from recheckbench.core.loaded import LoadedScenario
from recheckbench.core.policy_api import Resolution
from recheckbench.core.records import (
    EPISODE_COLUMNS,
    EpisodeRecord,
    EpisodeTrace,
    EventKind,
    EventRecord,
    distinct_observations,
)
from recheckbench.core.scenario import (
    Category,
    ObservedState,
    Provenance,
    ProvenanceKind,
    RecordedState,
    Scenario,
    ScenarioMeta,
    Snapshots,
    StoredFact,
    VerificationType,
    elapsed_days,
    version_signal,
)
from recheckbench.core.suite_rules import (
    PERMISSIVE_LICENSES,
    SuiteRules,
    check_suite,
    suite_violations,
)
from recheckbench.core.truth import Truth

# ----------------------------------------------------------- Q-13: the AST variant is deferred


def test_ast_hash_is_not_part_of_the_mvp_contract():
    assert {t.value for t in ProbeType} == {"age", "hash_raw", "version"}
    assert not hasattr(enums, "HashMode")
    assert not any("ast" in column for column in EPISODE_COLUMNS)
    assert not any("mode" in name for name in policy_api.POLICY_CONTEXT_METHODS)
    assert "mode" not in policy_api.PolicyContext.probe_content_hash.__code__.co_varnames


# ------------------------------------------------ Q-12: four statuses, never collapsed


def test_the_four_statuses_are_distinct_values():
    assert len({status.value for status in ProbeStatus}) == 4
    assert ProbeStatus.MISSING != ProbeStatus.UNCHANGED
    assert ProbeStatus.NOT_APPLICABLE != ProbeStatus.UNCHANGED
    assert ProbeStatus.MISSING != ProbeStatus.NOT_APPLICABLE


@pytest.mark.parametrize(
    ("recorded", "observed", "expected"),
    [
        ("1.0", "1.0", ProbeStatus.UNCHANGED),
        ("1.0", "1.0.0", ProbeStatus.CHANGED),  # no semantic (PEP 440) equivalence
        ("1.0", "1.0+local", ProbeStatus.CHANGED),  # a local build tag is a difference
        ("1.0", "1.0.1", ProbeStatus.CHANGED),
        ("v1", "V1", ProbeStatus.CHANGED),  # case-sensitive
        ("2.0", "1.9", ProbeStatus.CHANGED),  # no ordering: a downgrade is a change too
        ("1.0", None, ProbeStatus.MISSING),  # the package is gone
        (None, "1.0", ProbeStatus.NOT_APPLICABLE),  # nothing recorded to compare
        (None, None, ProbeStatus.NOT_APPLICABLE),
    ],
)
def test_version_comparison_is_exact_and_keeps_all_four_statuses(recorded, observed, expected):
    assert version_signal(recorded, observed) is expected


@pytest.mark.parametrize("bad", ["", " 1.0", "1.0 ", "1. 0", "1.0\n", "\t1.0", "v\u00e9", "x" * 65])
def test_versions_that_could_hide_a_difference_are_rejected_not_trimmed(bad):
    reason = "blank|printable ASCII"
    with pytest.raises(ContractError, match=reason):
        RecordedState(package="pkg", version=bad)
    with pytest.raises(ContractError, match=reason):
        ObservedState(elapsed_age_days=1, version=bad)
    with pytest.raises(ContractError):
        version_signal(bad, "1.0")


def test_a_missing_or_inapplicable_signal_is_never_reported_as_unchanged():
    for recorded, observed in ((None, None), (None, "1"), ("1", None)):
        assert version_signal(recorded, observed) is not ProbeStatus.UNCHANGED


# ----------------------------------- R-1: UTC timestamps and completed 24-hour periods

IST = timezone(timedelta(hours=5, minutes=30))
T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


def test_timestamps_are_normalised_to_utc():
    local = datetime(2026, 1, 1, 17, 30, tzinfo=IST)  # 12:00 UTC
    recorded = RecordedState(age_origin=local)
    observed = ObservedState(elapsed_age_days=0, observed_at=local)
    assert recorded.age_origin == T0 and recorded.age_origin.utcoffset() == timedelta(0)
    assert observed.observed_at is not None
    assert observed.observed_at.utcoffset() == timedelta(0)
    assert recorded.age_origin.tzinfo is UTC


def test_naive_timestamps_are_rejected():
    with pytest.raises(ContractError, match="UTC offset"):
        RecordedState(age_origin=datetime(2026, 1, 1, 12, 0))
    with pytest.raises(ContractError, match="UTC offset"):
        ObservedState(elapsed_age_days=0, observed_at=datetime(2026, 1, 1, 12, 0))


@pytest.mark.parametrize(
    ("delta", "days"),
    [
        (timedelta(0), 0),
        (timedelta(hours=23, minutes=59, seconds=59), 0),  # not yet a completed period
        (timedelta(hours=24), 1),
        (timedelta(hours=47, minutes=59), 1),
        (timedelta(hours=48), 2),
        (timedelta(days=90, seconds=1), 90),
    ],
)
def test_age_counts_completed_24_hour_periods(delta, days):
    assert elapsed_days(T0, T0 + delta) == days


def test_age_is_computed_in_absolute_time_whatever_the_offsets():
    start = datetime(2026, 1, 1, 23, 0, tzinfo=timezone(timedelta(hours=-8)))  # 07:00 UTC Jan 2
    end = datetime(2026, 1, 3, 6, 59, tzinfo=UTC)  # 23 h 59 min later in UTC
    assert elapsed_days(start, end) == 0  # calendar dates differ by days; elapsed time does not
    assert elapsed_days(start, end + timedelta(minutes=1)) == 1
    assert elapsed_days(end.astimezone(IST), (end + timedelta(days=2)).astimezone(IST)) == 2


def test_a_real_scenario_with_offset_timestamps_checks_the_normalised_age():
    t0 = datetime(2026, 1, 1, 17, 30, tzinfo=IST)  # 12:00 UTC
    t1 = datetime(2026, 1, 11, 4, 0, tzinfo=timezone(timedelta(hours=-8)))  # 12:00 UTC Jan 11
    scenario = Scenario(
        schema_version=1,
        meta=make_meta(),
        fact=make_fact(),
        recorded=RecordedState(age_origin=t0),
        observed=ObservedState(elapsed_age_days=10, observed_at=t1),
        provenance=make_real_provenance(),
    )
    assert scenario.observed.elapsed_age_days == 10
    with pytest.raises(ContractError, match="timestamps give 10"):
        dataclasses.replace(scenario, observed=ObservedState(elapsed_age_days=9, observed_at=t1))


# ------------------------------------------------- exact TOML keys, structured provenance


def test_documented_key_sets_equal_the_dataclass_fields():
    def names(cls: type) -> set[str]:
        return {f.name for f in dataclasses.fields(cls)}

    def keys(spec) -> set[str]:
        return {*spec.required, *spec.optional}

    assert keys(TRUTH_TOML_KEYS) == names(Truth)
    assert keys(SCENARIO_TOML_TABLES["meta"]) == names(ScenarioMeta)
    assert keys(SCENARIO_TOML_TABLES["fact"]) == names(StoredFact)
    assert keys(SCENARIO_TOML_TABLES["provenance"]) == names(Provenance)
    assert keys(SCENARIO_TOML_TABLES["observed"]) == names(ObservedState)
    assert keys(SCENARIO_TOML_TABLES["recorded"]) == names(RecordedState)
    assert keys(SCENARIO_TOML_TOP) == {"schema_version", *SCENARIO_TOML_TABLES} - {
        "recorded.anchor"
    }


def test_truth_toml_has_exactly_the_documented_keys():
    assert TRUTH_TOML_KEYS.required == (
        "schema_version",
        "scenario_id",
        "still_valid",
        "rationale",
        "method",
        "review_status",
    )
    assert TRUTH_TOML_KEYS.optional == ("evidence_refs", "verified_by")
    data = read_toml(SYNTHETIC_SCENARIO / "truth.toml")
    assert set(data) <= {*TRUTH_TOML_KEYS.required, *TRUTH_TOML_KEYS.optional}
    parse_truth(data)


def test_undocumented_or_missing_keys_are_contract_errors():
    truth = read_toml(SYNTHETIC_SCENARIO / "truth.toml")
    with pytest.raises(ContractError, match=r"truth\.toml: unknown key\(s\) category"):
        parse_truth({**truth, "category": "harmless_change"})
    without_rationale = {k: v for k, v in truth.items() if k != "rationale"}
    with pytest.raises(ContractError, match="missing required key"):
        parse_truth(without_rationale)

    scenario = read_toml(SYNTHETIC_SCENARIO / "scenario.toml")
    check_scenario_keys(scenario)
    for table, extra in (
        ("provenance", {"owner": "x"}),
        ("meta", {"difficulty": "hard"}),
        ("recorded", {"hash": "abc"}),
        ("observed", {"signal": 1}),
        ("fact", {"verification_type": "run_tests"}),  # moved to meta (decision 4)
    ):
        broken = {**scenario, table: {**scenario[table], **extra}}
        with pytest.raises(ContractError, match=rf"{table}: unknown key"):
            parse_scenario(broken)
    with pytest.raises(ContractError, match="scenario.toml: unknown key"):
        parse_scenario({**scenario, "extra": {}})
    with pytest.raises(ContractError, match=r"recorded\.anchor"):
        parse_scenario({**scenario, "recorded": {"anchor": {"region": "x"}}})


def test_check_toml_keys_reports_both_directions():
    check_toml_keys("t", {"a": 1}, required=("a",), optional=("b",))
    with pytest.raises(ContractError, match="unknown key"):
        check_toml_keys("t", {"a": 1, "z": 2}, required=("a",), optional=())
    with pytest.raises(ContractError, match="missing required"):
        check_toml_keys("t", {}, required=("a",), optional=())


def test_provenance_is_structured_by_kind():
    # A real source needs every source field; "note" is its only optional field.
    assert make_real_provenance().note is None
    assert make_real_provenance(note="free text").note == "free text"
    with pytest.raises(ContractError, match="requires license_spdx"):
        make_real_provenance(license_spdx=None)
    with pytest.raises(TypeError):
        make_real_provenance(vendor="x")  # no free-form fields
    # A synthetic example forbids every source field and requires the note.
    synthetic = load_reference(SYNTHETIC_SCENARIO).scenario.provenance
    with pytest.raises(ContractError, match="must not set"):
        dataclasses.replace(synthetic, license_spdx="MIT")


# ----------------------------------------------- D-08: deterministic modelled costs (ms)


def _ev(seq, kind=EventKind.PROBE, cost=0.0, **fields):
    return EventRecord(seq=seq, kind=kind, modeled_cost=cost, **fields)


def _verify(seq, cost=7.5, vtype=VerificationType.REREAD_REGION, answer=True):
    return _ev(seq, EventKind.VERIFY, cost, verification_type=vtype, returned_still_valid=answer)


def _ask(seq, answered=True, says_valid=True):
    return _ev(
        seq,
        EventKind.ASK,
        0.0,
        user_answered=answered,
        user_says_valid=says_valid if answered else None,
    )


def _age(seq, days=90):
    return _ev(seq, EventKind.PROBE, 0.0, probe_type=ProbeType.AGE, age_value=days)


def _finalize(events, *, user=(0.75, 0.8), policy="p", replicate=0, run_id="run-1"):
    loaded = load_reference(SYNTHETIC_SCENARIO)
    trace = EpisodeTrace(
        policy=policy,
        policy_params={},
        scenario_id="S-900",
        replicate=replicate,
        resolution=Resolution(use_stored=True),
        events=tuple(events),
        user=UserConfig(response_p=user[0], accuracy=user[1]),
    )
    return EpisodeRecord.finalize(trace, loaded, run_id=run_id, fixtures_digest="d")


def test_modelled_cost_is_a_constant_of_the_event_type_within_an_episode():
    assert _finalize([_verify(0, 7.5), _verify(1, 7.5)]).summary.modeled_cost_verify == 15.0
    with pytest.raises(ContractError, match="modeled cost differs within a type"):
        _finalize([_verify(0, 7.5), _verify(1, 9.0)])
    probe = {"probe_type": ProbeType.HASH_RAW, "probe_status": ProbeStatus.CHANGED}
    with pytest.raises(ContractError, match="modeled cost differs"):
        _finalize([_ev(0, cost=0.2, **probe), _ev(1, cost=0.3, **probe)])


def test_costs_are_finite_non_negative_milliseconds():
    for bad in (-1.0, float("nan"), float("inf")):
        with pytest.raises(ContractError):
            _verify(0, bad)


def test_same_events_give_identical_summaries_and_rows():
    events = [_age(0), _verify(1)]
    assert _finalize(events).to_row() == _finalize(events).to_row()


def test_verification_events_preserve_their_type_for_cost_analysis():
    record = _finalize([_age(0), _verify(1, 7.5), _verify(2, 7.5)])
    rows = [row for row in record.event_rows() if row["kind"] == "verify"]
    assert {row["verification_type"] for row in rows} == {"reread_region"}
    assert [row["modeled_cost"] for row in rows] == [7.5, 7.5]
    by_type = record.verification_cost_by_type()
    assert set(by_type) == set(VerificationType)  # every type has an entry
    assert by_type[VerificationType.REREAD_REGION] == 15.0
    assert by_type[VerificationType.RUN_TESTS] == 0.0
    assert sum(by_type.values()) == record.summary.modeled_cost_verify
    with pytest.raises(ContractError):
        _ev(0, EventKind.VERIFY, 7.5, returned_still_valid=True)  # type is mandatory


# ----------------------- R-7: user-independent episodes are never counted once per cell

GRID = [(p, a) for p in (0.5, 0.75, 1.0) for a in (0.6, 0.8, 1.0)]


def test_an_episode_without_a_question_is_user_independent():
    assert _finalize([_age(0), _verify(1)]).user_independent is True
    assert _finalize([_age(0), _ask(1), _verify(2)]).user_independent is False
    assert _finalize([]).to_row()["user_independent"] is True
    assert "user_independent" in EPISODE_COLUMNS


def test_a_policy_that_never_asks_is_counted_once_across_the_user_grid():
    episodes = [_finalize([_age(0)], user=cell) for cell in GRID]
    assert len(episodes) == 9
    assert len(distinct_observations(episodes)) == 1


def test_episodes_that_asked_are_kept_in_every_cell():
    episodes = [_finalize([_age(0), _ask(1)], user=cell) for cell in GRID]
    assert len(distinct_observations(episodes)) == 9


def test_independence_is_judged_per_scenario_replicate_and_policy():
    episodes = []
    for replicate in range(3):
        for policy in ("a", "b"):
            episodes += [
                _finalize([_age(0)], user=cell, policy=policy, replicate=replicate) for cell in GRID
            ]
    assert len(distinct_observations(episodes)) == 6  # 3 replicates x 2 policies, once each
    assert [r.policy for r in distinct_observations(episodes)][:2] == ["a", "b"]


def test_per_cell_tables_can_still_use_every_row():
    episodes = [_finalize([_age(0)], user=cell) for cell in GRID]
    assert {(e.user_response_p, e.user_accuracy) for e in episodes} == set(GRID)
    assert len(distinct_observations(episodes[:1])) == 1


def test_user_independent_episodes_that_differ_between_cells_are_an_error():
    first = _finalize([_age(0)], user=GRID[0])
    other = _finalize([_age(0), _verify(1)], user=GRID[1])
    with pytest.raises(ContractError, match="differ across user settings"):
        distinct_observations([first, other])


def test_asking_must_not_depend_on_the_user_cell():
    asked = _finalize([_age(0), _ask(1)], user=GRID[0])
    silent = _finalize([_age(0)], user=GRID[1])
    with pytest.raises(ContractError, match="asking must not depend"):
        distinct_observations([asked, silent])


# ------------------------------------------- Q-07/Q-08: explicit seed and replicate count


def test_every_run_states_its_master_seed_and_replicate_count():
    base = {
        "policies": [{"name": "always_trust"}, {"name": "age", "params": {"limit": 30}}],
        "cost_model_file": "c.toml",
        "fixtures_path": "f",
    }
    for missing in ("master_seed", "replicates"):
        mapping = {**base, "master_seed": 1, "replicates": 1}
        del mapping[missing]
        with pytest.raises(ContractError, match=missing):
            RunConfig.from_mapping(mapping)
    config = RunConfig.from_mapping({**base, "master_seed": 0, "replicates": 1})
    assert (config.master_seed, config.replicates) == (0, 1)
    assert [p.name for p in config.policies] == ["always_trust", "age"]  # sweep = separate entries


# ----------------------------------------------- dataset composition (suite rules)

LICENSES = sorted(PERMISSIVE_LICENSES)
_CATEGORY_CYCLE = list(Category)


def _loaded(number, category, valid, group, licence="MIT"):
    scenario_id = f"S-{number:03d}"
    scenario = Scenario(
        schema_version=1,
        meta=make_meta(scenario_id=scenario_id, category=category, source_group=group),
        fact=make_fact(),
        recorded=RecordedState(age_origin=datetime(2026, 1, 1, tzinfo=UTC)),
        observed=ObservedState(elapsed_age_days=10, observed_at=datetime(2026, 1, 11, tzinfo=UTC)),
        provenance=make_real_provenance(license_spdx=licence),
    )
    truth = make_truth(scenario_id=scenario_id, still_valid=valid)
    return LoadedScenario(scenario=scenario, snapshots=Snapshots(before=(), after=()), truth=truth)


def _truth_for(category, index):
    if category is Category.HARMFUL_DRIFT:
        return False
    if category in (Category.HARMLESS_CHANGE, Category.UNCHANGED_CONTROL):
        return True
    return index % 2 == 0  # bump and conflict: both outcomes


def make_suite(count=40, groups=14, **over):
    """A compliant suite: categories rotate, groups rotate, licences rotate."""
    suite = []
    for i in range(count):
        category = _CATEGORY_CYCLE[i % len(_CATEGORY_CYCLE)]
        suite.append(
            _loaded(
                i + 1,
                category,
                _truth_for(category, i // len(_CATEGORY_CYCLE)),
                f"group-{i % groups:02d}",
                LICENSES[i % len(LICENSES)],
            )
        )
    return suite


def test_a_compliant_suite_passes():
    suite = make_suite()
    assert suite_violations(suite) == []
    check_suite(suite)


def _regroup(item, group):
    meta = item.scenario.meta
    return _loaded(
        int(meta.scenario_id[2:]), meta.category, item.truth.still_valid, group,
        item.scenario.provenance.license_spdx,
    )  # fmt: skip


def test_at_most_four_scenarios_per_package():
    suite = make_suite(count=40, groups=13)
    for count in (4, 5):
        crowded = [_regroup(item, "crowded") if i < count else item for i, item in enumerate(suite)]
        problems = [p for p in suite_violations(crowded) if "'crowded'" in p]
        assert bool(problems) is (count > 4), count
        assert all("at most 4" in p for p in problems)


def test_at_least_twelve_distinct_packages():
    problems = suite_violations(make_suite(count=40, groups=11))
    assert any("11 source groups, at least 12" in p for p in problems)
    assert not any("source groups" in p for p in suite_violations(make_suite(groups=12)))


def test_only_permissive_licences_are_accepted():
    suite = make_suite()
    suite[3] = _loaded(4, Category.UNCHANGED_CONTROL, True, "group-03", licence="GPL-3.0-only")
    problems = suite_violations(suite)
    assert any("S-004" in p and "GPL-3.0-only" in p for p in problems)
    for licence in ("MIT OR Apache-2.0", "mit", "", "Apache-2.0+"):
        bad = make_suite()
        bad[3] = _loaded(4, Category.UNCHANGED_CONTROL, True, "group-03", licence=licence or "x")
        assert any("S-004" in p and "allow-list" in p for p in suite_violations(bad)), licence


def test_package_bump_and_conflict_need_both_truth_outcomes():
    suite = make_suite()
    only_valid = [
        _loaded(int(s.scenario.meta.scenario_id[2:]), s.scenario.meta.category, True,
                s.scenario.meta.source_group)
        if s.scenario.meta.category is Category.PACKAGE_BUMP
        else s
        for s in suite
    ]  # fmt: skip
    problems = suite_violations(only_valid)
    assert any("package_bump must contain both truth outcomes" in p for p in problems)
    assert not any("conflicting_signals" in p for p in problems)
    only_stale = [
        _loaded(int(s.scenario.meta.scenario_id[2:]), s.scenario.meta.category, False,
                s.scenario.meta.source_group)
        if s.scenario.meta.category is Category.CONFLICTING_SIGNALS
        else s
        for s in suite
    ]  # fmt: skip
    assert any(
        "conflicting_signals must contain both truth outcomes" in p
        for p in suite_violations(only_stale)
    )


def test_category_truth_alignment_and_coverage():
    suite = make_suite()
    wrong = suite[:]
    wrong[0] = _loaded(1, Category.HARMFUL_DRIFT, True, "group-00")  # drift cannot be valid
    assert any("harmful_drift must contain only stale" in p for p in suite_violations(wrong))
    missing_control = [
        s for s in suite if s.scenario.meta.category is not Category.UNCHANGED_CONTROL
    ]
    assert any("unchanged_control has no scenario" in p for p in suite_violations(missing_control))


def test_suite_size_is_forty_to_forty_eight():
    assert any("expected 40-48" in p for p in suite_violations(make_suite(count=39)))
    assert any("expected 40-48" in p for p in suite_violations(make_suite(count=49, groups=13)))
    assert not any("expected" in p for p in suite_violations(make_suite(count=48, groups=13)))
    small = SuiteRules(min_total=10, max_total=12, min_groups=2, max_per_group=4)
    assert suite_violations(make_suite(count=10, groups=5), small) == []


def test_synthetic_scenarios_are_never_part_of_a_suite():
    synthetic = load_reference(SYNTHETIC_SCENARIO)
    problems = suite_violations([*make_suite(), synthetic])
    assert any("S-900" in p and "synthetic" in p for p in problems)


def test_check_suite_raises_with_every_problem_listed():
    with pytest.raises(ContractError, match="suite rules violated") as caught:
        check_suite(make_suite(count=39, groups=11))
    assert "expected 40-48" in str(caught.value) and "11 source groups" in str(caught.value)


def test_duplicate_scenario_ids_are_reported():
    suite = make_suite()
    suite.append(suite[0])
    assert any("S-001: duplicate" in p for p in suite_violations(suite))


def test_the_fixture_tree_has_no_synthetic_copy():
    release = Path(__file__).parents[2] / "src" / "recheckbench" / "fixtures"
    assert not any(path.name.startswith("S-9") for path in release.rglob("*") if path.is_dir())


# ------------------------------------------------ round 3: documented rules are exact

RULES_DOC = (
    Path(__file__).parents[2] / "docs" / "contracts" / "policy-and-metric-rules.md"
).read_text(encoding="utf-8")


def ask_action(a: str, h: str, v: str) -> str:
    """Test-only reference of the documented Ask-the-User table (member C writes the policy)."""
    applicable = [signal for signal in (a, h, v) if signal != "n/a"]
    if all(signal == "clean" for signal in applicable):
        return "trust"
    if all(signal == "dirty" for signal in applicable):
        return "verify"
    return "ask_user"


def _doc_ask_rows() -> list[tuple[str, str, str, str]]:
    section = RULES_DOC.split("All 18 combinations:", 1)[1].split("**Step 3", 1)[0]
    rows = [
        tuple(cell.strip() for cell in line.strip("|").split("|"))
        for line in section.splitlines()
        if line.startswith("|") and not line.startswith(("| A ", "|---"))
    ]
    return [(r[0], r[1], r[2], r[3]) for r in rows]


def test_the_documented_ask_table_covers_all_18_combinations_and_follows_the_rule():
    rows = _doc_ask_rows()
    assert len(rows) == 18 and len({row[:3] for row in rows}) == 18
    for a, h, v, action in rows:
        assert ask_action(a, h, v) == action, (a, h, v)


def test_not_applicable_is_left_out_and_missing_is_dirty_in_the_ask_rule():
    def classify(status: ProbeStatus) -> str:
        return {
            ProbeStatus.UNCHANGED: "clean",
            ProbeStatus.CHANGED: "dirty",
            ProbeStatus.MISSING: "dirty",
            ProbeStatus.NOT_APPLICABLE: "n/a",
        }[status]

    assert len({classify(s) for s in ProbeStatus}) == 3  # four statuses, three roles
    assert classify(ProbeStatus.MISSING) != classify(ProbeStatus.UNCHANGED)
    assert classify(ProbeStatus.NOT_APPLICABLE) not in ("clean", "dirty")
    # A signal that is not applicable can neither create nor hide a disagreement.
    assert ask_action("clean", "n/a", "n/a") == "trust"
    assert ask_action("dirty", "n/a", "n/a") == "verify"  # age alone: never asks
    assert ask_action("clean", "dirty", "n/a") == "ask_user"
    assert ask_action("dirty", "clean", "n/a") == "ask_user"
    assert ask_action("dirty", "dirty", "n/a") == "verify"
    assert "never clean and never\nleft out" in RULES_DOC


def test_every_policy_has_a_documented_no_signal_fallback():
    section = RULES_DOC.split("## 3. Explicit fallback", 1)[1].split("## 4.", 1)[0]
    for policy in ("Always Trust", "Content Hash (raw)", "Installed Version"):
        assert f"| {policy} |" in section
    assert "Age Threshold has no `not_applicable` case" in section
    assert "no-signal fallback" in section
    assert "not a belief that the fact is valid" in section


# Worked metric example of the rules document, section 6. Test-only arithmetic (member D
# writes the real metrics); it proves the documented numbers follow the documented formulas.
EXAMPLE = [  # (truth_still_valid, use_stored, verify_calls)
    (False, False, 1),
    (False, True, 0),
    (False, False, 1),
    (True, True, 0),
    (True, True, 1),
    (True, True, 1),
    (True, True, 0),
    (True, True, 0),
]


def test_worked_metric_example_matches_the_documented_numbers():
    stale = [e for e in EXAMPLE if not e[0]]
    valid = [e for e in EXAMPLE if e[0]]
    assert (sum(1 for e in stale if e[1]), len(stale)) == (1, 3)  # M1 numerator, denominator
    assert round(1 / 3, 4) == 0.3333 and 1 / len(EXAMPLE) == 0.125
    assert (sum(1 for e in valid if e[2] >= 1), len(valid)) == (2, 5)  # M2
    total_verifications = sum(e[2] for e in EXAMPLE)
    unnecessary = sum(e[2] for e in valid)
    assert (unnecessary, total_verifications) == (2, 4)
    probe_cost = 8 * 0.0 + 8 * 0.2
    verify_cost = total_verifications * 5.0
    assert round(probe_cost, 4) == 1.6 and verify_cost == 20.0  # M3
    assert round(probe_cost + verify_cost, 4) == 21.6
    assert round((probe_cost + verify_cost) / 8, 4) == 2.7
    asked, answered, correct = 3, 2, 1  # M4 example: correct, wrong, timeout, not asked
    assert (asked - answered, answered - correct) == (1, 1)
    assert (asked / 4, (answered - correct) / answered) == (0.75, 0.5)
    assert (1 / 3 + 2 / 3) / 2 == pytest.approx(0.5)
    assert (1 + 0) / (2 + 1) == pytest.approx(1 / 3)
    for text in ("0.3333", "0.1250", "0.4000", "0.5000", "21.6", "2.7", "0.75", "0.5000"):
        assert text in RULES_DOC


def test_the_example_is_expressible_with_the_record_types():
    """The example's rows can be built as records and summarised without a metric library."""
    verify_event = _verify(1, 5.0)
    probe_event = _age(0)
    record = _finalize([probe_event, verify_event])
    assert record.summary.n_verify_reread_region == 1
    assert record.summary.modeled_cost_verify == 5.0


# ----------------------------------------------------- S-1 licence notices, S-4 targets


def test_licence_notices_must_be_preserved_in_the_attribution():
    suite = make_suite()
    assert suite_violations(suite) == []
    bare = Provenance(
        kind=ProvenanceKind.REAL,
        authored_by="a",
        source_url="https://example.invalid/x",
        revision_before="r1",
        revision_after="r2",
        retrieved_on=suite[0].scenario.provenance.retrieved_on,
        license_spdx="MIT",
        attribution="see upstream",
    )
    item = suite[0]
    broken = LoadedScenario(
        scenario=dataclasses.replace(item.scenario, provenance=bare),
        snapshots=item.snapshots,
        truth=item.truth,
    )
    problems = suite_violations([broken, *suite[1:]])
    assert any("copyright" in p and "attribution" in p for p in problems)
    free = dataclasses.replace(bare, license_spdx="Unlicense")
    ok = LoadedScenario(
        scenario=dataclasses.replace(item.scenario, provenance=free),
        snapshots=item.snapshots,
        truth=item.truth,
    )
    assert not any("copyright" in p for p in suite_violations([ok, *suite[1:]]))


def test_the_licence_allow_list_is_the_documented_one():
    assert sorted(PERMISSIVE_LICENSES) == [
        "0BSD",
        "Apache-2.0",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "ISC",
        "MIT",
        "PSF-2.0",
        "Unlicense",
        "Zlib",
    ]


def test_preferred_shape_is_advisory_and_only_forty_to_forty_eight_is_binding():
    from recheckbench.core.suite_rules import suite_advisories

    rules = SuiteRules()
    assert (rules.preferred_total, rules.preferred_per_category) == (45, 9)
    assert (rules.min_total, rules.max_total) == (40, 48)
    suite = make_suite(count=45, groups=13)
    assert suite_violations(suite) == []
    assert suite_advisories(suite) == []  # 45 scenarios, nine in each of the five categories
    forty = make_suite(count=40, groups=13)
    assert suite_violations(forty) == []  # legal ...
    notes = suite_advisories(forty)  # ... but not the preferred shape
    assert any("40 scenarios, preferred 45" in n for n in notes)
    assert any("has 8 scenarios, preferred 9" in n for n in notes)
    check_suite(forty)  # advisories never raise
    assert any("expected 40-48" in p for p in suite_violations(make_suite(count=49, groups=13)))
    assert any("expected 40-48" in p for p in suite_violations(make_suite(count=39, groups=13)))


def test_forty_five_scenarios_need_at_least_twelve_packages():
    assert 11 * SuiteRules().max_per_group < SuiteRules().preferred_total  # 44 < 45
    assert 12 * SuiteRules().max_per_group >= SuiteRules().preferred_total  # 48 >= 45


def test_young_and_old_boundaries_are_documented_as_a_validator_rule_not_a_core_check():
    # Every scenario in make_suite has the same age (10 days): the core checks no ages.
    assert suite_violations(make_suite()) == []
    doc = (Path(__file__).parents[2] / "docs" / "contracts" / "scenario-schema.md").read_text(
        encoding="utf-8"
    )
    assert "young* is 30 days or fewer" in doc and "180 days or more" in doc
    assert "The core package does not check ages" in doc


def test_the_architecture_decision_is_accepted_and_frozen_with_nothing_open():
    root = Path(__file__).parents[2] / "docs"
    adr = (root / "adr" / "0001-scenario-schema-and-shared-contracts.md").read_text(
        encoding="utf-8"
    )
    assert "**ACCEPTED and FROZEN.**" in adr and "no decision is open" in adr
    assert "Still needs your explicit approval" not in adr
    for name in ("scenario-schema.md", "interfaces.md", "policy-and-metric-rules.md"):
        text = (root / "contracts" / name).read_text(encoding="utf-8")
        assert "ACCEPTED and FROZEN" in text, name
        assert "awaiting" not in text and "needs your explicit approval" not in text, name


# ------------------------------------------------------- R-8: no false collapsing


def test_user_grid_duplicates_collapse_but_scenarios_and_replicates_do_not():
    from recheckbench.core.config import UserConfig

    loaded = load_reference(SYNTHETIC_SCENARIO)
    other = dataclasses.replace(
        loaded,
        scenario=dataclasses.replace(
            loaded.scenario, meta=dataclasses.replace(loaded.scenario.meta, scenario_id="S-901")
        ),
        truth=dataclasses.replace(loaded.truth, scenario_id="S-901"),
    )

    def episode(item, replicate, cell):
        trace = EpisodeTrace(
            policy="p",
            policy_params={},
            scenario_id=item.scenario_id,
            replicate=replicate,
            resolution=Resolution(use_stored=True),
            events=(_age(0),),
            user=UserConfig(response_p=cell[0], accuracy=cell[1]),
        )
        return EpisodeRecord.finalize(trace, item, run_id="r", fixtures_digest="d")

    records = [
        episode(item, replicate, cell)
        for item in (loaded, other)
        for replicate in range(3)
        for cell in GRID
    ]
    assert len(records) == 54
    kept = distinct_observations(records)
    assert len(kept) == 6  # 2 scenarios x 3 replicates: the 9 grid cells collapse, nothing else
    assert {(r.scenario_id, r.replicate) for r in kept} == {
        (sid, rep) for sid in ("S-900", "S-901") for rep in range(3)
    }


# ---------------------------------------------------------- N-8: omitted means absent


def test_omitted_optional_keys_become_none():
    scenario = load_reference(SYNTHETIC_SCENARIO).scenario
    raw = read_toml(SYNTHETIC_SCENARIO / "scenario.toml")
    assert "package" not in raw["recorded"] and scenario.recorded.package is None
    assert "version" not in raw["recorded"] and scenario.recorded.version is None
    assert "observed_at" not in raw["observed"] and scenario.observed.observed_at is None
    assert "version" not in raw["observed"] and scenario.observed.version is None
    assert "source_url" not in raw["provenance"] and scenario.provenance.source_url is None
    truth = load_reference(SYNTHETIC_SCENARIO).truth
    assert truth.verified_by == ()  # list-valued optionals default to the empty tuple


def test_cost_model_file_is_owned_by_b_and_applied_by_c():
    docs = Path(__file__).parents[2] / "docs"
    interfaces = (docs / "contracts" / "interfaces.md").read_text(encoding="utf-8")
    adr = (docs / "adr" / "0001-scenario-schema-and-shared-contracts.md").read_text(
        encoding="utf-8"
    )
    assert "owned by member B" in interfaces and "applied by member C" in interfaces
    assert "configs/cost_model.toml" in interfaces
    assert "Doc 03 lists component C-03 as producer of I-6" in adr  # the conflict is recorded
