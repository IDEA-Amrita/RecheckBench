"""Contract-test helper: turn a scenario directory into the core types.

This is NOT the scenario loader. Member B owns the real loader and validator
(component C-02: manifest checksums, suite-level rules, error reporting). This
helper exists only so the contract tests can prove that the documented TOML schema,
the synthetic fixture and the core dataclasses agree field for field. A TOML key
that is not in the documented key sets raises ``ContractError`` (``check_toml_keys``).
"""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from recheckbench.core._validation import check_toml_keys
from recheckbench.core.constants import (
    SCENARIO_TOML_TABLES,
    SCENARIO_TOML_TOP,
    TRUTH_TOML_KEYS,
)
from recheckbench.core.loaded import LoadedScenario
from recheckbench.core.policy_api import Anchor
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

SYNTHETIC_ROOT = Path(__file__).parents[1] / "data" / "synthetic_fixtures"
SYNTHETIC_SCENARIO = SYNTHETIC_ROOT / "scenarios" / "synthetic-contract" / "S-900"


def read_toml(path: Path) -> dict[str, Any]:
    with path.open("rb") as handle:  # binary: tomllib decodes UTF-8 itself
        return tomllib.load(handle)


def read_snapshots(directory: Path) -> tuple[SnapshotFile, ...]:
    if not directory.is_dir():
        return ()
    return tuple(
        SnapshotFile(path=file.relative_to(directory).as_posix(), content=file.read_bytes())
        for file in sorted(directory.rglob("*"))
        if file.is_file()
    )


def check_scenario_keys(data: dict[str, Any]) -> None:
    """Every table of ``scenario.toml`` holds exactly the documented keys."""
    check_toml_keys(
        "scenario.toml",
        data,
        required=SCENARIO_TOML_TOP.required,
        optional=SCENARIO_TOML_TOP.optional,
    )
    for name, keys in SCENARIO_TOML_TABLES.items():
        table: Any = data
        for part in name.split("."):
            table = table.get(part) if isinstance(table, dict) else None
        if table is None:
            continue  # only optional tables (recorded.anchor) may be absent: checked above
        check_toml_keys(name, table, required=keys.required, optional=keys.optional)


def parse_scenario(data: dict[str, Any]) -> Scenario:
    check_scenario_keys(data)
    recorded = dict(data["recorded"])
    anchor = recorded.pop("anchor", None)
    observed = dict(data["observed"])
    meta = dict(data["meta"])
    meta["category"] = Category(meta["category"])
    meta["verification_type"] = VerificationType(meta["verification_type"])
    fact = dict(data["fact"])
    fact["kind"] = FactKind(fact["kind"])
    provenance = dict(data["provenance"])
    provenance["kind"] = ProvenanceKind(provenance["kind"])
    return Scenario(
        schema_version=data["schema_version"],
        meta=ScenarioMeta(**meta),
        fact=StoredFact(**fact),
        recorded=RecordedState(anchor=None if anchor is None else Anchor(**anchor), **recorded),
        observed=ObservedState(**observed),
        provenance=Provenance(**provenance),
    )


def parse_truth(data: dict[str, Any]) -> Truth:
    check_toml_keys(
        "truth.toml", data, required=TRUTH_TOML_KEYS.required, optional=TRUTH_TOML_KEYS.optional
    )
    values = dict(data)
    values["review_status"] = ReviewStatus(values["review_status"])
    return Truth(**values)


def load_reference(directory: Path) -> LoadedScenario:
    return LoadedScenario(
        scenario=parse_scenario(read_toml(directory / "scenario.toml")),
        snapshots=Snapshots(
            before=read_snapshots(directory / "before"),
            after=read_snapshots(directory / "after"),
        ),
        truth=parse_truth(read_toml(directory / "truth.toml")),
    )
