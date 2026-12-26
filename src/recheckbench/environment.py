"""Minimal verification environment implementing ``PolicyContext``.

Trusted side only: wraps a :class:`LoadedScenario` and exposes only the
policy-visible ``PolicyContext`` surface. Ground truth is kept private and
reaches a policy only through :meth:`VerificationEnvironment.verify`.
"""

from __future__ import annotations

import hashlib

from recheckbench.core.enums import ProbeStatus, ProbeType
from recheckbench.core.errors import ContractError
from recheckbench.core.loaded import LoadedScenario
from recheckbench.core.policy_api import (
    AgeResult,
    FactView,
    ProbeResult,
    UserReply,
    VerifyResult,
)
from recheckbench.core.records import EventKind, EventRecord
from recheckbench.core.scenario import version_signal

__all__ = ["VerificationEnvironment"]


class VerificationEnvironment:
    """Trusted-side episode environment implementing ``PolicyContext``."""

    def __init__(self, loaded: LoadedScenario) -> None:
        if not isinstance(loaded, LoadedScenario):
            raise ContractError("VerificationEnvironment: expected a LoadedScenario")
        self._loaded = loaded
        self._events: list[EventRecord] = []

    @property
    def events(self) -> tuple[EventRecord, ...]:
        """Ordered log of metered operations called during this episode."""
        return tuple(self._events)

    def _record_probe(
        self,
        probe_type: ProbeType,
        *,
        age_value: int | None = None,
        probe_status: ProbeStatus | None = None,
    ) -> None:
        self._events.append(
            EventRecord(
                seq=len(self._events),
                kind=EventKind.PROBE,
                modeled_cost=0.0,
                probe_type=probe_type,
                age_value=age_value,
                probe_status=probe_status,
            )
        )

    def fact(self) -> FactView:
        """Return the policy-visible view of the stored fact."""
        return self._loaded.scenario.fact_view()

    def get_age(self) -> AgeResult:
        """Return the scenario's observed elapsed age in days and log one age probe."""
        days = self._loaded.scenario.observed.elapsed_age_days
        self._record_probe(ProbeType.AGE, age_value=days)
        return AgeResult(days=days)

    def probe_content_hash(self) -> ProbeResult:
        """Compare raw bytes of the anchored file in before/ and after/ snapshots."""
        anchor = self._loaded.scenario.recorded.anchor
        if anchor is None:
            status = ProbeStatus.NOT_APPLICABLE
        else:
            before_bytes = next(
                (f.content for f in self._loaded.snapshots.before if f.path == anchor.path),
                None,
            )
            after_bytes = next(
                (f.content for f in self._loaded.snapshots.after if f.path == anchor.path),
                None,
            )
            if before_bytes is None or after_bytes is None:
                status = ProbeStatus.MISSING
            elif hashlib.sha256(before_bytes).digest() == hashlib.sha256(after_bytes).digest():
                status = ProbeStatus.UNCHANGED
            else:
                status = ProbeStatus.CHANGED
        self._record_probe(ProbeType.HASH_RAW, probe_status=status)
        return ProbeResult(probe=ProbeType.HASH_RAW, status=status)

    def probe_installed_version(self) -> ProbeResult:
        """Compare recorded and observed package versions from the scenario fixture."""
        recorded = self._loaded.scenario.recorded
        observed = self._loaded.scenario.observed
        if recorded.package is None:
            status = ProbeStatus.NOT_APPLICABLE
        else:
            status = version_signal(recorded.version, observed.version)
        self._record_probe(ProbeType.VERSION, probe_status=status)
        return ProbeResult(probe=ProbeType.VERSION, status=status)

    def verify(self) -> VerifyResult:
        """Explicit verification: returns ground truth and logs one verify event."""
        still_valid = self._loaded.truth.still_valid
        verification_type = self._loaded.scenario.meta.verification_type
        self._events.append(
            EventRecord(
                seq=len(self._events),
                kind=EventKind.VERIFY,
                modeled_cost=0.0,
                verification_type=verification_type,
                returned_still_valid=still_valid,
            )
        )
        return VerifyResult(still_valid=still_valid)

    def ask_user(self) -> UserReply:
        """Simulated-user query (not implemented until Week 3)."""
        raise NotImplementedError("ask_user is not implemented yet")

    def __repr__(self) -> str:
        # Redacted so logs/tracebacks never leak scenario metadata or truth.
        return "VerificationEnvironment(<hidden>)"
