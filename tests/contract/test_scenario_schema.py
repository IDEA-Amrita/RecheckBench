"""I-1 contract: scenario/truth types, the synthetic fixture and byte preservation."""

from __future__ import annotations

import dataclasses
import shutil
import subprocess
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from contract.reference_parse import (
    SYNTHETIC_ROOT,
    SYNTHETIC_SCENARIO,
    load_reference,
    read_snapshots,
    read_toml,
)
from recheckbench.core.errors import ContractError
from recheckbench.core.loaded import LoadedScenario
from recheckbench.core.policy_api import Anchor, FactView
from recheckbench.core.scenario import (
    Category,
    FactKind,
    ObservedState,
    Provenance,
    ProvenanceKind,
    RecordedState,
    Scenario,
    ScenarioMeta,
    SnapshotFile,
    Snapshots,
    StoredFact,
    VerificationType,
    elapsed_days,
)
from recheckbench.core.truth import ReviewStatus, Truth

REPO_ROOT = Path(__file__).parents[2]


# --------------------------------------------------------------------------- builders


def make_meta(**over):
    values = {
        "scenario_id": "S-001",
        "category": Category.HARMLESS_CHANGE,
        "source_group": "some-group",
        "verification_type": VerificationType.REREAD_REGION,
    }
    return ScenarioMeta(**{**values, **over})


def make_fact(**over):
    values = {
        "text": "The default request timeout is 30 seconds.",
        "kind": FactKind.CONFIGURATION_VALUE,
    }
    return StoredFact(**{**values, **over})


def make_real_provenance(**over):
    values = {
        "kind": ProvenanceKind.REAL,
        "authored_by": "author",
        "source_url": "https://example.invalid/placeholder",
        "revision_before": "rev-a",
        "revision_after": "rev-b",
        "retrieved_on": date(2026, 1, 2),
        "license_spdx": "MIT",
        "attribution": "Copyright (c) 2026 Example Authors. MIT License.",
    }
    return Provenance(**{**values, **over})


T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
T1 = datetime(2026, 1, 11, 12, 0, tzinfo=UTC)


def make_scenario(**over):
    values = {
        "schema_version": 1,
        "meta": make_meta(),
        "fact": make_fact(),
        "recorded": RecordedState(age_origin=T0),
        "observed": ObservedState(elapsed_age_days=10, observed_at=T1),
        "provenance": make_real_provenance(),
    }
    return Scenario(**{**values, **over})


def make_truth(**over):
    values = {
        "schema_version": 1,
        "scenario_id": "S-001",
        "still_valid": True,
        "rationale": "why",
        "method": "how",
        "review_status": ReviewStatus.APPROVED,
    }
    return Truth(**{**values, **over})


# ------------------------------------------------------------------ synthetic fixture


def test_synthetic_fixture_loads_into_core_types():
    loaded = load_reference(SYNTHETIC_SCENARIO)
    scenario = loaded.scenario
    assert scenario.meta.scenario_id == "S-900"
    assert scenario.meta.category is Category.HARMLESS_CHANGE
    assert scenario.fact.text == "The default request timeout is 30 seconds."
    assert scenario.recorded.anchor == Anchor(path="config.py", region="whole file")
    assert scenario.observed.elapsed_age_days == 90
    assert scenario.fact.kind is FactKind.CONFIGURATION_VALUE
    assert scenario.meta.verification_type is VerificationType.REREAD_REGION
    assert (scenario.recorded.age_origin, scenario.observed.observed_at) == (None, None)
    assert loaded.truth.still_valid is True
    assert loaded.truth.scenario_id == scenario.meta.scenario_id


def test_synthetic_fixture_is_marked_synthetic_and_invents_no_provenance():
    provenance = load_reference(SYNTHETIC_SCENARIO).scenario.provenance
    assert provenance.kind is ProvenanceKind.SYNTHETIC
    for name in (
        "source_url",
        "revision_before",
        "revision_after",
        "retrieved_on",
        "license_spdx",
        "attribution",
    ):
        assert getattr(provenance, name) is None
    assert provenance.note and "no real repository" in provenance.note


