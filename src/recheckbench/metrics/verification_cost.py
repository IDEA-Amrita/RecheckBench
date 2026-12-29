"""M3 Verification Cost metric and summary CSV output (Member D).

Implements ``docs/contracts/policy-and-metric-rules.md`` (sections 6, 6.3, and 7) and
``docs/contracts/interfaces.md`` (section 5, "Costs"):

* Reads deterministic modelled costs (in milliseconds) strictly from
  :attr:`EpisodeRecord.summary` and :meth:`EpisodeRecord.verification_cost_by_type`.
  Never invents or hardcodes cost constants.
* Questions (``ASK`` events) are counted as interruptions (M4), never costed (``0`` ms).
* A policy that checks nothing reports ``0`` counts and ``0.0`` (``"0.0000"``) costs,
  never ``"n/a"``.
* Never combined with M1 into a composite score (AG-04).
* Pooled views (``per_user_cell=False``) apply
  :func:`~recheckbench.core.records.distinct_observations` first.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any

from recheckbench.core.records import EpisodeRecord
from recheckbench.core.scenario import VerificationType
from recheckbench.metrics._common import (
    DEFAULT_PRECISION,
    group_by_replicate,
    group_records,
    scope_records,
    validate_records,
    write_metric_csv,
)

__all__ = [
    "VERIFICATION_COST_COLUMNS",
    "VerificationCostRow",
    "compute_verification_cost",
    "write_verification_cost_csv",
]


@dataclass(frozen=True, slots=True, kw_only=True)
class VerificationCostRow:
    """Aggregated M3 modelled verification and probe cost metrics (ms) for one group."""

    run_id: str
    policy: str
    policy_params: str
    user_response_p: float | None
    user_accuracy: float | None
    category: str | None
    replicates: int
    total_episodes: int
    n_probe_age: int
    n_probe_hash_raw: int
    n_probe_version: int
    n_verify_reread_region: int
    n_verify_check_dependency: int
    n_verify_run_tests: int
    cost_verify_reread_region: float
    cost_verify_check_dependency: float
    cost_verify_run_tests: float
    modeled_cost_probe: float
    modeled_cost_verify: float
    total_cost: float
    mean_cost_per_scenario: float

    def to_row(self) -> dict[str, Any]:
        """Return native Python values in :data:`VERIFICATION_COST_COLUMNS` order."""
        return {field.name: getattr(self, field.name) for field in fields(self)}


VERIFICATION_COST_COLUMNS: tuple[str, ...] = tuple(
    field.name for field in fields(VerificationCostRow)
)

_COST_COLUMNS = frozenset(
    {
        "cost_verify_reread_region",
        "cost_verify_check_dependency",
        "cost_verify_run_tests",
        "modeled_cost_probe",
        "modeled_cost_verify",
        "total_cost",
        "mean_cost_per_scenario",
    }
)


def compute_verification_cost(
    records: Iterable[EpisodeRecord],
    *,
    by_category: bool = False,
    per_user_cell: bool = False,
) -> list[VerificationCostRow]:
    """Compute M3 counts and deterministic modelled costs (ms) per group."""
    materialized = validate_records(records)
    if not materialized:
        return []

    scoped = scope_records(materialized, per_user_cell=per_user_cell)
    results: list[VerificationCostRow] = []

    for key, group in group_records(scoped, by_category=by_category, per_user_cell=per_user_cell):
        run_id, policy, policy_params, user_p, user_a, category_value = key
        by_replicate = group_by_replicate(group)

        n_probe_age = 0
        n_probe_hash_raw = 0
        n_probe_version = 0
        n_verify_reread = 0
        n_verify_dep = 0
        n_verify_tests = 0
        cost_reread = 0.0
        cost_dep = 0.0
        cost_tests = 0.0
        cost_probe = 0.0
        cost_verify = 0.0
        episode_total = 0
        rep_means: list[float] = []

        for rep_records in by_replicate.values():
            rep_cost_probe = 0.0
            rep_cost_verify = 0.0
            for record in rep_records:
                summary = record.summary
                n_probe_age += summary.n_probe_age
                n_probe_hash_raw += summary.n_probe_hash_raw
                n_probe_version += summary.n_probe_version
                n_verify_reread += summary.n_verify_reread_region
                n_verify_dep += summary.n_verify_check_dependency
                n_verify_tests += summary.n_verify_run_tests

                by_type = record.verification_cost_by_type()
                cost_reread += by_type[VerificationType.REREAD_REGION]
                cost_dep += by_type[VerificationType.CHECK_DEPENDENCY]
                cost_tests += by_type[VerificationType.RUN_TESTS]

                rep_cost_probe += summary.modeled_cost_probe
                rep_cost_verify += summary.modeled_cost_verify

            cost_probe += rep_cost_probe
            cost_verify += rep_cost_verify
            episode_total += len(rep_records)
            rep_means.append((rep_cost_probe + rep_cost_verify) / len(rep_records))

        total_cost = cost_probe + cost_verify
        mean_cost_per_scenario = sum(rep_means) / len(rep_means)

        results.append(
            VerificationCostRow(
                run_id=run_id,
                policy=policy,
                policy_params=policy_params,
                user_response_p=user_p,
                user_accuracy=user_a,
                category=category_value,
                replicates=len(by_replicate),
                total_episodes=episode_total,
                n_probe_age=n_probe_age,
                n_probe_hash_raw=n_probe_hash_raw,
                n_probe_version=n_probe_version,
                n_verify_reread_region=n_verify_reread,
                n_verify_check_dependency=n_verify_dep,
                n_verify_run_tests=n_verify_tests,
                cost_verify_reread_region=cost_reread,
                cost_verify_check_dependency=cost_dep,
                cost_verify_run_tests=cost_tests,
                modeled_cost_probe=cost_probe,
                modeled_cost_verify=cost_verify,
                total_cost=total_cost,
                mean_cost_per_scenario=mean_cost_per_scenario,
            )
        )

    return results


def write_verification_cost_csv(
    rows: Iterable[VerificationCostRow],
    path: str | Path,
    *,
    precision: int = DEFAULT_PRECISION,
) -> Path:
    """Write aggregated M3 verification cost rows to a UTF-8 CSV file."""
    return write_metric_csv(
        rows,
        path,
        columns=VERIFICATION_COST_COLUMNS,
        row_type=VerificationCostRow,
        float_columns=_COST_COLUMNS,
        precision=precision,
    )
