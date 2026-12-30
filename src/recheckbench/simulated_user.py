"""The simulated user (issue #15): answers, sometimes wrongly, or does not reply.

Trusted side only: it holds the ground truth.
"""

from __future__ import annotations

import random

from recheckbench.core._validation import check_bool, check_int, fail
from recheckbench.core.config import UserConfig
from recheckbench.core.policy_api import UserReply
from recheckbench.seeding import derive_seed

__all__ = ["SimulatedUser"]


class SimulatedUser:
    """One user for one episode.

    Every question takes exactly two draws (does the user reply, is the reply right),
    whatever the settings. All user cells therefore see the same draws for a seed: a
    higher ``response_p`` or ``accuracy`` only adds replies or correct answers.
    """

    def __init__(self, config: UserConfig, *, still_valid: bool, seed: int) -> None:
        if not isinstance(config, UserConfig):
            raise fail("SimulatedUser", "config", "must be a UserConfig")
        self._config = config
        self._still_valid = check_bool("SimulatedUser", "still_valid", still_valid)
        check_int("SimulatedUser", "seed", seed, minimum=0)
        # Labelled, so other users of the episode seed do not share this stream.
        self._random = random.Random(derive_seed("simulated_user", seed))

    def ask(self) -> UserReply:
        """Reply with probability ``response_p``, correctly with probability ``accuracy``."""
        answers = self._random.random() < self._config.response_p
        correct = self._random.random() < self._config.accuracy
        if not answers:
            return UserReply(answered=False)
        return UserReply(answered=True, says_valid=self._still_valid == correct)

    def __repr__(self) -> str:
        return "SimulatedUser(<hidden>)"
