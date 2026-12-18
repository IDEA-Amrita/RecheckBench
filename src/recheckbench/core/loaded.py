"""A fully loaded scenario as the trusted side holds it.

``LoadedScenario`` bundles the three things the loader (C-02) produces and the
verification environment (C-03) consumes. It contains the ground truth, so it is
**trusted-side only**: never pass it, or any attribute of it other than
``scenario.fact_view()``, to a policy.
"""

from __future__ import annotations

from dataclasses import dataclass

from recheckbench.core._validation import fail
from recheckbench.core.scenario import ProvenanceKind, Scenario, Snapshots
from recheckbench.core.truth import ReviewStatus, Truth

__all__ = ["LoadedScenario"]


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class LoadedScenario:
    """Scenario + snapshot bytes + ground truth, kept as three separate objects."""

    scenario: Scenario
    snapshots: Snapshots
    truth: Truth

    def __post_init__(self) -> None:
        for name, kind in (("scenario", Scenario), ("snapshots", Snapshots), ("truth", Truth)):
            if not isinstance(getattr(self, name), kind):
                raise fail("LoadedScenario", name, f"must be a {kind.__name__}")
        if self.truth.scenario_id != self.scenario.meta.scenario_id:
            raise fail("LoadedScenario", "truth", "scenario_id does not match scenario.toml")
        synthetic = self.scenario.provenance.kind is ProvenanceKind.SYNTHETIC
        if synthetic != (self.truth.review_status is ReviewStatus.SYNTHETIC):
            raise fail(
                "LoadedScenario",
                "truth",
                "review_status 'synthetic' is for synthetic scenarios and only for them",
            )
        anchor = self.scenario.recorded.anchor
        if anchor is not None and anchor.path not in {file.path for file in self.snapshots.before}:
            raise fail(
                "LoadedScenario",
                "snapshots",
                f"anchor '{anchor.path}' has no file in before/",
            )

    @property
    def scenario_id(self) -> str:
        return self.scenario.meta.scenario_id

    def __repr__(self) -> str:
        return f"LoadedScenario(scenario_id={self.scenario_id!r}, <hidden>)"
