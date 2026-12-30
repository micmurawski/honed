"""An experiment's folder and settings: written at the first start, kept on resume, refused when they differ. No model
call, no Docker and no fetch: a synthetic checkout stands in for the example's pinned source."""

import json
import os
import re
import shutil
import subprocess
from importlib import metadata
from pathlib import Path

import pytest

from honed.benchmark import Suite
from honed.benchmark.source import FETCHED
from honed.experiment.settings import ExperimentError, check_runtime, drawn_order, open_experiment
from honed.reflection import Runtime
from honed.sandbox import Host, Sandbox
from honed.sessions import Sessions
from honed.sessions.sessions import default_index

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "legal-bench"
MODEL = "claude-sonnet-5"


def write_lab(root, tasks):
    """A checkout in LAB's layout: ``tasks`` (id → instructions), a system prompt, and small synthetic skills."""
    harness = root / "lab_core" / "harness"
    for name in ("docx", "pptx", "xlsx", "other"):
        scripts = harness / "skills" / name / "scripts"
        scripts.mkdir(parents=True)
        (scripts.parent / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Make {name} files\nlicense: none\n"
                                                 f"---\n\n# {name}\n\nRun the script.\n")
        (scripts / "pack.py").write_text(f"print('{name}')\n")
    (harness / "system_prompt.md").write_text("Synthetic system prompt.\n")
    for task, instructions in tasks.items():
        folder = root / "tasks" / task
        folder.mkdir(parents=True)
        (folder / "task.json").write_text(json.dumps({"instructions": instructions, "criteria": []}))


@pytest.fixture(scope="module")
def checkouts(tmp_path_factory):
    """A benchmark cache with a synthetic checkout of the example's pinned source, holding every task of its split."""
    suite = Suite.load(EXAMPLE / "project" / "benchmarks" / "lab")
    source, cache = suite.manifest.source, tmp_path_factory.mktemp("benchmarks")
    checkout = cache / f"github-com-harveyai-harvey-labs-{source.commit[:12]}"
    write_lab(checkout, {task: "Write the memo." for ids in suite.split.splits.values() for task in ids})
    (checkout / FETCHED).write_text(json.dumps({"paths": source.paths}))
    return cache


@pytest.fixture(autouse=True)
def cached(checkouts, monkeypatch):
    monkeypatch.setenv("HONED_BENCHMARK_CACHE", str(checkouts))


class Box(Sandbox):
    def __init__(self, image="sha256:box"):
        self.image = image

    def wrap(self, command, room, *, env, name):
        raise AssertionError("a scripted runtime starts nothing")

    def image_id(self):
        return self.image


class Agent(Runtime):
    harness = "claude"

    def __init__(self, version="2.1.0", sandbox=None):
        super().__init__(model=MODEL, sandbox=sandbox or Box())
        self.reported = version

    def version(self):
        return self.reported

    def conversation(self, *args, **kwargs):
        raise NotImplementedError


def start(folder, runtime=None, *, example=EXAMPLE, **given):
    """Open the experiment as learning does, and return its settings."""
    with open_experiment(folder, example=example, runtime=runtime or Agent(), given=given, create=True) as experiment:
        return experiment.settings


@pytest.fixture
def trial(tmp_path):
    """The folder of an experiment that was started."""
    start(tmp_path / "trial", model=MODEL, tasks=5, seed=3)
    return tmp_path / "trial"


def test_an_option_left_out_on_resume_keeps_its_stored_value(tmp_path):
    first = start(tmp_path / "trial", model=MODEL, tasks=5, seed=3)
    assert (first.tasks, first.seed) == (5, 3)
    assert start(tmp_path / "trial") == start(tmp_path / "trial", tasks=None, seed=None) == first


def test_the_order_of_tasks_is_the_split_shuffled_by_the_seed():
    suite = Suite.load(EXAMPLE / "project" / "benchmarks" / "lab")
    order = drawn_order(suite, "dev", 3)
    assert order == drawn_order(suite, "dev", 3) != drawn_order(suite, "dev", 4)
    assert sorted(order) == sorted(suite.split.splits["dev"]) and len(order) == 24
    with pytest.raises(ExperimentError, match="train"):
        drawn_order(suite, "train", 3)


