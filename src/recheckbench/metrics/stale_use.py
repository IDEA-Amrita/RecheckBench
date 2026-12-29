"""M1 Stale-Use Error Rate metric and summary CSV output (Member D).

Implements the approved M1 metric definition and aggregation rules from
``docs/contracts/policy-and-metric-rules.md`` (sections 6, 6.1, 6.5, and 7):

* A stale-use error occurs when ``truth_still_valid is False`` and
  ``resolution_use_stored is True``.
* Primary denominator is ``stale_total`` (episodes with ``truth_still_valid is False``),
  never all episodes (Q-03).
* Within one replicate, the rate is ``sum(numerators) / sum(denominators)``. Across
  replicates, the reported rate is the mean of the defined per-replicate rates, with
  ``min`` and ``max``.
* When a denominator is ``0``, the rate is undefined (``None`` in Python, ``"n/a"`` in
  CSV), never ``0``.
* Secondary column ``stale_use_rate_all`` uses the same numerator over all episodes
  (also aggregated as the mean of per-replicate rates when multiple replicates exist).
* When pooling across simulated-user cells (``per_user_cell=False``),
  :func:`~recheckbench.core.records.distinct_observations` is applied first so
  user-independent episodes are counted once instead of once per cell.

This module writes *aggregated metric summaries* only; it does not duplicate the
harness's ``records.csv`` or ``events.csv`` output.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from recheckbench.core.records import EpisodeRecord
from recheckbench.metrics._common import (
    DEFAULT_PRECISION,
    UNDEFINED_RATE,
    group_by_replicate,
    group_records,
    safe_rate,
    scope_records,
    summarize_rates,
    validate_records,
    write_metric_csv,
)

__all__ = [
    "STALE_USE_COLUMNS",
    "UNDEFINED_RATE",
    "StaleUseRow",
    "compute_stale_use",
    "is_stale_use_error",
    "write_stale_use_csv",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class StaleUseRow:
    """Aggregated M1 stale-use error metrics for one group of episodes.

    Unset optional grouping fields (``user_response_p``, ``user_accuracy``,
    ``category``) are ``None`` and written as blank cells in CSV. Undefined rates
    (denominator ``0``) are ``None`` and written as ``"n/a"`` in CSV.
    """

    run_id: str
    policy: str
    policy_params: str
    user_response_p: float | None
    user_accuracy: float | None
    category: str | None
    replicates: int
    stale_use_n: int
    stale_total: int
    total_episodes: int
    stale_use_rate: float | None
    stale_use_rate_min: float | None
    stale_use_rate_max: float | None
    stale_use_rate_all: float | None

    def to_row(self) -> dict[str, Any]:
        """Return native Python values in :data:`STALE_USE_COLUMNS` order."""
        return {field.name: getattr(self, field.name) for field in fields(self)}


#: Stable column order for the stale-use summary CSV output.
STALE_USE_COLUMNS: tuple[str, ...] = tuple(field.name for field in fields(StaleUseRow))

_RATE_COLUMNS = frozenset(
    {"stale_use_rate", "stale_use_rate_min", "stale_use_rate_max", "stale_use_rate_all"}
)


def is_stale_use_error(record: EpisodeRecord) -> bool:
    """Return ``True`` when the episode used a stored fact that was no longer valid."""
    if not isinstance(record, EpisodeRecord):
        raise TypeError(f"Expected EpisodeRecord, got {type(record).__name__}")
    return record.truth_still_valid is False and record.resolution_use_stored is True


def compute_stale_use(
    records: Iterable[EpisodeRecord],
    *,
    by_category: bool = False,
    per_user_cell: bool = False,
) -> list[StaleUseRow]:
    """Compute M1 stale-use error metrics grouped by policy configuration."""
    materialized = validate_records(records)
    if not materialized:
        return []

    scoped = scope_records(materialized, per_user_cell=per_user_cell)
    results: list[StaleUseRow] = []

    for key, group in group_records(scoped, by_category=by_category, per_user_cell=per_user_cell):
        run_id, policy, policy_params, user_p, user_a, category_value = key
        by_replicate = group_by_replicate(group)

        stale_use_total = 0
        stale_count_total = 0
        episode_total = 0
        replicate_rates: list[float | None] = []
        replicate_all_rates: list[float | None] = []

        for rep_records in by_replicate.values():
            rep_stale_total = sum(1 for r in rep_records if r.truth_still_valid is False)
            rep_stale_use_n = sum(1 for r in rep_records if is_stale_use_error(r))
            rep_total = len(rep_records)

            stale_use_total += rep_stale_use_n
            stale_count_total += rep_stale_total
            episode_total += rep_total
            replicate_rates.append(safe_rate(rep_stale_use_n, rep_stale_total))
            replicate_all_rates.append(safe_rate(rep_stale_use_n, rep_total))

        mean_rate, min_rate, max_rate = summarize_rates(replicate_rates)
        mean_all_rate, _, _ = summarize_rates(replicate_all_rates)

        results.append(
            StaleUseRow(
                run_id=run_id,
                policy=policy,
                policy_params=policy_params,
                user_response_p=user_p,
                user_accuracy=user_a,
                category=category_value,
                replicates=len(by_replicate),
                stale_use_n=stale_use_total,
                stale_total=stale_count_total,
                total_episodes=episode_total,
                stale_use_rate=mean_rate,
                stale_use_rate_min=min_rate,
                stale_use_rate_max=max_rate,
                stale_use_rate_all=mean_all_rate,
            )
        )

    return results


def write_stale_use_csv(
    rows: Iterable[StaleUseRow],
    path: str | Path,
    *,
    rate_precision: int = DEFAULT_PRECISION,
) -> Path:
    """Write aggregated stale-use metric rows to a UTF-8 CSV file."""
    try:
        return write_metric_csv(
            rows,
            path,
            columns=STALE_USE_COLUMNS,
            row_type=StaleUseRow,
            nullable_float_columns=_RATE_COLUMNS,
            precision=rate_precision,
        )
    except ValueError as error:
        if "precision" in str(error):
            raise ValueError("rate_precision must be a non-negative integer") from None
        raise
