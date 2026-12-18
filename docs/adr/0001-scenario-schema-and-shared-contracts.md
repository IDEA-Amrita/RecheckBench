# ADR 0001: Scenario schema and shared technical contracts (I-1 to I-5)

* **Status:** **ACCEPTED and FROZEN.** All project-lead decisions from the four review rounds are
  applied and approved; no decision is open. Changes follow the protocol in
  [interfaces.md](../contracts/interfaces.md) section 9. Nothing is committed.
* **Branch:** `feat/official-scenario-contracts`
* **Owner (shared types):** member A. **Consumers:** B (loader, validator, simulated user, fixtures),
  C (environment, policies), D (metrics, reporting).
* **Documents:** [scenario-schema.md](../contracts/scenario-schema.md),
  [interfaces.md](../contracts/interfaces.md),
  [policy-and-metric-rules.md](../contracts/policy-and-metric-rules.md)

## Context and source hierarchy

1. The approved specification (`RecheckBench_Final.pdf`) and the roadmap define the **requirements**:
   policies never see ground truth; verification returns the truth; costs are reported by type; every
   stochastic step is seeded; statistics group scenarios by source; versions and diffs are pinned fixtures;
   snapshots are byte-exact; at most four scenarios per package from at least 12 packages, permissively
   licensed.
2. The planning documents (`RecheckBench_Plan_Updated.zip`, docs 01-11) are **recommendations** until the
   project lead approves them.
3. Member B's provisional loader (`scenario-loader.zip`) is **reference material**. It is not in the
   repository, so nothing of B's was overwritten.

## Decisions

### Round 1 review: final (12 items)

| # | Decision | Where |
|---|---|---|
| 1 | **D-03.** Directory-per-scenario TOML with a physically separate `truth.toml` | `scenario.toml`, `truth.toml` |
| 2 | **Q-06.** Age is whole **days**, with a documented calculation | schema section 6; `scenario.elapsed_days`; `AgeResult(days)` |
| 3 | **Q-09.** One primary stored fact per scenario for the MVP | `Scenario.fact` |
| 4, 9 | **Q-11.** Verification type is hidden scenario metadata (`meta.verification_type`); `FactView` carries neither it nor the fact kind | `FactView(text, anchor, package, recorded_version)` |
| 5 | **Q-12 (contract).** Four distinct probe statuses | `ProbeStatus` |
| 6 | **Q-17.** `configuration_value` fact kind | `FactKind` |
| 7 | **N-1 withdrawn.** `ask_user()` is common to all policies; user simulation is global | `PolicySpec(name, params)`, `RunConfig.user` |
| 8 | Event records are canonical; aggregates are derived; doc 04 section 9.1 | `EpisodeRecord.events`, `EventSummary` |
| 10 | `S-900`..`S-999` are reserved for synthetic test fixtures; S-900 is test-only | `is_synthetic_id`, `ReviewStatus.SYNTHETIC` |
| 11 | Policies import only `core.policy_api`, `core.enums`, `core.params` | `tests/contract/boundary.py` |
| 12 | **D-04.** One in-package fixture location with ownership | `src/recheckbench/fixtures/` |

### Round 2 review: final (this round)

