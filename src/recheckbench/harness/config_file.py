"""Reading a run configuration file and checking it before anything runs.

``core.config`` checks the shape of every value (types, probabilities in 0..1, non-empty
lists, no repeated operating point). This module adds what needs the outside world or
knowledge of a policy: parameter values and paths.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

from recheckbench.core.config import PolicySpec, RunConfig
from recheckbench.core.errors import ContractError
from recheckbench.core.params import canonical_params
from recheckbench.harness.errors import HarnessError
from recheckbench.harness.fixtures import PACKAGED_FIXTURES, SCENARIOS_DIR, resolve_fixtures_path
from recheckbench.harness.output import FLOAT_DECIMALS

__all__ = ["PLACEHOLDER_COST_MODEL", "check_config", "load_config"]

#: ``cost_model_file`` value used until the file format (I-6) is defined: costs are 0.0 ms.
PLACEHOLDER_COST_MODEL = "placeholder"


def load_config(path: Path) -> RunConfig:
    """Read ``path`` (TOML, or a saved ``config.json``) into a checked ``RunConfig``."""
    try:
        data = _read(path)
        if isinstance(data, dict):  # no path given: the fixtures inside the package
            data.setdefault("fixtures_path", PACKAGED_FIXTURES)
        config = RunConfig.from_mapping(data)
        check_config(config)
    except FileNotFoundError:
        raise HarnessError(f"config file not found: {path}") from None
    except OSError as error:
        raise HarnessError(f"config file {path} cannot be read ({error.strerror})") from None
    except (tomllib.TOMLDecodeError, json.JSONDecodeError, UnicodeDecodeError) as error:
        raise HarnessError(f"{path}: cannot be parsed ({error})") from None
    except (ContractError, HarnessError) as error:
        raise HarnessError(f"{path}: {error}") from None
    return config


def _read(path: Path) -> Any:
    if path.suffix == ".json":
        return json.loads(path.read_text(encoding="utf-8"))
    with path.open("rb") as handle:
        return tomllib.load(handle)


def check_config(config: RunConfig) -> None:
    """Raise ``HarnessError`` for a bad policy parameter or a missing path."""
    for spec in config.policies:
        _check_params(spec)

    # records.csv writes these with fixed decimals; a finer value would make two user
    # cells look like the same combination there.
    for value in (*config.user.response_probabilities, *config.user.accuracies):
        if round(value, FLOAT_DECIMALS) != value:
            raise HarnessError(f"user grid: {value!r} has more than {FLOAT_DECIMALS} decimals")

    root = resolve_fixtures_path(config.fixtures_path)
    if not (root / SCENARIOS_DIR).is_dir():
        raise HarnessError(
            f"fixtures_path: {config.fixtures_path!r} has no {SCENARIOS_DIR}/ folder"
        )

    cost_model = config.cost_model_file
    if cost_model != PLACEHOLDER_COST_MODEL:
        if not Path(cost_model).is_file():
            raise HarnessError(f"cost_model_file: {cost_model!r} does not exist")
        raise HarnessError(
            f"cost_model_file: the file format (I-6) is not defined yet; "
            f"use {PLACEHOLDER_COST_MODEL!r}"
        )


def _check_params(spec: PolicySpec) -> None:
    params = dict(spec.params)
    where = f"policy {spec.name} {canonical_params(spec.params)}"
    if spec.name == "always_trust" and params:
        raise HarnessError(f"{where}: always_trust takes no parameters")
    if spec.name == "age_threshold":
        if set(params) != {"limit"}:
            raise HarnessError(f"{where}: age_threshold takes exactly one parameter, limit")
        limit = params["limit"]
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            raise HarnessError(f"{where}: limit must be a whole number of days, 0 or more")
