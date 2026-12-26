"""Tests for probes, cost-record event logging, and host/truth isolation."""

from __future__ import annotations

import importlib.metadata
from dataclasses import replace

import pytest
from contract.reference_parse import SYNTHETIC_SCENARIO, load_reference

from recheckbench.core.enums import ProbeStatus, ProbeType
from recheckbench.core.loaded import LoadedScenario
from recheckbench.core.policy_api import (
    POLICY_CONTEXT_METHODS,
    AgeResult,
    Anchor,
    ProbeResult,
    VerifyResult,
)
from recheckbench.core.records import EventKind, EventRecord
from recheckbench.core.scenario import SnapshotFile, Snapshots, VerificationType
from recheckbench.environment import VerificationEnvironment


def _base_s900() -> LoadedScenario:
    return load_reference(SYNTHETIC_SCENARIO)


def _with_anchor_bytes(
    loaded: LoadedScenario,
    *,
    before: bytes,
    after: bytes | None,
    path: str = "src/example.py",
) -> LoadedScenario:
    recorded = replace(loaded.scenario.recorded, anchor=Anchor(path=path))
    scenario = replace(loaded.scenario, recorded=recorded)
    before_files = (SnapshotFile(path=path, content=before),)
    after_files = () if after is None else (SnapshotFile(path=path, content=after),)
    return replace(loaded, scenario=scenario, snapshots=Snapshots(before=before_files, after=after_files))


def _without_anchor(loaded: LoadedScenario) -> LoadedScenario:
    recorded = replace(loaded.scenario.recorded, anchor=None)
    scenario = replace(loaded.scenario, recorded=recorded)
    return replace(loaded, scenario=scenario, snapshots=Snapshots())


def _with_versions(
    loaded: LoadedScenario,
    *,
    package: str | None,
    recorded_version: str | None,
    observed_version: str | None,
) -> LoadedScenario:
    recorded = replace(loaded.scenario.recorded, package=package, version=recorded_version)
    observed = replace(loaded.scenario.observed, version=observed_version)
    scenario = replace(loaded.scenario, recorded=recorded, observed=observed)
    return replace(loaded, scenario=scenario)


def test_get_age_returns_observed_elapsed_days_and_logs_probe():
    loaded = _base_s900()
    observed = replace(loaded.scenario.observed, elapsed_age_days=42)
    # Synthetic scenarios have no timestamps, so elapsed_age_days can be set directly.
    loaded = replace(loaded, scenario=replace(loaded.scenario, observed=observed))
    env = VerificationEnvironment(loaded)

    result = env.get_age()

    assert result == AgeResult(days=42)
    assert isinstance(env.events, tuple)
    assert env.events == (
        EventRecord(
            seq=0,
            kind=EventKind.PROBE,
            modeled_cost=0.0,
            probe_type=ProbeType.AGE,
            age_value=42,
        ),
    )


@pytest.mark.parametrize(
    ("before", "after", "expected_status"),
    [
        (b"x = 1\n", b"x = 1\n", ProbeStatus.UNCHANGED),
        (b"x = 1\n", b"x = 1\r\n", ProbeStatus.CHANGED),
        (b"x = 1\n", b"x = 1", ProbeStatus.CHANGED),
        (b"\xff\xfe\x00", b"\xff\xfe\x00", ProbeStatus.UNCHANGED),
        (b"\xff\xfe\x00", b"\xff\xfd\x00", ProbeStatus.CHANGED),
        (b"x = 1\n", None, ProbeStatus.MISSING),
    ],
)
def test_probe_content_hash_byte_exact_and_missing(
    before: bytes,
    after: bytes | None,
    expected_status: ProbeStatus,
):
    loaded = _with_anchor_bytes(_base_s900(), before=before, after=after)
    env = VerificationEnvironment(loaded)

    result = env.probe_content_hash()

    assert result == ProbeResult(probe=ProbeType.HASH_RAW, status=expected_status)
    assert env.events == (
        EventRecord(
            seq=0,
            kind=EventKind.PROBE,
            modeled_cost=0.0,
            probe_type=ProbeType.HASH_RAW,
            probe_status=expected_status,
        ),
    )


