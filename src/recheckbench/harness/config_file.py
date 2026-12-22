"""Reading a run configuration file into a ``RunConfig``."""

from __future__ import annotations

import tomllib
from pathlib import Path

from recheckbench.core.config import RunConfig
from recheckbench.core.errors import ContractError
from recheckbench.harness.errors import HarnessError

__all__ = ["load_config"]


def load_config(path: Path) -> RunConfig:
    """Read ``path`` (TOML) and build the ``RunConfig`` it describes."""
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
        return RunConfig.from_mapping(data)
    except FileNotFoundError:
        raise HarnessError(f"config file not found: {path}") from None
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as error:
        raise HarnessError(f"{path}: not a valid TOML file ({error})") from None
    except ContractError as error:
        raise HarnessError(f"{path}: {error}") from None
