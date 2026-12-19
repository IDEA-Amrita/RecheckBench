"""Minimal scenario loader: one scenario directory -> :class:`LoadedScenario`.

Format: ``docs/contracts/scenario-schema.md`` (``schema_version = 1``). The directory holds
``scenario.toml``, ``truth.toml`` and the byte-exact ``before/`` and ``after/`` excerpts.

Scope: this reads one scenario and rejects anything that breaks the shared contract. The
manifest checksums, the directory-name rule, evidence files, reviewer rules and the
suite-level rules belong to the validator (``core.suite_rules`` for the latter).

Every problem is reported as a :class:`ContractError` that names the scenario directory.
The loader performs no network access and never reads a wall clock.
"""

from __future__ import annotations

import tomllib
from enum import Enum
from pathlib import Path
from typing import Any, TypeVar

from recheckbench.core._validation import check_toml_keys
from recheckbench.core.constants import (
    SCENARIO_TOML_TABLES,
    SCENARIO_TOML_TOP,
    TRUTH_TOML_KEYS,
)
from recheckbench.core.errors import ContractError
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

__all__ = ["load_scenario"]

SCENARIO_FILE = "scenario.toml"
TRUTH_FILE = "truth.toml"
BEFORE_DIR = "before"
AFTER_DIR = "after"

E = TypeVar("E", bound=Enum)


def load_scenario(directory: str | Path) -> LoadedScenario:
    """Load and check the scenario stored in ``directory``.

    Raises :class:`ContractError` (message starts with the directory) when the scenario is
    missing, incomplete or breaks the shared contract.
    """
    root = Path(directory)
    try:
        if not root.is_dir():
            raise ContractError("not a directory")
        scenario = _parse_scenario(_read_toml(root / SCENARIO_FILE))
        truth = _parse_truth(_read_toml(root / TRUTH_FILE))
        snapshots = Snapshots(
            before=_read_snapshots(root / BEFORE_DIR),
            after=_read_snapshots(root / AFTER_DIR),
        )
        return LoadedScenario(scenario=scenario, snapshots=snapshots, truth=truth)
    except ContractError as error:
        raise ContractError(f"{root}: {error}") from None


def _read_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:  # binary: tomllib decodes UTF-8 itself
            return tomllib.load(handle)
    except FileNotFoundError:
        raise ContractError(f"{path.name}: file not found") from None
    except tomllib.TOMLDecodeError as error:
        raise ContractError(f"{path.name}: invalid TOML ({error})") from None
    except UnicodeDecodeError:
        raise ContractError(f"{path.name}: not valid UTF-8") from None
    except OSError as error:
        raise ContractError(f"{path.name}: cannot be read ({error.strerror})") from None


def _read_snapshots(directory: Path) -> tuple[SnapshotFile, ...]:
    """Raw bytes of every file below ``directory``; an absent directory holds no files."""
    if not directory.is_dir():
        return ()
    files = []
    try:
        for file in sorted(directory.rglob("*")):
            if file.is_file():
                relative = file.relative_to(directory).as_posix()
                files.append(SnapshotFile(path=relative, content=file.read_bytes()))
    except OSError as error:
        raise ContractError(f"{directory.name}/: cannot be read ({error.strerror})") from None
    return tuple(files)


def _table(data: dict[str, Any], name: str, label: str) -> dict[str, Any]:
    value = data[name]
    if not isinstance(value, dict):
        raise ContractError(f"{label}: must be a table")
    return value


def _enum(enum_type: type[E], label: str, value: object) -> E:
    try:
        return enum_type(value)
    except ValueError:
        allowed = ", ".join(member.value for member in enum_type)
        raise ContractError(f"{label}: {value!r} is not one of: {allowed}") from None


def _check_all_tables(data: dict[str, Any]) -> None:
    """Every table of ``scenario.toml`` holds exactly the documented keys."""
    check_toml_keys(
        SCENARIO_FILE,
        data,
        required=SCENARIO_TOML_TOP.required,
        optional=SCENARIO_TOML_TOP.optional,
    )
    for dotted, keys in SCENARIO_TOML_TABLES.items():
        table: dict[str, Any] = data
        found = True
        for part in dotted.split("."):
            if part not in table:  # only optional sub-tables (recorded.anchor) can be absent
                found = False
                break
            table = _table(table, part, dotted)
        if found:
            check_toml_keys(dotted, table, required=keys.required, optional=keys.optional)


def _parse_scenario(data: dict[str, Any]) -> Scenario:
    _check_all_tables(data)
    meta = dict(_table(data, "meta", "meta"))
    fact = dict(_table(data, "fact", "fact"))
    recorded = dict(_table(data, "recorded", "recorded"))
    observed = dict(_table(data, "observed", "observed"))
    provenance = dict(_table(data, "provenance", "provenance"))

    meta["category"] = _enum(Category, "meta.category", meta["category"])
    meta["verification_type"] = _enum(
        VerificationType, "meta.verification_type", meta["verification_type"]
    )
    fact["kind"] = _enum(FactKind, "fact.kind", fact["kind"])
    provenance["kind"] = _enum(ProvenanceKind, "provenance.kind", provenance["kind"])

    anchor = recorded.pop("anchor", None)
    return Scenario(
        schema_version=data["schema_version"],
        meta=ScenarioMeta(**meta),
        fact=StoredFact(**fact),
        recorded=RecordedState(anchor=None if anchor is None else Anchor(**anchor), **recorded),
        observed=ObservedState(**observed),
        provenance=Provenance(**provenance),
    )


def _parse_truth(data: dict[str, Any]) -> Truth:
    check_toml_keys(
        TRUTH_FILE, data, required=TRUTH_TOML_KEYS.required, optional=TRUTH_TOML_KEYS.optional
    )
    values = dict(data)
    values["review_status"] = _enum(ReviewStatus, "review_status", values["review_status"])
    return Truth(**values)
