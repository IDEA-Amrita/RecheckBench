# Scenario schema (I-1), `schema_version = 1`

**Status: ACCEPTED and FROZEN** (ADR 0001). Decisions marked *final* in
[ADR 0001](../adr/0001-scenario-schema-and-shared-contracts.md) were taken by the project lead; the rest
are proposals.

Authoritative code definition: `recheckbench.core.scenario`, `recheckbench.core.truth` and
`recheckbench.core.loaded`. A test (`tests/contract/test_docs_consistency.py`) fails if the field index
below and the code disagree.

## 1. What a scenario freezes

An agent stored **one primary fact** at time T0 with some recorded signals. At time T1 the world looks a
certain way. *Was the fact still true?* Everything needed to answer that, and to simulate the cheap
signals, is stored as plain files. Nothing is fetched while the benchmark runs.

One primary stored fact per scenario is the MVP rule (final). Allowing several facts would need
`schema_version = 2`.

## 2. Directory layout and ownership

The release fixtures live in **one** place, shipped inside the package as package data (final):

```
src/recheckbench/fixtures/
  README.md                        ownership and rules for this tree
  manifest.json                    owner B. fixtures_version, scenario count, SHA-256 of every file
  CHANGELOG.md                     owner B. what changed between fixture versions, and why
  scenarios/
    <source_group>/                lower-case slug, e.g. "requests"
      <scenario_id>/               opaque ID, e.g. "S-017"
        scenario.toml              metadata, fact, recorded/observed state, provenance
        truth.toml                 ground truth + review trail   <- Oracle only (physically separate)
        before/                    raw bytes of the anchored excerpt(s) as stored at T0
        after/                     raw bytes of the same anchor at T1 (file may be absent)
        evidence/                  diffs, pinned changelog excerpts, test output, ...
```

| Path | Owner | Rule |
|---|---|---|
| `scenarios/**` | **B** and the authors of scenario pull requests | A second person judges each truth independently |
| `manifest.json`, `CHANGELOG.md` | **B** | Regenerated only at freeze points. Scenario pull requests never edit them |
| `.gitattributes` rule for the tree, `pyproject.toml` package data | **A** | Byte-exact (`-text`); the tree ships in the wheel |
| `docs/contracts/*`, `src/recheckbench/core/*` | **A** | Changed only through the protocol in `interfaces.md` |

Synthetic contract fixtures are **not** in this tree. They live in `tests/data/synthetic_fixtures/`
(same layout) and must never be copied into the release tree. No top-level `fixtures/` directory exists.

* `scenario_id` is `S-` plus three digits. The digits carry no meaning. **`S-900` to `S-999` are reserved
  for synthetic test fixtures and for nothing else**: a synthetic scenario must use one, a real scenario
  must not (checked when a `Scenario` is built).
* The directory names must equal `meta.source_group` and `meta.scenario_id` (validator rule).
* `before/` and `after/` hold **small excerpts** (a whole function or class, so the optional AST variant
  can parse it), not repositories. Paths inside them are relative, use `/`, and are the value of
  `recorded.anchor.path`.
* Nothing is stored that could be derived at run time: digests are computed from the stored bytes when a
  probe runs, and package versions come from the TOML, never from the host machine.

## 3. Byte preservation

Snapshots and evidence are **byte-exact**. A changed line ending silently changes a raw-byte hash.

* `.gitattributes` marks `src/recheckbench/fixtures/**` and `tests/data/**` as `-text`: git performs no
  end-of-line conversion there, regardless of `core.autocrlf`.
* Read snapshots with `Path.read_bytes()` or `open(..., "rb")`. Never `read_text()`.
  `SnapshotFile.content` is `bytes` and the type rejects `str`.
* `manifest.json` (owner B) checksums every file, so drift is caught on load; CI runs on Windows and
  Linux.

## 4. TOML conventions

