import re
import shutil
from pathlib import Path

import pytest

from recheckbench.core.errors import ContractError
from recheckbench.core.loaded import LoadedScenario
from recheckbench.core.scenario import Category, ProvenanceKind
from recheckbench.core.truth import ReviewStatus
from recheckbench.loader import load_scenario

# Synthetic, test-only "harmless change" scenario defined by the shared contract.
STARTER = (
    Path(__file__).parent / "data" / "synthetic_fixtures" / "scenarios" / "synthetic-contract" / "S-900"
)


@pytest.fixture
def scenario_dir(tmp_path):
    return Path(shutil.copytree(STARTER, tmp_path / "S-900"))


def rewrite(directory, name, old, new):
    path = directory / name
    text = path.read_bytes().decode("utf-8")
    assert old in text, f"test setup: {old!r} not in {name}"
    path.write_bytes(text.replace(old, new, 1).encode("utf-8"))


# ---------------------------------------------------------------- valid input


def test_loads_starter_scenario():
    loaded = load_scenario(STARTER)
    assert isinstance(loaded, LoadedScenario)
    assert loaded.scenario_id == "S-900"
    assert loaded.scenario.meta.category is Category.HARMLESS_CHANGE
    assert loaded.scenario.provenance.kind is ProvenanceKind.SYNTHETIC
    assert loaded.scenario.fact.text == "The default request timeout is 30 seconds."
    assert loaded.scenario.recorded.anchor.path == "config.py"
    assert loaded.scenario.observed.elapsed_age_days == 90
    assert loaded.truth.still_valid is True
    assert loaded.truth.review_status is ReviewStatus.SYNTHETIC


def test_accepts_str_path():
    assert load_scenario(str(STARTER)).scenario_id == "S-900"


def test_snapshots_are_the_raw_bytes_of_the_files():
    loaded = load_scenario(STARTER)
    before = {file.path: file.content for file in loaded.snapshots.before}
    after = {file.path: file.content for file in loaded.snapshots.after}
    assert before == {"config.py": (STARTER / "before" / "config.py").read_bytes()}
    assert after == {"config.py": (STARTER / "after" / "config.py").read_bytes()}
    assert before != after


def test_line_endings_are_not_translated(scenario_dir):
    (scenario_dir / "before" / "config.py").write_bytes(b"A = 1\r\nB = 2\r\n")
    loaded = load_scenario(scenario_dir)
    assert loaded.snapshots.before[0].content == b"A = 1\r\nB = 2\r\n"


def test_nested_snapshot_paths_use_forward_slashes(scenario_dir):
    nested = scenario_dir / "before" / "pkg"
    nested.mkdir()
    (nested / "mod.py").write_bytes(b"x = 1\n")
    paths = [file.path for file in load_scenario(scenario_dir).snapshots.before]
    assert paths == ["config.py", "pkg/mod.py"]


def test_missing_after_file_is_a_valid_scenario(scenario_dir):
    (scenario_dir / "after" / "config.py").unlink()
    assert load_scenario(scenario_dir).snapshots.after == ()


def test_absent_after_directory_is_a_valid_scenario(scenario_dir):
    shutil.rmtree(scenario_dir / "after")
    assert load_scenario(scenario_dir).snapshots.after == ()


# -------------------------------------------------------------- invalid input


def test_not_a_directory(tmp_path):
    with pytest.raises(ContractError, match="not a directory"):
        load_scenario(tmp_path / "nope")


@pytest.mark.parametrize("name", ["scenario.toml", "truth.toml"])
def test_missing_toml_file(scenario_dir, name):
    (scenario_dir / name).unlink()
    with pytest.raises(ContractError, match=f"{name}: file not found"):
        load_scenario(scenario_dir)


@pytest.mark.parametrize("name", ["scenario.toml", "truth.toml"])
def test_invalid_toml_syntax(scenario_dir, name):
    (scenario_dir / name).write_bytes(b"schema_version = = 1\n")
    with pytest.raises(ContractError, match=f"{name}: invalid TOML"):
        load_scenario(scenario_dir)


def test_toml_that_is_not_utf8(scenario_dir):
    (scenario_dir / "scenario.toml").write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(ContractError, match="not valid UTF-8"):
        load_scenario(scenario_dir)


@pytest.mark.parametrize(
    ("name", "old", "new", "message"),
    [
        ("scenario.toml", 'text = "The default', 'oops = "x"\ntext = "The default', "unknown key"),
        ("scenario.toml", 'kind = "configuration_value"', "", "missing required key.*kind"),
        ("scenario.toml", "[meta]", "[extra]\nx = 1\n\n[meta]", "unknown key.*extra"),
        ("scenario.toml", "schema_version = 1", "schema_version = 2", "unsupported"),
        ("scenario.toml", 'category = "harmless_change"', 'category = "tiny"', "meta.category"),
        ("scenario.toml", 'kind = "synthetic"', 'kind = "fake"', "provenance.kind"),
        ("scenario.toml", "elapsed_age_days = 90", "elapsed_age_days = -1", "elapsed_age_days"),
        ("scenario.toml", 'scenario_id = "S-900"', 'scenario_id = "S-12"', "scenario_id"),
        ("scenario.toml", 'scenario_id = "S-900"', 'scenario_id = "S-017"', "synthetic"),
        ("truth.toml", "still_valid = true", 'still_valid = "yes"', "still_valid"),
        ("truth.toml", 'review_status = "synthetic"', 'review_status = "x"', "review_status"),
        ("truth.toml", "still_valid = true", "", "missing required key.*still_valid"),
        ("truth.toml", 'scenario_id = "S-900"', 'scenario_id = "S-901"', "does not match"),
        ("truth.toml", 'verified_by = []', 'verified_by = ["Ana"]', "no reviewers"),
        ("truth.toml", 'evidence/before-after.diff"', 'before-after.diff"', "evidence/"),
    ],
)
def test_invalid_field_gives_clear_error(scenario_dir, name, old, new, message):
    rewrite(scenario_dir, name, old, new)
    with pytest.raises(ContractError, match=message):
        load_scenario(scenario_dir)


