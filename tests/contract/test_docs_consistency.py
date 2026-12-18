"""The documents under ``docs/contracts`` must describe exactly what the code defines."""

from __future__ import annotations

import dataclasses
import re
from pathlib import Path

from recheckbench.core.config import PolicySpec, RunConfig
from recheckbench.core.enums import ProbeStatus, ProbeType
from recheckbench.core.policy_api import POLICY_CONTEXT_METHODS, Anchor, FactView
from recheckbench.core.records import EPISODE_COLUMNS, EVENT_COLUMNS
from recheckbench.core.scenario import (
    Category,
    FactKind,
    ObservedState,
    Provenance,
    ProvenanceKind,
    RecordedState,
    ScenarioMeta,
    StoredFact,
    VerificationType,
)
from recheckbench.core.truth import ReviewStatus, Truth

DOCS = Path(__file__).parents[2] / "docs" / "contracts"
SCHEMA_DOC = (DOCS / "scenario-schema.md").read_text(encoding="utf-8")
INTERFACE_DOC = (DOCS / "interfaces.md").read_text(encoding="utf-8")

FIELD_ROW = re.compile(
    r"^\| `(?P<file>scenario|truth)\.toml` \| `(?P<key>[^`]+)` \| (?P<type>[^|]+) \| "
    r"(?P<required>yes|no|conditional) \| (?P<visibility>visible|age-probe|probe-only|hidden|oracle-only) \|",
    re.MULTILINE,
)


def documented_fields() -> dict[tuple[str, str], dict[str, str]]:
    return {(m["file"], m["key"]): m.groupdict() for m in FIELD_ROW.finditer(SCHEMA_DOC)}


def code_fields() -> dict[tuple[str, str], dataclasses.Field]:
    """Every TOML key implied by the dataclasses, mapped to its dataclass field."""
    found: dict[tuple[str, str], dataclasses.Field] = {}

    def add(file: str, prefix: str, cls, skip=()):
        for field in dataclasses.fields(cls):
            if field.name not in skip:
                found[(file, f"{prefix}{field.name}")] = field

    found[("scenario", "schema_version")] = next(
        f for f in dataclasses.fields(Truth) if f.name == "schema_version"
    )
    add("scenario", "meta.", ScenarioMeta)
    add("scenario", "fact.", StoredFact)
    add("scenario", "recorded.", RecordedState, skip=("anchor",))
    add("scenario", "recorded.anchor.", Anchor)
    add("scenario", "observed.", ObservedState)
    add("scenario", "provenance.", Provenance)
    add("truth", "", Truth)
    return found


def test_schema_doc_documents_every_field_and_nothing_else():
    assert set(documented_fields()) == set(code_fields())


def test_schema_doc_required_column_matches_the_code():
    docs = documented_fields()
    for key, field in code_fields().items():
        required_in_code = (
            field.default is dataclasses.MISSING and field.default_factory is dataclasses.MISSING
        )
        status = docs[key]["required"]
        if required_in_code:
            # Only the anchor table is optional as a whole; inside it, `path` is required.
            assert status == (
                "conditional" if key == ("scenario", "recorded.anchor.path") else "yes"
            )
        else:
            assert status in ("no", "conditional"), key
    # The two conditional groups are exactly the real-provenance fields and the anchor.
    conditional = {k for k, v in documented_fields().items() if v["required"] == "conditional"}
    assert conditional == {
        ("scenario", "recorded.age_origin"),
        ("scenario", "observed.observed_at"),
        ("scenario", "recorded.anchor.path"),
        ("scenario", "provenance.source_url"),
        ("scenario", "provenance.revision_before"),
        ("scenario", "provenance.revision_after"),
        ("scenario", "provenance.retrieved_on"),
        ("scenario", "provenance.license_spdx"),
        ("scenario", "provenance.attribution"),
        ("scenario", "provenance.note"),
    }


