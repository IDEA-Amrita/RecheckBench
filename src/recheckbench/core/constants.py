"""Schema-level constants shared by the scenario and truth records."""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Current ``schema_version`` of ``scenario.toml`` and ``truth.toml``.
SCHEMA_VERSION = 1
SUPPORTED_SCHEMA_VERSIONS: tuple[int, ...] = (1,)

#: Opaque scenario IDs: ``S-`` plus three digits. The digits carry no meaning.
SCENARIO_ID_PATTERN = re.compile(r"S-\d{3}")

#: Source groups double as directory names: lower-case slug.
SOURCE_GROUP_PATTERN = re.compile(r"[a-z0-9][a-z0-9._-]*")

#: Evidence references are paths inside the scenario's ``evidence/`` directory.
EVIDENCE_PREFIX = "evidence/"

#: IDs ``S-900`` to ``S-999`` are reserved for synthetic test fixtures. A synthetic
#: scenario must use one; a real scenario must not.
SYNTHETIC_ID_FIRST = 900
SYNTHETIC_ID_LAST = 999


def is_synthetic_id(scenario_id: str) -> bool:
    """True if ``scenario_id`` (``S-NNN``) lies in the reserved synthetic range."""
    return SYNTHETIC_ID_FIRST <= int(scenario_id[2:]) <= SYNTHETIC_ID_LAST


@dataclass(frozen=True, slots=True)
class TableKeys:
    """The exact keys a TOML table may hold: nothing outside ``required + optional``."""

    required: tuple[str, ...]
    optional: tuple[str, ...] = ()


#: Exact keys of ``truth.toml`` (a flat table). Anything else is an error.
TRUTH_TOML_KEYS = TableKeys(
    required=(
        "schema_version",
        "scenario_id",
        "still_valid",
        "rationale",
        "method",
        "review_status",
    ),
    optional=("evidence_refs", "verified_by"),
)

#: Exact keys of ``scenario.toml``: the top level, then each table by dotted name.
#: ``recorded`` may hold the optional sub-table ``anchor``.
SCENARIO_TOML_TOP = TableKeys(
    required=("schema_version", "meta", "fact", "recorded", "observed", "provenance")
)
SCENARIO_TOML_TABLES: dict[str, TableKeys] = {
    "meta": TableKeys(
        required=("scenario_id", "category", "source_group", "verification_type"),
        optional=("notes",),
    ),
    "fact": TableKeys(required=("text", "kind")),
    "recorded": TableKeys(required=(), optional=("age_origin", "anchor", "package", "version")),
    "recorded.anchor": TableKeys(required=("path",), optional=("region",)),
    "observed": TableKeys(required=("elapsed_age_days",), optional=("observed_at", "version")),
    "provenance": TableKeys(
        required=("kind", "authored_by"),
        optional=(
            "source_url",
            "revision_before",
            "revision_after",
            "retrieved_on",
            "license_spdx",
            "attribution",
            "note",
        ),
    ),
}

#: Fact-age arithmetic: one completed period is 24 hours of absolute (UTC) time.
SECONDS_PER_AGE_DAY = 86_400
