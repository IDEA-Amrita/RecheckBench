"""Shared internal helpers for the four RecheckBench metric modules (M1-M4).

Centralises input validation, user-grid deduplication via
:func:`~recheckbench.core.records.distinct_observations`, deterministic grouping and
sorting, replicate aggregation, undefined-rate handling, and LF-terminated CSV output.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from recheckbench.core.records import EpisodeRecord, distinct_observations
from recheckbench.core.scenario import Category

#: Text written to CSV whenever a metric rate has denominator 0 (undefined).
UNDEFINED_RATE = "n/a"

#: Fixed decimal precision for all formatted float and rate CSV columns.
DEFAULT_PRECISION = 4

GroupKey = tuple[str, str, str, float | None, float | None, str | None]


def validate_records(records: Iterable[EpisodeRecord]) -> list[EpisodeRecord]:
    """Materialize ``records`` and reject any item that is not an ``EpisodeRecord``."""
    materialized = list(records)
    for record in materialized:
        if not isinstance(record, EpisodeRecord):
            raise TypeError(f"Expected EpisodeRecord, got {type(record).__name__}")
    return materialized


def scope_records(
    records: list[EpisodeRecord], *, per_user_cell: bool
) -> list[EpisodeRecord]:
    """Return records scoped for either per-cell or pooled aggregation.

    Per-cell views keep every row (each user cell needs its full scenario population).
    Pooled views call :func:`distinct_observations` first so user-independent episodes
    are counted once instead of once per cell in the simulated-user grid.
    """
    return records if per_user_cell else distinct_observations(records)


def _group_sort_key(key: GroupKey) -> tuple[str, str, str, float, float, str]:
    run_id, policy, policy_params, user_p, user_a, category = key
    return (
        run_id,
        policy,
        policy_params,
        -1.0 if user_p is None else user_p,
        -1.0 if user_a is None else user_a,
        "" if category is None else category,
    )


def group_records(
    records: list[EpisodeRecord],
    *,
    by_category: bool,
    per_user_cell: bool,
) -> list[tuple[GroupKey, list[EpisodeRecord]]]:
    """Group ``records`` deterministically by policy config, optional cell and category."""
    groups: dict[GroupKey, list[EpisodeRecord]] = defaultdict(list)
    for record in records:
        category_value: str | None = None
        if by_category:
            category = record.category
            category_value = category.value if isinstance(category, Category) else str(category)
        user_p = float(record.user_response_p) if per_user_cell else None
        user_a = float(record.user_accuracy) if per_user_cell else None
        key: GroupKey = (
            record.run_id,
            record.policy,
            record.policy_params,
            user_p,
            user_a,
            category_value,
        )
        groups[key].append(record)
    return [(key, groups[key]) for key in sorted(groups, key=_group_sort_key)]


def group_by_replicate(records: list[EpisodeRecord]) -> dict[int, list[EpisodeRecord]]:
    """Group ``records`` by ``replicate``, ordered by ascending replicate index."""
    buckets: dict[int, list[EpisodeRecord]] = defaultdict(list)
    for record in records:
        buckets[record.replicate].append(record)
    return {replicate_id: buckets[replicate_id] for replicate_id in sorted(buckets)}


def safe_rate(numerator: float, denominator: float) -> float | None:
    """Return ``numerator / denominator``, or ``None`` when ``denominator == 0``."""
    if denominator == 0:
        return None
    return numerator / denominator


def summarize_rates(
    rates: list[float | None],
) -> tuple[float | None, float | None, float | None]:
    """Return ``(mean, min, max)`` over defined rates, or ``(None, None, None)``."""
    defined = [rate for rate in rates if rate is not None]
    if not defined:
        return None, None, None
    return sum(defined) / len(defined), min(defined), max(defined)


def _format_csv_row(
    row: Any,
    *,
    float_columns: frozenset[str],
    nullable_float_columns: frozenset[str],
    precision: int,
) -> dict[str, object]:
    formatted: dict[str, object] = {}
    for column, value in row.to_row().items():
        if column in nullable_float_columns:
            formatted[column] = UNDEFINED_RATE if value is None else f"{value:.{precision}f}"
        elif column in float_columns:
            formatted[column] = f"{float(value):.{precision}f}"
        elif value is None:
            formatted[column] = ""
        else:
            formatted[column] = value
    return formatted


def write_metric_csv(
    rows: Iterable[Any],
    path: str | Path,
    *,
    columns: tuple[str, ...],
    row_type: type[Any],
    float_columns: frozenset[str] = frozenset(),
    nullable_float_columns: frozenset[str] = frozenset(),
    precision: int = DEFAULT_PRECISION,
) -> Path:
    """Write metric summary rows to a deterministic UTF-8, LF-terminated CSV file."""
    if isinstance(precision, bool) or not isinstance(precision, int) or precision < 0:
        raise ValueError("precision must be a non-negative integer")

    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            if not isinstance(row, row_type):
                raise TypeError(f"Expected {row_type.__name__}, got {type(row).__name__}")
            writer.writerow(
                _format_csv_row(
                    row,
                    float_columns=float_columns,
                    nullable_float_columns=nullable_float_columns,
                    precision=precision,
                )
            )
    return target
