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

import csv
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from recheckbench.core.records import EpisodeRecord, distinct_observations
from recheckbench.core.scenario import Category

__all__ = [
    "STALE_USE_COLUMNS",
    "UNDEFINED_RATE",
    "StaleUseRow",
    "compute_stale_use",
    "is_stale_use_error",
    "write_stale_use_csv",
]

#: Text written to CSV whenever a metric rate has denominator 0 (undefined).
UNDEFINED_RATE = "n/a"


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


def is_stale_use_error(record: EpisodeRecord) -> bool:
    """Return ``True`` when the episode used a stored fact that was no longer valid."""
    if not isinstance(record, EpisodeRecord):
        raise TypeError(f"Expected EpisodeRecord, got {type(record).__name__}")
    return record.truth_still_valid is False and record.resolution_use_stored is True


def _safe_rate(numerator: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return numerator / denominator


def _summarize_replicate_rates(
    rates: list[float | None],
) -> tuple[float | None, float | None, float | None]:
    defined = [rate for rate in rates if rate is not None]
    if not defined:
        return None, None, None
    return sum(defined) / len(defined), min(defined), max(defined)


def compute_stale_use(
    records: Iterable[EpisodeRecord],
    *,
    by_category: bool = False,
    per_user_cell: bool = False,
) -> list[StaleUseRow]:
    """Compute M1 stale-use error metrics grouped by policy configuration.

    Parameters
    ----------
    records:
        Finalized :class:`EpisodeRecord` instances.
    by_category:
        When ``True``, split each group by ``category`` (using ``Category.value``).
        When ``False``, compute overall metrics across all categories in the group.
    per_user_cell:
        When ``True``, keep every row and group by ``(user_response_p, user_accuracy)``
        (for per-cell views such as the Ask-the-User sweep). When ``False``, call
        :func:`distinct_observations` first so user-independent episodes are not
        double-counted across the simulated-user grid.

    Returns
    -------
    list[StaleUseRow]
        One row per group, ordered deterministically by its group key.
    """
    materialized = list(records)
    for record in materialized:
        if not isinstance(record, EpisodeRecord):
            raise TypeError(f"Expected EpisodeRecord, got {type(record).__name__}")

    if not materialized:
        return []

    scoped = materialized if per_user_cell else distinct_observations(materialized)

    groups: dict[tuple[object, ...], list[EpisodeRecord]] = defaultdict(list)
    for record in scoped:
        category_value: str | None = None
        if by_category:
            category = record.category
            category_value = category.value if isinstance(category, Category) else str(category)
        user_p = record.user_response_p if per_user_cell else None
        user_a = record.user_accuracy if per_user_cell else None
        key = (
            record.run_id,
            record.policy,
            record.policy_params,
            user_p,
            user_a,
            category_value,
        )
        groups[key].append(record)

    def _sort_key(key: tuple[object, ...]) -> tuple[object, ...]:
        run_id, policy, policy_params, user_p, user_a, category_value = key
        return (
            run_id,
            policy,
            policy_params,
            -1.0 if user_p is None else float(user_p),
            -1.0 if user_a is None else float(user_a),
            "" if category_value is None else str(category_value),
        )

    results: list[StaleUseRow] = []
    for key in sorted(groups, key=_sort_key):
        run_id, policy, policy_params, user_p, user_a, category_value = key
        group_records = groups[key]

        by_replicate: dict[int, list[EpisodeRecord]] = defaultdict(list)
        for record in group_records:
            by_replicate[record.replicate].append(record)

        stale_use_total = 0
        stale_count_total = 0
        episode_total = 0
        replicate_rates: list[float | None] = []
        replicate_all_rates: list[float | None] = []

        for replicate_id in sorted(by_replicate):
            rep_records = by_replicate[replicate_id]
            rep_stale_total = sum(1 for r in rep_records if r.truth_still_valid is False)
            rep_stale_use_n = sum(1 for r in rep_records if is_stale_use_error(r))
            rep_total = len(rep_records)

            stale_use_total += rep_stale_use_n
            stale_count_total += rep_stale_total
            episode_total += rep_total
            replicate_rates.append(_safe_rate(rep_stale_use_n, rep_stale_total))
            replicate_all_rates.append(_safe_rate(rep_stale_use_n, rep_total))

        mean_rate, min_rate, max_rate = _summarize_replicate_rates(replicate_rates)
        mean_all_rate, _, _ = _summarize_replicate_rates(replicate_all_rates)

        results.append(
            StaleUseRow(
                run_id=str(run_id),
                policy=str(policy),
                policy_params=str(policy_params),
                user_response_p=None if user_p is None else float(user_p),
                user_accuracy=None if user_a is None else float(user_a),
                category=None if category_value is None else str(category_value),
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


_RATE_COLUMNS = frozenset(
    {"stale_use_rate", "stale_use_rate_min", "stale_use_rate_max", "stale_use_rate_all"}
)


def _format_csv_row(row: StaleUseRow, *, rate_precision: int) -> dict[str, object]:
    formatted: dict[str, object] = {}
    for column, value in row.to_row().items():
        if column in _RATE_COLUMNS:
            formatted[column] = (
                UNDEFINED_RATE if value is None else f"{value:.{rate_precision}f}"
            )
        elif value is None:
            formatted[column] = ""
        else:
            formatted[column] = value
    return formatted


def write_stale_use_csv(
    rows: Iterable[StaleUseRow],
    path: str | Path,
    *,
    rate_precision: int = 4,
) -> Path:
    """Write aggregated stale-use metric rows to a UTF-8 CSV file.

    Uses ``lineterminator="\\n"`` for consistent cross-platform output. Undefined rate
    fields (``None``) are written as ``"n/a"``; unset optional grouping fields are
    written as empty strings.
    """
    if (
        isinstance(rate_precision, bool)
        or not isinstance(rate_precision, int)
        or rate_precision < 0
    ):
        raise ValueError("rate_precision must be a non-negative integer")

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=STALE_USE_COLUMNS,
            lineterminator="\n",
        )
        writer.writeheader()
        for row in rows:
            if not isinstance(row, StaleUseRow):
                raise TypeError(f"Expected StaleUseRow, got {type(row).__name__}")
            writer.writerow(_format_csv_row(row, rate_precision=rate_precision))
    return target