def test_schema_doc_visibility_matches_what_a_policy_can_see():
    visible_keys = {
        key for (file, key), row in documented_fields().items() if row["visibility"] == "visible"
    }
    mapped = {
        "fact.text": "text",
        "recorded.anchor.path": "anchor",
        "recorded.anchor.region": "anchor",
        "recorded.package": "package",
        "recorded.version": "recorded_version",
    }
    assert visible_keys == set(mapped)
    assert set(mapped.values()) == {f.name for f in dataclasses.fields(FactView)}
    # Everything in truth.toml is oracle-only; nothing hidden is called visible.
    for (file, key), row in documented_fields().items():
        if file == "truth":
            assert row["visibility"] == "oracle-only", key
        if key.startswith(("meta.", "provenance.")) or key in ("fact.kind", "recorded.age_origin"):
            assert row["visibility"] == "hidden", key
    assert documented_fields()[("scenario", "meta.verification_type")]["visibility"] == "hidden"
    assert ("scenario", "fact.verification_type") not in documented_fields()


def test_schema_doc_enum_table_matches_the_code():
    enums = (Category, FactKind, VerificationType, ProvenanceKind, ReviewStatus)
    for enum in (*enums, ProbeStatus, ProbeType):
        row = next(
            line for line in SCHEMA_DOC.splitlines() if line.startswith(f"| `{enum.__name__}`")
        )
        assert set(re.findall(r"`([a-z_]+)`", row.split("|")[2])) == {m.value for m in enum}, enum


def table_first_column(doc: str, heading: str) -> list[str]:
    section = doc.split(heading, 1)[1]
    section = re.split(r"\n#{2,3} ", section, maxsplit=1)[0]
    return re.findall(r"^\| `([^`]+)` \|", section, re.MULTILINE)


def test_interface_doc_event_columns_match_the_code():
    documented = table_first_column(INTERFACE_DOC, "### Event record columns")
    assert set(documented) == set(EVENT_COLUMNS)
    assert len(documented) == len(set(documented))


def test_interface_doc_episode_columns_match_the_code_in_order():
    documented = table_first_column(INTERFACE_DOC, "### Episode record columns")
    assert tuple(documented) == EPISODE_COLUMNS


def test_interface_doc_context_methods_match_the_code():
    section = INTERFACE_DOC.split("## 3. I-2 `PolicyContext`", 1)[1].split("\n## ", 1)[0]
    rows = re.findall(r"^\| `(\w+)\(", section, re.MULTILINE)
    assert tuple(rows) == POLICY_CONTEXT_METHODS


def test_interface_doc_run_config_keys_match_the_code():
    section = INTERFACE_DOC.split("## 6. I-5 `RunConfig`", 1)[1].split("\n## ", 1)[0]
    documented = set(re.findall(r"^\| `(\w+)` \|", section, re.MULTILINE))
    sample = RunConfig(
        policies=(PolicySpec(name="p"),),
        master_seed=0,
        replicates=1,
        cost_model_file="c",
        fixtures_path="f",
    )
    assert documented == set(sample.to_mapping())


def test_interface_doc_module_map_lists_every_core_module():
    core_dir = Path(__file__).parents[2] / "src" / "recheckbench" / "core"
    modules = {
        path.stem for path in core_dir.glob("*.py") if path.stem not in ("__init__", "_validation")
    }
    documented = set(re.findall(r"`core\.(\w+)`", INTERFACE_DOC.split("## 2.", 1)[0]))
    assert modules <= documented, modules - documented


def test_schema_doc_states_the_age_definition_and_it_matches_the_code():
    section = SCHEMA_DOC.split("## 6. How age is calculated", 1)[1].split("\n## ", 1)[0]
    assert "floor( (T1 - T0) / 86 400 seconds )" in section
    assert "elapsed_days" in section and "completed 24-hour periods" in section
    assert "normalised to UTC" in section
    assert "AgeUnit" not in SCHEMA_DOC and "age_unit" not in SCHEMA_DOC
    assert "AgeUnit" not in INTERFACE_DOC


