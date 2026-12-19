"""Baseline policy: Always Trust.

Never probes, never verifies, never asks the user; always relies on the stored fact.
"""

from __future__ import annotations

from collections.abc import Mapping

from recheckbench.core.params import ParamValue, freeze_params
from recheckbench.core.policy_api import PolicyContext, Resolution

__all__ = ["AlwaysTrustPolicy"]


class AlwaysTrustPolicy:
    """Baseline policy that always trusts the stored fact."""

    @property
    def name(self) -> str:
        return "always_trust"

    @property
    def params(self) -> Mapping[str, ParamValue]:
        return freeze_params({})

    def decide(self, context: PolicyContext) -> Resolution:
        return Resolution(use_stored=True)