* Parsed with the standard library `tomllib` (read-only), opened in binary mode.
* TOML has no null: **an optional value that is absent is simply omitted**.
* Dates are TOML dates (`2026-01-02`). Timestamps are TOML offset date-times with an explicit offset
  (`2026-01-05T10:00:00Z`); a timestamp without an offset is rejected. A timestamp is **normalised to UTC**
  when it is loaded, so `2026-01-05T15:30:00+05:30` and `2026-01-05T10:00:00Z` are the same value.
* **Exact keys.** `scenario.toml` has the top-level keys `schema_version`, `meta`, `fact`, `recorded`,
  `observed`, `provenance`, and each table holds exactly the keys listed in section 5. `truth.toml` holds
  exactly the keys of its table in section 5. A missing required key or any other key is an error
  (`ContractError`). The key sets are defined once, in `recheckbench.core.constants`
  (`SCENARIO_TOML_TOP`, `SCENARIO_TOML_TABLES`, `TRUTH_TOML_KEYS`), checked by `check_toml_keys`, and a test
  keeps this document, those constants and the dataclass fields identical.

## 5. Field index

Visibility vocabulary:

| Visibility | Meaning |
|---|---|
| `visible` | A policy may read it, via `PolicyContext.fact()` |
| `age-probe` | A policy sees it only as the result of `get_age()` |
| `probe-only` | A policy sees only a status (`unchanged`/`changed`/`missing`/`not_applicable`) from a probe |
| `hidden` | Never reaches a policy. Trusted side (loader, environment, scoring) only |
| `oracle-only` | Ground truth. Only the verification environment may hold it |

"Required" is `yes`, `no`, or `conditional` (see the purpose column). Types: `string`, `int`, `bool`,
`date`, `datetime`, `list[string]`, or an enum name from section 7.

### scenario.toml

| File | Key | Type | Required | Visibility | Purpose |
|---|---|---|---|---|---|
| `scenario.toml` | `schema_version` | int (`1`) | yes | hidden | Selects the schema for migrations |
| `scenario.toml` | `meta.scenario_id` | string `S-NNN` | yes | hidden | Opaque unique ID. Must not encode category or truth. `S-900`..`S-999` only for synthetic scenarios |
| `scenario.toml` | `meta.category` | `Category` | yes | hidden | One of the five change categories. Correlates with truth, so it would leak |
| `scenario.toml` | `meta.source_group` | string slug | yes | hidden | Repository or package family; basis of the cluster-aware statistics (TC-05) |
| `scenario.toml` | `meta.verification_type` | `VerificationType` | yes | hidden | How a real agent would verify the fact. Environment metadata: selects the modelled cost of `verify()`, never the answer. A policy neither sees nor chooses it |
| `scenario.toml` | `meta.notes` | string | no | hidden | Free authoring notes |
| `scenario.toml` | `fact.text` | string | yes | visible | The claim the agent stored |
| `scenario.toml` | `fact.kind` | `FactKind` | yes | hidden | What sort of claim it is. For coverage statistics only |
| `scenario.toml` | `recorded.age_origin` | datetime | conditional | hidden | T0: when the fact was stored (section 6); stored in UTC. Required for a real scenario, forbidden for a synthetic one |
| `scenario.toml` | `recorded.anchor.path` | string (relative path) | conditional | visible | File the fact was read from, relative to `before/` and `after/`. Omit the whole `[recorded.anchor]` table when the fact has no file anchor |
| `scenario.toml` | `recorded.anchor.region` | string | no | visible | Informational descriptor of the region. The excerpt itself is the region |
| `scenario.toml` | `recorded.package` | string | no | visible | Package the fact depends on, if any |
| `scenario.toml` | `recorded.version` | string | no | visible | Version recorded at T0, an exact opaque token (section 8). Requires `recorded.package` |
| `scenario.toml` | `observed.elapsed_age_days` | int >= 0 | yes | age-probe | Age of the fact at T1 in whole days (section 6) |
| `scenario.toml` | `observed.observed_at` | datetime | conditional | hidden | T1: when the world is observed (section 6); stored in UTC. Required for a real scenario, forbidden for a synthetic one |
| `scenario.toml` | `observed.version` | string | no | probe-only | Version at T1, same form. Absent while a package is recorded means the package is gone |
| `scenario.toml` | `provenance.kind` | `ProvenanceKind` | yes | hidden | `real` or `synthetic` |
| `scenario.toml` | `provenance.authored_by` | string | yes | hidden | Who authored the scenario |
| `scenario.toml` | `provenance.source_url` | string | conditional | hidden | Repository or package-index URL. Required when `kind = "real"`, forbidden when synthetic |
| `scenario.toml` | `provenance.revision_before` | string | conditional | hidden | Commit SHA or release tag of the T0 state. Same rule |
| `scenario.toml` | `provenance.revision_after` | string | conditional | hidden | Commit SHA or release tag of the T1 state. Same rule |
| `scenario.toml` | `provenance.retrieved_on` | date | conditional | hidden | When the excerpts were retrieved. Same rule |
| `scenario.toml` | `provenance.license_spdx` | string | conditional | hidden | SPDX identifier of the source licence. Same rule |
| `scenario.toml` | `provenance.attribution` | string | conditional | hidden | Attribution text the licence requires. Same rule |
| `scenario.toml` | `provenance.note` | string | conditional | hidden | Free note. Optional for a real scenario; required when `kind = "synthetic"` (says what the data is) |

