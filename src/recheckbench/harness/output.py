"""Writing a run folder: ``records.csv``, ``config.json`` and ``summary.csv``.

The files hold no timestamps, host names or absolute paths, so two runs of the same
configuration over the same fixtures give identical bytes.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

from recheckbench.core.config import RunConfig
from recheckbench.core.records import EPISODE_COLUMNS
from recheckbench.harness.errors import HarnessError
from recheckbench.harness.runner import RunResult
from recheckbench.metrics import compute_stale_use, write_stale_use_csv

__all__ = [
    "CONFIG_FILE",
    "FLOAT_DECIMALS",
    "RECORDS_FILE",
    "SUMMARY_FILE",
    "check_output_dir",
    "format_cell",
    "write_run",
]

RECORDS_FILE = "records.csv"
CONFIG_FILE = "config.json"
SUMMARY_FILE = "summary.csv"

#: Decimals written for every float column.
FLOAT_DECIMALS = 4


def format_cell(value: object) -> str:
    """One CSV cell: blank for unset, ``true``/``false``, fixed decimals for floats."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:.{FLOAT_DECIMALS}f}"
    return str(value)


def check_output_dir(out: Path, *, force: bool) -> None:
    """Refuse a folder that already holds files, so runs are never mixed."""
    if out.exists() and not out.is_dir():
        raise HarnessError(f"output path {out} is not a folder")
    if out.is_dir() and any(out.iterdir()) and not force:
        raise HarnessError(f"output folder {out} is not empty; use --force to overwrite")


def write_run(out: Path, config: RunConfig, result: RunResult) -> None:
    """Write the three run files into ``out``."""
    out.mkdir(parents=True, exist_ok=True)

    with (out / RECORDS_FILE).open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(EPISODE_COLUMNS)
        for record in result.records:
            row = record.to_row()
            writer.writerow(format_cell(row[column]) for column in EPISODE_COLUMNS)

    text = json.dumps(config.to_mapping(), indent=2, sort_keys=True) + "\n"
    (out / CONFIG_FILE).write_bytes(text.encode("utf-8"))

    write_stale_use_csv(compute_stale_use(result.records), out / SUMMARY_FILE)
