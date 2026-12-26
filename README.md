# RecheckBench
An open-source benchmark for evaluating re-verification policies for stored facts in AI coding agents.

## Checking scenarios

```
recheckbench validate
recheckbench validate --require-approved
```

The same checks run before every benchmark run. `--require-approved` is the freeze gate: every
scenario `approved`, with two reviewers who are not its author.

## Running the benchmark

Needs Python 3.11 or later. From the repository root:

```
pip install -e .
recheckbench run
```

| Option | Default | Meaning |
|---|---|---|
| `--config PATH` | `configs/default_run.toml` | Run configuration: TOML, or the `config.json` of an earlier run |
| `--out DIR` | `runs/default` | Folder for the output files |
| `--force` | off | Replace the files of an earlier run. A folder holding anything else is always refused |

A run writes three files:

- `records.csv`: one row per policy, parameters, user setting, scenario and replicate.
- `config.json`: the configuration that was run.
- `summary.csv`: the stale-use rate of each policy.

The same configuration and fixtures give the same bytes. To check, run twice and compare:

```
recheckbench run --out runs/a
recheckbench run --out runs/b
diff -r runs/a runs/b
```

`diff` prints nothing when the files are identical. In PowerShell, run
`Get-FileHash runs\a\*, runs\b\*` instead and compare the hashes.

`events.csv` (one row per probe, verification or question) is deferred: the environment cannot
record verification events yet (defect F1).