def test_the_first_start_writes_every_setting(tmp_path):
    settings = start(tmp_path / "trial", model=MODEL)
    assert json.loads((tmp_path / "trial" / "experiment.json").read_text()) == {
        "model": MODEL, "seed": 0, "tasks": 24, "evolve_every": 1, "seed_config": "lab-parity", "image": "sha256:box",
        "timeout": 3600, "harness_version": "2.1.0", "lab_commit": "d2c8fbbb91f381591e27ce7ed08d2a22969b0a00",
        "split": "dev=010fb077f3f8 test=a898aedc4507", "name": "trial", "honed": metadata.version("honed"),
        "recipe": None}
    assert start(tmp_path / "trial", timeout=3600.0, arm="trial") == settings  # The same values, given again.
    assert start(tmp_path / "other", model=MODEL, arm="placebo").name == "placebo"


def test_an_experiment_started_before_recipes_goes_on_without_one(trial):
    path = trial / "experiment.json"
    path.write_text(json.dumps({name: value for name, value in json.loads(path.read_text()).items()
                                if name != "recipe"}))
    assert start(trial).recipe is None


@pytest.mark.parametrize("name, value", [
    ("model", "claude-opus-5"), ("seed", 4), ("tasks", 6), ("tasks", 25), ("arm", "second"), ("evolve_every", 2),
    ("seed_config", "bare"), ("timeout", 60)])
def test_an_option_with_another_value_is_refused_and_named(trial, name, value):
    before = (trial / "experiment.json").read_bytes()
    with pytest.raises(ExperimentError, match=rf"\b{name}\b"):
        start(trial, **{name: value})
    assert (trial / "experiment.json").read_bytes() == before


@pytest.mark.parametrize("name, runtime", [
    ("image", Agent(sandbox=Box("sha256:rebuilt"))), ("harness_version", Agent("2.1.1"))])
def test_a_runtime_other_than_the_stored_one_is_refused_and_named(trial, name, runtime):
    path = trial / "experiment.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "honed": "0.0.1"}))
    before = path.read_bytes()
    with pytest.raises(ExperimentError, match=rf"\b{name}\b.*honed 0\.0\.1"):  # An image holds one honed.
        start(trial, runtime)
    assert path.read_bytes() == before


@pytest.mark.parametrize("name, file, old, new", [
    ("lab_commit", "benchmark.json", "d2c8fbbb", "00000000"), ("split", "split.json", '"dev": [', '"dev": ["added",')])
def test_another_benchmark_is_refused_and_named(trial, tmp_path, name, file, old, new):
    changed = shutil.copytree(EXAMPLE, tmp_path / "example") / "project" / "benchmarks" / "lab" / file
    text = changed.read_text()
    assert old in text
    changed.write_text(text.replace(old, new))
    with pytest.raises(ExperimentError, match=rf"\b{name}\b"):
        start(trial, example=tmp_path / "example")


def test_another_honed_version_alone_is_not_refused(trial):
    path = trial / "experiment.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "honed": "0.0.1"}))
    before = path.read_bytes()
    assert start(trial).honed == "0.0.1"
    assert path.read_bytes() == before


@pytest.mark.parametrize("given, runtime, message", [
    ({"tasks": 25}, Agent(), r"\btasks\b.*\b24\b"),
    ({"tasks": 0}, Agent(), r"\btasks\b"),
    ({"evolve_every": 0}, Agent(), r"\bevolve_every\b"),
    ({"timeout": 0}, Agent(), r"\btimeout\b"),
    ({"model": None}, Agent(), r"\bmodel\b"),
    ({"colour": "red"}, Agent(), r"\bcolour\b"),
    ({}, Agent("unknown"), r"\bharness_version\b"),
    ({}, Agent(sandbox=Box("unknown")), r"\bimage\b"),
    ({}, Agent(sandbox=Host()), r"\bimage\b"),
])
def test_a_first_start_that_cannot_work_writes_nothing(tmp_path, given, runtime, message):
    with pytest.raises(ExperimentError, match=message):
        start(tmp_path / "trial", runtime, **{"model": MODEL, **given})
    assert not (tmp_path / "trial").exists()


def test_a_runtime_honed_can_tell_is_accepted():
    check_runtime(Agent())
    with pytest.raises(ExperimentError, match="harness_version"):
        check_runtime(Agent("unknown"))


