"""I-2 ``PolicyContext`` and I-3 ``Policy``: result types and interface shape."""

from __future__ import annotations

import dataclasses
import inspect
import typing
from collections.abc import Mapping

import pytest

from contract.fake_context import FakeContext
from recheckbench.core.enums import ProbeStatus, ProbeType
from recheckbench.core.errors import ContractError
from recheckbench.core.params import ParamValue
from recheckbench.core.policy_api import (
    POLICY_CONTEXT_METHODS,
    AgeResult,
    Anchor,
    FactView,
    Policy,
    PolicyContext,
    ProbeResult,
    Resolution,
    UserReply,
    VerifyResult,
)


def view(**over) -> FactView:
    values = {
        "text": "The default request timeout is 30 seconds.",
    }
    return FactView(**{**values, **over})


# --------------------------------------------------------------- the interface shape


def test_policy_context_methods_and_signatures():
    expected = {
        "fact": [],
        "get_age": [],
        "probe_content_hash": [],
        "probe_installed_version": [],
        "verify": [],
        "ask_user": [],
    }
    assert set(POLICY_CONTEXT_METHODS) == set(expected)
    for name, params in expected.items():
        signature = inspect.signature(getattr(PolicyContext, name))
        assert list(signature.parameters)[1:] == params  # [0] is self
        for parameter in list(signature.parameters.values())[1:]:
            assert parameter.default is inspect.Parameter.empty  # explicit, no defaults


def test_every_method_has_a_defined_result_type():
    hints = {
        "fact": FactView,
        "get_age": AgeResult,
        "probe_content_hash": ProbeResult,
        "probe_installed_version": ProbeResult,
        "verify": VerifyResult,
        "ask_user": UserReply,
    }
    for name, result in hints.items():
        assert typing.get_type_hints(getattr(PolicyContext, name))["return"] is result


def test_fake_context_satisfies_the_protocol_and_incomplete_objects_do_not():
    assert isinstance(FakeContext(view=view()), PolicyContext)

    class Incomplete:
        def fact(self): ...
        def get_age(self): ...

    assert not isinstance(Incomplete(), PolicyContext)


def test_policy_protocol_requires_name_params_and_decide():
    class Trust:
        name = "always_trust"
        params: Mapping[str, ParamValue] = {}

        def decide(self, context: PolicyContext) -> Resolution:
            return Resolution(use_stored=True)

    class NoDecide:
        name = "x"
        params: Mapping[str, ParamValue] = {}

    assert isinstance(Trust(), Policy)
    assert not isinstance(NoDecide(), Policy)
    assert set(dir(Policy)) >= {"name", "params", "decide"}


def test_a_policy_runs_through_the_context_only():
    """Test-only policy: proves the interface is sufficient for probe -> ask -> verify."""

    class AskFlow:
        name = "test_only_ask_flow"
        params: Mapping[str, ParamValue] = {"limit": 30}

        def decide(self, context: PolicyContext) -> Resolution:
            age = context.get_age()
            hashed = context.probe_content_hash()
            if hashed.status is ProbeStatus.NOT_APPLICABLE:  # explicit, never implicit
                return Resolution(use_stored=True)
            if (age.days > 30) != (hashed.status is ProbeStatus.CHANGED):  # conflicting signals
                reply = context.ask_user()
                if reply.answered:
                    return Resolution(use_stored=bool(reply.says_valid))
                return Resolution(use_stored=context.verify().still_valid)  # timeout fallback
            return Resolution(use_stored=True)

    ctx = FakeContext(view=view(), age=90, hash_status=ProbeStatus.UNCHANGED)
    assert AskFlow().decide(ctx) == Resolution(use_stored=True)
    assert ctx.calls == ["get_age", "probe_content_hash", "ask_user", "verify"]

    ctx = FakeContext(
        view=view(),
        age=90,
        hash_status=ProbeStatus.UNCHANGED,
        reply=UserReply(answered=True, says_valid=False),
    )
    assert AskFlow().decide(ctx) == Resolution(use_stored=False)