def test_synthetic_scenario_id_is_opaque_and_in_reserved_range():
    loaded = load_reference(SYNTHETIC_SCENARIO)
    assert loaded.scenario_id == "S-900"
    # Neither the ID nor the directory names reveal category or truth.
    for hidden in ("harmless", "valid", "stale", "drift", "bump", "control"):
        assert hidden not in loaded.scenario_id.lower()
    assert SYNTHETIC_SCENARIO.name == loaded.scenario_id
    assert SYNTHETIC_SCENARIO.parent.name == loaded.scenario.meta.source_group


def test_synthetic_fixture_directory_layout():
    expected = {
        "scenario.toml",
        "truth.toml",
        "before/config.py",
        "after/config.py",
        "evidence/before-after.diff",
    }
    found = {p.relative_to(SYNTHETIC_SCENARIO).as_posix() for p in SYNTHETIC_SCENARIO.rglob("*")}
    assert expected <= found
    assert "S-900" not in {p.name for p in SYNTHETIC_ROOT.iterdir()}  # no flat IDs at the root


def test_truth_lives_in_its_own_file_not_in_scenario_toml():
    scenario_toml = read_toml(SYNTHETIC_SCENARIO / "scenario.toml")
    text = (SYNTHETIC_SCENARIO / "scenario.toml").read_text(encoding="utf-8")
    assert "still_valid" not in text
    assert "verified_by" not in text
    assert "review_status" not in text
    assert "truth" not in scenario_toml
    assert "still_valid" in read_toml(SYNTHETIC_SCENARIO / "truth.toml")


def test_synthetic_evidence_diff_matches_the_snapshots():
    import difflib

    before = (SYNTHETIC_SCENARIO / "before" / "config.py").read_bytes().decode().splitlines(True)
    after = (SYNTHETIC_SCENARIO / "after" / "config.py").read_bytes().decode().splitlines(True)
    expected = "".join(
        difflib.unified_diff(before, after, fromfile="before/config.py", tofile="after/config.py")
    )
    actual = (SYNTHETIC_SCENARIO / "evidence" / "before-after.diff").read_bytes().decode()
    assert actual == expected


def test_every_truth_evidence_ref_resolves():
    loaded = load_reference(SYNTHETIC_SCENARIO)
    assert loaded.truth.evidence_refs
    for ref in loaded.truth.evidence_refs:
        assert (SYNTHETIC_SCENARIO / ref).is_file()


# ------------------------------------------------------------ byte preservation (R-06)


def test_snapshots_are_read_as_exact_bytes():
    loaded = load_reference(SYNTHETIC_SCENARIO)
    before = {f.path: f.content for f in loaded.snapshots.before}
    after = {f.path: f.content for f in loaded.snapshots.after}
    assert before == {"config.py": b"DEFAULT_TIMEOUT_SECONDS = 30\n"}
    assert after == {"config.py": b'"""Request settings."""\n\nDEFAULT_TIMEOUT_SECONDS = 30\n'}
    assert all(isinstance(f.content, bytes) for f in loaded.snapshots.before)


def test_fixture_files_contain_no_carriage_returns():
    # If git ever converts line endings on checkout this fails (and so would raw hashes).
    for file in SYNTHETIC_ROOT.rglob("*"):
        if file.is_file():
            assert b"\r" not in file.read_bytes(), file


def test_crlf_snapshot_bytes_survive_unchanged(tmp_path):
    (tmp_path / "x.py").write_bytes(b"a = 1\r\nb = 2\r\n")
    (snapshot,) = read_snapshots(tmp_path)
    assert snapshot.content == b"a = 1\r\nb = 2\r\n"
    assert SnapshotFile(path="x.py", content=snapshot.content).content == snapshot.content


def test_gitattributes_disables_text_conversion_for_fixtures():
    text = (REPO_ROOT / ".gitattributes").read_text(encoding="utf-8")
    rules = [line for line in text.splitlines() if line and not line.startswith("#")]
    assert rules == ["src/recheckbench/fixtures/** -text", "tests/data/** -text"]