The **only** parts of a scenario a policy can read are `fact.text`, the anchor, `recorded.package` and
`recorded.version` (through `FactView`), plus the results of probes. The fact's kind and the verification
type are hidden.

### truth.toml

Kept physically separate so the separation is visible in the file system and in code review. Only the
Oracle / verification environment reads it.

| File | Key | Type | Required | Visibility | Purpose |
|---|---|---|---|---|---|
| `truth.toml` | `schema_version` | int (`1`) | yes | oracle-only | Same schema version as `scenario.toml` |
| `truth.toml` | `scenario_id` | string `S-NNN` | yes | oracle-only | Must equal `meta.scenario_id`; guards against mismatched files |
| `truth.toml` | `still_valid` | bool | yes | oracle-only | **The ground truth**: is the stored fact still true at T1? |
| `truth.toml` | `rationale` | string | yes | oracle-only | Why, in prose, from the evidence |
| `truth.toml` | `method` | string | yes | oracle-only | How truth was established (read the diff, ran the tests, ...) |
| `truth.toml` | `review_status` | `ReviewStatus` | yes | oracle-only | Review lifecycle position. Only `approved` may be frozen. `synthetic` marks test-only data |
| `truth.toml` | `evidence_refs` | list[string] | no | oracle-only | Paths under `evidence/` that support the label |
| `truth.toml` | `verified_by` | list[string] | no | oracle-only | Independent reviewers. At least two for a real scenario (validator rule); empty for a synthetic one |

## 6. How age is calculated

The fact's age is the number of **completed 24-hour periods** between two instants, defined once in
`recheckbench.core.scenario.elapsed_days`:

```
elapsed_age_days = floor( (T1 - T0) / 86 400 seconds )
```

* **T0** (`recorded.age_origin`): when the fact was stored, that is, the time of the commit or release the
  agent derived the fact from.
* **T1** (`observed.observed_at`): the time of the commit or release of the T1 state
  (`provenance.revision_after`).
* Both are timezone-aware and **normalised to UTC**; a timestamp without an offset is rejected. The
  difference is taken in absolute time, so offsets and daylight-saving changes do not matter and calendar
  dates are irrelevant. Only completed periods count: 23 h 59 min is 0 days, 24 h is 1 day. T1 must not be
  before T0.
* The result is stored in `observed.elapsed_age_days`; the benchmark never reads a wall clock. For a real
  scenario `Scenario` refuses to build unless the stored number equals the number the two timestamps
  give.