def test_probe_content_hash_not_applicable_when_no_anchor():
    loaded = _without_anchor(_base_s900())
    env = VerificationEnvironment(loaded)

    result = env.probe_content_hash()

    assert result == ProbeResult(probe=ProbeType.HASH_RAW, status=ProbeStatus.NOT_APPLICABLE)
    assert env.events == (
        EventRecord(
            seq=0,
            kind=EventKind.PROBE,
            modeled_cost=0.0,
            probe_type=ProbeType.HASH_RAW,
            probe_status=ProbeStatus.NOT_APPLICABLE,
        ),
    )


@pytest.mark.parametrize(
    ("package", "recorded_ver", "observed_ver", "expected_status"),
    [
        ("requests", "2.31.0", "2.31.0", ProbeStatus.UNCHANGED),
        ("requests", "1.0", "1.0.0", ProbeStatus.CHANGED),
        ("requests", "2.31.0", "2.32.0", ProbeStatus.CHANGED),
        ("requests", "2.31.0", None, ProbeStatus.MISSING),
        (None, None, None, ProbeStatus.NOT_APPLICABLE),
    ],
)
def test_probe_installed_version_statuses(
    package: str | None,
    recorded_ver: str | None,
    observed_ver: str | None,
    expected_status: ProbeStatus,
):
    loaded = _with_versions(
        _base_s900(),
        package=package,
        recorded_version=recorded_ver,
        observed_version=observed_ver,
    )
    env = VerificationEnvironment(loaded)

    result = env.probe_installed_version()

    assert result == ProbeResult(probe=ProbeType.VERSION, status=expected_status)
    assert env.events == (
        EventRecord(
            seq=0,
            kind=EventKind.PROBE,
            modeled_cost=0.0,
            probe_type=ProbeType.VERSION,
            probe_status=expected_status,
        ),
    )


@pytest.mark.parametrize("still_valid", [True, False])
@pytest.mark.parametrize("verification_type", list(VerificationType))
def test_verify_returns_truth_and_logs_declared_verification_type(
    still_valid: bool,
    verification_type: VerificationType,
):
    base = _base_s900()
    meta = replace(base.scenario.meta, verification_type=verification_type)
    loaded = replace(
        base,
        scenario=replace(base.scenario, meta=meta),
        truth=replace(base.truth, still_valid=still_valid),
    )
    env = VerificationEnvironment(loaded)

    result = env.verify()

    assert result == VerifyResult(still_valid=still_valid)
    assert env.events == (
        EventRecord(
            seq=0,
            kind=EventKind.VERIFY,
            modeled_cost=0.0,
            verification_type=verification_type,
            returned_still_valid=still_valid,
        ),
    )


def test_cost_log_records_each_call_once_in_order_and_is_read_only():
    loaded = _with_versions(
        _with_anchor_bytes(_base_s900(), before=b"a", after=b"b"),
        package="demo",
        recorded_version="1.0",
        observed_version="1.0",
    )
    env = VerificationEnvironment(loaded)

    env.fact()  # free, not logged
    env.get_age()
    env.probe_content_hash()
    env.probe_installed_version()
    env.verify()

    events = env.events
    assert isinstance(events, tuple)
    assert len(events) == 4
    assert [e.seq for e in events] == [0, 1, 2, 3]
    assert [e.kind for e in events] == [
        EventKind.PROBE,
        EventKind.PROBE,
        EventKind.PROBE,
        EventKind.VERIFY,
    ]
    assert [e.probe_type for e in events[:3]] == [
        ProbeType.AGE,
        ProbeType.HASH_RAW,
        ProbeType.VERSION,
    ]
    assert events[3].verification_type is loaded.scenario.meta.verification_type
    assert events[3].returned_still_valid is loaded.truth.still_valid

    with pytest.raises(AttributeError):
        env.events = ()  # type: ignore[misc]


