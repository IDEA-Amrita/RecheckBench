"""I-4 event and episode records (doc 04, section 9).

Trusted side only.

**Event records are the canonical execution history.** An episode is its ordered
``EventRecord`` list plus the policy's resolution. Every aggregate in the episode
table (probe and verification counts, modelled costs, interruption counts) is
*derived* from the events by :meth:`EventSummary.from_events`; an ``EpisodeRecord``
has no count fields that could disagree with its events.

Hidden metadata and truth enter a scoring record only after the policy has returned:

1. During the episode the environment builds ``EventRecord``s and, when the policy
   returns, an :class:`EpisodeTrace`. A trace holds no category, source group or truth.
2. :meth:`EpisodeRecord.finalize` combines the finished trace with the
   :class:`~recheckbench.core.loaded.LoadedScenario` and checks the events against the
   scenario (declared verification type, and TC-02: ``verify()`` returned the truth).

``EPISODE_COLUMNS`` / ``EVENTS_TABLE_COLUMNS`` are the authoritative column lists for
``records.csv`` / ``events.csv``. ``to_row()`` yields native Python values; the
harness owns number and line-ending formatting.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, fields
from enum import Enum, StrEnum
from typing import Any

from recheckbench.core._validation import (
    check_bool,
    check_enum,
    check_int,
    check_number,
    check_optional_bool,
    check_optional_enum,
    check_str,
    fail,
    set_field,
)
from recheckbench.core.config import UserConfig
from recheckbench.core.constants import SCENARIO_ID_PATTERN, SUPPORTED_SCHEMA_VERSIONS
from recheckbench.core.enums import ProbeStatus, ProbeType
from recheckbench.core.errors import ContractError
from recheckbench.core.loaded import LoadedScenario
from recheckbench.core.params import Params, canonical_params, freeze_params
from recheckbench.core.policy_api import Resolution
from recheckbench.core.scenario import Category, VerificationType

__all__ = [
    "EPISODE_COLUMNS",
    "EPISODE_KEY_COLUMNS",
    "EVENTS_TABLE_COLUMNS",
    "EVENT_COLUMNS",
    "SUMMARY_COLUMNS",
    "EpisodeRecord",
    "EpisodeTrace",
    "EventKind",
    "EventRecord",
    "EventSummary",
    "distinct_observations",
]


class EventKind(StrEnum):
    """The three things a policy can spend: a probe, a verification, a question."""

    PROBE = "probe"
    VERIFY = "verify"
    ASK = "ask"


def _plain(value: object) -> object:
    return value.value if isinstance(value, Enum) else value


@dataclass(frozen=True, slots=True, kw_only=True)
class EventRecord:
    """One metered call during an episode, in call order.

    Which optional fields are set depends on ``kind``:

    * ``PROBE`` + ``age``: ``age_value`` (whole days).
    * ``PROBE`` + hash/version: ``probe_status``.
    * ``VERIFY``: ``verification_type`` and ``returned_still_valid`` (= truth, TC-02).
    * ``ASK``: ``user_answered`` and, when answered, ``user_says_valid``.

    ``modeled_cost`` is in milliseconds from the cost model (I-6): a deterministic
    constant per event type (per probe type, per verification type), never a measured
    time. Questions are counted as interruptions, not costed, so an ``ASK`` event must
    cost ``0``. A ``VERIFY`` event always records its ``verification_type``, so cost can
    be analysed by type from the events alone.
    """

    seq: int
    kind: EventKind
    modeled_cost: float
    probe_type: ProbeType | None = None
    age_value: int | None = None
    probe_status: ProbeStatus | None = None
    verification_type: VerificationType | None = None
    returned_still_valid: bool | None = None
    user_answered: bool | None = None
    user_says_valid: bool | None = None

    def __post_init__(self) -> None:
        o = "EventRecord"
        check_int(o, "seq", self.seq, minimum=0)
        check_enum(o, "kind", self.kind, EventKind)
        set_field(
            self, "modeled_cost", check_number(o, "modeled_cost", self.modeled_cost, minimum=0)
        )
        check_optional_enum(o, "probe_type", self.probe_type, ProbeType)
        check_optional_enum(o, "probe_status", self.probe_status, ProbeStatus)
        check_optional_enum(o, "verification_type", self.verification_type, VerificationType)
        check_optional_bool(o, "returned_still_valid", self.returned_still_valid)
        check_optional_bool(o, "user_answered", self.user_answered)
        check_optional_bool(o, "user_says_valid", self.user_says_valid)
        if self.age_value is not None:
            check_int(o, "age_value", self.age_value, minimum=0)

        used = {
            "probe_type": self.probe_type,
            "age_value": self.age_value,
            "probe_status": self.probe_status,
            "verification_type": self.verification_type,
            "returned_still_valid": self.returned_still_valid,
            "user_answered": self.user_answered,
            "user_says_valid": self.user_says_valid,
        }
        if self.kind is EventKind.PROBE:
            if self.probe_type is None:
                raise fail(o, "probe_type", "required for a probe event")
            if self.probe_type is ProbeType.AGE:
                allowed = {"probe_type", "age_value"}
            else:
                allowed = {"probe_type", "probe_status"}
        elif self.kind is EventKind.VERIFY:
            allowed = {"verification_type", "returned_still_valid"}
        else:
            allowed = {"user_answered", "user_says_valid"}
        required = allowed - ({"user_says_valid"} if self.kind is EventKind.ASK else set())
        for name in sorted(required):
            if used[name] is None:
                raise fail(o, name, f"required for a {self.kind.value} event")
        for name, value in used.items():
            if value is not None and name not in allowed:
                raise fail(o, name, f"not allowed for this {self.kind.value} event")
        if self.kind is EventKind.ASK:
            if self.user_answered and self.user_says_valid is None:
                raise fail(o, "user_says_valid", "required when user_answered=True")
            if not self.user_answered and self.user_says_valid is not None:
                raise fail(o, "user_says_valid", "must be None when user_answered=False")
            if self.modeled_cost != 0:
                raise fail(o, "modeled_cost", "questions are counted, not costed (must be 0)")

    def to_row(self) -> dict[str, object]:
        return {f.name: _plain(getattr(self, f.name)) for f in fields(self)}


EVENT_COLUMNS: tuple[str, ...] = tuple(f.name for f in fields(EventRecord))


@dataclass(frozen=True, slots=True, kw_only=True)
class EventSummary:
    """Aggregates of one episode's events. Always derived, never entered by hand.

    ``asked``, ``answered``, ``timed_out`` and ``user_answer_correct`` are counts
    (0 or 1 for a policy that asks at most once). ``user_answer_correct`` counts the
    answered questions whose answer equals the truth; incorrect answers are
    ``answered - user_answer_correct``. Costs are in milliseconds.
    """

    n_probe_age: int
    n_probe_hash_raw: int
    n_probe_version: int
    n_verify_reread_region: int
    n_verify_check_dependency: int
    n_verify_run_tests: int
    modeled_cost_probe: float
    modeled_cost_verify: float
    asked: int
    answered: int
    timed_out: int
    user_answer_correct: int

    @classmethod
    def from_events(cls, events: Iterable[EventRecord], *, truth_still_valid: bool) -> EventSummary:
        log = tuple(events)

        def probes(kind: ProbeType) -> int:
            return sum(1 for e in log if e.kind is EventKind.PROBE and e.probe_type is kind)

        def verifications(kind: VerificationType) -> int:
            return sum(1 for e in log if e.kind is EventKind.VERIFY and e.verification_type is kind)

        asks = [e for e in log if e.kind is EventKind.ASK]
        answered = [e for e in asks if e.user_answered]
        return cls(
            n_probe_age=probes(ProbeType.AGE),
            n_probe_hash_raw=probes(ProbeType.HASH_RAW),
            n_probe_version=probes(ProbeType.VERSION),
            n_verify_reread_region=verifications(VerificationType.REREAD_REGION),
            n_verify_check_dependency=verifications(VerificationType.CHECK_DEPENDENCY),
            n_verify_run_tests=verifications(VerificationType.RUN_TESTS),
            modeled_cost_probe=sum(e.modeled_cost for e in log if e.kind is EventKind.PROBE),
            modeled_cost_verify=sum(e.modeled_cost for e in log if e.kind is EventKind.VERIFY),
            asked=len(asks),
            answered=len(answered),
            timed_out=len(asks) - len(answered),
            user_answer_correct=sum(1 for e in answered if e.user_says_valid == truth_still_valid),
        )

    def to_row(self) -> dict[str, Any]:
        return {f.name: getattr(self, f.name) for f in fields(self)}


SUMMARY_COLUMNS: tuple[str, ...] = tuple(f.name for f in fields(EventSummary))


def _check_events(owner: str, value: object) -> tuple[EventRecord, ...]:
    if isinstance(value, (str, bytes)) or not hasattr(value, "__iter__"):
        raise fail(owner, "events", "must be a sequence of EventRecord")
    events = tuple(value)
    if not all(isinstance(event, EventRecord) for event in events):
        raise fail(owner, "events", "must contain only EventRecord")
    if [event.seq for event in events] != list(range(len(events))):
        raise fail(owner, "events", "seq must run 0..n-1 in call order")
    constants: dict[tuple[object, ...], float] = {}
    for event in events:  # D-08: a modelled cost is a constant of the event type
        key = (event.kind, event.probe_type, event.verification_type)
        if constants.setdefault(key, event.modeled_cost) != event.modeled_cost:
            raise fail(owner, "events", f"event {event.seq}: modeled cost differs within a type")
    return events


@dataclass(frozen=True, slots=True, kw_only=True)
class EpisodeTrace:
    """Everything observable about one episode *before* scoring.

    Carries no category, source group or truth label. (Verify events do record the
    value ``verify()`` returned; the trace is trusted-side data and is never shown
    to a policy.) Every episode has a ``user``: user simulation is global and
    ``ask_user()`` is common to all policies.
    """

    policy: str
    policy_params: Params
    scenario_id: str
    replicate: int
    resolution: Resolution
    events: tuple[EventRecord, ...]
    user: UserConfig

    def __post_init__(self) -> None:
        o = "EpisodeTrace"
        check_str(o, "policy", self.policy)
        set_field(self, "policy_params", freeze_params(dict(self.policy_params)))
        check_str(o, "scenario_id", self.scenario_id)
        if not SCENARIO_ID_PATTERN.fullmatch(self.scenario_id):
            raise fail(o, "scenario_id", "must look like 'S-017'")
        check_int(o, "replicate", self.replicate, minimum=0)
        if not isinstance(self.resolution, Resolution):
            raise fail(o, "resolution", "must be a Resolution")
        set_field(self, "events", _check_events(o, self.events))
        if not isinstance(self.user, UserConfig):
            raise fail(o, "user", "must be a UserConfig")


#: Columns that identify an episode; repeated on every row of the events table.
EPISODE_KEY_COLUMNS: tuple[str, ...] = (
    "run_id",
    "policy",
    "policy_params",
    "user_response_p",
    "user_accuracy",
    "replicate",
    "scenario_id",
)


@dataclass(frozen=True, slots=True, kw_only=True)
class EpisodeRecord:
    """One scored episode: one row of ``records.csv``, plus its events.

    ``category``, ``source_group`` and ``truth_still_valid`` are hidden metadata and
    truth, copied in after the episode. The aggregates are the derived ``summary``.
    Use :meth:`finalize` to build one from a finished trace.
    """

    run_id: str
    policy: str
    policy_params: str
    user_response_p: float
    user_accuracy: float
    replicate: int
    scenario_id: str
    category: Category  # hidden
    source_group: str  # hidden
    truth_still_valid: bool  # hidden
    resolution_use_stored: bool
    events: tuple[EventRecord, ...]
    fixtures_digest: str
    schema_version: int

    def __post_init__(self) -> None:
        o = "EpisodeRecord"
        for name in ("run_id", "policy", "policy_params", "scenario_id", "source_group"):
            check_str(o, name, getattr(self, name))
        check_str(o, "fixtures_digest", self.fixtures_digest)
        check_enum(o, "category", self.category, Category)
        check_bool(o, "truth_still_valid", self.truth_still_valid)
        check_bool(o, "resolution_use_stored", self.resolution_use_stored)
        check_int(o, "replicate", self.replicate, minimum=0)
        for name in ("user_response_p", "user_accuracy"):
            set_field(self, name, check_number(o, name, getattr(self, name), minimum=0, maximum=1))
        set_field(self, "events", _check_events(o, self.events))
        if self.schema_version not in SUPPORTED_SCHEMA_VERSIONS:
            raise fail(o, "schema_version", f"unsupported version {self.schema_version}")
        for event in self.events:  # TC-02: an explicit verification returns the truth
            if (
                event.kind is EventKind.VERIFY
                and event.returned_still_valid != self.truth_still_valid
            ):
                raise fail(o, "events", f"event {event.seq}: verify() did not return the truth")

    @property
    def summary(self) -> EventSummary:
        """Aggregates derived from ``events``."""
        return EventSummary.from_events(self.events, truth_still_valid=self.truth_still_valid)

    @property
    def user_independent(self) -> bool:
        """True if the user simulation could not have influenced this episode.

        The user is reached only through ``ask_user()``. An episode in which no question
        was asked is identical under every user setting, so it must be counted once, not
        once per user cell (see :func:`distinct_observations`).
        """
        return not any(event.kind is EventKind.ASK for event in self.events)

    def verification_cost_by_type(self) -> dict[VerificationType, float]:
        """Modelled verification cost (ms) per verification type, from the events."""
        costs = dict.fromkeys(VerificationType, 0.0)
        for event in self.events:
            if event.kind is EventKind.VERIFY and event.verification_type is not None:
                costs[event.verification_type] += event.modeled_cost
        return costs

    @classmethod
    def finalize(
        cls,
        trace: EpisodeTrace,
        loaded: LoadedScenario,
        *,
        run_id: str,
        fixtures_digest: str,
    ) -> EpisodeRecord:
        """Score a finished episode: attach hidden metadata and truth to the trace."""
        if trace.scenario_id != loaded.scenario_id:
            raise fail("EpisodeRecord", "scenario_id", "trace and scenario do not match")
        declared = loaded.scenario.meta.verification_type
        for event in trace.events:
            if event.kind is EventKind.VERIFY and event.verification_type is not declared:
                raise fail(
                    "EpisodeRecord",
                    "events",
                    f"event {event.seq}: verification type is not the scenario's declared type",
                )
        return cls(
            run_id=run_id,
            policy=trace.policy,
            policy_params=canonical_params(trace.policy_params),
            user_response_p=trace.user.response_p,
            user_accuracy=trace.user.accuracy,
            replicate=trace.replicate,
            scenario_id=trace.scenario_id,
            category=loaded.scenario.meta.category,
            source_group=loaded.scenario.meta.source_group,
            truth_still_valid=loaded.truth.still_valid,
            resolution_use_stored=trace.resolution.use_stored,
            events=trace.events,
            fixtures_digest=fixtures_digest,
            schema_version=loaded.scenario.schema_version,
        )

    def to_row(self) -> dict[str, Any]:
        """The ``records.csv`` row: identity, resolution, derived summary, provenance."""
        row: dict[str, Any] = {name: _plain(getattr(self, name)) for name in _IDENTITY_COLUMNS}
        row.update(self.summary.to_row())
        row["user_independent"] = self.user_independent
        row.update({name: getattr(self, name) for name in _PROVENANCE_COLUMNS})
        return row

    def event_rows(self) -> list[dict[str, Any]]:
        """The ``events.csv`` rows: the episode key plus one event, in call order."""
        key = {name: getattr(self, name) for name in EPISODE_KEY_COLUMNS}
        return [{**key, **event.to_row()} for event in self.events]


_IDENTITY_COLUMNS = (
    *EPISODE_KEY_COLUMNS,
    "category",
    "source_group",
    "truth_still_valid",
    "resolution_use_stored",
)
_PROVENANCE_COLUMNS = ("fixtures_digest", "schema_version")

#: Derived columns after the event aggregates (not in doc 04, section 9.1: see ADR R-7).
_DERIVED_COLUMNS = ("user_independent",)

EPISODE_COLUMNS: tuple[str, ...] = (
    *_IDENTITY_COLUMNS,
    *SUMMARY_COLUMNS,
    *_DERIVED_COLUMNS,
    *_PROVENANCE_COLUMNS,
)
EVENTS_TABLE_COLUMNS: tuple[str, ...] = (*EPISODE_KEY_COLUMNS, *EVENT_COLUMNS)


def distinct_observations(records: Iterable[EpisodeRecord]) -> list[EpisodeRecord]:
    """The independent observations among ``records``, in input order.

    Use this before any aggregation that pools episodes across user settings (counting
    policies, scenarios or episodes in a total, the cluster bootstrap, Pareto points).
    The user is reached only through ``ask_user()``, so an episode that asked nothing is
    the same observation in every user cell; counting it nine times would give a policy
    that never asks nine times the weight. Episodes that asked are kept as they are.

    Within one ``(run_id, policy, policy_params, scenario_id, replicate)`` the first
    user-independent episode is kept and the others are dropped, *provided* they really
    are identical (same resolution and same events). Anything else means the harness
    seeded or ran episodes differently across user cells, which is a defect, so it is
    an error rather than a silent choice. Per-cell tables should keep every row.
    """
    kept: list[EpisodeRecord] = []
    first: dict[tuple[object, ...], EpisodeRecord] = {}
    asked: set[tuple[object, ...]] = set()
    for record in records:
        key = (
            record.run_id,
            record.policy,
            record.policy_params,
            record.scenario_id,
            record.replicate,
        )
        if not record.user_independent:
            asked.add(key)
            kept.append(record)
            continue
        seen = first.setdefault(key, record)
        if seen is record:
            kept.append(record)
        elif (seen.resolution_use_stored, seen.events) != (
            record.resolution_use_stored,
            record.events,
        ):
            raise ContractError(
                "distinct_observations: episodes that asked no question differ across user "
                f"settings for {record.policy} on {record.scenario_id} (replicate "
                f"{record.replicate}); the harness must not make them depend on the user cell"
            )
    if asked & first.keys():
        raise ContractError(
            "distinct_observations: the same episode asked a question under one user setting "
            "and none under another; asking must not depend on the user cell"
        )
    return kept
