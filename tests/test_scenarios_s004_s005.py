"""The two issue #14 scenarios: S-004 (Harmless, attrs) and S-005 (Conflict, pluggy)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from recheckbench.core.scenario import Category, FactKind, elapsed_days, version_signal
from recheckbench.core.suite_rules import suite_violations
from recheckbench.core.truth import ReviewStatus
from recheckbench.loader import load_scenario

SCENARIOS = Path(__file__).parents[1] / "src" / "recheckbench" / "fixtures" / "scenarios"
S004 = SCENARIOS / "attrs" / "S-004"
S005 = SCENARIOS / "pluggy" / "S-005"


@pytest.mark.parametrize(
    ("directory", "category", "kind", "still_valid"),
    [
        (S004, Category.HARMLESS_CHANGE, FactKind.API_SIGNATURE, True),
        (S005, Category.CONFLICTING_SIGNALS, FactKind.FILE_PATH, False),
    ],
)
def test_the_scenario_loads_with_an_old_fact_and_a_proposed_truth(
    directory, category, kind, still_valid
):
    loaded = load_scenario(directory)
    meta = loaded.scenario.meta
    assert (meta.scenario_id, meta.source_group) == (directory.name, directory.parent.name)
    assert (meta.category, loaded.scenario.fact.kind) == (category, kind)
    assert loaded.truth.still_valid is still_valid
    assert loaded.truth.review_status is ReviewStatus.TRUTH_PROPOSED
    assert not loaded.truth.verified_by  # no second reviewer yet
    age = loaded.scenario.observed.elapsed_age_days
    assert age >= 180
    assert age == elapsed_days(
        loaded.scenario.recorded.age_origin, loaded.scenario.observed.observed_at
    )


@pytest.mark.parametrize("directory", [S004, S005])
def test_provenance_and_evidence_are_complete(directory):
    loaded = load_scenario(directory)
    provenance = loaded.scenario.provenance
    assert provenance.license_spdx == "MIT"
    assert "Copyright" in provenance.attribution
    assert len(provenance.revision_before) == len(provenance.revision_after) == 40
    for reference in loaded.truth.evidence_refs:
        assert (directory / reference).is_file(), reference
    assert (directory / "evidence" / "LICENSE").read_bytes().startswith(b"The MIT License")


def test_the_new_scenarios_break_no_suite_rule_of_their_own():
    loaded = [load_scenario(S004), load_scenario(S005)]
    about_them = [p for p in suite_violations(loaded) if "S-004" in p or "S-005" in p]
    assert about_them == []


def test_s004_bytes_changed_and_no_package_is_recorded():
    loaded = load_scenario(S004)
    assert (S004 / "before" / "converters.py").read_bytes() != (
        S004 / "after" / "converters.py"
    ).read_bytes()
    assert loaded.scenario.recorded.version is None


def accepted_values(path: Path) -> list[set[object]]:
    """The constant sets and tuples in ``to_bool``, read without running it."""
    nodes = ast.walk(ast.parse(path.read_bytes()))
    groups = [n for n in nodes if isinstance(n, (ast.Set, ast.Tuple)) and len(n.elts) > 2]
    return [
        {(type(e.value), e.value) for e in group.elts if isinstance(e, ast.Constant)}
        for group in sorted(groups, key=lambda group: group.lineno)
    ]


def test_s004_accepts_the_same_values_before_and_after():
    before = accepted_values(S004 / "before" / "converters.py")
    after = accepted_values(S004 / "after" / "converters.py")
    assert len(before) == 2
    assert before == after


def test_s005_excerpt_is_identical_while_the_version_changed():
    loaded = load_scenario(S005)
    assert (S005 / "before" / "__init__.py").read_bytes() == (
        S005 / "after" / "__init__.py"
    ).read_bytes()
    recorded, observed = loaded.scenario.recorded, loaded.scenario.observed
    assert version_signal(recorded.version, observed.version).value == "changed"
