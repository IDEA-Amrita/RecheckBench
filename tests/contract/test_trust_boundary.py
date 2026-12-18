"""TC-01: policies must not be able to reach ground truth or hidden metadata.

These tests check the *structure* of the contracts. Behavioural leak tests (label-flip
invariance against the real environment, a deliberately cheating policy) need the
verification environment and belong to the hidden-label test suite (members B and C).
"""

from __future__ import annotations

import ast
import dataclasses
import subprocess
import sys
import typing
from pathlib import Path

import pytest

from contract.boundary import (
    ALLOWED_POLICY_IMPORTS,
    HIDDEN_CORE_MODULES,
    find_forbidden_imports,
)
from contract.fake_context import FakeContext
from contract.reference_parse import SYNTHETIC_SCENARIO, load_reference
from recheckbench.core import enums, params, policy_api
from recheckbench.core.enums import ProbeStatus, ProbeType
from recheckbench.core.loaded import LoadedScenario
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
from recheckbench.core.records import EpisodeRecord, EpisodeTrace, EventRecord, EventSummary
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
)
from recheckbench.core.truth import ReviewStatus, Truth

REPO_ROOT = Path(__file__).parents[2]
POLICY_SIDE_TYPES = (FactView, Anchor, AgeResult, ProbeResult, VerifyResult, UserReply, Resolution)
HIDDEN_TYPES = (
    Scenario,
    ScenarioMeta,
    StoredFact,
    RecordedState,
    ObservedState,
    Provenance,
    ProvenanceKind,
    Category,
    FactKind,
    VerificationType,
    Truth,
    ReviewStatus,
    LoadedScenario,
    Snapshots,
    SnapshotFile,
    EventRecord,
    EpisodeTrace,
    EpisodeRecord,
    EventSummary,
)
#: Field names that must never appear on a type a policy can receive.
HIDDEN_FIELD_NAMES = {
    "category",
    "source_group",
    "scenario_id",
    "provenance",
    "notes",
    "truth",
    "rationale",
    "evidence_refs",
    "verified_by",
    "review_status",
    "method",
    "age_origin",
    "authored_by",
    "license_spdx",
    "source_url",
    "truth_still_valid",
    "kind",
    "verification_type",
    "unit",
}


# ------------------------------------------------------------------- L2: the interface


def public_methods(protocol: type) -> set[str]:
    return {
        name
        for name, member in vars(protocol).items()
        if not name.startswith("_") and callable(member)
    }


def test_policy_context_exposes_exactly_the_allow_list():
    assert public_methods(PolicyContext) == set(POLICY_CONTEXT_METHODS)
    assert POLICY_CONTEXT_METHODS == (
        "fact",
        "get_age",
        "probe_content_hash",
        "probe_installed_version",
        "verify",
        "ask_user",
    )


def test_no_context_method_returns_a_scenario_truth_or_hidden_type():
    for name in POLICY_CONTEXT_METHODS:
        returned = typing.get_type_hints(getattr(PolicyContext, name))["return"]
        assert returned in POLICY_SIDE_TYPES
        assert returned not in HIDDEN_TYPES


def test_policy_interface_only_takes_the_context():
    hints = typing.get_type_hints(Policy.decide)
    assert hints == {"context": PolicyContext, "return": Resolution}


def reachable_types(root: type, seen: set[type] | None = None) -> set[type]:
    """Every class reachable through dataclass field annotations (the type graph)."""
    seen = set() if seen is None else seen
    if root in seen:
        return seen
    seen.add(root)
    if dataclasses.is_dataclass(root):
        for annotation in typing.get_type_hints(root).values():
            for candidate in _classes_in(annotation):
                reachable_types(candidate, seen)
    return seen


def _classes_in(annotation: object) -> list[type]:
    found: list[type] = []
    stack = [annotation]
    while stack:
        item = stack.pop()
        args = typing.get_args(item)
        if args:
            stack.extend(args)
        elif isinstance(item, type):
            found.append(item)
    return found


