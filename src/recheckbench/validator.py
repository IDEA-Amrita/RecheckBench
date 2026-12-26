"""Scenario validator (issue #15): the file-level rules on top of the loader.

``validate_scenario`` returns the loaded scenario or raises one ``ContractError`` that
lists every broken rule as ``<scenario> [<rule>]: <message>``.

Review rule: a ``draft`` or ``truth_proposed`` scenario is waiting for its reviewer and
loads. A scenario that claims to be reviewed (``truth_reviewed``, ``approved``) must
record someone other than the author. ``require_approved=True`` is the freeze gate of
scenario-schema.md section 10: ``approved`` with at least two such reviewers.
"""

from __future__ import annotations

import hashlib
import json
import tomllib
from collections import Counter
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from recheckbench.core.errors import ContractError
from recheckbench.core.loaded import LoadedScenario
from recheckbench.core.scenario import ProvenanceKind
from recheckbench.core.suite_rules import SuiteRules
from recheckbench.core.truth import ReviewStatus
from recheckbench.loader import load_scenario

__all__ = ["ALLOWED_LICENSES", "build_checksums", "validate_scenario", "validate_tree"]

#: MIT, BSD, Apache-2.0 and PSF (issue #15). Narrower than ``PERMISSIVE_LICENSES``.
ALLOWED_LICENSES = frozenset({"MIT", "BSD-2-Clause", "BSD-3-Clause", "Apache-2.0", "PSF-2.0"})

MANIFEST_FILE = "manifest.json"
_TRUTH_ONLY_KEYS = frozenset({"still_valid", "rationale", "review_status", "verified_by"})
_SOURCE_FIELDS = (
    "authored_by",
    "source_url",
    "revision_before",
    "revision_after",
    "retrieved_on",
    "license_spdx",
    "attribution",
)


def validate_scenario(directory: str | Path, *, require_approved: bool = False) -> LoadedScenario:
    """Load ``directory`` and apply every single-scenario rule."""
    root = Path(directory)
    raw = _raw_scenario(root)
    # The raw checks come first: they name the rule where the loader would only say "schema".
    problems = [*_truth_separation(root, raw), *_provenance_fields(raw)]
    if not problems:
        try:
            loaded = load_scenario(root)
        except ContractError as error:
            problems.append(("schema", str(error)))
        else:
            problems = [
                *_layout(root, loaded),
                *_license(root, loaded),
                *_evidence(root, loaded),
                *_review(loaded, require_approved),
                *_snapshots(loaded),
            ]
    if problems:
        raise ContractError("\n".join(f"{root.name} [{rule}]: {text}" for rule, text in problems))
    return loaded


def validate_tree(fixtures: str | Path, *, require_approved: bool = False) -> list[LoadedScenario]:
    """Validate every ``scenarios/<group>/<id>`` below ``fixtures`` and the rules across them."""
    root = Path(fixtures)
    loaded: list[LoadedScenario] = []
    problems: list[str] = []
    directories = sorted(path for path in (root / "scenarios").glob("*/*") if path.is_dir())
    if not directories:
        problems.append(f"{root} [layout]: no scenarios found")
    for directory in directories:
        try:
            loaded.append(validate_scenario(directory, require_approved=require_approved))
        except ContractError as error:
            problems.append(str(error))

    groups: dict[str, list[str]] = {}
    for item in loaded:
        groups.setdefault(item.scenario.meta.source_group, []).append(item.scenario_id)
    limit = SuiteRules().max_per_group
    for group, ids in sorted(groups.items()):
        if len(ids) > limit:
            problems.append(
                f"{', '.join(ids)} [package-cap]: source group {group!r} has {len(ids)} "
                f"scenarios, at most {limit}"
            )
    for sid, count in sorted(Counter(item.scenario_id for item in loaded).items()):
        if count > 1:
            problems.append(f"{sid} [duplicate-id]: used by {count} scenarios")
    problems.extend(_manifest(root))

    if problems:
        raise ContractError("validation failed:\n" + "\n".join(problems))
    return sorted(loaded, key=lambda item: item.scenario_id)


def build_checksums(fixtures: str | Path) -> dict[str, str]:
    """SHA-256 of every scenario file, keyed by its ``/``-separated path under ``fixtures``."""
    root = Path(fixtures)
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted((root / "scenarios").rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }


def _manifest(root: Path) -> Iterator[str]:
    """After a freeze, ``manifest.json`` pins every byte. Before one there is no manifest."""
    path = root / MANIFEST_FILE
    if not path.is_file():
        return
    try:
        expected = json.loads(path.read_bytes())["files"]
        names = set(expected)
    except (OSError, ValueError, KeyError, TypeError):
        yield f"{MANIFEST_FILE} [byte-exact]: cannot be read as {{'files': {{path: sha256}}}}"
        return
    actual = build_checksums(root)
    for name in sorted(names | set(actual)):
        if name not in actual:
            problem = "listed in the manifest but missing"
        elif name not in names:
            problem = "not listed in the manifest"
        elif actual[name] != expected[name]:
            problem = "bytes differ from the manifest checksum"
        else:
            continue
        parts = name.split("/")
        yield f"{parts[2] if len(parts) > 3 else name} [byte-exact]: {name}: {problem}"


