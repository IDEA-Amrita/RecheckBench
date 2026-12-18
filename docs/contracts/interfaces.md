# Shared interface contracts I-1 to I-5

**Status: ACCEPTED and FROZEN** (ADR 0001). Decisions marked *final* in the ADR were taken by the project
lead. Once approved, changes follow the interface-change protocol (section 9). Rationale and open questions: see
[ADR 0001](../adr/0001-scenario-schema-and-shared-contracts.md). The scenario file format is in
[scenario-schema.md](scenario-schema.md).

Authoritative definitions are the Python modules named below; this document describes them and a
test (`tests/contract/test_docs_consistency.py`) checks that the tables here match the code.

## 1. Module map and import rules

`recheckbench.core` (component C-01) holds definitions only: enums, immutable dataclasses and
`Protocol`s. It imports only the standard library and performs no I/O. **Nothing is re-exported from
`recheckbench.core`**, so every import line shows which side of the trust boundary it is on.

| Module | Contents | May be imported by |
|---|---|---|
| `core.enums` | `ProbeType`, `ProbeStatus` (the probe vocabulary only) | everyone |
| `core.params` | `ParamValue`, `Params`, `freeze_params`, `canonical_params` | everyone |
| `core.policy_api` | **I-2** `PolicyContext`, **I-3** `Policy`, result types, `Resolution` | everyone, **including policies** |
| `core.scenario` | **I-1** `ScenarioMeta`, `StoredFact`, `RecordedState`, `ObservedState`, `Provenance`, `Scenario`, `SnapshotFile`, `Snapshots`, `Category`, `FactKind`, `VerificationType`, `ProvenanceKind`, `elapsed_days`, `version_signal` | trusted side |
| `core.truth` | **I-1** `Truth`, `ReviewStatus` | trusted side (Oracle) |
| `core.loaded` | `LoadedScenario` (scenario + snapshots + truth) | trusted side |
| `core.records` | **I-4** `EventRecord`, `EventSummary`, `EpisodeTrace`, `EpisodeRecord`, `distinct_observations` | trusted side |
| `core.suite_rules` | `SuiteRules`, `suite_violations`, `check_suite`, `PERMISSIVE_LICENSES`: dataset composition rules over loaded scenarios | trusted side (validator) |
| `core.config` | **I-5** `RunConfig`, `PolicySpec`, `UserGrid`, `UserConfig` | trusted side |
| `core.constants`, `core.errors` | schema constants (including the exact TOML key sets), `ContractError` | trusted side |

**Policy modules may import the standard library, `recheckbench.core.policy_api`, `.enums`, `.params`,
and other `recheckbench.policies` modules. Nothing else from this project (final).** Hidden metadata
enums (`Category`, `FactKind`, `VerificationType`, ...) are defined outside `core.enums` precisely so a
policy cannot name them through an allowed import.
`tests/contract/boundary.py::find_forbidden_imports` implements the rule and
`test_policy_modules_obey_the_import_rule` applies it to `src/recheckbench/policies/` as soon as that
directory exists.

All records are `@dataclass(frozen=True, slots=True, kw_only=True)`. Constructors validate **shape**
(types, ranges, formats, invariants between the fields of one record) and raise
`ContractError` (a `ValueError`). Enum-typed fields require the enum member, not its string value.

## 2. I-1 Scenario schema

See [scenario-schema.md](scenario-schema.md). In code:

* `Scenario` = `ScenarioMeta` (hidden, incl. the verification type) + `StoredFact` (text visible, kind hidden)
  + `RecordedState` + `ObservedState` + `Provenance` (hidden). Parsed from `scenario.toml`. One primary
  stored fact per scenario.
* `Truth`: parsed from `truth.toml`. Never part of `Scenario`.
* `Snapshots`: the raw bytes of `before/` and `after/`.
* `LoadedScenario(scenario, snapshots, truth)`: the trusted bundle the loader (B) produces and the
  environment (C) consumes. Checks that the three belong together.
* `Scenario.fact_view() -> FactView`: the **single** definition of what `PolicyContext.fact()` may reveal:
  the fact text, the anchor, the package and the recorded version. Not the kind, not the verification type.

Parsing TOML into these types, checking the manifest and enforcing suite-level rules is the loader and
validator's job (member B).

## 3. I-2 `PolicyContext`

One instance per episode, created by the environment. Every call is metered.

