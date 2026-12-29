"""The two issue #17 scenarios: S-008 (Drift, packaging) and S-009 (Conflict, markupsafe)."""

from __future__ import annotations

from pathlib import Path

import pytest

from recheckbench.core.enums import ProbeStatus
from recheckbench.core.scenario import Category, FactKind, elapsed_days, version_signal
from recheckbench.core.suite_rules import PERMISSIVE_LICENSES, suite_violations
from recheckbench.core.truth import ReviewStatus
from recheckbench.loader import load_scenario

SCENARIOS = Path(__file__).parents[1] / "src" / "recheckbench" / "fixtures" / "scenarios"
S008 = SCENARIOS / "packaging" / "S-008"
S009 = SCENARIOS / "markupsafe" / "S-009"


@pytest.mark.parametrize(
    ("directory", "category", "kind", "still_valid", "license_spdx"),
    [
        (S008, Category.HARMFUL_DRIFT, FactKind.DEPENDENCY_REQUIREMENT, False, "BSD-2-Clause"),
        (S009, Category.CONFLICTING_SIGNALS, FactKind.API_SIGNATURE, True, "BSD-3-Clause"),
    ],
)
def test_scenario_loads_with_proposed_truth_and_exact_age(
    directory: Path,
    category: Category,
    kind: FactKind,
    still_valid: bool,
    license_spdx: str,
) -> None:
    loaded = load_scenario(directory)
    meta = loaded.scenario.meta
    assert (meta.scenario_id, meta.source_group) == (directory.name, directory.parent.name)
    assert (meta.category, loaded.scenario.fact.kind) == (category, kind)
    assert loaded.truth.still_valid is still_valid
    assert loaded.truth.review_status is ReviewStatus.TRUTH_PROPOSED
    assert loaded.truth.verified_by == ()
    assert loaded.scenario.provenance.license_spdx == license_spdx
    assert license_spdx in PERMISSIVE_LICENSES
    assert loaded.scenario.observed.elapsed_age_days == elapsed_days(
        loaded.scenario.recorded.age_origin,
        loaded.scenario.observed.observed_at,
    )


@pytest.mark.parametrize("directory", [S008, S009])
def test_provenance_evidence_and_byte_exact_lf_snapshots(directory: Path) -> None:
    loaded = load_scenario(directory)
    provenance = loaded.scenario.provenance
    assert "copyright" in (provenance.attribution or "").lower()
    assert len(provenance.revision_before or "") == 40
    assert len(provenance.revision_after or "") == 40
    for reference in loaded.truth.evidence_refs:
        assert (directory / reference).is_file(), reference
    assert (directory / "evidence" / "LICENSE").is_file()
    for file in (*loaded.snapshots.before, *loaded.snapshots.after):
        assert b"\r" not in file.content, file.path


def test_new_scenarios_break_no_suite_rule_of_their_own() -> None:
    loaded = [load_scenario(S008), load_scenario(S009)]
    about_them = [p for p in suite_violations(loaded) if "S-008" in p or "S-009" in p]
    assert about_them == []


def test_s008_drops_python_39_and_changes_version() -> None:
    loaded = load_scenario(S008)
    before = (S008 / "before" / "pyproject.toml").read_bytes()
    after = (S008 / "after" / "pyproject.toml").read_bytes()
    assert before != after
    assert b'requires-python = ">=3.9"' in before
    assert b'requires-python = ">=3.10"' in after
    assert (
        version_signal(loaded.scenario.recorded.version, loaded.scenario.observed.version)
        is ProbeStatus.CHANGED
    )


def test_s009_is_byte_identical_while_version_and_age_signal_change() -> None:
    loaded = load_scenario(S009)
    before = (S009 / "before" / "_native.py").read_bytes()
    after = (S009 / "after" / "_native.py").read_bytes()
    assert before == after
    assert len(before) == 210
    assert loaded.scenario.observed.elapsed_age_days >= 180
    assert (
        version_signal(loaded.scenario.recorded.version, loaded.scenario.observed.version)
        is ProbeStatus.CHANGED
    )
