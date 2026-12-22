"""Finding, loading and fingerprinting a fixtures tree.

Layout: ``<fixtures>/scenarios/<source_group>/<S-NNN>/``.
"""

from __future__ import annotations

import hashlib
import itertools
from importlib import resources
from pathlib import Path

from recheckbench.core.loaded import LoadedScenario
from recheckbench.harness.errors import HarnessError
from recheckbench.loader import load_scenario

__all__ = ["PACKAGED_FIXTURES", "fixtures_digest", "load_scenarios", "resolve_fixtures_path"]

#: The ``fixtures_path`` value that means the fixtures shipped inside the package.
PACKAGED_FIXTURES = "recheckbench/fixtures"

SCENARIOS_DIR = "scenarios"


def resolve_fixtures_path(path: str) -> Path:
    """The folder named by ``RunConfig.fixtures_path``."""
    if path == PACKAGED_FIXTURES:
        return Path(str(resources.files("recheckbench").joinpath("fixtures")))
    return Path(path)


def load_scenarios(root: Path) -> tuple[LoadedScenario, ...]:
    """Every scenario under ``root``, sorted by scenario ID."""
    # TODO: load only frozen scenarios once B's validator and manifest exist (doc 04,
    # section 10). Nothing is frozen yet, so drafts are loaded.
    directories = [path for path in (root / SCENARIOS_DIR).glob("*/*") if path.is_dir()]
    if not directories:
        raise HarnessError(f"no scenarios found under {root / SCENARIOS_DIR}")
    loaded = sorted(
        (load_scenario(directory) for directory in directories),
        key=lambda item: item.scenario_id,
    )
    for first, second in itertools.pairwise(loaded):
        if first.scenario_id == second.scenario_id:
            raise HarnessError(f"scenario ID {first.scenario_id} is used twice under {root}")
    return tuple(loaded)


def fixtures_digest(root: Path) -> str:
    """SHA-256 over the relative path and bytes of every scenario file.

    Paths are compared as ``/``-separated strings so the order is the same on every
    system. Each field is prefixed with its length, so no two trees can give the same
    byte stream. Python's ``__pycache__`` folders are not fixtures and are skipped.
    """
    base = root / SCENARIOS_DIR
    files: list[tuple[str, Path]] = []
    for path in base.rglob("*"):
        relative = path.relative_to(base)
        if path.is_file() and "__pycache__" not in relative.parts:
            files.append((relative.as_posix(), path))

    digest = hashlib.sha256()
    for name, path in sorted(files):
        for part in (name.encode("utf-8"), path.read_bytes()):
            digest.update(len(part).to_bytes(8, "big"))
            digest.update(part)
    return digest.hexdigest()
