"""Minimal verification environment implementing ``PolicyContext``.

Trusted side only: wraps a :class:`LoadedScenario` and exposes only the
policy-visible ``PolicyContext`` surface. Ground truth is kept private and
reaches a policy only through :meth:`VerificationEnvironment.verify`.
"""

from __future__ import annotations

from recheckbench.core.errors import ContractError
from recheckbench.core.loaded import LoadedScenario
from recheckbench.core.policy_api import (
    AgeResult,
    FactView,
    ProbeResult,
    UserReply,
    VerifyResult,
)

__all__ = ["VerificationEnvironment"]


class VerificationEnvironment:
    """Trusted-side episode environment implementing ``PolicyContext``."""

    def __init__(self, loaded: LoadedScenario) -> None:
        if not isinstance(loaded, LoadedScenario):
            raise ContractError("VerificationEnvironment: expected a LoadedScenario")
        self._loaded = loaded
        self._events: list[str] = []

    @property
    def events(self) -> tuple[str, ...]:
        """Ordered log of metered operations called during this episode."""
        return tuple(self._events)

    def fact(self) -> FactView:
        """Return the policy-visible view of the stored fact."""
        return self._loaded.scenario.fact_view()

    def get_age(self) -> AgeResult:
        """Elapsed-age probe (not implemented until Week 3)."""
        raise NotImplementedError("get_age is not implemented yet")

    def probe_content_hash(self) -> ProbeResult:
        """Raw content-hash probe (not implemented until Week 3)."""
        raise NotImplementedError("probe_content_hash is not implemented yet")

    def probe_installed_version(self) -> ProbeResult:
        """Installed-version probe (not implemented until Week 3)."""
        raise NotImplementedError("probe_installed_version is not implemented yet")

    def verify(self) -> VerifyResult:
        """Explicit verification: returns ground truth and logs one verify event."""
        still_valid = self._loaded.truth.still_valid
        self._events.append("verify")
        return VerifyResult(still_valid=still_valid)

    def ask_user(self) -> UserReply:
        """Simulated-user query (not implemented until Week 3)."""
        raise NotImplementedError("ask_user is not implemented yet")

    def __repr__(self) -> str:
        # Redacted so logs/tracebacks never leak scenario metadata or truth.
        return "VerificationEnvironment(<hidden>)"
