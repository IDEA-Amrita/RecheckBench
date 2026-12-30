import os
import random
import subprocess
import sys

import pytest

from recheckbench.core.config import UserConfig
from recheckbench.core.errors import ContractError
from recheckbench.harness import adapters
from recheckbench.seeding import episode_seed
from recheckbench.simulated_user import SimulatedUser


def replies(seed, *, p=0.5, accuracy=0.5, still_valid=True, n=50):
    user = SimulatedUser(
        UserConfig(response_p=p, accuracy=accuracy), still_valid=still_valid, seed=seed
    )
    return [user.ask() for _ in range(n)]


def test_seed_is_pinned():
    # Changing this value changes every published result.
    assert episode_seed(1, "S-001", 0) == 48844149266575883


def test_seed_is_the_same_in_another_process():
    code = "from recheckbench.seeding import episode_seed; print(episode_seed(7, 'S-006', 2))"
    for salt in ("1", "2"):
        out = subprocess.run(
            [sys.executable, "-c", code],
            check=True,
            capture_output=True,
            text=True,
            env={**os.environ, "PYTHONHASHSEED": salt},
        )
        assert int(out.stdout) == episode_seed(7, "S-006", 2)


def test_every_input_changes_the_seed():
    base = episode_seed(1, "S-001", 0)
    assert (
        len(
            {
                base,
                episode_seed(2, "S-001", 0),
                episode_seed(1, "S-002", 0),
                episode_seed(1, "S-001", 1),
            }
        )
        == 4
    )


@pytest.mark.parametrize("key", [(-1, "S-001", 0), (1, "001", 0), (1, "S-001", -1)])
def test_bad_seed_inputs_are_rejected(key):
    with pytest.raises(ContractError):
        episode_seed(*key)


def test_harness_uses_this_seed_function():
    assert adapters.episode_seed is episode_seed


def test_replies_do_not_depend_on_run_order_or_global_random():
    keys = [(1, sid, rep) for sid in ("S-001", "S-002", "S-006") for rep in range(3)]
    forward = {key: replies(episode_seed(*key)) for key in keys}
    random.seed(12345)
    backward = {key: replies(episode_seed(*key)) for key in reversed(keys)}
    assert forward == backward


def test_probability_limits():
    assert not any(reply.answered for reply in replies(1, p=0))
    assert all(
        reply.says_valid is False for reply in replies(1, p=1, accuracy=1, still_valid=False)
    )
    assert all(reply.says_valid is True for reply in replies(1, p=1, accuracy=0, still_valid=False))


def test_configured_rates_are_respected():
    got = replies(3, p=0.7, accuracy=0.8, n=20_000)
    answered = [reply for reply in got if reply.answered]
    assert len(answered) / len(got) == pytest.approx(0.7, abs=0.02)
    assert sum(reply.says_valid for reply in answered) / len(answered) == pytest.approx(
        0.8, abs=0.02
    )


def test_user_cells_share_draws():
    low = replies(5, p=0.4, accuracy=0.6)
    high = replies(5, p=0.9, accuracy=0.9)
    for a, b in zip(low, high, strict=True):
        if a.answered:
            assert b.answered
            assert b.says_valid or not a.says_valid