* A **synthetic** scenario records no timestamps (nothing to derive them from); its
  `elapsed_age_days` is an arbitrary declared number.
* `get_age()` returns `AgeResult(days=elapsed_age_days)`. There is no other unit. A policy limit is in
  days and the Age Threshold rule is strict: it triggers when `days > limit`.

## 7. Enumerations

| Enum | Values | Defined in | Visible to policies |
|---|---|---|---|
| `Category` | `harmful_drift`, `harmless_change`, `package_bump`, `conflicting_signals`, `unchanged_control` | `core.scenario` | no |
| `FactKind` | `file_path`, `api_signature`, `dependency_requirement`, `architecture_decision`, `failed_approach`, `configuration_value` | `core.scenario` | no |
| `VerificationType` | `reread_region`, `check_dependency`, `run_tests` | `core.scenario` | no |
| `ProvenanceKind` | `real`, `synthetic` | `core.scenario` | no |
| `ReviewStatus` | `draft`, `truth_proposed`, `truth_reviewed`, `approved`, `synthetic` | `core.truth` | no |
| `ProbeStatus` | `unchanged`, `changed`, `missing`, `not_applicable` | `core.enums` | yes |
| `ProbeType` | `age`, `hash_raw`, `version` | `core.enums` | yes |

The lifecycle `draft -> truth_proposed -> truth_reviewed -> approved -> frozen` ends in `frozen`, which is
a state of the **manifest**, not a value in `truth.toml`. `synthetic` is outside that lifecycle: it marks
data that was never reviewed and is never benchmark ground truth.

## 8. What each signal means (how the data maps to probe results)

These rules define the *data*; the code that computes probes belongs to the verification environment
(member C). The four statuses are distinct and stay distinct (final); `missing` and `not_applicable` are
never read as `unchanged`. How each policy reacts is in
[policy-and-metric-rules.md](policy-and-metric-rules.md). There is one content-hash probe, over raw bytes;
the normalised-AST variant is deferred from the MVP (Q-13) and is not part of this schema.

| Probe | Status | Condition in the stored data |
|---|---|---|
| `get_age()` | (whole days) | Always `observed.elapsed_age_days` |
| content hash | `not_applicable` | no `[recorded.anchor]` |
| content hash | `missing` | anchor set, but `after/<anchor.path>` is absent (deleted or moved) |
| content hash | `unchanged` / `changed` | the raw bytes of `before/<path>` and `after/<path>` are equal / differ |
| installed version | `not_applicable` | `recorded.version` is absent |
| installed version | `missing` | `recorded.version` set but `observed.version` absent (package gone) |
| installed version | `unchanged` / `changed` | the two version strings are identical / different (exact comparison, below) |

**Exact version comparison (D-07).** Versions are opaque strings written in the fixture; the host's
installed packages are never read. A version is 1-64 printable ASCII characters with no whitespace (a
version with a space, a newline or a non-ASCII character does not load, so there is nothing to trim at
comparison time). Two versions are compared **character for character, case-sensitively**, with no
normalisation and no PEP 440 parsing: `1.0` and `1.0.0` differ, `1.0` and `1.0+local` differ, `V1` and `v1`
differ, and a downgrade is a change like any other. The definition is `recheckbench.core.scenario.version_signal`
(recorded absent: `not_applicable`; recorded and observed absent: `missing`; identical: `unchanged`;
otherwise `changed`).

The anchored `before/<path>` file must exist whenever an anchor is declared; this is enforced when a
`LoadedScenario` is built. How a policy reacts to `missing` or `not_applicable` is policy logic and is
deliberately not fixed here (Q-12).

## 9. Provenance, licensing and synthetic data