| # | Decision | Effect |
|---|---|---|
| 1 | **Q-02 approved.** Probes return signals only; explicit verification returns the ground truth | `VerifyResult` / `UserReply` are the only doors to truth (TC-02 checked in `EpisodeRecord`) |
| 2 | **Q-12 approved.** All four statuses retained; `missing` and `not_applicable` are never read as `unchanged`. Expected handling per policy documented for C | [policy-and-metric-rules.md](../contracts/policy-and-metric-rules.md) section 3; `version_signal` |
| 3 | **Q-03, Q-05: presented, not yet approved.** Exact formulas, denominators and the Ask-the-User rule are written out from the original documents | policy-and-metric-rules.md sections 4-6 |
| 4 | **Q-01, Q-10 approved.** Five categories (Drift, Harmless, Bump, Conflict, Control); Bump and Conflict must contain both truth outcomes | `Category`; enforced by `suite_rules.check_suite` |
| 5 | **Q-13: AST hash deferred from the MVP.** Future extension, additive | `HashMode` and `ProbeType.HASH_AST` removed; `probe_content_hash()` takes no argument; interfaces.md section 10 |
| 6 | **Q-07, Q-08 approved.** A parameter sweep is several separate policy entries; every run states `master_seed` and `replicates` explicitly | `RunConfig` has no defaults for either; `from_mapping` names the missing key |
| 7 | **Q-14, Q-16 enforced.** At most 4 scenarios per package, at least 12 packages, permissive licences only | `suite_rules` (`SuiteRules`, `PERMISSIVE_LICENSES`, `check_suite`) |
| 8 | **D-07, D-08.** Exact installed-version comparison; deterministic modelled costs in milliseconds | `version_signal`, `check_optional_version`; per-type cost constant checked in `_check_events` |
| 9 | **D-13, N-3, N-4, N-9, N-13 approved.** `Resolution` is a dataclass; constructors validate; provenance is structured with only documented optional fields; `truth.toml` has exact keys | `TRUTH_TOML_KEYS`, `SCENARIO_TOML_TABLES`, `check_toml_keys` |
| 10 | **R-1 to R-7 kept**, with the four qualifications below | see below |

The four qualifications of item 10:

* **Timestamps** are timezone-aware and **normalised to UTC** when a `RecordedState` or `ObservedState` is
  built. **Age is the number of completed 24-hour periods**, `floor((T1 - T0) / 86 400 s)`.
* **Event records remain canonical.** The episode row, its summary and the per-type costs are derived from
  them; the record has no count fields.
* **Verification events keep their verification type** (mandatory on every `verify` event), so cost by type
  is always recoverable (`EpisodeRecord.verification_cost_by_type()`; the events table has the column).
* **User-independent results are not double counted.** The user is reached only through `ask_user()`, so an
  episode with no question is identical in all nine user cells. Each record exposes `user_independent`
  (a derived column), and `distinct_observations` collapses such episodes before any pooled aggregation.
  It raises if "identical" episodes differ or if asking depends on the user cell.

### Details introduced in the previous round, now confirmed (R-1 to R-7)

| ID | Detail |
|---|---|
| R-1 | Age timestamps `recorded.age_origin` (T0) and `observed.observed_at` (T1) are validated against `observed.elapsed_age_days`; synthetic scenarios record none |
| R-2 | `FactKind` and `VerificationType` live in `core.scenario`, outside the policy-importable `core.enums` |
| R-3 | `VerifyResult` carries only `still_valid` |
| R-4 | `fact.kind` stays in `[fact]` (hidden); `verification_type` is in `[meta]` |
| R-5 | `asked`, `answered`, `timed_out`, `user_answer_correct` are per-episode counts; no `verification_type` column on the episode row |
| R-6 | `ReviewStatus.SYNTHETIC` marks test-only truth with no reviewers |
| R-7 | A policy that never asks yields identical rows in every user cell (handled as above) |

### Round 3 review: resolved

| ID | Decision | Effect |
|---|---|---|
| Q-03 | Formulas shown with numerator, denominator, aggregation level and one worked number each; nothing new invented | policy-and-metric-rules.md section 6 (approved in round 4) |
| Q-05 | Exact 18-row Ask-the-User table; `not_applicable` is left out of the comparison, `missing` is dirty; no reply means `verify()` | policy-and-metric-rules.md section 4; table checked by a test |
| Q-12 | `not_applicable` is no signal, not evidence of validity; an explicit no-signal fallback is documented for every policy | policy-and-metric-rules.md section 3. The fallback value is open (below) |
| S-1 | **Approved.** SPDX allow-list kept; for every listed licence except `0BSD` and `Unlicense`, `attribution` must carry the copyright notice (enforced); upstream licence text in `evidence/LICENSE` and untouched header comments (validator rule for B) | `suite_rules`, schema section 10 |
| S-2 | **Approved.** Drift all stale; Harmless and Control all valid | `suite_rules` |
| S-3 | Young/old boundaries: young <= 30 days, old >= 180 days, at least 3 of each per category of 9 (approved in round 4; validator rule, not in core) | schema section 10 |
| S-4 | **Approved.** Target nine per category and 45 in total, advisory only | `SuiteRules.preferred_*`, `suite_advisories` |
| S-5 | **Approved.** 40-48 scenarios binding | `suite_rules` |
| D-04 | **Approved.** `src/recheckbench/fixtures/` is the official packaged location | pyproject package data, fixtures README |
| N-8 | **Approved.** An omitted optional TOML key means absent (`None`) | schema section 4; tested |
| I-6 | **Approved.** B owns the cost-model file (`configs/cost_model.toml`); C owns its implementation in the environment | interfaces.md sections 5 and 8 |
| R-8 | **Approved.** `user_independent` and `distinct_observations` kept; only user-grid duplicates collapse, never different scenarios or replicates | tested with 2 scenarios x 3 replicates x 9 cells -> 6 observations |
| R-9 | **Settled by R-8.** Replicates are not collapsed | |