def test_type_graph_of_policy_visible_types_contains_no_hidden_type():
    reachable: set[type] = set()
    for root in POLICY_SIDE_TYPES:
        reachable_types(root, reachable)
    assert not (reachable & set(HIDDEN_TYPES)), reachable & set(HIDDEN_TYPES)


def test_policy_visible_types_have_no_hidden_field_names():
    for kind in POLICY_SIDE_TYPES:
        names = {f.name for f in dataclasses.fields(kind)}
        assert not (names & HIDDEN_FIELD_NAMES), (kind.__name__, names & HIDDEN_FIELD_NAMES)


def test_truth_is_only_carried_by_verify_and_the_noisy_user_reply():
    carriers = {
        kind.__name__
        for kind in POLICY_SIDE_TYPES
        if {f.name for f in dataclasses.fields(kind)} & {"still_valid", "says_valid"}
    }
    assert carriers == {"VerifyResult", "UserReply"}


def test_probe_results_expose_a_status_and_nothing_else():
    assert {f.name for f in dataclasses.fields(ProbeResult)} == {"probe", "status"}
    assert {f.name for f in dataclasses.fields(AgeResult)} == {"days"}
    assert set(typing.get_type_hints(ProbeResult).values()) == {ProbeType, ProbeStatus}


def test_fact_view_fields_are_exactly_the_documented_visible_set():
    assert {f.name for f in dataclasses.fields(FactView)} == {
        "text",
        "anchor",
        "package",
        "recorded_version",
    }


# ----------------------------------------------------- the policy module is self-contained


def test_policy_api_does_not_import_any_hidden_module():
    tree = ast.parse(Path(policy_api.__file__).read_text(encoding="utf-8"))
    imported = {
        node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom) and node.module
    }
    assert not (imported & HIDDEN_CORE_MODULES), imported & HIDDEN_CORE_MODULES


def test_importing_policy_api_loads_no_hidden_module():
    code = (
        "import sys, recheckbench.core.policy_api\n"
        "print('\\n'.join(sorted(m for m in sys.modules if m.startswith('recheckbench'))))"
    )
    out = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True
    ).stdout.split()
    assert "recheckbench.core.policy_api" in out
    assert not (set(out) & HIDDEN_CORE_MODULES), sorted(set(out) & HIDDEN_CORE_MODULES)


def test_every_module_a_policy_may_import_holds_no_hidden_type():
    leaked = [
        (module.__name__, name)
        for module in (policy_api, enums, params)
        for name, value in vars(module).items()
        if value in HIDDEN_TYPES  # also catches imports under another name
    ]
    assert leaked == []
    assert set(policy_api.__all__).isdisjoint({t.__name__ for t in HIDDEN_TYPES})


def test_policy_safe_enums_are_exactly_the_probe_vocabulary():
    members = {
        name
        for name, value in vars(enums).items()
        if isinstance(value, type) and value.__module__ == enums.__name__
    }
    assert members == {"ProbeType", "ProbeStatus"}
    for hidden in (Category, FactKind, VerificationType, ReviewStatus, ProvenanceKind):
        assert hidden.__module__ != enums.__name__


def test_core_package_reexports_nothing():
    from recheckbench import core

    for hidden in (Truth, Scenario, Category, LoadedScenario, FactView, Resolution):
        assert not hasattr(core, hidden.__name__)


# ---------------------------------------------------------- L3: the import rule (reusable)


VIOLATIONS = [
    "from recheckbench.core.truth import Truth",
    "import recheckbench.core.scenario",
    "from recheckbench.core import truth",
    "from recheckbench.core import scenario as s",
    "from recheckbench.core.loaded import LoadedScenario",
    "from recheckbench.core.records import EpisodeRecord",
    "from recheckbench.scenarios.loader import load",
    "from recheckbench.environment import oracle",
    "from recheckbench.metrics import stale_use",
    "from . import sibling",
    "import pandas",
    "import yaml",
]
COMPLIANT = [
    "from __future__ import annotations",
    "import math, json",
    "from recheckbench.core.policy_api import PolicyContext, Resolution",
    "from recheckbench.core.enums import ProbeStatus, ProbeType",
    "from recheckbench.core.params import ParamValue",
    "from recheckbench.policies.base import helper",
    "from recheckbench.core.policy_api import ( \n    Policy,\n)",
]


