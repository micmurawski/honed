"""The setup record: what a run was made with, the key that decides reuse, and which records can be compared."""

import json
from dataclasses import replace

import pytest

from honed.verification import SetupRecord, compare_setups

RECORD = SetupRecord(
    configuration="sha256:aaa", harness="claude", harness_version="2.1.0", model="claude-sonnet-5",
    task_text="sha256:bbb", source="https://example.com/tasks@abc", split="0123456789ab", runs=1, image="sha256:ccc",
    protocol=1, effort=None, timeout=3600, honed="0.4.3", experiment="first",
)
CHANGED = {
    "configuration": "sha256:other", "harness": "codex", "harness_version": "2.1.1", "model": "claude-opus-5",
    "task_text": None, "source": "https://example.com/tasks@def", "split": None, "runs": 2, "image": None,
    "protocol": 2, "effort": "high", "timeout": None,
}


@pytest.mark.parametrize("field", CHANGED)
def test_every_keyed_field_changes_the_key(field):
    assert replace(RECORD, **{field: CHANGED[field]}).key != RECORD.key


def test_the_key_is_16_hex_digits_and_leaves_out_what_is_only_recorded():
    assert len(RECORD.key) == 16 and int(RECORD.key, 16)
    assert replace(RECORD, honed="0.5.0", experiment=None).key == RECORD.key
    assert replace(RECORD, timeout=3600.0).key == RECORD.key  # The same time limit, written differently.


def test_a_record_reads_back_from_json():
    assert SetupRecord.from_dict(json.loads(json.dumps(RECORD.to_dict()))) == RECORD


def test_a_comparison_names_the_fields_that_differ():
    other_model = replace(RECORD, model="claude-opus-5")
    assert compare_setups(RECORD, other_model) == ["model"]
    assert compare_setups(RECORD.to_dict(), other_model.to_dict()) == ["model"]
    assert compare_setups(RECORD, replace(RECORD, honed="0.5.0", experiment="second")) == []


def test_only_the_configuration_may_differ_unless_the_caller_says_otherwise():
    other = replace(RECORD, configuration="sha256:other", image=None)
    assert compare_setups(RECORD, other) == ["image"]
    assert compare_setups(RECORD, other, allow=("configuration", "image")) == []
    assert compare_setups(RECORD, other, allow=()) == ["configuration", "image"]


def test_an_unknown_value_equals_nothing_in_a_comparison_and_itself_in_the_key():
    unknown = replace(RECORD, model="unknown")
    assert compare_setups(unknown, unknown) == ["model (unknown)"]
    assert compare_setups(RECORD, unknown) == compare_setups(unknown, RECORD) == ["model (unknown)"]
    assert compare_setups(unknown, unknown, allow=("model",)) == []
    assert unknown.key == replace(RECORD, model="unknown").key


def test_a_missing_value_equals_only_a_missing_value():
    missing = replace(RECORD, split=None)
    assert compare_setups(missing, missing) == []
    assert compare_setups(missing, RECORD) == ["split"]


def test_a_run_without_a_record_is_not_comparable():
    assert compare_setups(None, RECORD) == ["no setup recorded"]
    assert compare_setups(RECORD, None) == ["no setup recorded"]
    assert compare_setups(None, None) == ["no setup recorded"]