| Method | Returns | Reveals truth? | Metered as |
|---|---|---|---|
| `fact()` | `FactView(text, anchor, package, recorded_version)` | no | free |
| `get_age()` | `AgeResult(days)` | no | probe `age` |
| `probe_content_hash()` | `ProbeResult(probe, status)` | no | probe `hash_raw` |
| `probe_installed_version()` | `ProbeResult(probe, status)` | no | probe `version` |
| `verify()` | `VerifyResult(still_valid)` | **yes, exactly** (TC-02) | verification of the scenario's declared type (the environment applies it; the policy does not see or choose it) |
| `ask_user()` | `UserReply(answered, says_valid)` | only via a noisy answer | interruption |

`ProbeStatus` is `unchanged`, `changed`, `missing` or `not_applicable`; the four stay distinct (final).
`AgeResult.days` is whole elapsed days (see the schema, section 6). Truth reaches a policy through exactly
two doors, `VerifyResult.still_valid` and `UserReply.says_valid`. `UserReply(answered=False)` is a timeout
(`says_valid` is then `None`).

`ask_user()` is **common to every policy** and takes no arguments. The user simulation is configured once,
globally, in `RunConfig.user`; no policy declares anything about it.

The Protocol is `@runtime_checkable`. `POLICY_CONTEXT_METHODS` is the allow-list of its public surface.

## 4. I-3 `Policy`

```python
class Policy(Protocol):
    @property
    def name(self) -> str: ...                     # snake_case, e.g. "age_threshold"
    @property
    def params(self) -> Mapping[str, ParamValue]: ...   # e.g. {"limit": 30}
    def decide(self, context: PolicyContext) -> Resolution: ...
```

`Resolution(use_stored: bool)`. A policy is stateless between episodes. Returning `use_stored=True` after
`verify()` said stale is allowed (and will be scored as a stale-use error).

## 5. I-4 Event and episode records

**Event records are the canonical execution history.** An episode is its ordered list of `EventRecord`s
plus the policy's resolution. Every aggregate (probe and verification counts, modelled costs, interruption
counts) is **derived** from the events by `EventSummary.from_events`. An `EpisodeRecord` stores its events
and has no count fields that could disagree with them; `record.summary` and `to_row()` always recompute.

Hidden metadata and truth enter a record **only after the policy has returned**:

1. During the episode the environment builds `EventRecord`s and, when the policy returns, an
   `EpisodeTrace` (policy, params, scenario ID, replicate, user setting, resolution, events). A trace
   contains no category, source group or truth label. Every episode has a user setting, because
   `ask_user()` is common to all policies.
2. `EpisodeRecord.finalize(trace, loaded, run_id=..., fixtures_digest=...)` attaches the hidden metadata and
   the truth. It is the only constructor path that does so. It also checks the log against the scenario:
   every verification must be of the scenario's declared type, and every `verify()` must have returned the
   truth (TC-02).

`records.csv` rows come from `EpisodeRecord.to_row()`; `events.csv` rows from `EpisodeRecord.event_rows()`
(the episode key plus one event, in call order). `EventRecord.modeled_cost` is in milliseconds. Questions are
counted as interruptions, not costed. The harness owns number formatting and writes with
`lineterminator="\n"`; rows hold native values (enums as their string value, unset values as `None`).

The episode table follows doc 04, section 9.1.

### Event record columns

| Column | Set for | Meaning |
|---|---|---|
| `seq` | all | 0-based call order within the episode |
| `kind` | all | `probe`, `verify` or `ask` |
| `modeled_cost` | all | Milliseconds from the cost model (I-6); `0` for `ask` |
| `probe_type` | probe | `age`, `hash_raw`, `version` |
| `age_value` | probe (age) | Age returned, whole days |
| `probe_status` | probe (hash/version) | Status returned |
| `verification_type` | verify | Type of verification run. Always recorded, so cost can be analysed by type from the events alone |
| `returned_still_valid` | verify | Value `verify()` returned (equals the truth, for audit) |
| `user_answered` | ask | False means timeout |
| `user_says_valid` | ask (answered) | The user's answer |

The events table repeats these episode-key columns on every row: `run_id`, `policy`, `policy_params`,
`user_response_p`, `user_accuracy`, `replicate`, `scenario_id`.

### Episode record columns

Identity and scoring columns, then the columns **derived from the events**, then provenance.

