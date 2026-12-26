"""Reproducible seeds (issue #15).

A seed depends on ``(master_seed, scenario_id, replicate)`` and nothing else: not on
the run order, the policy, the user cell, the process or the platform. Python's
``hash()`` is salted per process, so SHA-256 is used instead.

Draw from a seeded stream with ``random.Random(seed).random()`` only. Python keeps
that method's sequence stable across versions; ``choice``, ``randrange`` and
``shuffle`` carry no such promise.
"""

from __future__ import annotations

import hashlib

from recheckbench.core._validation import check_int, check_str, fail
from recheckbench.core.constants import SCENARIO_ID_PATTERN

__all__ = ["derive_seed", "episode_seed"]


def derive_seed(*parts: str | int) -> int:
    """A 64-bit seed from ``parts``. Each part is length-prefixed, so none can run together."""
    digest = hashlib.sha256()
    for part in parts:
        data = str(part).encode("utf-8")
        digest.update(len(data).to_bytes(8, "big"))
        digest.update(data)
    return int.from_bytes(digest.digest()[:8], "big")


def episode_seed(master_seed: int, scenario_id: str, replicate: int) -> int:
    """The seed of one episode."""
    check_int("episode_seed", "master_seed", master_seed, minimum=0)
    check_str("episode_seed", "scenario_id", scenario_id)
    if not SCENARIO_ID_PATTERN.fullmatch(scenario_id):
        raise fail("episode_seed", "scenario_id", "must look like 'S-017'")
    check_int("episode_seed", "replicate", replicate, minimum=0)
    return derive_seed(master_seed, scenario_id, replicate)
