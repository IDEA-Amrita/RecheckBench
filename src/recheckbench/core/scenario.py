"""I-1 scenario schema: the *non-truth* half of a scenario (``scenario.toml``).

Trusted side only. Policies never receive a ``Scenario``; they receive the
``FactView`` returned by :meth:`Scenario.fact_view` through ``PolicyContext.fact()``.

Visibility of each part (see ``docs/contracts/scenario-schema.md``):

==================  ===========================================================
``ScenarioMeta``    HIDDEN: opaque ID, category, source group, verification type
``StoredFact``      ``text`` visible; ``kind`` HIDDEN
``RecordedState``   anchor, package, version visible; ``age_origin`` HIDDEN
``ObservedState``   not visible directly; surfaces only as probe results
``Provenance``      HIDDEN
==================  ===========================================================

The ground truth is *not* part of this module; see ``recheckbench.core.truth``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import StrEnum

from recheckbench.core._validation import (
    check_date,
    check_enum,
    check_int,
    check_optional_str,
    check_optional_version,
    check_package_version,
    check_relative_path,
    check_str,
    check_utc_datetime,
    fail,
    set_field,
)
from recheckbench.core.constants import (
    SCENARIO_ID_PATTERN,
    SECONDS_PER_AGE_DAY,
    SOURCE_GROUP_PATTERN,
    SUPPORTED_SCHEMA_VERSIONS,
    is_synthetic_id,
)
from recheckbench.core.enums import ProbeStatus
from recheckbench.core.errors import ContractError
from recheckbench.core.policy_api import Anchor, FactView

__all__ = [
    "Category",
    "FactKind",
    "ObservedState",
    "Provenance",
    "ProvenanceKind",
    "RecordedState",
    "Scenario",
    "ScenarioMeta",
    "SnapshotFile",
    "Snapshots",
    "StoredFact",
    "VerificationType",
    "elapsed_days",
    "version_signal",
]


class Category(StrEnum):
    """Change category. HIDDEN: it correlates with the truth label."""

    HARMFUL_DRIFT = "harmful_drift"
    HARMLESS_CHANGE = "harmless_change"
    PACKAGE_BUMP = "package_bump"
    CONFLICTING_SIGNALS = "conflicting_signals"
    UNCHANGED_CONTROL = "unchanged_control"


class FactKind(StrEnum):
    """What sort of claim a stored fact is. HIDDEN from policies."""

    FILE_PATH = "file_path"
    API_SIGNATURE = "api_signature"
    DEPENDENCY_REQUIREMENT = "dependency_requirement"
    ARCHITECTURE_DECISION = "architecture_decision"
    FAILED_APPROACH = "failed_approach"
    CONFIGURATION_VALUE = "configuration_value"


class VerificationType(StrEnum):
    """How a real agent would verify the fact; selects the modelled cost, not the answer.

    Scenario/environment metadata. HIDDEN from policies: a policy calls ``verify()``
    and never learns, or chooses, the type (Q-11).
    """

    REREAD_REGION = "reread_region"
    CHECK_DEPENDENCY = "check_dependency"
    RUN_TESTS = "run_tests"


class ProvenanceKind(StrEnum):
    """Where a scenario's data came from."""

    REAL = "real"
    #: Hand-written contract/test data. Never counts towards the 40-48 release suite.
    SYNTHETIC = "synthetic"