| Column | Meaning |
|---|---|
| `run_id` | Deterministic digest of config + fixtures digest (no timestamp); set by the harness |
| `policy` | Policy name |
| `policy_params` | `canonical_params(...)`: compact JSON, sorted keys |
| `user_response_p` | Simulated-user response probability for this episode |
| `user_accuracy` | Simulated-user accuracy for this episode |
| `replicate` | Replicate index |
| `scenario_id` | Opaque scenario ID |
| `category` | Hidden metadata, copied in after the episode |
| `source_group` | Hidden metadata, copied in after the episode |
| `truth_still_valid` | Ground truth, copied in after the episode |
| `resolution_use_stored` | The policy's final answer |
| `n_probe_age` | Derived: number of age probes |
| `n_probe_hash_raw` | Derived: number of raw-hash probes |
| `n_probe_version` | Derived: number of version probes |
| `n_verify_reread_region` | Derived: verifications of type `reread_region` |
| `n_verify_check_dependency` | Derived: verifications of type `check_dependency` |
| `n_verify_run_tests` | Derived: verifications of type `run_tests` |
| `modeled_cost_probe` | Derived: sum of modelled probe costs (ms) |
| `modeled_cost_verify` | Derived: sum of modelled verification costs (ms) |
| `asked` | Derived: questions asked (a count; 0 or 1 for a policy that asks at most once) |
| `answered` | Derived: questions answered |
| `timed_out` | Derived: questions that timed out (`asked - answered`) |
| `user_answer_correct` | Derived: answered questions whose answer equals the truth (incorrect = `answered - user_answer_correct`) |
| `user_independent` | Derived: `true` when no question was asked, so the user simulation could not have influenced the episode (see below). The one column beyond doc 04, section 9.1 |
| `fixtures_digest` | Digest of the fixtures used |
| `schema_version` | Scenario schema version |

Adding a probe or verification type adds `n_probe_*` / `n_verify_*` columns; a test enforces that the
columns and the enums stay in step. The scenario's verification type is hidden metadata and is not a record
column; cost and counts by verification type are the `n_verify_*` and `modeled_cost_verify` columns. There
is no composite score column (AG-04).

### Costs

`EventRecord.modeled_cost` is **deterministic and in milliseconds**: a constant of the event type (one value
per probe type, one per verification type) taken from the cost model (I-6; the file is **owned by member B**, consistent with the roadmap, and
**applied by member C** in the verification environment), never a measured
time, a wall clock or anything that depends on the host or the seed. Equal events therefore always give
equal costs. The record types enforce what they can: a cost is finite and non-negative; an `ask` costs `0`
(questions are counted, not costed); within one episode every event of the same type has the same cost.
Cost by verification type is the sum over `verify` events grouped by their recorded `verification_type`
(`EpisodeRecord.verification_cost_by_type()`); it is never folded into the stale-use metric (AG-04). The
file format of the cost model (I-6) is not defined here.

### User simulation is global: no double counting

Because user simulation is global, every episode carries a user setting, and the harness runs every policy
in every user cell. The user is reached **only** through `ask_user()`, so an episode in which no question was
asked is identical in all nine cells (`user_independent = true`). Counting it nine times would give a policy
that never asks nine times the weight of one that does.

* Per-cell tables (the Ask-the-User sweep) keep every row: each cell needs its full scenario population.
* Any aggregation that **pools across user cells** (the cluster bootstrap, scenario or episode counts,
  Pareto points for policies without a user dependence, "N" in the report) must first call
  `distinct_observations(records)`. It keeps every episode that asked and keeps one episode per
  `(run_id, policy, policy_params, scenario_id, replicate)` among those that did not.
* It raises `ContractError` if the "identical" episodes are not identical, or if asking depends on the user
  cell. Both mean the harness is seeding or running episodes differently per cell, which is a defect: the
  harness (A) must derive seeds from `(master_seed, scenario, replicate)` and must not let the user cell
  influence anything before the first `ask_user()` call.
* Replicates of a policy that never asks are also identical (only the user is stochastic); this contract does
  not collapse them, and member D should say so when reporting replicate spread (open decision, ADR).

## 6. I-5 `RunConfig`