def test_running_same_calls_twice_gives_identical_logs():
    loaded = _with_versions(
        _with_anchor_bytes(_base_s900(), before=b"a", after=b"a"),
        package="demo",
        recorded_version="1.0",
        observed_version="2.0",
    )

    def run_once() -> tuple[EventRecord, ...]:
        env = VerificationEnvironment(loaded)
        env.get_age()
        env.probe_content_hash()
        env.probe_installed_version()
        env.verify()
        return env.events

    assert run_once() == run_once()


def test_probes_never_expose_truth_and_are_invariant_to_label_flip():
    base = _with_versions(
        _with_anchor_bytes(_base_s900(), before=b"before", after=b"after"),
        package="demo",
        recorded_version="1.0",
        observed_version="1.0",
    )
    valid_env = VerificationEnvironment(replace(base, truth=replace(base.truth, still_valid=True)))
    stale_env = VerificationEnvironment(replace(base, truth=replace(base.truth, still_valid=False)))

    assert valid_env.get_age() == stale_env.get_age()
    assert valid_env.probe_content_hash() == stale_env.probe_content_hash()
    assert valid_env.probe_installed_version() == stale_env.probe_installed_version()
    assert valid_env.events == stale_env.events


def test_public_surface_repr_and_probe_logs_hide_secrets():
    loaded = _with_anchor_bytes(
        _base_s900(),
        before=b"SECRET_BEFORE_BYTES",
        after=b"SECRET_AFTER_BYTES",
    )
    env = VerificationEnvironment(loaded)
    env.get_age()
    env.probe_content_hash()
    env.probe_installed_version()

    public_attrs = {name for name in dir(env) if not name.startswith("_")}
    assert public_attrs == set(POLICY_CONTEXT_METHODS) | {"events"}

    rendered = repr(env)
    for secret in (
        loaded.scenario_id,
        loaded.scenario.meta.category.value,
        loaded.scenario.meta.source_group,
        "still_valid",
        "truth",
        "SECRET_BEFORE_BYTES",
        "SECRET_AFTER_BYTES",
    ):
        assert secret not in rendered

    events_blob = repr(env.events)
    assert all(event.returned_still_valid is None for event in env.events)
    for secret in (
        loaded.scenario_id,
        loaded.scenario.meta.category.value,
        loaded.scenario.meta.source_group,
        "truth",
        "SECRET_BEFORE_BYTES",
        "SECRET_AFTER_BYTES",
    ):
        assert secret not in events_blob


def test_probes_do_not_read_from_host_machine(monkeypatch: pytest.MonkeyPatch):
    loaded = _with_versions(
        _with_anchor_bytes(_base_s900(), before=b"abc", after=b"abc"),
        package="pytest",
        recorded_version="0.0.1",
        observed_version="0.0.1",
    )
    baseline_env = VerificationEnvironment(loaded)
    baseline = (
        baseline_env.get_age(),
        baseline_env.probe_content_hash(),
        baseline_env.probe_installed_version(),
    )

    def fail_host(*args, **kwargs):
        raise RuntimeError("host access is forbidden")

    monkeypatch.setattr(importlib.metadata, "version", fail_host)
    monkeypatch.setattr(importlib.metadata, "distribution", fail_host)
    monkeypatch.setattr(importlib.metadata, "distributions", fail_host)

    isolated_env = VerificationEnvironment(loaded)
    isolated = (
        isolated_env.get_age(),
        isolated_env.probe_content_hash(),
        isolated_env.probe_installed_version(),
    )
    assert isolated == baseline
    assert isolated_env.events == baseline_env.events


def test_ask_user_still_raises_not_implemented():
    env = VerificationEnvironment(_base_s900())
    with pytest.raises(NotImplementedError, match="ask_user is not implemented yet"):
        env.ask_user()
    assert env.events == ()