def elapsed_days(start: datetime, end: datetime) -> int:
    """The definition of a fact's age: the number of *completed* 24-hour periods.

    ``start`` is when the fact was stored (T0) and ``end`` is when the world is
    observed (T1). Both must be timezone-aware; both are normalised to UTC first. The
    result is ``floor((end - start) / 86 400 seconds)`` in absolute time, so UTC
    offsets and daylight-saving changes do not matter, and 23 h 59 min is 0 days.
    """
    start_utc = check_utc_datetime("elapsed_days", "start", start)
    end_utc = check_utc_datetime("elapsed_days", "end", end)
    seconds = (end_utc - start_utc).total_seconds()
    if seconds < 0:
        raise ContractError("elapsed_days: end must not be before start")
    return int(seconds // SECONDS_PER_AGE_DAY)


def version_signal(recorded: str | None, observed: str | None) -> ProbeStatus:
    """The definition of the installed-version signal (D-07). Pure; no host access.

    Versions are opaque strings recorded in the fixture (never read from the machine).
    They are compared **exactly**: case-sensitive, character for character, with no
    normalisation, no trimming and no semantic (PEP 440) parsing, so ``"1.0"`` and
    ``"1.0.0"`` differ and ``"1.0"`` and ``"1.0+local"`` differ. The scenario types
    reject whitespace and non-ASCII in a version, so there is nothing to trim.

    * no recorded version -> ``NOT_APPLICABLE`` (there is nothing to compare);
    * recorded, no observed version (the package is gone) -> ``MISSING``;
    * identical strings -> ``UNCHANGED``; any other pair -> ``CHANGED``.

    ``MISSING`` and ``NOT_APPLICABLE`` are never ``UNCHANGED``.
    """
    check_optional_version("version_signal", "recorded", recorded)
    check_optional_version("version_signal", "observed", observed)
    if recorded is None:
        return ProbeStatus.NOT_APPLICABLE
    if observed is None:
        return ProbeStatus.MISSING
    return ProbeStatus.UNCHANGED if recorded == observed else ProbeStatus.CHANGED


def _check_schema_version(owner: str, value: object) -> int:
    version = check_int(owner, "schema_version", value)
    if version not in SUPPORTED_SCHEMA_VERSIONS:
        raise fail(owner, "schema_version", f"unsupported version {version}")
    return version


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class ScenarioMeta:
    """HIDDEN metadata: scoring, statistics and the environment's cost model."""

    scenario_id: str
    category: Category
    source_group: str
    verification_type: VerificationType
    notes: str | None = None

    def __post_init__(self) -> None:
        check_str("ScenarioMeta", "scenario_id", self.scenario_id)
        if not SCENARIO_ID_PATTERN.fullmatch(self.scenario_id):
            raise fail("ScenarioMeta", "scenario_id", "must look like 'S-017'")
        check_enum("ScenarioMeta", "category", self.category, Category)
        check_str("ScenarioMeta", "source_group", self.source_group)
        if not SOURCE_GROUP_PATTERN.fullmatch(self.source_group):
            raise fail("ScenarioMeta", "source_group", "must be a lower-case slug")
        check_enum("ScenarioMeta", "verification_type", self.verification_type, VerificationType)
        check_optional_str("ScenarioMeta", "notes", self.notes)

    def __repr__(self) -> str:
        # Redacted: category must not leak through logs or tracebacks (L6).
        return f"ScenarioMeta(scenario_id={self.scenario_id!r}, <hidden>)"


@dataclass(frozen=True, slots=True, kw_only=True)
class StoredFact:
    """The one primary claim the agent stored (one fact per scenario for the MVP, Q-09)."""

    text: str
    kind: FactKind

    def __post_init__(self) -> None:
        check_str("StoredFact", "text", self.text)
        check_enum("StoredFact", "kind", self.kind, FactKind)


@dataclass(frozen=True, slots=True, kw_only=True)
class RecordedState:
    """What the agent recorded at time T0.

    ``age_origin`` is T0: when the fact was stored, i.e. the commit or release time the
    fact was derived from. It must be timezone-aware and is normalised to UTC. Hidden
    audit field; a policy only ever sees the resulting age. Absent for synthetic
    scenarios. ``version`` is an exact, opaque string (see :func:`version_signal`).
    """

    age_origin: datetime | None = None
    anchor: Anchor | None = None
    package: str | None = None
    version: str | None = None

    def __post_init__(self) -> None:
        if self.age_origin is not None:
            set_field(
                self,
                "age_origin",
                check_utc_datetime("RecordedState", "age_origin", self.age_origin),
            )
        if self.anchor is not None and not isinstance(self.anchor, Anchor):
            raise fail("RecordedState", "anchor", "must be an Anchor or None")
        check_optional_str("RecordedState", "package", self.package)
        check_optional_version("RecordedState", "version", self.version)
        check_package_version("RecordedState", self.package, self.version)


@dataclass(frozen=True, slots=True, kw_only=True)
class ObservedState:
    """What the world looks like at time T1 (never read from the host machine).

    ``elapsed_age_days`` is the fact's age at T1 in whole days, stored (not computed
    at run time). ``observed_at`` is T1, timezone-aware and normalised to UTC. For real
    scenarios ``elapsed_age_days`` must equal ``elapsed_days(age_origin, observed_at)``. ``version=None`` while ``RecordedState.package`` is set means the
    package is gone at T1 (probe status ``missing``).
    """

    elapsed_age_days: int
    observed_at: datetime | None = None
    version: str | None = None

    def __post_init__(self) -> None:
        check_int("ObservedState", "elapsed_age_days", self.elapsed_age_days, minimum=0)
        if self.observed_at is not None:
            set_field(
                self,
                "observed_at",
                check_utc_datetime("ObservedState", "observed_at", self.observed_at),
            )
        check_optional_version("ObservedState", "version", self.version)


@dataclass(frozen=True, slots=True, kw_only=True)
class Provenance:
    """Where a scenario came from and under what licence. HIDDEN from policies.

    ``kind=REAL`` requires every source field. ``kind=SYNTHETIC`` forbids them
    (nothing about a synthetic example may pretend to be real) and requires ``note``.
    """

    kind: ProvenanceKind
    authored_by: str
    source_url: str | None = None
    revision_before: str | None = None
    revision_after: str | None = None
    retrieved_on: date | None = None
    license_spdx: str | None = None
    attribution: str | None = None
    note: str | None = None

    _SOURCE_FIELDS = (
        "source_url",
        "revision_before",
        "revision_after",
        "retrieved_on",
        "license_spdx",
        "attribution",
    )

    def __post_init__(self) -> None:
        check_enum("Provenance", "kind", self.kind, ProvenanceKind)
        check_str("Provenance", "authored_by", self.authored_by)
        for name in ("source_url", "revision_before", "revision_after", "license_spdx"):
            check_optional_str("Provenance", name, getattr(self, name))
        check_optional_str("Provenance", "attribution", self.attribution)
        check_optional_str("Provenance", "note", self.note)
        if self.retrieved_on is not None:
            check_date("Provenance", "retrieved_on", self.retrieved_on)

        present = [name for name in self._SOURCE_FIELDS if getattr(self, name) is not None]
        if self.kind is ProvenanceKind.REAL:
            missing = [name for name in self._SOURCE_FIELDS if name not in present]
            if missing:
                raise ContractError(f"Provenance: a real scenario requires {', '.join(missing)}")
        else:
            if present:
                raise ContractError(
                    "Provenance: a synthetic scenario must not set "
                    f"{', '.join(present)} (no invented sources)"
                )
            if self.note is None:
                raise fail("Provenance", "note", "required for a synthetic scenario")


@dataclass(frozen=True, slots=True, kw_only=True)
class Scenario:
    """One scenario without its ground truth (the content of ``scenario.toml``)."""

    schema_version: int
    meta: ScenarioMeta
    fact: StoredFact
    recorded: RecordedState
    observed: ObservedState
    provenance: Provenance

    def __post_init__(self) -> None:
        _check_schema_version("Scenario", self.schema_version)
        for name, kind in (
            ("meta", ScenarioMeta),
            ("fact", StoredFact),
            ("recorded", RecordedState),
            ("observed", ObservedState),
            ("provenance", Provenance),
        ):
            if not isinstance(getattr(self, name), kind):
                raise fail("Scenario", name, f"must be a {kind.__name__}")
        if self.observed.version is not None and self.recorded.package is None:
            raise fail("Scenario", "observed.version", "requires recorded.package to be set")
        self._check_age()
        self._check_id_range()

    def _check_age(self) -> None:
        start, end = self.recorded.age_origin, self.observed.observed_at
        if self.provenance.kind is ProvenanceKind.SYNTHETIC:
            if start is not None or end is not None:
                raise fail("Scenario", "age_origin", "synthetic scenarios record no timestamps")
            return
        if start is None or end is None:
            raise fail(
                "Scenario",
                "age_origin",
                "a real scenario needs recorded.age_origin and observed.observed_at",
            )
        expected = elapsed_days(start, end)
        if self.observed.elapsed_age_days != expected:
            raise fail(
                "Scenario",
                "observed.elapsed_age_days",
                f"is {self.observed.elapsed_age_days} but the timestamps give {expected}",
            )

    def _check_id_range(self) -> None:
        synthetic = self.provenance.kind is ProvenanceKind.SYNTHETIC
        if is_synthetic_id(self.meta.scenario_id) != synthetic:
            raise fail(
                "Scenario",
                "meta.scenario_id",
                "S-900..S-999 are reserved for synthetic scenarios and for nothing else",
            )

    def fact_view(self) -> FactView:
        """Project the policy-visible part of this scenario.

        This is the single definition of what ``PolicyContext.fact()`` may reveal.
        """
        return FactView(
            text=self.fact.text,
            anchor=self.recorded.anchor,
            package=self.recorded.package,
            recorded_version=self.recorded.version,
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class SnapshotFile:
    """One snapshot excerpt as raw bytes (no decoding, no newline translation)."""

    path: str
    content: bytes

    def __post_init__(self) -> None:
        check_relative_path("SnapshotFile", "path", self.path)
        if not isinstance(self.content, bytes):
            raise fail("SnapshotFile", "content", "must be bytes (read files in binary mode)")


def _sorted_unique(owner: str, field: str, files: object) -> tuple[SnapshotFile, ...]:
    if isinstance(files, (str, bytes)) or not hasattr(files, "__iter__"):
        raise fail(owner, field, "must be a sequence of SnapshotFile")
    items = tuple(files)
    for item in items:
        if not isinstance(item, SnapshotFile):
            raise fail(owner, field, "must contain only SnapshotFile")
    paths = [item.path for item in items]
    if len(set(paths)) != len(paths):
        raise fail(owner, field, "duplicate paths")
    return tuple(sorted(items, key=lambda item: item.path))


@dataclass(frozen=True, slots=True, kw_only=True)
class Snapshots:
    """The ``before/`` and ``after/`` excerpts of one scenario, sorted by path.

    ``after`` may legitimately lack the anchor file (deleted or moved): that is the
    explicit "missing" case policies must handle.
    """

    before: tuple[SnapshotFile, ...] = ()
    after: tuple[SnapshotFile, ...] = ()

    def __post_init__(self) -> None:
        set_field(self, "before", _sorted_unique("Snapshots", "before", self.before))
        set_field(self, "after", _sorted_unique("Snapshots", "after", self.after))
