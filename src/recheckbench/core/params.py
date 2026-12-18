"""Policy parameter values and their canonical (reproducible) text form."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping

from recheckbench.core.errors import ContractError

#: Scalar values allowed as policy parameters. No ``None``, no nesting.
ParamValue = str | int | float | bool

#: Immutable, key-sorted parameter set stored in records and configs.
Params = tuple[tuple[str, ParamValue], ...]


def freeze_params(params: Mapping[str, ParamValue]) -> Params:
    """Validate ``params`` and return them as an immutable, key-sorted tuple of pairs."""
    if not isinstance(params, Mapping):
        raise ContractError(f"params must be a mapping, got {type(params).__name__}")
    pairs: list[tuple[str, ParamValue]] = []
    for key, value in params.items():
        if not isinstance(key, str) or not key.strip():
            raise ContractError(f"param names must be non-blank str, got {key!r}")
        if not isinstance(value, (str, int, float, bool)):
            raise ContractError(f"param {key!r}: unsupported value type {type(value).__name__}")
        if isinstance(value, float) and not math.isfinite(value):
            raise ContractError(f"param {key!r}: must be finite")
        pairs.append((key, value))
    return tuple(sorted(pairs, key=lambda pair: pair[0]))


def canonical_params(params: Params | Mapping[str, ParamValue]) -> str:
    """Compact, key-sorted JSON text of ``params``: the one form used in records.

    ``{}`` becomes ``"{}"``. The same parameters always give the same string on every
    platform, so it is safe to group and compare on.
    """
    pairs = params if isinstance(params, tuple) else freeze_params(params)
    return json.dumps(dict(pairs), sort_keys=True, separators=(",", ":"), allow_nan=False)