@pytest.mark.parametrize("source", VIOLATIONS)
def test_import_rule_catches_violations(source):
    assert find_forbidden_imports(source), source


@pytest.mark.parametrize("source", COMPLIANT)
def test_import_rule_accepts_compliant_imports(source):
    assert find_forbidden_imports(source) == []


def test_allow_list_contains_no_hidden_module():
    assert not (ALLOWED_POLICY_IMPORTS & HIDDEN_CORE_MODULES)


def test_policy_modules_obey_the_import_rule():
    """Vacuous until member C adds ``src/recheckbench/policies/``; then it enforces TC-01."""
    root = REPO_ROOT / "src" / "recheckbench" / "policies"
    problems = {
        str(path.relative_to(REPO_ROOT)): found
        for path in (root.rglob("*.py") if root.is_dir() else [])
        if (found := find_forbidden_imports(path.read_text(encoding="utf-8")))
    }
    assert problems == {}


# --------------------------------------------- L4/L6: what a policy is handed, and logs


def hidden_strings(loaded: LoadedScenario) -> set[str]:
    scenario, truth = loaded.scenario, loaded.truth
    return {
        scenario.meta.scenario_id,
        scenario.meta.category.value,
        scenario.meta.source_group,
        scenario.meta.verification_type.value,
        scenario.fact.kind.value,
        scenario.meta.notes or "",
        scenario.provenance.authored_by,
        scenario.provenance.note or "",
        str(scenario.recorded.age_origin or ""),
        truth.rationale,
        truth.method,
        truth.review_status.value,
        *truth.evidence_refs,
    } - {""}


def test_nothing_handed_to_a_policy_contains_a_hidden_value():
    loaded = load_reference(SYNTHETIC_SCENARIO)
    ctx = FakeContext(view=loaded.scenario.fact_view(), age=90)
    handed = [
        ctx.fact(),
        ctx.get_age(),
        ctx.probe_content_hash(),
        ctx.probe_installed_version(),
        UserReply(answered=False),
    ]
    # verify() is deliberately excluded: it returns the truth bit, nothing else.
    blob = "\n".join(repr(item) + str(dataclasses.asdict(item)) for item in handed)
    for secret in hidden_strings(loaded):
        assert secret not in blob, secret


def test_fact_view_projection_drops_every_hidden_part():
    loaded = load_reference(SYNTHETIC_SCENARIO)
    view = loaded.scenario.fact_view()
    assert view.text == loaded.scenario.fact.text
    assert view.anchor == loaded.scenario.recorded.anchor
    for secret in hidden_strings(loaded):
        assert secret not in repr(view)


def test_hidden_records_redact_themselves_in_repr_and_str():
    loaded = load_reference(SYNTHETIC_SCENARIO)
    for obj in (loaded, loaded.truth, loaded.scenario.meta, loaded.scenario):
        text = repr(obj) + str(obj)
        assert "harmless_change" not in text
        assert loaded.truth.rationale not in text
        assert "still_valid" not in text
    assert "S-900" in repr(loaded)  # the opaque ID is fine and useful for debugging


def test_truth_never_reaches_a_record_before_scoring():
    trace_fields = {f.name for f in dataclasses.fields(EpisodeTrace)}
    assert not (trace_fields & {"category", "source_group", "truth_still_valid", "truth"})
    record_fields = {f.name for f in dataclasses.fields(EpisodeRecord)}
    assert {"category", "source_group", "truth_still_valid"} <= record_fields
    # The only constructor that attaches them takes the finished trace *and* the loaded scenario.
    assert EpisodeRecord.finalize.__func__.__code__.co_varnames[:3] == (
        "cls",
        "trace",
        "loaded",
    )


def test_resolution_is_the_only_policy_output():
    assert {f.name for f in dataclasses.fields(Resolution)} == {"use_stored"}
