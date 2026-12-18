"""I-1 ground truth: the content of ``truth.toml``, kept apart from the scenario.

Trusted side only, and further restricted: only the Oracle / verification
environment may hold a ``Truth``. It must never be reachable from anything a
policy can touch, and it reaches scoring records only after the policy returns.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from recheckbench.core._validation import (
    check_bool,
    check_enum,
    check_int,
    check_relative_path,
    check_str,
    check_str_tuple,
    fail,
    set_field,
)
from recheckbench.core.constants import (
    EVIDENCE_PREFIX,
    SCENARIO_ID_PATTERN,
    SUPPORTED_SCHEMA_VERSIONS,
)

__all__ = ["ReviewStatus", "Truth"]


class ReviewStatus(StrEnum):
    """Ground-truth review lifecycle recorded in ``truth.toml``.

    ``frozen`` is deliberately absent: that state lives in the fixtures manifest.
    """

    DRAFT = "draft"
    TRUTH_PROPOSED = "truth_proposed"
    TRUTH_REVIEWED = "truth_reviewed"
    APPROVED = "approved"
    #: Test-only data that was never reviewed. Valid only for synthetic scenarios and
    #: never counts as benchmark ground truth.
    SYNTHETIC = "synthetic"


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class Truth:
    """Whether the stored fact is still valid at T1, and why we believe so."""

    schema_version: int
    scenario_id: str
    still_valid: bool
    rationale: str
    method: str
    review_status: ReviewStatus
    evidence_refs: tuple[str, ...] = ()
    verified_by: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        version = check_int("Truth", "schema_version", self.schema_version)
        if version not in SUPPORTED_SCHEMA_VERSIONS:
            raise fail("Truth", "schema_version", f"unsupported version {version}")
        check_str("Truth", "scenario_id", self.scenario_id)
        if not SCENARIO_ID_PATTERN.fullmatch(self.scenario_id):
            raise fail("Truth", "scenario_id", "must look like 'S-017'")
        check_bool("Truth", "still_valid", self.still_valid)
        check_str("Truth", "rationale", self.rationale)
        check_str("Truth", "method", self.method)
        check_enum("Truth", "review_status", self.review_status, ReviewStatus)

        refs = check_str_tuple("Truth", "evidence_refs", self.evidence_refs)
        for ref in refs:
            check_relative_path("Truth", "evidence_refs", ref)
            if not ref.startswith(EVIDENCE_PREFIX):
                raise fail("Truth", "evidence_refs", f"{ref!r} must be under '{EVIDENCE_PREFIX}'")
        reviewers = check_str_tuple("Truth", "verified_by", self.verified_by)
        if len(set(reviewers)) != len(reviewers):
            raise fail("Truth", "verified_by", "duplicate reviewer")
        if self.review_status is ReviewStatus.SYNTHETIC and reviewers:
            raise fail("Truth", "verified_by", "a synthetic truth has no reviewers (none exist)")
        set_field(self, "evidence_refs", refs)
        set_field(self, "verified_by", reviewers)

    def __repr__(self) -> str:
        # Redacted: the label must not leak through logs or tracebacks (L6).
        return f"Truth(scenario_id={self.scenario_id!r}, <hidden>)"
