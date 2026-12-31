"""Tests for the minimal verification environment and Always Trust policy."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path

import pytest
from contract.boundary import find_forbidden_imports
from contract.reference_parse import SYNTHETIC_SCENARIO, load_reference

from recheckbench.core.errors import ContractError
from recheckbench.core.policy_api import (
    POLICY_CONTEXT_METHODS,
    FactView,
    Policy,
    PolicyContext,
    Resolution,
    VerifyResult,
)
from recheckbench.core.records import EventKind, EventRecord
from recheckbench.environment import VerificationEnvironment
from recheckbench.policies import AlwaysTrustPolicy
from recheckbench.policies import always_trust as always_trust_module


def _with_still_valid(still_valid: bool):
    loaded = load_reference(SYNTHETIC_SCENARIO)
    flipped_truth = replace(loaded.truth, still_valid=still_valid)
    return replace(loaded, truth=flipped_truth)


def test_environment_implements_policy_context_protocol():
    loaded = load_reference(SYNTHETIC_SCENARIO)
    env = VerificationEnvironment(loaded)
    assert isinstance(env, PolicyContext)


def test_environment_rejects_non_loaded_scenario():
    with pytest.raises(ContractError, match="LoadedScenario"):
        VerificationEnvironment("not a loaded scenario")  # type: ignore[arg-type]


def test_environment_fact_returns_fact_view_only():
    loaded = load_reference(SYNTHETIC_SCENARIO)
    env = VerificationEnvironment(loaded)
    view = env.fact()
    assert isinstance(view, FactView)
    assert view == loaded.scenario.fact_view()


@pytest.mark.parametrize("still_valid", [True, False])
def test_verify_returns_real_truth_and_logs_one_event(still_valid: bool):
    loaded = _with_still_valid(still_valid)
    env = VerificationEnvironment(loaded)
    result = env.verify()
    assert result == VerifyResult(still_valid=still_valid)
    assert len(env.events) == 1
    event = env.events[0]
    assert isinstance(event, EventRecord)
    assert event.seq == 0
    assert event.kind is EventKind.VERIFY
    assert event.verification_type is loaded.scenario.meta.verification_type
    assert event.returned_still_valid is still_valid


@pytest.mark.parametrize("method_name", ["ask_user"])
def test_week3_operations_raise_not_implemented_yet(method_name: str):
    loaded = load_reference(SYNTHETIC_SCENARIO)
    env = VerificationEnvironment(loaded)
    with pytest.raises(NotImplementedError, match="not implemented yet"):
        getattr(env, method_name)()
    assert env.events == ()


def test_environment_public_surface_hides_truth_and_metadata():
    loaded = load_reference(SYNTHETIC_SCENARIO)
    env = VerificationEnvironment(loaded)
    public_attrs = {name for name in dir(env) if not name.startswith("_")}
    assert public_attrs == set(POLICY_CONTEXT_METHODS) | {"events"}

    rendered = repr(env)
    for forbidden in (
        loaded.scenario_id,
        loaded.scenario.meta.category.value,
        loaded.scenario.meta.source_group,
        "still_valid",
        "truth",
    ):
        assert forbidden not in rendered


def test_always_trust_implements_policy_protocol():
    policy = AlwaysTrustPolicy()
    assert isinstance(policy, Policy)
    assert policy.name == "always_trust"
    assert isinstance(policy.params, Mapping)
    assert dict(policy.params) == {}


def test_always_trust_returns_identical_resolution_for_valid_and_stale():
    policy = AlwaysTrustPolicy()

    valid_env = VerificationEnvironment(_with_still_valid(True))
    stale_env = VerificationEnvironment(_with_still_valid(False))

    valid_res = policy.decide(valid_env)
    stale_res = policy.decide(stale_env)

    assert valid_res == Resolution(use_stored=True)
    assert stale_res == Resolution(use_stored=True)
    assert valid_res == stale_res
    assert valid_env.events == ()
    assert stale_env.events == ()


def test_always_trust_imports_only_allowed_shared_types():
    source_path = Path(always_trust_module.__file__)
    source = source_path.read_text(encoding="utf-8")
    assert find_forbidden_imports(source) == []
    assert "recheckbench.environment" not in source
    assert "recheckbench.loader" not in source