def test_a_harness_other_than_claude_code_is_refused_by_name(tmp_path):
    codex = Agent("unknown")
    codex.harness = "codex"
    with pytest.raises(ExperimentError, match=r"\bcodex\b.*Claude Code"):
        check_runtime(codex)
    with pytest.raises(ExperimentError, match=r"\bcodex\b.*Claude Code"):
        start(tmp_path / "trial", codex, model=MODEL)
    assert not (tmp_path / "trial").exists()


def test_a_folder_without_an_experiment_is_refused_unless_it_may_be_created(tmp_path):
    with (pytest.raises(ExperimentError, match="no experiment"),
          open_experiment(tmp_path / "trial", example=EXAMPLE, runtime=Agent())):
        pass
    assert not (tmp_path / "trial").exists()


def test_a_second_command_on_the_folder_is_refused_while_one_works_on_it(tmp_path):
    trial = tmp_path / "trial"
    with open_experiment(trial, example=EXAMPLE, runtime=Agent(), given={"model": MODEL}, create=True) as experiment:
        assert (trial / ".lock").is_file()
        with pytest.raises(ExperimentError, match="another command is working on"):
            start(trial)
        with pytest.raises(ExperimentError, match="another command is working on"):  # Still held after a refusal.
            start(trial, seed=9)
        assert start(tmp_path / "other", model=MODEL).name == "other"
        assert default_index() == experiment.index
    assert start(trial) == experiment.settings
    with pytest.raises(KeyError), open_experiment(trial, example=EXAMPLE, runtime=Agent()):
        raise KeyError("stopped")
    assert start(trial) == experiment.settings


def checkout(folder, name="honed"):
    """A git checkout of a project with a ``honed`` folder."""
    (folder / "honed").mkdir(parents=True)
    (folder / "pyproject.toml").write_text(f'[project]\nname = "{name}"\n')
    subprocess.run(["git", "init", "-q", str(folder)], check=True)
    return folder


def test_a_folder_inside_honeds_repository_is_refused_before_anything_is_written(tmp_path):
    repository = checkout(tmp_path / "source")
    (tmp_path / "link").symlink_to(repository)
    for folder in (repository, repository / "examples" / "trial", tmp_path / "link" / "trial"):
        with pytest.raises(ExperimentError, match="honed's own repository"):
            start(folder, model=MODEL)
    assert sorted(path.name for path in repository.iterdir()) == [".git", "honed", "pyproject.toml"]


@pytest.mark.skipif(not (EXAMPLE.parents[1] / ".git").exists(), reason="the tests run outside a git checkout")
def test_a_folder_inside_this_checkout_is_refused():
    with pytest.raises(ExperimentError, match="honed's own repository"):
        start(EXAMPLE / "trial", model=MODEL)
    assert not (EXAMPLE / "trial").exists()


def test_a_folder_in_another_projects_repository_is_accepted(tmp_path):
    assert start(checkout(tmp_path / "other", name="other") / "trial", model=MODEL).name == "trial"


@pytest.mark.parametrize("own", [True, False])
def test_the_experiments_index_is_used_only_while_it_is_open(trial, monkeypatch, session_index, own):
    if not own:
        monkeypatch.delenv("HONED_INDEX")
    with (pytest.raises(KeyError, match="stopped"),
          open_experiment(trial, example=EXAMPLE, runtime=Agent()) as experiment):
        assert default_index() == experiment.index == trial.resolve() / "index" / "learning.sqlite"
        Sessions().close()
        assert experiment.index.is_file()
        raise KeyError("stopped")
    assert os.environ.get("HONED_INDEX") == (str(session_index) if own else None)
    assert not session_index.exists()


def test_finished_steps_are_kept_in_order(trial):
    steps = [{"step": "session", "episode": 1}, {"step": "evolution", "group": 1, "made": None, "reason": "§ 2"}]
    with open_experiment(trial, example=EXAMPLE, runtime=Agent()) as experiment:
        folder = trial.resolve()
        assert (experiment.folder, experiment.project, experiment.learning, experiment.tests) == (
            folder, folder / "project", folder / "learning", folder / "tests")
        assert experiment.steps() == []
        for step in steps:
            experiment.finish_step(step)
    with open_experiment(trial, example=EXAMPLE, runtime=Agent()) as experiment:
        assert experiment.steps() == steps
    assert [json.loads(line) for line in (trial / "steps.jsonl").read_text(encoding="utf-8").splitlines()] == steps
