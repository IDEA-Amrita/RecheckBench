"""M4 User Interruptions metric and summary CSV output (Member D).

Implements ``docs/contracts/policy-and-metric-rules.md`` (sections 6, 6.4, and 7):

* Reads ``asked``, ``answered``, ``timed_out`` and ``user_answer_correct`` strictly
  from :attr:`EpisodeRecord.summary`. ``incorrect_answers = answered - user_answer_correct``.
* ``asked_rate = asked / scenarios`` (``0.0`` when no question was asked).
* ``incorrect_rate = incorrect_answers / answered`` (``None`` / ``"n/a"`` when
  ``answered == 0``).
* Default aggregation is per policy configuration **and user cell** (``per_user_cell=True``),
  summed over scenarios within one replicate, then averaged over replicates. When pooled
  across user cells (``per_user_cell=False``),
  :func:`~recheckbench.core.records.distinct_observations` is applied first to prevent
  9x duplication of user-independent episodes.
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
    "INTERRUPTION_COLUMNS",
    "InterruptionRow",
    "compute_interruptions",
    "write_interruptions_csv",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class InterruptionRow:
    """Aggregated M4 user interruption metrics for one policy/user-cell group."""

    run_id: str
    policy: str
    policy_params: str
    user_response_p: float | None
    user_accuracy: float | None
    category: str | None
    replicates: int
    total_episodes: int
    asked: int
    answered: int
    timed_out: int
    user_answer_correct: int
    incorrect_answers: int
    asked_rate: float | None
    incorrect_rate: float | None

    def to_row(self) -> dict[str, Any]:
        """Return native Python values in :data:`INTERRUPTION_COLUMNS` order."""
        return {field.name: getattr(self, field.name) for field in fields(self)}


INTERRUPTION_COLUMNS: tuple[str, ...] = tuple(field.name for field in fields(InterruptionRow))

_RATE_COLUMNS = frozenset({"asked_rate", "incorrect_rate"})


def compute_interruptions(
    records: Iterable[EpisodeRecord],
    *,
    by_category: bool = False,
    per_user_cell: bool = True,
) -> list[InterruptionRow]:
    """Compute M4 user interruption metrics (default: per policy and user cell)."""
    materialized = validate_records(records)
    if not materialized:
        return []

    scoped = scope_records(materialized, per_user_cell=per_user_cell)
    results: list[InterruptionRow] = []

    for key, group in group_records(scoped, by_category=by_category, per_user_cell=per_user_cell):
        run_id, policy, policy_params, user_p, user_a, category_value = key
        by_replicate = group_by_replicate(group)

        asked_total = 0
        answered_total = 0
        timed_out_total = 0
        correct_total = 0
        incorrect_total = 0
        episode_total = 0
        asked_rates: list[float | None] = []
        incorrect_rates: list[float | None] = []

        for rep_records in by_replicate.values():
            rep_asked = 0
            rep_answered = 0
            rep_timed_out = 0
            rep_correct = 0
            for record in rep_records:
                summary = record.summary
                rep_asked += summary.asked
                rep_answered += summary.answered
                rep_timed_out += summary.timed_out
                rep_correct += summary.user_answer_correct
            rep_incorrect = rep_answered - rep_correct
            rep_scenarios = len(rep_records)

            asked_total += rep_asked
            answered_total += rep_answered
            timed_out_total += rep_timed_out
            correct_total += rep_correct
            incorrect_total += rep_incorrect
            episode_total += rep_scenarios
            asked_rates.append(safe_rate(rep_asked, rep_scenarios))
            incorrect_rates.append(safe_rate(rep_incorrect, rep_answered))

        mean_asked_rate, _, _ = summarize_rates(asked_rates)
        mean_incorrect_rate, _, _ = summarize_rates(incorrect_rates)

        results.append(
            InterruptionRow(
                run_id=run_id,
                policy=policy,
                policy_params=policy_params,
                user_response_p=user_p,
                user_accuracy=user_a,
                category=category_value,
                replicates=len(by_replicate),
                total_episodes=episode_total,
                asked=asked_total,
                answered=answered_total,
                timed_out=timed_out_total,
                user_answer_correct=correct_total,
                incorrect_answers=incorrect_total,
                asked_rate=mean_asked_rate,
                incorrect_rate=mean_incorrect_rate,
            )
        )

    return results


def write_interruptions_csv(
    rows: Iterable[InterruptionRow],
    path: str | Path,
    *,
    rate_precision: int = DEFAULT_PRECISION,
) -> Path:
    """Write aggregated M4 user interruption rows to a UTF-8 CSV file."""
    try:
        return write_metric_csv(
            rows,
            path,
            columns=INTERRUPTION_COLUMNS,
            row_type=InterruptionRow,
            nullable_float_columns=_RATE_COLUMNS,
            precision=rate_precision,
        )
    except ValueError as error:
        if "precision" in str(error):
            raise ValueError("rate_precision must be a non-negative integer") from None
        raise
