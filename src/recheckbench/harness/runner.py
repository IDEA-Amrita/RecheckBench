"""The episode loop: (policy, parameters, user setting, scenario, replicate)."""

from __future__ import annotations

import functools
import hashlib
import json
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from recheckbench.core.config import PolicySpec, RunConfig, UserConfig
from recheckbench.core.loaded import LoadedScenario
from recheckbench.core.params import ParamValue, canonical_params, freeze_params
from recheckbench.core.policy_api import Policy
from recheckbench.core.records import EpisodeRecord, EpisodeTrace
from recheckbench.harness import adapters
from recheckbench.harness.errors import HarnessError
from recheckbench.harness.fixtures import fixtures_digest, load_scenarios, resolve_fixtures_path
from recheckbench.policies import AlwaysTrustPolicy

__all__ = [
    "POLICIES",
    "Combination",
    "PolicyFactory",
    "RunResult",
    "check_complete",
    "compute_run_id",
    "expand",
    "run_benchmark",
]

PolicyFactory = Callable[[Mapping[str, ParamValue]], Policy]


def _always_trust(params: Mapping[str, ParamValue]) -> Policy:
    if params:
        raise HarnessError("always_trust takes no parameters")
    return AlwaysTrustPolicy()


#: Policy name -> factory. A new policy is added here when member C delivers it.
POLICIES: Mapping[str, PolicyFactory] = {"always_trust": _always_trust}


@dataclass(frozen=True, slots=True, kw_only=True)
class Combination:
    """One episode to run."""

    spec: PolicySpec
    user: UserConfig
    scenario_id: str
    replicate: int


@dataclass(frozen=True, slots=True, kw_only=True)
class RunResult:
    """The records of a finished run, in output order."""

    run_id: str
    fixtures_digest: str
    records: tuple[EpisodeRecord, ...]


def expand(config: RunConfig, scenario_ids: Iterable[str]) -> tuple[Combination, ...]:
    """Every combination of the run, in a stable sorted order.

    The order does not depend on the order of entries in the configuration. Every
    policy runs in every user cell (interfaces.md, section 5).
    """
    specs = sorted(config.policies, key=lambda spec: (spec.name, canonical_params(spec.params)))
    users = sorted(config.user.cells(), key=lambda cell: (cell.response_p, cell.accuracy))
    ids = sorted(scenario_ids)
    return tuple(
        Combination(spec=spec, user=user, scenario_id=scenario_id, replicate=replicate)
        for spec in specs
        for user in users
        for scenario_id in ids
        for replicate in range(config.replicates)
    )


def compute_run_id(config: RunConfig, digest: str) -> str:
    """A digest of the configuration's content and the fixtures digest.

    No time is involved. The order of list entries does not matter, and
    ``fixtures_path`` is left out because ``digest`` already covers the content.
    """
    content = config.to_mapping()
    del content["fixtures_path"]
    content["policies"] = sorted(
        content["policies"],
        key=lambda entry: (entry["name"], canonical_params(entry["params"])),
    )
    content["user"] = {name: sorted(values) for name, values in content["user"].items()}
    text = json.dumps(
        {"config": content, "fixtures_digest": digest}, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _make_policy(spec: PolicySpec, policies: Mapping[str, PolicyFactory]) -> Policy:
    policy = policies[spec.name](dict(spec.params))
    if policy.name != spec.name or freeze_params(policy.params) != spec.params:
        raise HarnessError(
            f"policy {spec.name} with {canonical_params(spec.params)} was built as "
            f"{policy.name} with {canonical_params(dict(policy.params))}"
        )
    return policy


def _run_episode(
    combination: Combination,
    loaded: LoadedScenario,
    *,
    master_seed: int,
    policies: Mapping[str, PolicyFactory],
    context_factory: adapters.ContextFactory,
    seed_fn: adapters.SeedFunction,
    run_id: str,
    digest: str,
) -> EpisodeRecord:
    spec = combination.spec
    # Called only if a simulated user is needed, and at most once per episode.
    seed = functools.cache(
        functools.partial(seed_fn, master_seed, combination.scenario_id, combination.replicate)
    )
    try:
        context = context_factory(loaded, combination.user, seed)
        # A fresh instance per episode, so no state can carry over between episodes.
        resolution = _make_policy(spec, policies).decide(context)
        trace = EpisodeTrace(
            policy=spec.name,
            policy_params=spec.params,
            scenario_id=combination.scenario_id,
            replicate=combination.replicate,
            resolution=resolution,
            events=adapters.read_events(context),
            user=combination.user,
        )
        return EpisodeRecord.finalize(trace, loaded, run_id=run_id, fixtures_digest=digest)
    except Exception as error:  # a failed episode fails the whole run (doc 03, section 4)
        raise HarnessError(
            f"policy {spec.name} {canonical_params(spec.params)} failed on "
            f"{combination.scenario_id}, replicate {combination.replicate}: "
            f"{type(error).__name__}: {error}"
        ) from error


def check_complete(
    config: RunConfig, scenario_count: int, records: tuple[EpisodeRecord, ...]
) -> None:
    """Fail unless there is exactly one record per combination."""
    counts = Counter(
        (
            record.policy,
            record.policy_params,
            record.user_response_p,
            record.user_accuracy,
            record.scenario_id,
            record.replicate,
        )
        for record in records
    )
    repeated = sorted(key for key, count in counts.items() if count > 1)
    if repeated:
        raise HarnessError(
            f"{len(repeated)} duplicate record key(s); first (policy, params, response_p, "
            f"accuracy, scenario, replicate): {repeated[0]}"
        )
    expected = len(config.policies) * len(config.user.cells()) * scenario_count * config.replicates
    if len(records) != expected:
        raise HarnessError(f"expected {expected} records, got {len(records)}")


def run_benchmark(
    config: RunConfig,
    *,
    policies: Mapping[str, PolicyFactory] = POLICIES,
    context_factory: adapters.ContextFactory = adapters.build_context,
    seed_fn: adapters.SeedFunction | None = None,
) -> RunResult:
    """Run every combination and return the records. Writes nothing."""
    missing = sorted({spec.name for spec in config.policies} - set(policies))
    if missing:
        raise HarnessError(
            f"policy not implemented: {', '.join(missing)} "
            f"(available: {', '.join(sorted(policies))})"
        )
    root = resolve_fixtures_path(config.fixtures_path)
    scenarios = {item.scenario_id: item for item in load_scenarios(root)}
    digest = fixtures_digest(root)
    run_id = compute_run_id(config, digest)
    records = tuple(
        _run_episode(
            combination,
            scenarios[combination.scenario_id],
            master_seed=config.master_seed,
            policies=policies,
            context_factory=context_factory,
            seed_fn=seed_fn or adapters.episode_seed,
            run_id=run_id,
            digest=digest,
        )
        for combination in expand(config, scenarios)
    )
    check_complete(config, len(scenarios), records)
    return RunResult(run_id=run_id, fixtures_digest=digest, records=records)