### Round 4 review: final approvals

| ID | Decision |
|---|---|
| Q-03 | **Approved.** Metric formulas, denominators, aggregation order and the worked numbers (policy-and-metric-rules.md section 6) |
| Q-12 fallback | **Approved.** Content Hash and Installed Version trust when their signal is `not_applicable` (no-signal fallback, not evidence of validity) |
| Q-05 detail | **Approved.** `missing` counts as a dirty signal in the Ask-the-User rule |
| S-3 | **Approved.** Young is 30 days or fewer, old is 180 days or more, at least 3 of each per category of nine. Enforcement belongs to B's validator; the core package does not check ages (no scope added) |

No decision is open.

## Conflicts between the specification, roadmap and design documents (all resolved as shown)

| Topic | Conflict | Resolution here |
|---|---|---|
| Cost-model file owner (I-6) | Doc 03 lists component C-03 as producer of I-6; the roadmap says "B for the scenario manifest and cost model" and doc 10 gives `configs/cost_model.toml` to B | Roadmap and doc 10 followed: B owns the file, C applies it. Doc 03 should be corrected |
| Cost: estimated or measured | Specification section 3 says "estimated runtime"; section 5 says "measured runtime/call costs" and reproducible figures | Modelled deterministic constants (D-08, Q-04); no measured columns exist in the contract. Adding measured columns later is an additive change |
| Age unit | Specification: "time/step limit"; Q-06 decided days only | Days only, by your decision. Steps are not expressible |
| Number of categories | Specification section 3 says "four change categories" but lists five items (with Unchanged Controls) | Five, by your decision |
| Ask fallback | Specification: "falling back gracefully"; roadmap: verify; doc 05: verify, configurable to trust | Verify only. The configurable alternative is not in the MVP |
| Dirty `missing` | Doc 05 P5 defines H as "hash changed"; P3 verifies on `missing` | `missing` is dirty (approved) |
| Verification type visibility | Doc 04 marks `fact.verification_type` visible | Hidden, by your decision |
| AST variant | Specification calls it optional; doc 11 recommended including it | Deferred, by your decision |
| Per-category balance | Doc 04 and the validator plan said 8-9 per category | Nine each, 45 in total, advisory (S-4) |
| Package cap and size | 45 scenarios at most 4 per package need at least 12 packages | The minimum of 12 is tight (48 is the ceiling at 12 packages); consistent, but leaves no slack |
| Seeds | Roadmap: seed from master seed, scenario and replicate (no user cell) | Consistent with R-8: the user cell must not influence any episode before the first question |

## Frozen contracts (effective on acceptance of this ADR)

