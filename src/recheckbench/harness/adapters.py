"""The seams between the harness and components other members own.

Two things are not finished yet and are reached only through this module:

* member B's seed function and simulated user (issue #15), and
* the event log of member C's environment, which must hold ``EventRecord`` objects.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Protocol

from recheckbench.core.config import UserConfig
from recheckbench.core.loaded import LoadedScenario
from recheckbench.core.policy_api import PolicyContext
from recheckbench.core.records import EventRecord
from recheckbench.environment import VerificationEnvironment
from recheckbench.harness.errors import HarnessError

__all__ = [
    "ContextFactory",
    "EpisodeContext",
    "SeedFunction",
    "build_context",
    "episode_seed",
    "read_events",
]

#: ``(master_seed, scenario_id, replicate) -> seed``. The user cell is not an input.
SeedFunction = Callable[[int, str, int], int]


class EpisodeContext(PolicyContext, Protocol):
    """A ``PolicyContext`` the harness can also read the event log from."""

    @property
    def events(self) -> tuple[object, ...]: ...


#: Builds the context of one episode. The last argument returns the episode seed;
#: only a simulated user calls it, so a policy that never asks never needs a seed.
ContextFactory = Callable[[LoadedScenario, UserConfig, Callable[[], int]], EpisodeContext]


def episode_seed(master_seed: int, scenario_id: str, replicate: int) -> int:
    """The seed of one episode. Owned by member B."""
    # TODO(#15): replace the body with a call to B's seed function.
    raise NotImplementedError("the seed function (issue #15) is not on main yet")


def build_context(
    loaded: LoadedScenario, user: UserConfig, seed: Callable[[], int]
) -> EpisodeContext:
    """The context of one episode, using member C's environment."""
    # TODO(#15): give the environment a simulated user built from ``user`` and
    # ``seed``. The environment has no user yet, so both are unused and ``seed`` is
    # never called; ``ask_user()`` raises NotImplementedError there.
    return VerificationEnvironment(loaded)


def read_events(context: EpisodeContext) -> tuple[EventRecord, ...]:
    """The event log of a finished episode."""
    events = tuple(context.events)
    records = tuple(event for event in events if isinstance(event, EventRecord))
    if len(records) != len(events):
        raise HarnessError(
            "the environment logged events that are not EventRecord objects, so a policy "
            "that probes or verifies cannot be recorded yet (known defect F1)"
        )
    return records