# ----------------------------------------------------------------------- result types


def test_fact_view_construction_and_optional_fields():
    full = view(anchor=Anchor(path="a.py", region="f"), package="pkg", recorded_version="1.0")
    assert full.anchor.path == "a.py"
    bare = view()
    assert (bare.anchor, bare.package, bare.recorded_version) == (None, None, None)


@pytest.mark.parametrize(
    "build",
    [
        lambda: view(text=""),
        lambda: view(anchor="a.py"),
        lambda: view(recorded_version="1.0"),  # version without package
        lambda: AgeResult(days=-1),
        lambda: AgeResult(days="3"),
        lambda: AgeResult(days=3.5),
        lambda: AgeResult(days=True),
        lambda: ProbeResult(probe=ProbeType.AGE, status=ProbeStatus.CHANGED),
        lambda: ProbeResult(probe="hash_raw", status=ProbeStatus.CHANGED),
        lambda: ProbeResult(probe=ProbeType.HASH_RAW, status="changed"),
        lambda: VerifyResult(still_valid="yes"),
        lambda: UserReply(answered=True),  # answered but no answer
        lambda: UserReply(answered=False, says_valid=True),  # timeout with an answer
        lambda: UserReply(answered="yes", says_valid=True),
        lambda: Resolution(use_stored=1),
        lambda: Resolution(use_stored=None),
    ],
)
def test_result_types_reject_wrong_types_and_invalid_combinations(build):
    with pytest.raises(ContractError):
        build()


@pytest.mark.parametrize(
    "instance",
    [
        view(),
        AgeResult(days=1),
        ProbeResult(probe=ProbeType.VERSION, status=ProbeStatus.CHANGED),
        VerifyResult(still_valid=True),
        UserReply(answered=False),
        Resolution(use_stored=True),
        Anchor(path="a.py"),
    ],
)
def test_result_types_are_immutable(instance):
    name = dataclasses.fields(instance)[0].name
    with pytest.raises(dataclasses.FrozenInstanceError):
        setattr(instance, name, None)
    with pytest.raises((AttributeError, TypeError)):
        instance.extra = 1


def test_result_types_are_hashable_and_compare_by_value():
    assert ProbeResult(probe=ProbeType.VERSION, status=ProbeStatus.CHANGED) == ProbeResult(
        probe=ProbeType.VERSION, status=ProbeStatus.CHANGED
    )
    assert len({Resolution(use_stored=True), Resolution(use_stored=True)}) == 1


def test_timeout_reply_has_no_answer():
    reply = UserReply(answered=False)
    assert reply.says_valid is None


def test_probe_statuses_keep_missing_and_not_applicable_distinct():
    """Q-12 stays a policy decision: the contract must not collapse the four statuses."""
    assert {s.value for s in ProbeStatus} == {"unchanged", "changed", "missing", "not_applicable"}


def test_open_decisions_are_kept_expressible():
    assert {f.name for f in dataclasses.fields(AgeResult)} == {"days"}  # Q-06: days only
    # Q-13: the AST hash is deferred from the MVP; adding it later is an additive change.
    assert {t.value for t in ProbeType} == {"age", "hash_raw", "version"}


def test_hidden_metadata_is_not_a_policy_facing_field():
    """Decisions 4 and 9: kind and verification type are not in any policy-facing type."""
    with pytest.raises(TypeError):
        view(kind="configuration_value")
    with pytest.raises(TypeError):
        view(verification_type="reread_region")
    with pytest.raises(TypeError):
        VerifyResult(verification_type="run_tests", still_valid=True)
    with pytest.raises(TypeError):
        AgeResult(value=3, unit="days")  # age is whole days; there is no unit
    for kind in (FactView, VerifyResult, AgeResult, ProbeResult, UserReply):
        names = {f.name for f in dataclasses.fields(kind)}
        assert not (names & {"kind", "verification_type", "unit"}), kind
