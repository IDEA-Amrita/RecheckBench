"""M2 Unnecessary Verification Rate metric and summary CSV output (Member D).

Implements ``docs/contracts/policy-and-metric-rules.md`` (sections 6, 6.2, and 7):

* ``verify_calls = n_verify_reread_region + n_verify_check_dependency + n_verify_run_tests``
  (from :attr:`EpisodeRecord.summary`). Probes are excluded; verifications triggered
  after an unanswered ``ask_user()`` timeout are included.
* Primary rate: valid-truth episodes with at least one verification call divided by all
  valid-truth episodes (Q-03). Undefined (``None`` / ``"n/a"``) when ``valid_total == 0``.
* Secondary rate (``unnecessary_verify_share``): verification calls on valid-truth
  episodes divided by all verification calls. Undefined (``None`` / ``"n/a"``) when
  ``total_verify_calls == 0``.
* Within one replicate the rate is summed numerator / summed denominator; across
  replicates the reported rate is the mean of defined per-replicate rates (with min/max).
* Pooled views (``per_user_cell=False``) apply
  :func:`~recheckbench.core.records.distinct_observations` first.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from recheckbench.core.records import EpisodeRecord
from recheckbench.metrics._common import (
    DEFAULT_PRECISION,
    group_by_replicate,
    group_records,
    safe_rate,
    scope_records,
    summarize_rates,
    validate_records,
    write_metric_csv,
)

__all__ = [
    "UNNECESSARY_VERIFICATION_COLUMNS",
    "UnnecessaryVerificationRow",
    "compute_unnecessary_verification",
    "is_unnecessary_verification",
    "verify_call_count",
    "write_unnecessary_verification_csv",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class UnnecessaryVerificationRow:
    """Aggregated M2 unnecessary verification metrics for one group of episodes."""

    run_id: str
    policy: str
    policy_params: str
    user_response_p: float | None
    user_accuracy: float | None
    category: str | None
    replicates: int
    unnecessary_verify_n: int
    valid_total: int
    unnecessary_verify_calls: int
    total_verify_calls: int
    total_episodes: int
    unnecessary_verification_rate: float | None
    unnecessary_verification_rate_min: float | None
    unnecessary_verification_rate_max: float | None
    unnecessary_verify_share: float | None

    def to_row(self) -> dict[str, Any]:
        """Return native Python values in :data:`UNNECESSARY_VERIFICATION_COLUMNS` order."""
        return {field.name: getattr(self, field.name) for field in fields(self)}


UNNECESSARY_VERIFICATION_COLUMNS: tuple[str, ...] = tuple(
    field.name for field in fields(UnnecessaryVerificationRow)
)

_RATE_COLUMNS = frozenset(
    {
        "unnecessary_verification_rate",
        "unnecessary_verification_rate_min",
        "unnecessary_verification_rate_max",
        "unnecessary_verify_share",
    }
)


def verify_call_count(record: EpisodeRecord) -> int:
    """Return total ``verify()`` calls in ``record`` (probes excluded)."""
    if not isinstance(record, EpisodeRecord):
        raise TypeError(f"Expected EpisodeRecord, got {type(record).__name__}")
    summary = record.summary
    return (
        summary.n_verify_reread_region
        + summary.n_verify_check_dependency
        + summary.n_verify_run_tests
    )


def is_unnecessary_verification(record: EpisodeRecord) -> bool:
    """Return ``True`` when a still-valid fact was explicitly verified at least once."""
    if not isinstance(record, EpisodeRecord):
        raise TypeError(f"Expected EpisodeRecord, got {type(record).__name__}")
    return record.truth_still_valid is True and verify_call_count(record) >= 1


def compute_unnecessary_verification(
    records: Iterable[EpisodeRecord],
    *,
    by_category: bool = False,
    per_user_cell: bool = False,
) -> list[UnnecessaryVerificationRow]:
    """Compute M2 unnecessary verification metrics grouped by policy configuration."""
    materialized = validate_records(records)
    if not materialized:
        return []

    scoped = scope_records(materialized, per_user_cell=per_user_cell)
    results: list[UnnecessaryVerificationRow] = []

    for key, group in group_records(scoped, by_category=by_category, per_user_cell=per_user_cell):
        run_id, policy, policy_params, user_p, user_a, category_value = key
        by_replicate = group_by_replicate(group)

        unnecessary_n_total = 0
        valid_count_total = 0
        unnecessary_calls_total = 0
        verify_calls_total = 0
        episode_total = 0
        replicate_rates: list[float | None] = []
        replicate_shares: list[float | None] = []

        for rep_records in by_replicate.values():
            rep_valid_total = sum(1 for r in rep_records if r.truth_still_valid is True)
            rep_unnecessary_n = 0
            rep_unnecessary_calls = 0
            rep_verify_calls = 0
            for record in rep_records:
                calls = verify_call_count(record)
                rep_verify_calls += calls
                if record.truth_still_valid is True and calls >= 1:
                    rep_unnecessary_n += 1
                    rep_unnecessary_calls += calls

            unnecessary_n_total += rep_unnecessary_n
            valid_count_total += rep_valid_total
            unnecessary_calls_total += rep_unnecessary_calls
            verify_calls_total += rep_verify_calls
            episode_total += len(rep_records)
            replicate_rates.append(safe_rate(rep_unnecessary_n, rep_valid_total))
            replicate_shares.append(safe_rate(rep_unnecessary_calls, rep_verify_calls))

        mean_rate, min_rate, max_rate = summarize_rates(replicate_rates)
        mean_share, _, _ = summarize_rates(replicate_shares)

        results.append(
            UnnecessaryVerificationRow(
                run_id=run_id,
                policy=policy,
                policy_params=policy_params,
                user_response_p=user_p,
                user_accuracy=user_a,
                category=category_value,
                replicates=len(by_replicate),
                unnecessary_verify_n=unnecessary_n_total,
                valid_total=valid_count_total,
                unnecessary_verify_calls=unnecessary_calls_total,
                total_verify_calls=verify_calls_total,
                total_episodes=episode_total,
                unnecessary_verification_rate=mean_rate,
                unnecessary_verification_rate_min=min_rate,
                unnecessary_verification_rate_max=max_rate,
                unnecessary_verify_share=mean_share,
            )
        )

    return results


def write_unnecessary_verification_csv(
    rows: Iterable[UnnecessaryVerificationRow],
    path: str | Path,
    *,
    rate_precision: int = DEFAULT_PRECISION,
) -> Path:
    """Write aggregated M2 unnecessary verification rows to a UTF-8 CSV file."""
    try:
        return write_metric_csv(
            rows,
            path,
            columns=UNNECESSARY_VERIFICATION_COLUMNS,
            row_type=UnnecessaryVerificationRow,
            nullable_float_columns=_RATE_COLUMNS,
            precision=rate_precision,
        )
    except ValueError as error:
        if "precision" in str(error):
            raise ValueError("rate_precision must be a non-negative integer") from None
        raise
