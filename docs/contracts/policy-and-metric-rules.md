# Policy handling of signals, and metric definitions

**Status: ACCEPTED and FROZEN** (ADR 0001); every decision in section 8 is approved. Nothing here is code in `recheckbench.core`: policies are member C's, metrics are member D's.
This document fixes what they build against. It follows the approved requirements and copies the project
design document (doc 05) where the requirements are silent; it adds no rules of its own. Every rule below
names its source:

* **[SPEC]** `RecheckBench_Final.pdf` (the approved specification).
* **[ROADMAP]** the project roadmap and work plan.
* **[DOC05]** planning document 05, *Policy and Metrics Design* (a recommendation until approved).

## 1. Two stages (Q-02, approved)

* A **probe** returns a signal and never the truth: `get_age()` (whole days), `probe_content_hash()` and
  `probe_installed_version()` (a `ProbeStatus`).
* **Explicit verification** (`verify()`) returns the ground truth, exactly (TC-02 / [SPEC] section 5: "an
  explicit verification check is assumed to return the correct ground truth").
* `ask_user()` returns a noisy answer, or none.

A hash or version comparison is therefore never "the truth": a harmless whitespace edit changes a hash and
the fact is still valid; that is what lets Content Hash raise a false alarm, which the benchmark measures.

## 2. The four probe statuses (Q-12, approved)

`unchanged`, `changed`, `missing`, `not_applicable` are four distinct values and stay distinct everywhere
(types, events, tables). **`missing` and `not_applicable` are never interpreted as `unchanged`.**

| Status | Meaning | Evidence about the fact |
|---|---|---|
| `unchanged` | the signal exists and shows no difference | evidence **for** validity (a clean signal) |
| `changed` | the signal exists and shows a difference | evidence **against** validity (a dirty signal) |
| `missing` | the signal existed when the fact was stored and is gone now (anchored file absent at T1; package absent at T1) | evidence **against** validity (a dirty signal): the thing the fact points at has disappeared |
| `not_applicable` | the scenario has no such signal (no anchor; no recorded version) | **none**. It is *no signal*, not evidence of validity and not evidence of change |

## 3. Explicit fallback of every policy (for member C)

"Verify" means call `verify()` and use the truth it returns; "trust" means `use_stored = true`. A policy
must have a separate, tested branch for each status. `not_applicable` removes a signal from consideration;
it is never mapped to `unchanged`. Because a policy must still return a `Resolution`, each policy has an
explicit **no-signal fallback**: the action it takes when none of its own triggers can fire. Taking that
action is a rule of the policy, not a belief that the fact is valid.

| Policy | `unchanged` | `changed` | `missing` | `not_applicable` (no-signal fallback) |
|---|---|---|---|---|
| Always Trust | n/a: never probes | n/a | n/a | trust (this is its only behaviour) |
| Content Hash (raw) | trust | verify | **verify** (a moved or deleted anchor is the specification's own example of drift) | **trust**: no anchor, so the policy has no trigger |
| Installed Version | trust | verify | **verify** (the package is gone) | **trust**: no recorded version, so the policy has no trigger |

Age Threshold has no `not_applicable` case: age is always applicable. It verifies when `age_days > limit`
(strictly greater, so `age == limit` trusts) and otherwise trusts [DOC05 P2]. Ask the User is decided by the
table in section 4; there a `not_applicable` signal is left out of the comparison, so it has no fallback of
its own.

The no-signal fallback "trust" for Content Hash and Installed Version is the planning document's
recommendation [DOC05 P3, P4]; the specification is silent. It is the one place where a `not_applicable`
scenario costs stale-use errors without any verification, which is exactly what the benchmark should show
for a hash-only or version-only policy. The alternative, `verify`, would make both policies verify on every
scenario without that signal. The choice is approved (section 8).

Tests for C (documented here, not implemented here): for Content Hash and Installed Version, feed each of
the four statuses through a fake context and assert the action in the table; assert that `missing` verifies
(so it differs from `unchanged`) and that the `not_applicable` branch is a separate, named branch.

## 4. Ask the User: exact decision table (Q-05)

[SPEC] section 3: "Combines age, hash, and version signals; triggers a confirmation request when signals
conflict, falling back gracefully if unanswered." [ROADMAP]: "Ask when applicable signals disagree; verify if
there is no reply." The detail below is [DOC05 P5].

**Step 1: classify each signal.**

| Signal | `clean` | `dirty` | `n/a` (not applicable, left out) |
|---|---|---|---|
| A (age) | `age_days <= limit` | `age_days > limit` | never: age is always applicable |
| H (content hash) | status `unchanged` | status `changed` or `missing` | status `not_applicable` |
| V (installed version) | status `unchanged` | status `changed` or `missing` | status `not_applicable` |

**Step 2: apply the rule to the applicable signals only (those that are not `n/a`).**

* all applicable signals clean: **trust**;
* all applicable signals dirty: **verify**;
* at least one dirty and at least one clean (the applicable signals disagree): **ask_user**.

A `not_applicable` signal therefore counts neither as clean nor as dirty: it cannot create a disagreement and
it cannot hide one. `missing` is a dirty signal (an applicable signal that fired), never clean and never
left out. Because age is always applicable there is always at least one applicable signal, so the case "no
applicable signal" does not occur. If H and V are both `n/a`, the age signal alone decides and the policy
never asks. All 18 combinations:

| A | H | V | Action |
|---|---|---|---|
| clean | clean | clean | trust |
| clean | clean | dirty | ask_user |
| clean | clean | n/a | trust |
| clean | dirty | clean | ask_user |
| clean | dirty | dirty | ask_user |
| clean | dirty | n/a | ask_user |
| clean | n/a | clean | trust |
| clean | n/a | dirty | ask_user |
| clean | n/a | n/a | trust |
| dirty | clean | clean | ask_user |
| dirty | clean | dirty | ask_user |
| dirty | clean | n/a | ask_user |
| dirty | dirty | clean | ask_user |
| dirty | dirty | dirty | verify |
| dirty | dirty | n/a | verify |
| dirty | n/a | clean | ask_user |
| dirty | n/a | dirty | verify |
| dirty | n/a | n/a | verify |

**Step 3: after `ask_user()`.**

| Reply | Action |
|---|---|
| answered "still valid" | trust; no verification |
| answered "stale" | `use_stored = false`; no verification |
| **no reply (timeout)** | **`verify()`** [ROADMAP: "verify if there is no reply"] |

A wrong answer is an expected, measured outcome: "valid" on a stale fact is a stale-use error; "stale" on a
valid fact is a needless discard. The simulated user (B) answers with probability `response_p` and is
correct with probability `accuracy`, both from seeded streams. Not in the MVP, because no approved
requirement asks for them: a configurable fallback to "trust", a conflict rule that ignores age, majority
vote ([DOC05] lists them as possible named variants).

## 5. Episode outcomes

For one episode, with the ground truth `valid` or `stale` [DOC05 section 5]:

| Outcome | Condition |
|---|---|
| Stale use | `use_stored = true` and truth = stale |
| Unnecessary verification | at least one `verify()` call and truth = valid |
| Needless discard (diagnostic) | `use_stored = false` and truth = valid |
| Question asked / answered / timed out / answered wrongly | from the `ask` events; wrongly means the answer differs from the truth |

## 6. Metrics: exact formulas, aggregation and worked examples

The specification requires four metric families **side by side and never combined into one score** ([SPEC]
section 4, AG-04). It names them but gives no formulas; the formulas below are [DOC05 section 6], unchanged.
Each metric is reported with its numerator and denominator. Column names are those of `records.csv`
(`EPISODE_COLUMNS`). An *episode* is one `(policy configuration, scenario, replicate, user cell)` run.

**Aggregation level and order** [DOC05 section 7]. Counts (numerators and denominators) are summed over the
episodes of one **group**: a policy configuration (for Ask the User also one user cell), optionally restricted
to one category. Within one replicate the rate is `sum of numerators / sum of denominators`. The reported
value is the **mean over replicates** of those per-replicate rates, with min-max (or standard deviation).
Intervals come from a cluster bootstrap over `source_group` on the per-group counts, per TC-05. A group
whose denominator is 0 has an **undefined (n/a)** rate, never 0 (exception: M3, section 6.3). Before any
aggregation that pools across user cells, apply `distinct_observations` (section 7).

**Worked data used by every example below.** One policy configuration, one replicate, eight scenarios,
`reread_region` costing 5.0 ms per verification and the hash probe 0.2 ms; every episode makes one age probe
(0.0 ms) and one hash probe.

| Scenario | Truth | `resolution_use_stored` | `verify` calls |
|---|---|---|---|
| S-001 | stale | false | 1 |
| S-002 | stale | **true** | 0 |
| S-003 | stale | false | 1 |
| S-004 | valid | true | 0 |
| S-005 | valid | true | 1 |
| S-006 | valid | true | 1 |
| S-007 | valid | true | 0 |
| S-008 | valid | true | 0 |

### 6.1 M1 Stale-Use Error Rate [SPEC: "frequency of acting on invalid facts"]

```
stale_use_rate = #{episodes: resolution_use_stored = true and truth_still_valid = false}
                 ----------------------------------------------------------------------
                 #{episodes: truth_still_valid = false}
```

Aggregation level: per policy configuration (and user cell), per category, overall; reported as
`stale_use_rate` with `stale_use_n / stale_total`. A secondary column uses the same numerator over **all**
episodes. **Q-03: the primary denominator is the stale episodes.** Always Trust scores 100 % by definition.

*Example.* Stale episodes: S-001, S-002, S-003, so the denominator is 3. Stale use: S-002 only, so the
numerator is 1. `stale_use_rate = 1 / 3 = 0.3333`. Secondary: `1 / 8 = 0.1250`. For the category "harmless
change" (all valid) the denominator is 0, so the rate is **n/a**, not 0.

### 6.2 M2 Unnecessary Verification Rate [SPEC: "frequency of checking facts that were still true"]

```
unnecessary_verification_rate = #{episodes: truth_still_valid = true and (verify calls >= 1)}
                                --------------------------------------------------------
                                #{episodes: truth_still_valid = true}
```

"Verify calls" is `n_verify_reread_region + n_verify_check_dependency + n_verify_run_tests`. Aggregation level
as M1. Secondary: *unnecessary share* = verifications made on valid facts / all verifications. n/a when
the group has no valid fact. Verifications that follow a user timeout **are** counted; probes are **not**
(they appear in cost). **Q-03: the primary denominator is the valid episodes.**

*Example.* Valid episodes: S-004 to S-008, so the denominator is 5. Valid episodes with at least one
verification: S-005 and S-006, so the numerator is 2. `unnecessary_verification_rate = 2 / 5 = 0.4000`.
Secondary: verifications in total are 4 (S-001, S-003, S-005, S-006), of which 2 were on valid facts:
`2 / 4 = 0.5000`.

### 6.3 M3 Verification Cost [SPEC: "total checks run and estimated runtime or compute overhead", by type]

```
count(type)          = number of events of that probe type or verification type
modeled_cost_probe   = sum of modeled_cost over probe events          (ms)
modeled_cost_verify  = sum of modeled_cost over verify events         (ms)
total                = modeled_cost_probe + modeled_cost_verify
per-scenario mean    = total / number of scenarios in the group
```

Aggregation level: per policy configuration, then by category and by verification type; sums first, then
the per-scenario mean. Costs are deterministic constants in **milliseconds** (interfaces.md, "Costs"), never
measured times. A policy that checks nothing shows **0, not n/a**: the denominator (scenarios) is always
defined. Never folded into M1.

*Example.* Probes: 8 age probes at 0.0 ms and 8 hash probes at 0.2 ms, so `n_probe_age = 8`,
`n_probe_hash_raw = 8`, `modeled_cost_probe = 1.6`. Verifications: 4 of type `reread_region` at 5.0 ms, so
`n_verify_reread_region = 4` and `modeled_cost_verify = 20.0`. Total `21.6` ms; per-scenario mean
`21.6 / 8 = 2.7` ms.

### 6.4 M4 User Interruptions [SPEC: "questions asked, unanswered timeouts, and incorrect answers"]

```
questions asked      = asked
answered             = answered
unanswered timeouts  = timed_out            (= asked - answered)
incorrect answers    = answered - user_answer_correct
asked rate           = asked / scenarios
incorrect rate       = incorrect answers / answered      (n/a when answered = 0)
```

Record columns: `asked`, `answered`, `timed_out`, `user_answer_correct`. Aggregation level: per policy
configuration and user cell (the 3x3 grid), summed over the scenarios of one replicate, then the mean over
replicates. A policy that never asks has 0 for every count by construction
and n/a for the conditional incorrect rate.

*Example.* Four scenarios under one Ask-the-User configuration: S-A asked and answered correctly; S-B asked
and answered wrongly; S-C asked and timed out; S-D not asked. Then `asked = 3`, `answered = 2`,
`timed_out = 1`, `user_answer_correct = 1`, incorrect answers `2 - 1 = 1`. Asked rate `3 / 4 = 0.75`;
incorrect rate `1 / 2 = 0.5`.

### 6.5 Aggregation example (replicates and clusters)

Two replicates of the M1 example give per-replicate rates `1/3 = 0.3333` and `2/3 = 0.6667`; the reported
value is the mean `0.5000` (min 0.3333, max 0.6667). For the cluster view, the counts per source group are
kept as pairs `(numerator, denominator)`, for example group P `(1, 2)`, group Q `(0, 1)`; the pooled rate is
`(1 + 0) / (2 + 1) = 0.3333`, and the bootstrap resamples the pairs, not individual scenarios.

## 7. User-independent episodes and the user grid (R-8)

Every episode carries a user cell, but the user is reached only through `ask_user()`. An episode that asked
no question is identical in all nine cells: those nine rows are **one** observation, not nine.
`distinct_observations` collapses only such duplicates, and only when everything that identifies a genuine
observation is equal: `run_id`, policy, policy parameters, **scenario** and **replicate**. Different
scenarios and different replicates are never collapsed; episodes that asked are never collapsed; per-cell
tables keep every row.

## 8. Decision status

| Item | Status |
|---|---|
| Q-02 two-stage model | **approved** |
| Q-12 four distinct statuses; `not_applicable` is no signal | **approved** |
| Q-12 no-signal fallback = trust for Content Hash and Installed Version (section 3) | **approved** (alternative considered: verify) |
| Q-03 formulas, denominators, aggregation (sections 5-6), unchanged from doc 05 | **approved** (worked numbers included) |
| Q-05 Ask-the-User table (section 4), fallback = verify | **approved**: follows the roadmap; `missing` is dirty |
| R-8 `user_independent`, `distinct_observations` | **approved**, with the clarification of section 7 |
