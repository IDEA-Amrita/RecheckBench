# Release fixtures

This directory is the **only** location of the frozen benchmark fixtures (decision D-04, ADR 0001).
It ships inside the package as package data, so `pip install .` is self-contained (AC-5).

```
src/recheckbench/fixtures/
  manifest.json          fixtures_version, scenario count, SHA-256 of every file
  CHANGELOG.md           what changed between fixture versions, and why
  scenarios/<source_group>/<S-NNN>/
    scenario.toml  truth.toml  before/  after/  evidence/
```

Format: [docs/contracts/scenario-schema.md](../../../docs/contracts/scenario-schema.md).

## Ownership

| Path | Owner | Rule |
|---|---|---|
| `scenarios/**` | **B** (data owner), with authors of scenario pull requests | Each scenario is reviewed by a second person who judges the truth independently |
| `manifest.json`, `CHANGELOG.md` | **B** | Regenerated only at freeze points. **Scenario pull requests never edit them** |
| `.gitattributes` rule for this tree | **A** | Files are byte-exact (`-text`); never convert line endings |
| Packaging (`pyproject.toml` package data) | **A** | Includes this tree in the wheel |

## Rules

* Only scenarios with real provenance belong here. Synthetic data (IDs `S-900`..`S-999`) lives in
  `tests/data/` and must never be copied into this tree.
* Nothing here is fetched at run time and nothing is edited after a freeze except through a new
  `fixtures_version`.
* The loader skips this README; only `manifest.json` and `scenarios/` are fixtures.
