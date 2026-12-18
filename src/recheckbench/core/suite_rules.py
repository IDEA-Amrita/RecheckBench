"""Suite-composition rules fixed by the project requirements (dataset quality).

Pure checks over already-loaded scenarios; no file access. The loader and validator
(member B) call :func:`check_suite` and add the file-level rules (manifest, checksums,
reviewer independence, anti-triviality). Sources of each rule:

* at most four scenarios per source package, from at least 12 packages, and only
  permissively licensed sources: roadmap, "Scenario quality" rule 1 and 4;
* 40-48 scenarios, all categories present: specification, section 3;
* a licence that requires its notice to be kept (every allow-listed licence except
  ``0BSD`` and ``Unlicense``) needs the copyright notice in ``provenance.attribution``;
* the preferred suite is nine scenarios per category, 45 in total: reported by
  :func:`suite_advisories`, never a violation (only 40-48 is binding);
* a harmful-drift scenario is stale, a harmless or unchanged-control scenario is
  valid (the specification defines those categories by that outcome); package-bump and
  conflicting-signals scenarios must contain *both* outcomes: project-lead decision
  on Q-01/Q-10.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass

from recheckbench.core.errors import ContractError
from recheckbench.core.loaded import LoadedScenario
from recheckbench.core.scenario import Category, ProvenanceKind

__all__ = [
    "NOTICE_FREE_LICENSES",
    "PERMISSIVE_LICENSES",
    "SuiteRules",
    "check_suite",
    "suite_advisories",
    "suite_violations",
]

#: SPDX identifiers accepted as permissive. Compared exactly (no "OR" expressions, no
#: "-or-later" variants): the author names the licence the excerpt is used under.
PERMISSIVE_LICENSES: frozenset[str] = frozenset(
    {
        "0BSD",
        "Apache-2.0",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "ISC",
        "MIT",
        "PSF-2.0",
        "Unlicense",
        "Zlib",
    }
)

#: Allow-listed licences that do not oblige the user to keep a copyright notice.
NOTICE_FREE_LICENSES: frozenset[str] = frozenset({"0BSD", "Unlicense"})

_ALWAYS_STALE = frozenset({Category.HARMFUL_DRIFT})
_ALWAYS_VALID = frozenset({Category.HARMLESS_CHANGE, Category.UNCHANGED_CONTROL})
_BOTH_OUTCOMES = frozenset({Category.PACKAGE_BUMP, Category.CONFLICTING_SIGNALS})


@dataclass(frozen=True, slots=True, kw_only=True)
class SuiteRules:
    """The numeric limits. The defaults are the requirements; tests may shrink them."""

    max_per_group: int = 4
    min_groups: int = 12
    min_total: int = 40
    max_total: int = 48
    #: Targets, not limits: see :func:`suite_advisories`.
    preferred_total: int = 45
    preferred_per_category: int = 9


def suite_violations(
    scenarios: Iterable[LoadedScenario], rules: SuiteRules = SuiteRules()
) -> list[str]:
    """Every way ``scenarios`` breaks a composition rule (empty list: it complies)."""
    suite = list(scenarios)
    problems: list[str] = []

    for item in suite:
        meta, provenance = item.scenario.meta, item.scenario.provenance
        if provenance.kind is ProvenanceKind.SYNTHETIC:
            problems.append(f"{meta.scenario_id}: synthetic scenarios are not part of a suite")
        elif provenance.license_spdx not in PERMISSIVE_LICENSES:
            problems.append(
                f"{meta.scenario_id}: licence {provenance.license_spdx!r} is not on the "
                "permissive allow-list"
            )
        elif provenance.license_spdx not in NOTICE_FREE_LICENSES and (
            "copyright" not in (provenance.attribution or "").lower()
        ):
            problems.append(
                f"{meta.scenario_id}: licence {provenance.license_spdx} requires the copyright "
                "notice to be kept in provenance.attribution"
            )

    if not rules.min_total <= len(suite) <= rules.max_total:
        problems.append(
            f"suite has {len(suite)} scenarios, expected {rules.min_total}-{rules.max_total}"
        )

    per_group = Counter(item.scenario.meta.source_group for item in suite)
    for group, count in sorted(per_group.items()):
        if count > rules.max_per_group:
            problems.append(
                f"source group {group!r} has {count} scenarios, at most {rules.max_per_group}"
            )
    if len(per_group) < rules.min_groups:
        problems.append(f"suite has {len(per_group)} source groups, at least {rules.min_groups}")

    seen = Counter(item.scenario.meta.scenario_id for item in suite)
    problems.extend(
        f"{sid}: duplicate scenario ID" for sid, count in sorted(seen.items()) if count > 1
    )

    outcomes: dict[Category, set[bool]] = {category: set() for category in Category}
    for item in suite:
        outcomes[item.scenario.meta.category].add(item.truth.still_valid)
    for category in Category:
        found = outcomes[category]
        if not found:
            problems.append(f"category {category.value} has no scenario")
        elif category in _BOTH_OUTCOMES and found != {True, False}:
            problems.append(f"category {category.value} must contain both truth outcomes")
        elif category in _ALWAYS_STALE and found != {False}:
            problems.append(f"category {category.value} must contain only stale facts")
        elif category in _ALWAYS_VALID and found != {True}:
            problems.append(f"category {category.value} must contain only valid facts")
    return problems


def suite_advisories(
    scenarios: Iterable[LoadedScenario], rules: SuiteRules = SuiteRules()
) -> list[str]:
    """Where the suite differs from the preferred shape (45 scenarios, nine per category).

    Advisory only: these are targets, not rules, so :func:`check_suite` ignores them.
    """
    suite = list(scenarios)
    notes: list[str] = []
    if len(suite) != rules.preferred_total:
        notes.append(f"suite has {len(suite)} scenarios, preferred {rules.preferred_total}")
    per_category = Counter(item.scenario.meta.category for item in suite)
    for category in Category:
        if per_category[category] != rules.preferred_per_category:
            notes.append(
                f"category {category.value} has {per_category[category]} scenarios, "
                f"preferred {rules.preferred_per_category}"
            )
    return notes


def check_suite(scenarios: Iterable[LoadedScenario], rules: SuiteRules = SuiteRules()) -> None:
    """Raise :class:`ContractError` listing every violation of the composition rules."""
    problems = suite_violations(scenarios, rules)
    if problems:
        raise ContractError("suite rules violated:\n- " + "\n- ".join(problems))