| ID | Contract | Module | Frozen content |
|---|---|---|---|
| I-1 | Scenario schema | `core.scenario`, `core.truth`, `core.loaded`, `core.constants` | `schema_version = 1`; exact TOML key sets; hidden/visible split; synthetic-ID range; age and version definitions |
| I-2 | `PolicyContext` | `core.policy_api` | six methods; `FactView`, `AgeResult(days)`, `ProbeResult`, `VerifyResult(still_valid)`, `UserReply`; `ProbeStatus` with four values |
| I-3 | `Policy` and `Resolution` | `core.policy_api` | `name`, `params`, `decide(context) -> Resolution(use_stored)` |
| I-4 | Event and episode records | `core.records` | `EventRecord`, `EventSummary`, `EpisodeTrace`, `EpisodeRecord`; `EPISODE_COLUMNS`, `EVENTS_TABLE_COLUMNS` |
| I-5 | Run configuration | `core.config` | `RunConfig`, `PolicySpec`, `UserGrid`, `UserConfig`; explicit seed and replicates |
| - | Trust boundary | `tests/contract/boundary.py` | policies import only `core.policy_api`, `core.enums`, `core.params` |
| - | Suite composition | `core.suite_rules` | per-package cap 4, at least 12 packages, permissive licences, both outcomes in Bump and Conflict |
| - | Fixtures | `src/recheckbench/fixtures/` | location, byte-exact rules, ownership |

Not frozen and not defined here: I-6 (cost-model file), the loader and validator, the verification
environment, the policies, the metric code, the runner and the CLI.

## Using B's `harmless-001`

Adapted, not copied, as `tests/data/synthetic_fixtures/scenarios/synthetic-contract/S-900/`: the
`configuration_value` fact "The default request timeout is 30 seconds." is stored; a module docstring is
added; the timeout is unchanged. Marked synthetic and test-only; no timestamps, repository, commit, licence or
reviewer invented. It is **not** a benchmark scenario and is not counted towards the 40-48.

## Compatibility changes for B's provisional loader

Nothing in the repository depends on it yet. For the real loader:

| Provisional | Official |
|---|---|
| `scenario.json`, `json.loads` | `scenario.toml` and `truth.toml`, `tomllib.load` on a file opened `"rb"`; check keys with `check_toml_keys` and `SCENARIO_TOML_TABLES` / `TRUTH_TOML_KEYS` |
| `id: "harmless-001"` | `meta.scenario_id = "S-NNN"` (opaque) |
| `category: "harmless"` | `meta.category` (hidden enum) |
| `description` | `meta.notes` (hidden) |
| `fact.statement` | `fact.text`; add `fact.kind` (hidden) and `meta.verification_type` (hidden) |
| `fact.references: ["config.py"]` | `[recorded.anchor] path = "config.py"` (one anchor) |
| version strings, any form | exact tokens: 1-64 printable ASCII, no whitespace |
| `snapshots.before/after` (names) | Fixed directories `before/` and `after/` |
| `expected.fact_still_valid` | `truth.toml: still_valid` |
| (no age) | `observed.elapsed_age_days`; real scenarios also `recorded.age_origin` and `observed.observed_at` (any offset; stored in UTC) |
| suite checks | call `suite_rules.check_suite` and add the file-level rules in schema section 10 |
| `types.Scenario` / `types.Fact` with `Path`s | `core.scenario.Scenario`, `core.truth.Truth`, `core.scenario.Snapshots` (bytes), `core.loaded.LoadedScenario` |
| `ScenarioError` | Wrap `core.errors.ContractError` into the validation report |
| `read_text` on snapshots | `read_bytes` only |
| scenarios under `scenarios/` at the repo root | `src/recheckbench/fixtures/scenarios/<source_group>/<S-NNN>/` |

`tests/contract/reference_parse.py` is a **test-only** example of the TOML-to-type mapping; it is not the
loader and B may replace it.

## Not implemented here (other members' work)

The loader and validator, manifest generation, the real fixtures, the cost-model file, the verification
environment and oracle, hashing probes, the five policies, the simulated user, metric calculations,
reporting, the runner and the CLI. `recheckbench run|validate|report` still fail with their placeholder
message.

## Consequences

* B, C and D can code against fixed names and types today, including a fake `PolicyContext`
  (`tests/contract/fake_context.py`).
* After the final approval, changing a frozen contract follows the protocol in
  [interfaces.md](../contracts/interfaces.md) section 9.
* Still outstanding for the release gate: the loader and validator (B), the environment (C), and the
  label-flip and cheating-policy tests that need them.