def test_table_given_as_a_value(scenario_dir):
    (scenario_dir / "scenario.toml").write_bytes(
        b"schema_version = 1\nmeta = 5\nfact = 1\nrecorded = 1\nobserved = 1\nprovenance = 1\n"
    )
    with pytest.raises(ContractError, match="meta: must be a table"):
        load_scenario(scenario_dir)


def test_anchor_file_missing_from_before(scenario_dir):
    (scenario_dir / "before" / "config.py").unlink()
    with pytest.raises(ContractError, match="no file in before/"):
        load_scenario(scenario_dir)


def test_error_names_the_scenario_directory(scenario_dir):
    (scenario_dir / "truth.toml").unlink()
    with pytest.raises(ContractError) as error:
        load_scenario(scenario_dir)
    assert str(scenario_dir) in str(error.value)
    # ------------------------------------------- no anchor, empty snapshots, truth.toml checks


def drop_anchor(directory):
    """Remove the anchor; the contract still requires an (empty) [recorded] table."""
    path = directory / "scenario.toml"
    text = path.read_bytes().decode("utf-8")
    cut = re.sub(r"\[recorded\.anchor\]\npath = [^\n]*\nregion = [^\n]*\n", "[recorded]\n", text)
    assert cut != text, "test setup: anchor table not found"
    path.write_bytes(cut.encode("utf-8"))


def test_no_anchor_and_no_snapshot_folders(scenario_dir):
    drop_anchor(scenario_dir)
    shutil.rmtree(scenario_dir / "before")
    shutil.rmtree(scenario_dir / "after")
    loaded = load_scenario(scenario_dir)
    assert loaded.scenario.recorded.anchor is None
    assert loaded.snapshots.before == ()
    assert loaded.snapshots.after == ()


def test_no_anchor_and_empty_snapshot_folders(scenario_dir):
    drop_anchor(scenario_dir)
    for name in ("before", "after"):
        shutil.rmtree(scenario_dir / name)
        (scenario_dir / name).mkdir()
    loaded = load_scenario(scenario_dir)
    assert loaded.snapshots.before == ()
    assert loaded.snapshots.after == ()


def test_anchor_set_but_before_folder_missing(scenario_dir):
    shutil.rmtree(scenario_dir / "before")
    with pytest.raises(ContractError, match="no file in before/"):
        load_scenario(scenario_dir)


def test_truth_unknown_key(scenario_dir):
    rewrite(scenario_dir, "truth.toml", "still_valid = true", "still_valid = true\nextra = 1")
    with pytest.raises(ContractError, match="truth.toml: unknown key.*extra"):
        load_scenario(scenario_dir)


def test_truth_unsupported_schema_version(scenario_dir):
    rewrite(scenario_dir, "truth.toml", "schema_version = 1", "schema_version = 2")
    with pytest.raises(ContractError, match="unsupported version 2"):
        load_scenario(scenario_dir)


# ------------------------------------------------- the real starter scenario (S-001)

REAL = Path(__file__).parents[1] / "src" / "recheckbench" / "fixtures" / "scenarios" / "requests" / "S-001"


def test_loads_real_starter_scenario():
    loaded = load_scenario(REAL)
    scenario = loaded.scenario
    assert loaded.scenario_id == "S-001"
    assert scenario.meta.category is Category.HARMLESS_CHANGE
    assert scenario.meta.source_group == "requests"
    assert scenario.provenance.kind is ProvenanceKind.REAL
    assert scenario.provenance.license_spdx == "Apache-2.0"
    assert scenario.recorded.age_origin is not None  # real scenarios record both timestamps
    assert scenario.observed.elapsed_age_days == 32  # core re-derives this from the timestamps
    assert loaded.truth.still_valid is True
    assert loaded.truth.review_status is ReviewStatus.TRUTH_REVIEWED
    assert loaded.truth.verified_by == ("Varun",)


def test_real_scenario_is_a_byte_exact_harmless_change():
    loaded = load_scenario(REAL)
    before = loaded.snapshots.before[0]
    after = loaded.snapshots.after[0]
    assert before.path == after.path == "hooks.py"
    assert before.content != after.content  # a raw-byte hash probe reports "changed"
    assert b"\r" not in before.content + after.content  # no line-ending conversion happened


def test_real_scenario_evidence_files_exist():
    loaded = load_scenario(REAL)
    for reference in loaded.truth.evidence_refs:
        assert (REAL / reference).is_file(), reference