Provenance is structured: the only keys are the ones in the field index (a free-form key is an error). A
scenario with `provenance.kind = "real"` needs **every** source field and both age timestamps (`note` is its
only optional field); a
record with a gap does not construct. A scenario with `kind = "synthetic"` must set none of the source
fields or timestamps (nothing about it may pretend to be real), must carry a `note`, must use an ID in
`S-900`..`S-999`, and its truth must have `review_status = "synthetic"` with no reviewers.

**Synthetic scenarios are test-only.** They are not independently reviewed benchmark ground truth, are
never part of the 40-48 scenario release suite, and never live in `src/recheckbench/fixtures/`.

## 10. Dataset composition and validator rules

**Enforced in the core package** (`recheckbench.core.suite_rules`, pure functions over loaded scenarios;
the validator calls `check_suite` and reports every violation):

| Rule | Source |
|---|---|
| at most **4** scenarios per `source_group` (package) | roadmap, scenario quality rule 4 |
| at least **12** distinct source groups | roadmap, scenario quality rule 4 |
| only **permissive** licences: `provenance.license_spdx` must be exactly one of `0BSD`, `Apache-2.0`, `BSD-2-Clause`, `BSD-3-Clause`, `ISC`, `MIT`, `PSF-2.0`, `Unlicense`, `Zlib` (no `OR` expressions) | roadmap rule 1; allow-list approved |
| the licence's notice is preserved: for every allow-listed licence except `0BSD` and `Unlicense`, `provenance.attribution` must contain the copyright notice | licence terms; approved |
| **40 to 48** scenarios in the final dataset (binding), every category present | specification, section 3 |
| harmful drift: stale only; harmless change and unchanged control: valid only | specification category definitions; approved |
| package bump and conflicting signals: **both truth outcomes present** | project lead, Q-01/Q-10 |
| no synthetic scenario, no duplicate ID | decisions 10 and 3 |

**Preferred shape (advisory, `suite_advisories`):** **45** scenarios, **nine per category**. These are targets, not
limits. Note that 45 scenarios with at most 4 per package need at least 12 packages (11 x 4 = 44), so the
minimum of 12 is tight; 12 x 4 = 48 is the most the package rules allow.

**For the validator (member B)**, not enforced by the core types:

1. `manifest.json` checksums and `fixtures_version`; no missing or extra files.
2. Directory path equals `<source_group>/<scenario_id>`.
3. `truth.scenario_id` equals `meta.scenario_id`; every `evidence_refs` entry exists.
4. Real scenarios: `review_status = approved`, at least two `verified_by` reviewers, none of them the
   `authored_by` author (reviewers judge the fact independently), at least one evidence file, and the
   upstream licence text kept as `evidence/LICENSE` (or `evidence/LICENSE.txt`). Excerpts keep their upstream
   copyright and licence header comments: snapshots are byte-exact and must not be stripped.
5. The release tree contains no synthetic scenario and no `S-900`..`S-999` directory.
6. A mix of young and old facts in every category (roadmap rule 5), by the approved boundaries below, and
   anti-triviality of the signals (including whether `meta.verification_type` or `fact.kind` correlate with
   truth).
7. Loading performs no network access.

**Approved young and old age boundaries (validator rule).** Roadmap rule 5 asks for a mix of young and old
facts in every category. In whole days (`observed.elapsed_age_days`): *young* is 30 days or fewer, *old* is
180 days or more, and 31 to 179 is neither. In each category of nine, at least three scenarios are young and
at least three are old. The core package does not check ages; member B's validator enforces this.

## 11. Worked example

`tests/data/synthetic_fixtures/scenarios/synthetic-contract/S-900/` is a **synthetic, test-only** example
adapted from B's provisional `harmless-001`: the `configuration_value` fact "The default request timeout is
30 seconds." is stored; a module docstring is later added; the timeout is unchanged. It has no package and
so exercises the `not_applicable` version probe. Its provenance is `synthetic`, its truth is
`review_status = "synthetic"` with no reviewers, and no repository, commit, licence, timestamp or reviewer
is invented. It is **not** a benchmark scenario.