def test_docs_state_the_fixture_location_and_ownership():
    assert "src/recheckbench/fixtures/" in SCHEMA_DOC
    for text in ("**B**", "**A**", "manifest.json", "never edit"):
        assert text in SCHEMA_DOC
    assert "No top-level `fixtures/` directory exists" in SCHEMA_DOC
    assert "location still open" not in SCHEMA_DOC


def test_docs_state_that_synthetic_data_is_reserved_and_test_only():
    assert "`S-900` to `S-999` are reserved" in SCHEMA_DOC
    assert (
        "never benchmark ground truth" in SCHEMA_DOC or "not independently reviewed" in SCHEMA_DOC
    )
    assert "test-only" in SCHEMA_DOC.lower()


def test_docs_do_not_expose_hidden_metadata_to_policies():
    context_section = INTERFACE_DOC.split("## 3. I-2 `PolicyContext`", 1)[1].split("\n## ", 1)[0]
    fact_row = next(line for line in context_section.splitlines() if line.startswith("| `fact()`"))
    assert "kind" not in fact_row and "verification_type" not in fact_row
    verify_row = next(
        line for line in context_section.splitlines() if line.startswith("| `verify()`")
    )
    assert "VerifyResult(still_valid)" in verify_row
    assert "uses_user" not in INTERFACE_DOC and "uses_user" not in SCHEMA_DOC


def test_docs_define_exact_version_comparison_and_defer_the_ast_variant():
    assert "character for character, case-sensitively" in SCHEMA_DOC
    assert "version_signal" in SCHEMA_DOC
    assert "after trimming" not in SCHEMA_DOC
    for doc in (SCHEMA_DOC, INTERFACE_DOC):
        assert "HashMode" not in doc and "hash_ast`, `version" not in doc
    assert "Deferred" in INTERFACE_DOC and "Q-13" in INTERFACE_DOC


def test_schema_doc_lists_the_suite_rules_the_code_enforces():
    from recheckbench.core.suite_rules import PERMISSIVE_LICENSES, SuiteRules

    section = SCHEMA_DOC.split("## 10. Dataset composition", 1)[1].split("\n## ", 1)[0]
    rules = SuiteRules()
    assert f"at most **{rules.max_per_group}**" in section
    assert f"at least **{rules.min_groups}**" in section
    assert f"{rules.min_total} to {rules.max_total}" in section
    for licence in PERMISSIVE_LICENSES:
        assert f"`{licence}`" in section
    assert "both truth outcomes" in section


def test_schema_doc_names_the_exact_key_sets_defined_in_code():
    from recheckbench.core.constants import SCENARIO_TOML_TABLES, TRUTH_TOML_KEYS

    documented = {key for table, key in documented_fields() if table == "truth"}
    assert documented == {*TRUTH_TOML_KEYS.required, *TRUTH_TOML_KEYS.optional}
    scenario_keys = {key for table, key in documented_fields() if table == "scenario"}
    for table, keys in SCENARIO_TOML_TABLES.items():
        for key in (*keys.required, *keys.optional):
            if key == "anchor":
                continue  # a sub-table, documented as recorded.anchor.*
            assert f"{table}.{key}" in scenario_keys, (table, key)


def test_policy_and_metric_rules_doc_matches_the_contract():
    rules = (DOCS / "policy-and-metric-rules.md").read_text(encoding="utf-8")
    for status in ProbeStatus:
        assert f"`{status.value}`" in rules
    assert "never interpreted as `unchanged`" in rules
    assert "age_days > limit" in rules and "verify if there is no reply" in rules
    assert "distinct_observations" in rules
    for formula in ("stale_use_rate", "unnecessary_verification_rate"):
        assert formula in rules
    assert "undefined (n/a)" in rules and "never 0" in rules
    assert "milliseconds" in rules
    for column in ("asked", "answered", "timed_out", "user_answer_correct"):
        assert f"`{column}`" in rules
        assert column in EPISODE_COLUMNS
