"""I-5 ``RunConfig``: what one benchmark run is asked to do.

Pure data plus shape validation and a lossless mapping round-trip
(``to_mapping`` / ``from_mapping``) for ``configs/*.toml`` and ``config.json``.
Reading the file, expanding sweeps and resolving paths belong to the harness.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from recheckbench.core._validation import (
    check_int,
    check_number,
    check_str,
    fail,
    set_field,
)
from recheckbench.core.constants import SUPPORTED_SCHEMA_VERSIONS
from recheckbench.core.errors import ContractError
from recheckbench.core.params import Params, freeze_params

__all__ = [
    "DEFAULT_ACCURACIES",
    "DEFAULT_RESPONSE_PROBABILITIES",
    "POLICY_NAME_PATTERN",
    "PolicySpec",
    "RunConfig",
    "UserConfig",
    "UserGrid",
]

#: Policy identifiers are snake_case (``age_threshold``).
POLICY_NAME_PATTERN = re.compile(r"[a-z][a-z0-9_]*")

#: Simulated-user grid fixed by the specification (AC-3).
DEFAULT_RESPONSE_PROBABILITIES: tuple[float, ...] = (0.5, 0.75, 1.0)
DEFAULT_ACCURACIES: tuple[float, ...] = (0.6, 0.8, 1.0)


@dataclass(frozen=True, slots=True, kw_only=True)
class UserConfig:
    """One simulated-user setting: how often it answers, and how often it is right."""

    response_p: float
    accuracy: float

    def __post_init__(self) -> None:
        set_field(
            self,
            "response_p",
            check_number("UserConfig", "response_p", self.response_p, minimum=0, maximum=1),
        )
        set_field(
            self,
            "accuracy",
            check_number("UserConfig", "accuracy", self.accuracy, minimum=0, maximum=1),
        )


def _probabilities(owner: str, name: str, values: object) -> tuple[float, ...]:
    if isinstance(values, (str, bytes)) or not hasattr(values, "__iter__"):
        raise fail(owner, name, "must be a sequence of numbers")
    items = tuple(check_number(owner, name, v, minimum=0, maximum=1) for v in values)
    if not items:
        raise fail(owner, name, "must not be empty")
    if len(set(items)) != len(items):
        raise fail(owner, name, "must not contain duplicates")
    return items


@dataclass(frozen=True, slots=True, kw_only=True)
class UserGrid:
    """The global simulated-user sweep: every response probability x every accuracy.

    Applies to every policy through the common ``ask_user()`` interface.
    """

    response_probabilities: tuple[float, ...] = DEFAULT_RESPONSE_PROBABILITIES
    accuracies: tuple[float, ...] = DEFAULT_ACCURACIES

    def __post_init__(self) -> None:
        set_field(
            self,
            "response_probabilities",
            _probabilities("UserGrid", "response_probabilities", self.response_probabilities),
        )
        set_field(self, "accuracies", _probabilities("UserGrid", "accuracies", self.accuracies))

    def cells(self) -> tuple[UserConfig, ...]:
        """All grid cells in a fixed order (response probability major, accuracy minor)."""
        return tuple(
            UserConfig(response_p=p, accuracy=a)
            for p in self.response_probabilities
            for a in self.accuracies
        )


@dataclass(frozen=True, slots=True, kw_only=True)
class PolicySpec:
    """One concrete policy operating point (a policy name plus its parameters).

    A parameter sweep is expressed as several ``PolicySpec`` entries. There is no
    per-policy user setting: every policy sees the same ``ask_user()`` and the user
    simulation is configured once, globally, in ``RunConfig.user``.
    """

    name: str
    params: Params = ()

    def __post_init__(self) -> None:
        check_str("PolicySpec", "name", self.name)
        if not POLICY_NAME_PATTERN.fullmatch(self.name):
            raise fail("PolicySpec", "name", "must be snake_case")
        try:
            frozen = freeze_params(dict(self.params))  # accepts a mapping or pairs
        except (TypeError, ValueError) as error:
            if isinstance(error, ContractError):
                raise
            raise fail("PolicySpec", "params", "must be a mapping or (name, value) pairs") from None
        set_field(self, "params", frozen)


_RUN_CONFIG_KEYS = frozenset(
    {
        "schema_version",
        "policies",
        "user",
        "master_seed",
        "replicates",
        "cost_model_file",
        "fixtures_path",
    }
)


@dataclass(frozen=True, slots=True, kw_only=True)
class RunConfig:
    """I-5: everything needed to reproduce a run, apart from the fixtures themselves.

    ``replicates`` and ``master_seed`` have no default on purpose: the number of
    replicates is an open question (Q-08) and a seed must be an explicit choice.
    Paths are stored as given (relative paths stay relative) so result files contain
    no machine-specific absolute paths.
    """

    policies: tuple[PolicySpec, ...]
    master_seed: int
    replicates: int
    cost_model_file: str
    fixtures_path: str
    user: UserGrid = field(default_factory=UserGrid)
    schema_version: int = 1

    def __post_init__(self) -> None:
        version = check_int("RunConfig", "schema_version", self.schema_version)
        if version not in SUPPORTED_SCHEMA_VERSIONS:
            raise fail("RunConfig", "schema_version", f"unsupported version {version}")
        if isinstance(self.policies, (str, bytes)) or not hasattr(self.policies, "__iter__"):
            raise fail("RunConfig", "policies", "must be a sequence of PolicySpec")
        policies = tuple(self.policies)
        if not policies:
            raise fail("RunConfig", "policies", "must not be empty")
        if not all(isinstance(spec, PolicySpec) for spec in policies):
            raise fail("RunConfig", "policies", "must contain only PolicySpec")
        if len({(spec.name, spec.params) for spec in policies}) != len(policies):
            raise fail("RunConfig", "policies", "duplicate (name, params) operating point")
        set_field(self, "policies", policies)
        check_int("RunConfig", "master_seed", self.master_seed, minimum=0)
        check_int("RunConfig", "replicates", self.replicates, minimum=1)
        check_str("RunConfig", "cost_model_file", self.cost_model_file)
        check_str("RunConfig", "fixtures_path", self.fixtures_path)
        if not isinstance(self.user, UserGrid):
            raise fail("RunConfig", "user", "must be a UserGrid")

    def to_mapping(self) -> dict[str, Any]:
        """JSON/TOML-friendly mapping; ``from_mapping(to_mapping(c)) == c``."""
        return {
            "schema_version": self.schema_version,
            "policies": [
                {"name": spec.name, "params": dict(spec.params)} for spec in self.policies
            ],
            "user": {
                "response_probabilities": list(self.user.response_probabilities),
                "accuracies": list(self.user.accuracies),
            },
            "master_seed": self.master_seed,
            "replicates": self.replicates,
            "cost_model_file": self.cost_model_file,
            "fixtures_path": self.fixtures_path,
        }

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> RunConfig:
        """Build a ``RunConfig`` from parsed TOML/JSON. Unknown keys are errors."""
        if not isinstance(data, Mapping):
            raise ContractError("RunConfig: top level must be a mapping")
        unknown = set(data) - _RUN_CONFIG_KEYS
        if unknown:
            raise ContractError(f"RunConfig: unknown keys {sorted(unknown)}")
        for required in (
            "policies",
            "master_seed",
            "replicates",
            "cost_model_file",
            "fixtures_path",
        ):
            if required not in data:
                raise ContractError(f"RunConfig: missing key '{required}'")

        raw_policies = data["policies"]
        if not isinstance(raw_policies, (list, tuple)):
            raise ContractError("RunConfig.policies: must be a list of tables")
        specs = []
        for entry in raw_policies:
            if not isinstance(entry, Mapping) or set(entry) - {"name", "params"}:
                raise ContractError(f"RunConfig.policies: bad entry {entry!r}")
            if "name" not in entry:
                raise ContractError("RunConfig.policies: entry missing 'name'")
            specs.append(
                PolicySpec(
                    name=entry["name"],
                    params=freeze_params(entry.get("params", {})),
                )
            )

        raw_user = data.get("user", {})
        if not isinstance(raw_user, Mapping) or set(raw_user) - {
            "response_probabilities",
            "accuracies",
        }:
            raise ContractError(f"RunConfig.user: bad table {raw_user!r}")
        user = UserGrid(
            response_probabilities=raw_user.get(
                "response_probabilities", DEFAULT_RESPONSE_PROBABILITIES
            ),
            accuracies=raw_user.get("accuracies", DEFAULT_ACCURACIES),
        )

        return cls(
            policies=tuple(specs),
            master_seed=data["master_seed"],
            replicates=data["replicates"],
            cost_model_file=data["cost_model_file"],
            fixtures_path=data["fixtures_path"],
            user=user,
            schema_version=data.get("schema_version", 1),
        )
