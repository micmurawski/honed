"""The setup record: what a run was made with, the key that decides reuse, and which records can be compared."""

import json
from dataclasses import replace
from importlib import metadata

import pytest

from honed.reflection import Runtime
from honed.sandbox import Sandbox
from honed.verification import RUN_PROTOCOL, Evals, Provenance, SetupRecord, compare_setups, setup_record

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


def skill_evals(folder, prompt="Total the sales", sales="month,total\njan,3\n") -> Evals:
    (folder / "evals").mkdir(parents=True)
    (folder / "evals" / "sales.csv").write_text(sales)
    (folder / "evals" / "evals.json").write_text(json.dumps({"skill_name": "retry", "evals": [
        {"id": 1, "prompt": prompt, "files": ["evals/sales.csv"]}, {"id": 2, "prompt": "Plot them"}]}))
    return Evals.load(folder / "evals" / "evals.json")


def test_a_skills_evals_are_known_by_their_cases_and_files(tmp_path):
    first = skill_evals(tmp_path / "one").provenance
    assert first.source.startswith("sha256:") and first.task_text is None and first.split is None
    assert skill_evals(tmp_path / "same").provenance == first  # Wherever they are.
    assert skill_evals(tmp_path / "prompt", prompt="Sum the sales").provenance != first
    assert skill_evals(tmp_path / "file", sales="month,total\njan,4\n").provenance != first


def test_evals_given_a_provenance_keep_it_in_a_selection(tmp_path):
    evals = skill_evals(tmp_path)
    given = evals.with_provenance(Provenance(task_text=None, source="https://example.com/tasks@abc", split="0123"))
    assert given.provenance == given.select(["2"]).provenance
    assert given.provenance.source == "https://example.com/tasks@abc"
    assert given.source("evals/sales.csv").is_file()
    assert evals.provenance.source.startswith("sha256:")  # The original is as it was.


class Box(Sandbox):
    def wrap(self, command, room, *, env, name):
        raise AssertionError("a scripted runtime starts nothing")

    def image_id(self):
        return "sha256:box"


class Agent(Runtime):
    harness = "claude"

    def conversation(self, *args, **kwargs):
        raise NotImplementedError


class Versioned(Agent):
    def version(self):
        return "2.1.0"


def test_a_setup_record_is_made_from_the_agent_the_evals_and_the_runtime(agent, tmp_path):
    evals = skill_evals(tmp_path).with_provenance(Provenance("sha256:text", "https://example.com/tasks@abc", "0123"))
    runtime = Versioned(model="claude-sonnet-5", effort="high", timeout=60, sandbox=Box())
    assert setup_record(agent, evals, runtime, runs=3, experiment="first") == SetupRecord(
        configuration=agent.files().revision, harness="claude", harness_version="2.1.0", model="claude-sonnet-5",
        task_text="sha256:text", source="https://example.com/tasks@abc", split="0123", runs=3, image="sha256:box",
        protocol=RUN_PROTOCOL, effort="high", timeout=60, honed=metadata.version("honed"), experiment="first")


def test_a_setup_record_says_what_is_not_known_and_what_does_not_apply(agent, tmp_path):
    evals = skill_evals(tmp_path)
    record = setup_record(agent, evals, Agent(), runs=1)
    assert (record.model, record.harness_version) == ("unknown", "unknown")
    assert (record.effort, record.experiment, record.image, record.task_text, record.split) == (None,) * 5
    assert record.source == evals.provenance.source and record.timeout == 900
    relabelled = agent.model_copy(deep=True)
    relabelled.version = "9.9.9"
    assert setup_record(relabelled, evals, Agent(), runs=1) == record  # The content counts, not its version label.


def test_a_missing_value_equals_only_a_missing_value():
    missing = replace(RECORD, split=None)
    assert compare_setups(missing, missing) == []
    assert compare_setups(missing, RECORD) == ["split"]


def test_a_run_without_a_record_is_not_comparable():
    assert compare_setups(None, RECORD) == ["no setup recorded"]
    assert compare_setups(RECORD, None) == ["no setup recorded"]
    assert compare_setups(None, None) == ["no setup recorded"]