@pytest.mark.skipif(shutil.which("git") is None, reason="git not available")
def test_git_reports_text_unset_for_fixture_paths():
    paths = [
        "tests/data/synthetic_fixtures/scenarios/synthetic-contract/S-900/after/config.py",
        "src/recheckbench/fixtures/scenarios/group/S-001/before/a.py",
        "src/recheckbench/fixtures/manifest.json",
    ]
    out = subprocess.run(
        ["git", "check-attr", "text", "--", *paths],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    assert out.count("text: unset") == len(paths), out


def test_fixture_location_is_the_package_data_directory():
    """Decision D-04: one location, shipped in the wheel, with documented ownership."""
    import tomllib

    pyproject = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    setuptools = pyproject["tool"]["setuptools"]
    assert "fixtures/**/*" in setuptools["package-data"]["recheckbench"]
    assert setuptools["packages"]["find"]["namespaces"] is False  # data, not packages

    readme = (REPO_ROOT / "src" / "recheckbench" / "fixtures" / "README.md").read_text(
        encoding="utf-8"
    )
    for text in ("**B**", "**A**", "manifest.json", "never edit", "S-900"):
        assert text in readme
    assert not (REPO_ROOT / "fixtures").exists()  # no competing top-level location


# -------------------------------------------------------------------- construction


def test_valid_real_scenario_constructs():
    scenario = make_scenario()
    assert scenario.provenance.kind is ProvenanceKind.REAL
    assert make_truth().still_valid is True


def test_age_is_whole_days_only():
    assert ObservedState(elapsed_age_days=3).elapsed_age_days == 3
    for bad in (3.0, 3.5, "3", True, -1):
        with pytest.raises(ContractError):
            ObservedState(elapsed_age_days=bad)


# ---------------------------------------------------------------------- immutability

FROZEN_INSTANCES = [
    lambda: make_meta(),
    lambda: make_fact(),
    lambda: RecordedState(),
    lambda: ObservedState(elapsed_age_days=1),
    lambda: make_real_provenance(),
    lambda: make_scenario(),
    lambda: make_truth(),
    lambda: SnapshotFile(path="a", content=b""),
    lambda: Snapshots(),
    lambda: Anchor(path="a.py"),
]


@pytest.mark.parametrize("build", FROZEN_INSTANCES)
def test_records_are_frozen_and_slotted(build):
    instance = build()
    first_field = dataclasses.fields(instance)[0].name
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(instance, first_field, "changed")
    with pytest.raises((AttributeError, TypeError)):
        instance.brand_new_attribute = 1  # slots: no ad-hoc attributes


def test_loaded_scenario_is_frozen():
    loaded = load_reference(SYNTHETIC_SCENARIO)
    with pytest.raises(dataclasses.FrozenInstanceError):
        loaded.truth = make_truth(scenario_id="S-900")


def test_collections_are_immutable_tuples():
    truth = make_truth(evidence_refs=["evidence/a.diff"], verified_by=["x", "y"])
    assert isinstance(truth.evidence_refs, tuple)
    assert isinstance(truth.verified_by, tuple)
    snapshots = Snapshots(
        before=[SnapshotFile(path="b", content=b""), SnapshotFile(path="a", content=b"")]
    )
    assert isinstance(snapshots.before, tuple)
    assert [f.path for f in snapshots.before] == ["a", "b"]  # sorted: stable order


# --------------------------------------------------------------- required fields


@pytest.mark.parametrize(
    "cls",
    [ScenarioMeta, StoredFact, RecordedState, ObservedState, Provenance, Scenario, Truth, Anchor],
)
def test_constructors_are_keyword_only(cls):
    with pytest.raises(TypeError):
        cls("positional")


@pytest.mark.parametrize(
    ("cls", "missing"),
    [
        (ScenarioMeta, "scenario_id"),
        (ScenarioMeta, "category"),
        (ScenarioMeta, "source_group"),
        (StoredFact, "text"),
        (StoredFact, "kind"),
        (ScenarioMeta, "verification_type"),
        (ObservedState, "elapsed_age_days"),
        (Provenance, "kind"),
        (Provenance, "authored_by"),
        (Scenario, "meta"),
        (Scenario, "provenance"),
        (Truth, "still_valid"),
        (Truth, "rationale"),
        (Truth, "review_status"),
        (Truth, "scenario_id"),
    ],
)
def test_required_fields_have_no_default(cls, missing):
    field = next(f for f in dataclasses.fields(cls) if f.name == missing)
    assert field.default is dataclasses.MISSING
    assert field.default_factory is dataclasses.MISSING


def test_optional_fields_default_to_none_or_empty():
    meta = make_meta()
    assert meta.notes is None
    recorded = RecordedState()
    assert (recorded.age_origin, recorded.anchor, recorded.package, recorded.version) == (
        None,
        None,
        None,
        None,
    )
    assert ObservedState(elapsed_age_days=0).version is None
    truth = make_truth()
    assert truth.evidence_refs == () and truth.verified_by == ()


# --------------------------------------------------------------- type correctness


@pytest.mark.parametrize(
    "build",
    [
        lambda: make_meta(category="harmless_change"),  # str, not Category
        lambda: make_meta(scenario_id=17),
        lambda: make_meta(scenario_id="harmless-001"),  # not opaque
        lambda: make_meta(scenario_id="S-17"),
        lambda: make_meta(source_group="Has Spaces"),
        lambda: make_meta(source_group=""),
        lambda: make_meta(notes=5),
        lambda: make_fact(text="   "),
        lambda: make_fact(text=None),
        lambda: make_fact(kind="file_path"),
        lambda: make_meta(verification_type="run_tests"),
        lambda: RecordedState(age_origin="2026-01-01"),  # string, not a datetime
        lambda: RecordedState(age_origin=datetime(2026, 1, 1)),  # naive: no UTC offset
        lambda: RecordedState(anchor="config.py"),
        lambda: RecordedState(version="1.0"),  # version without package
        lambda: ObservedState(elapsed_age_days="10"),
        lambda: ObservedState(elapsed_age_days=1.5),
        lambda: ObservedState(elapsed_age_days=-1),
        lambda: ObservedState(elapsed_age_days=float("nan")),
        lambda: ObservedState(elapsed_age_days=1, observed_at=datetime(2026, 1, 1)),
        lambda: Anchor(path="../escape.py"),
        lambda: Anchor(path="/abs.py"),
        lambda: Anchor(path="C:/abs.py"),
        lambda: Anchor(path="a\\b.py"),
        lambda: Anchor(path="a//b.py"),
        lambda: Anchor(path=""),
        lambda: make_scenario(schema_version=2),
        lambda: make_scenario(schema_version="1"),
        lambda: make_scenario(schema_version=True),
        lambda: make_scenario(meta=make_fact()),
        lambda: make_scenario(
            observed=ObservedState(elapsed_age_days=10, observed_at=T1, version="2"),
        ),  # observed version without a recorded package
        lambda: make_truth(still_valid="yes"),
        lambda: make_truth(still_valid=1),
        lambda: make_truth(review_status="approved"),
        lambda: make_truth(rationale=" "),
        lambda: make_truth(method=""),
        lambda: make_truth(scenario_id="S-1"),
        lambda: make_truth(schema_version=9),
        lambda: make_truth(evidence_refs="evidence/a.diff"),  # bare str, not a sequence
        lambda: make_truth(evidence_refs=["notes/a.diff"]),  # outside evidence/
        lambda: make_truth(evidence_refs=["evidence/../a"]),
        lambda: make_truth(verified_by=["a", "a"]),
        lambda: make_truth(verified_by=[""]),
        lambda: SnapshotFile(path="a.py", content="text"),  # str, not bytes
        lambda: SnapshotFile(path="a.py", content=bytearray(b"x")),
        lambda: Snapshots(
            before=[SnapshotFile(path="a", content=b""), SnapshotFile(path="a", content=b"")]
        ),
        lambda: Snapshots(before=["a.py"]),
    ],
)
def test_wrong_types_and_values_are_rejected(build):
    with pytest.raises(ContractError):
        build()


def test_contract_error_is_a_value_error():
    assert issubclass(ContractError, ValueError)


# ------------------------------------------------------------------------ provenance


def test_real_provenance_requires_every_source_field():
    for name in (
        "source_url",
        "revision_before",
        "revision_after",
        "retrieved_on",
        "license_spdx",
        "attribution",
    ):
        with pytest.raises(ContractError, match=name):
            make_real_provenance(**{name: None})


def test_synthetic_provenance_rejects_any_source_field_and_requires_a_note():
    ok = Provenance(kind=ProvenanceKind.SYNTHETIC, authored_by="a", note="n")
    assert ok.source_url is None
    with pytest.raises(ContractError, match="must not set"):
        Provenance(kind=ProvenanceKind.SYNTHETIC, authored_by="a", note="n", license_spdx="MIT")
    with pytest.raises(ContractError, match="note"):
        Provenance(kind=ProvenanceKind.SYNTHETIC, authored_by="a")


def test_retrieval_date_must_be_a_date_not_a_datetime_or_string():
    with pytest.raises(ContractError):
        make_real_provenance(retrieved_on="2026-01-02")
    with pytest.raises(ContractError):
        make_real_provenance(retrieved_on=datetime(2026, 1, 2, 3, 4))


# -------------------------------------------------------- loaded scenario integrity


def test_loaded_scenario_requires_matching_ids():
    loaded = load_reference(SYNTHETIC_SCENARIO)
    with pytest.raises(ContractError, match="scenario_id"):
        LoadedScenario(
            scenario=loaded.scenario,
            snapshots=loaded.snapshots,
            truth=make_truth(scenario_id="S-901"),
        )


def test_loaded_scenario_requires_the_anchor_in_before():
    loaded = load_reference(SYNTHETIC_SCENARIO)
    with pytest.raises(ContractError, match="anchor"):
        LoadedScenario(scenario=loaded.scenario, snapshots=Snapshots(), truth=loaded.truth)


def test_missing_after_snapshot_is_representable():
    # The anchor file deleted at T1 is a legitimate "missing" case (not an error).
    loaded = load_reference(SYNTHETIC_SCENARIO)
    deleted = LoadedScenario(
        scenario=loaded.scenario,
        snapshots=Snapshots(before=loaded.snapshots.before, after=()),
        truth=loaded.truth,
    )
    assert deleted.snapshots.after == ()


def test_package_scenario_without_anchor_is_representable():
    scenario = make_scenario(
        recorded=RecordedState(age_origin=T0, package="pkg", version="1.0"),
        observed=ObservedState(elapsed_age_days=10, observed_at=T1, version="2.0"),
    )
    loaded = LoadedScenario(scenario=scenario, snapshots=Snapshots(), truth=make_truth())
    view = loaded.scenario.fact_view()
    assert isinstance(view, FactView)
    assert (view.anchor, view.package, view.recorded_version) == (None, "pkg", "1.0")


# ----------------------------------------------------- age: definition and consistency


def test_age_is_whole_elapsed_days_rounded_down():
    assert elapsed_days(T0, T0) == 0
    assert elapsed_days(T0, T0 + timedelta(hours=23, minutes=59)) == 0
    assert elapsed_days(T0, T0 + timedelta(days=1)) == 1
    assert elapsed_days(T0, T0 + timedelta(days=89, hours=23)) == 89
    assert elapsed_days(T0, T0 + timedelta(days=365, seconds=1)) == 365


def test_age_uses_absolute_time_so_utc_offsets_do_not_matter():
    plus_five = timezone(timedelta(hours=5, minutes=30))
    same_instant = T0.astimezone(plus_five)
    assert elapsed_days(same_instant, T1) == elapsed_days(T0, T1) == 10
    # 23:30 on Jan 1 at +05:30 is 18:00 UTC; 01:00 UTC on Jan 2 is only 7 hours later.
    start = datetime(2026, 1, 1, 23, 30, tzinfo=plus_five)
    assert elapsed_days(start, datetime(2026, 1, 2, 1, 0, tzinfo=UTC)) == 0


def test_age_rejects_naive_and_reversed_times():
    with pytest.raises(ContractError):
        elapsed_days(datetime(2026, 1, 1), T1)
    with pytest.raises(ContractError, match="before"):
        elapsed_days(T1, T0)


def test_real_scenario_age_must_match_its_timestamps():
    assert make_scenario().observed.elapsed_age_days == 10
    with pytest.raises(ContractError, match="timestamps give 10"):
        make_scenario(observed=ObservedState(elapsed_age_days=11, observed_at=T1))


def test_real_scenario_requires_both_timestamps():
    with pytest.raises(ContractError, match="needs"):
        make_scenario(recorded=RecordedState(), observed=ObservedState(elapsed_age_days=10))
    with pytest.raises(ContractError, match="needs"):
        make_scenario(observed=ObservedState(elapsed_age_days=10))


def make_synthetic(**over):
    values = {
        "meta": make_meta(scenario_id="S-901"),
        "recorded": RecordedState(),
        "observed": ObservedState(elapsed_age_days=90),
        "provenance": Provenance(kind=ProvenanceKind.SYNTHETIC, authored_by="a", note="n"),
    }
    return make_scenario(**{**values, **over})


def test_synthetic_scenario_must_not_carry_timestamps():
    with pytest.raises(ContractError, match="no timestamps"):
        make_synthetic(recorded=RecordedState(age_origin=T0))
    assert make_synthetic().observed.elapsed_age_days == 90


# --------------------------------------------- reserved synthetic IDs and review status


def test_reserved_id_range_is_for_synthetic_scenarios_only():
    assert make_synthetic().meta.scenario_id == "S-901"
    for sid in ("S-900", "S-950", "S-999"):
        make_synthetic(meta=make_meta(scenario_id=sid))
        with pytest.raises(ContractError, match="reserved"):
            make_scenario(meta=make_meta(scenario_id=sid))  # real scenario in the range
    for sid in ("S-001", "S-899"):
        assert make_scenario(meta=make_meta(scenario_id=sid))
        with pytest.raises(ContractError, match="reserved"):
            make_synthetic(meta=make_meta(scenario_id=sid))  # synthetic outside the range


def test_synthetic_truth_is_never_approved_ground_truth():
    fixture = load_reference(SYNTHETIC_SCENARIO)
    assert fixture.truth.review_status is ReviewStatus.SYNTHETIC
    assert fixture.truth.verified_by == ()
    assert "No human review" in fixture.truth.method
    text = (SYNTHETIC_SCENARIO / "truth.toml").read_text(encoding="utf-8")
    assert "NOT independently reviewed benchmark ground truth" in text
    with pytest.raises(ContractError, match="no reviewers"):
        make_truth(review_status=ReviewStatus.SYNTHETIC, verified_by=["someone"])


def test_review_status_synthetic_pairs_only_with_synthetic_provenance():
    fixture = load_reference(SYNTHETIC_SCENARIO)
    with pytest.raises(ContractError, match="synthetic"):  # synthetic scenario, approved truth
        LoadedScenario(
            scenario=fixture.scenario,
            snapshots=fixture.snapshots,
            truth=make_truth(scenario_id="S-900", review_status=ReviewStatus.APPROVED),
        )
    with pytest.raises(ContractError, match="synthetic"):  # real scenario, synthetic truth
        LoadedScenario(
            scenario=make_scenario(),
            snapshots=Snapshots(),
            truth=make_truth(review_status=ReviewStatus.SYNTHETIC),
        )


def test_synthetic_fixture_files_announce_that_they_are_test_only():
    for name in ("scenario.toml", "truth.toml"):
        head = (SYNTHETIC_SCENARIO / name).read_text(encoding="utf-8").splitlines()[0]
        assert head.startswith("# SYNTHETIC"), (name, head)


# --------------------------------------------------------- the fact view (decisions 4, 9)


def test_fact_view_hides_kind_and_verification_type():
    view = load_reference(SYNTHETIC_SCENARIO).scenario.fact_view()
    assert {f.name for f in dataclasses.fields(view)} == {
        "text",
        "anchor",
        "package",
        "recorded_version",
    }
    assert "configuration_value" not in repr(view)
    assert "reread_region" not in repr(view)


def test_configuration_value_is_a_fact_kind():
    assert FactKind("configuration_value") is FactKind.CONFIGURATION_VALUE
    assert len(list(FactKind)) == 6