def _raw_scenario(root: Path) -> dict[str, Any]:
    """``scenario.toml`` as written; empty if unreadable (the loader then says why)."""
    try:
        with (root / "scenario.toml").open("rb") as handle:
            return tomllib.load(handle)
    except (OSError, ValueError):
        return {}


def _keys(value: object) -> Iterator[str]:
    if isinstance(value, dict):
        for key, child in value.items():
            yield key
            yield from _keys(child)


def _truth_separation(root: Path, raw: dict[str, Any]) -> Iterator[tuple[str, str]]:
    leaked = sorted(_TRUTH_ONLY_KEYS & set(_keys(raw)))
    if leaked:
        yield "truth-separation", f"scenario.toml holds truth key(s) {', '.join(leaked)}"
    if root.is_dir() and not (root / "truth.toml").is_file():
        yield "truth-separation", "truth.toml is missing; the truth needs its own file"
    for folder in ("before", "after", "evidence"):
        if any((root / folder).rglob("truth.toml")):
            yield "truth-separation", f"{folder}/ holds a truth.toml"


def _provenance_fields(raw: dict[str, Any]) -> Iterator[tuple[str, str]]:
    if not raw:
        return
    table = raw.get("provenance")
    if not isinstance(table, dict):
        yield "provenance", "the [provenance] table is missing"
    elif table.get("kind") == ProvenanceKind.REAL.value:
        missing = [name for name in _SOURCE_FIELDS if table.get(name) in (None, "")]
        if missing:
            yield "provenance", f"missing {', '.join(missing)}"


def _layout(root: Path, loaded: LoadedScenario) -> Iterator[tuple[str, str]]:
    meta = loaded.scenario.meta
    resolved = root.resolve()
    if (resolved.parent.name, resolved.name) != (meta.source_group, meta.scenario_id):
        yield "layout", f"folder must be {meta.source_group}/{meta.scenario_id}"


def _is_real(loaded: LoadedScenario) -> bool:
    return loaded.scenario.provenance.kind is ProvenanceKind.REAL


def _license(root: Path, loaded: LoadedScenario) -> Iterator[tuple[str, str]]:
    if not _is_real(loaded):
        return
    provenance = loaded.scenario.provenance
    if provenance.license_spdx not in ALLOWED_LICENSES:
        allowed = ", ".join(sorted(ALLOWED_LICENSES))
        yield "license", f"{provenance.license_spdx!r} is not one of: {allowed}"
    if "copyright" not in (provenance.attribution or "").lower():
        yield "license", "provenance.attribution must keep the copyright notice"
    if not any((root / "evidence" / name).is_file() for name in ("LICENSE", "LICENSE.txt")):
        yield "license", "the upstream licence text is missing (evidence/LICENSE)"


def _evidence(root: Path, loaded: LoadedScenario) -> Iterator[tuple[str, str]]:
    refs = loaded.truth.evidence_refs
    if _is_real(loaded) and not refs:
        yield "provenance", "a real scenario needs at least one evidence_refs entry"
    for reference in refs:
        if not (root / reference).is_file():
            yield "provenance", f"evidence file {reference} does not exist"


def _review(loaded: LoadedScenario, require_approved: bool) -> Iterator[tuple[str, str]]:
    if not _is_real(loaded):
        return
    truth = loaded.truth
    author = loaded.scenario.provenance.authored_by.casefold()
    others = [name for name in truth.verified_by if name.casefold() != author]
    if len(others) != len(truth.verified_by):
        yield "second-reviewer", "the author cannot review their own scenario"
    status = truth.review_status
    if require_approved:
        if status is not ReviewStatus.APPROVED or len(others) < 2:
            yield (
                "second-reviewer",
                (
                    f"release needs 'approved' and two reviewers, has {status.value!r} "
                    f"and {len(others)}"
                ),
            )
    elif status in (ReviewStatus.TRUTH_REVIEWED, ReviewStatus.APPROVED) and not others:
        yield "second-reviewer", f"{status.value!r} but no second reviewer in verified_by"


def _snapshots(loaded: LoadedScenario) -> Iterator[tuple[str, str]]:
    """Catch rewritten line endings; a manifest (once frozen) catches every other change."""
    for folder in ("before", "after"):
        for file in getattr(loaded.snapshots, folder):
            if b"\r" in file.content:
                yield "byte-exact", f"{folder}/{file.path} has CR line endings"