| Key | Type | Required | Meaning |
|---|---|---|---|
| `schema_version` | int | no (default `1`) | Config schema version |
| `policies` | list of `{name, params}` | yes | Concrete policy operating points. A parameter sweep is **several separate entries** (final). No per-policy user setting |
| `user` | `{response_probabilities, accuracies}` | no | **Global** simulated-user grid, applied through the common `ask_user()`. Default is the specification's 3x3 grid |
| `master_seed` | int >= 0 | yes (no default) | Root of all seeds. Every benchmark run states it explicitly |
| `replicates` | int >= 1 | yes (no default) | Replicates per stochastic episode. The number is chosen per run |
| `cost_model_file` | string | yes | Path of the cost-model file (I-6, defined elsewhere) |
| `fixtures_path` | string | yes | Path of the fixtures tree. The release default is the packaged `recheckbench/fixtures` directory, which the harness (A) locates with `importlib.resources` when no path is given |

`RunConfig.to_mapping()` / `from_mapping()` round-trip through TOML and JSON; unknown keys are errors.
Paths are stored as written (relative stays relative) so result files carry no machine-specific paths.
Reading the file, resolving paths and expanding sweeps belong to the harness.

## 7. Trust-boundary layers

Python cannot hide attributes, so enforcement is layered (doc 05, section 2).

| Layer | Mechanism | Status |
|---|---|---|
| L1 Structural | Truth in its own file (`truth.toml`) and its own type (`Truth`), held only in `LoadedScenario` | implemented here |
| L2 Interface | `PolicyContext` exposes six methods; no result type contains a hidden type or field (no kind, no verification type) | implemented here, tested by type-graph and field-name checks |
| L3 Import rules | Policies import only `core.policy_api` / `enums` / `params`; `policy_api` itself loads no hidden module | rule + checker implemented here; applied to `policies/` once C adds it |
| L4 Allow-list | `FactView` and `Scenario.fact_view()` enumerate the visible fields: text, anchor, package, recorded version | implemented here |
| L5 Label-flip invariance | Needs the real environment and a cheating test policy | **member B / C** |
| L6 Logging | `repr` of `Truth`, `ScenarioMeta`, `LoadedScenario` is redacted; traces carry no truth | implemented here; runtime log scan is B / C |
| L7 Review checklist | PR template item | **member A** |

## 8. What each member builds against these contracts

| Member | Builds | Imports |
|---|---|---|
| B | Loader/validator: TOML -> `Scenario`/`Truth`/`Snapshots` -> `LoadedScenario`; manifest; the fixtures tree; **the cost-model file `configs/cost_model.toml` (I-6)**; simulated user; hidden-label tests | `core.scenario`, `core.truth`, `core.loaded`, `core.config` (`UserConfig`) |
| C | Environment implementing `PolicyContext`; oracle; probes and hashing; ledger; **reads and applies B's cost model**; the five policies | environment: all trusted modules; policies: `core.policy_api`, `core.enums`, `core.params` only |
| D | Metrics, tables, plots over the episode (and optionally events) table | `core.records` (`EPISODE_COLUMNS`, `EVENTS_TABLE_COLUMNS`), `core.scenario.Category`, `core.enums` |
| A | Harness, `RunConfig` file loading, CLI, run directory writing | `core.config`, `core.records` |

## 9. Changing a contract

1. Open an issue naming the interface (I-1 to I-5), the change and the affected members.
2. The affected members approve it.
3. A makes the change in its own pull request together with an ADR in `docs/adr/`, updating the
   documents and the tests in the same change.
4. Everyone merges `main` the same day. A scenario-schema change means B re-validates the fixtures.

Compatible extensions: new optional fields on a record with a default; new enum members (with the
matching record columns, which the completeness test demands); new optional `Resolution` fields.
A per-policy user setting, a verification type that a policy can see or choose, or an extra field on
`FactView` are **not** compatible extensions: each is a contract change that needs the protocol above.

## 10. Future extensions (deliberately not in the MVP)

* **Normalised-AST content hash (Q-13).** Deferred. It is not in `ProbeType`, `PolicyContext`, the record
  columns or the fixtures. Adding it later is additive: a `hash_ast` member of `ProbeType`, an optional
  `mode` argument of `probe_content_hash()` that defaults to raw, and an `n_probe_hash_ast` column. AST
  digests must never be stored in fixtures (they can differ between Python versions).
* Several stored facts per scenario (needs `schema_version = 2`).
* Configurable Ask-the-User fallback; PEP 440 version comparison. Neither is requested.

Policy behaviour per probe status (including how a policy must treat `missing` and `not_applicable`), the
Ask-the-User rule and the metric formulas are in [policy-and-metric-rules.md](policy-and-metric-rules.md).
