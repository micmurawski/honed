"""The before-and-after test: the first and the last version on the same tasks, without learning. A scripted runtime
stands in for the agent, without a model call."""

import json
import threading

import pytest

from honed.benchmark import Suite
from honed.experiment import testing
from honed.experiment.settings import BENCHMARK, ExperimentError, drawn_order, open_experiment
from honed.reflection import ReflectionError, TaskRun, Usage
from honed.reflection.runtimes import ClaudeRuntime
from honed.sandbox import Docker
from honed.sessions.stores import claude_project_folder

from .test_experiment_learn import Worker, adding, example, start  # noqa: F401 -- the fixture
from .test_experiment_settings import Agent, Box

TASKS = tuple(f"tax/test-{number:02d}" for number in range(1, 13))


class Examinee(Agent):
    """Works on a test task, and keeps the project of each call. A call goes on once ``together`` are under way."""

    def __init__(self, together=1, **given):
        super().__init__(**given)
        self.projects, self.lock, self.meeting = [], threading.Lock(), threading.Barrier(together)

    def task(self, project, prompt, *, home=None, unsafe_host=False, env=None):
        with self.lock:
            self.projects.append(project)
            session = f"t{len(self.projects)}"
        self.meeting.wait(timeout=20)
        store = home / ".claude" / "projects" / claude_project_folder(project)
        store.mkdir(parents=True)
        (store / f"{session}.jsonl").write_text(json.dumps(
            {"type": "user", "message": {"role": "user", "content": prompt}, "sessionId": session,
             "cwd": str(project), "timestamp": "2099-01-01T11:00:00Z", "uuid": "u1"}) + "\n")
        return TaskRun("done", Usage(input=100, output=10), 2.0, session)


class Stopping(Worker):
    """A learner whose second session fails."""

    def task(self, project, prompt, **kwargs):
        if self.sessions == 1:
            raise ReflectionError("timeout", "claude did not finish")
        return super().task(project, prompt, **kwargs)


@pytest.fixture
def finished(tmp_path, example):  # noqa: F811
    """The folder of an experiment that learned one lesson, and its example."""
    source, log = example(1, tests=TASKS), []
    start(tmp_path / "trial", source, Worker(log), adding(log), seed=3)
    return tmp_path / "trial", source


def refused(folder, source, runtime, message, **given):
    """The test is refused before any run, and writes nothing."""
    with pytest.raises(ExperimentError, match=message):
        testing.run_tests(folder, example=source, runtime=runtime, **given)
    assert runtime.projects == [] and not (folder / "tests").exists()


def test_a_sample_runs_the_same_first_tasks_with_the_first_and_the_last_version(finished):
    folder, source = finished
    said = []
    tested = testing.run_tests(folder, example=source, sample=10, runtime=Examinee(), echo=said.append)
    assert tested == testing.Tested(tasks=10, sample=True, made=20)
    with open_experiment(folder, example=source, runtime=Agent()) as experiment:
        runs = testing.test_runs(experiment)
        wanted = drawn_order(experiment.suite, "test", 3)[:10]
        configurations = {"first": experiment.first().files().revision, "last": experiment.release().files().revision}
    assert sorted((run.task, run.version) for run in runs) == sorted(
        (task, version) for task in wanted for version in ("first", "last"))
    for run in runs:
        assert run.folder == run.run.folder == folder.resolve() / "tests" / f"eval-{run.task}" / run.version
        assert ("Lesson 1." in (run.run.project / "CLAUDE.md").read_text()) == (run.version == "last")
        assert not list(run.run.project.rglob("reflect"))
        assert len(list((run.folder / "store").rglob("*.jsonl"))) == 1
        setup = json.loads((run.folder / "run.json").read_text())["setup"]
        assert (setup["experiment"], setup["runs"]) == ("trial", 1)
        assert setup["configuration"] == configurations[run.version]
    assert len((folder / "tests" / "runs.jsonl").read_text().splitlines()) == 20
    assert said and all("sample" in line for line in said)
    assert not (folder / "project" / ".honed" / "workspace" / "verifications.jsonl").exists()


def test_a_test_is_refused_before_learning_is_finished(tmp_path, example):  # noqa: F811
    source, log = example(2), []
    with pytest.raises(ExperimentError, match="episode 2"):
        start(tmp_path / "trial", source, Stopping(log), adding(log))
    refused(tmp_path / "trial", source, Examinee(), "learning is not finished: 1 of 2 episodes")


def test_a_test_is_refused_when_nothing_was_learned(tmp_path, example):  # noqa: F811
    source, log = example(1), []
    assert start(tmp_path / "trial", source, Worker(log, reflects=()), adding(log)).finished
    refused(tmp_path / "trial", source, Examinee(), "nothing was learned")


def test_a_runtime_other_than_the_experiments_is_refused_and_named(finished):
    codex = Examinee()
    codex.harness = "codex"
    refused(*finished, codex, r"\bcodex\b.*Claude Code")
    refused(*finished, Examinee(sandbox=Box("sha256:rebuilt")), r"\bimage\b")
    refused(*finished, Examinee(version="2.1.1"), r"\bharness_version\b")


def test_a_number_that_cannot_be_is_refused_and_named(finished):
    for sample in (0, -1, 13):
        refused(*finished, Examinee(), r"\bsample\b.*\b12\b", sample=sample)
    refused(*finished, Examinee(), r"\bparallel\b", parallel=0)


def test_another_honed_version_alone_runs_and_four_runs_are_made_at_once(finished):
    folder, source = finished
    path = folder / "experiment.json"
    path.write_text(json.dumps({**json.loads(path.read_text()), "honed": "0.0.1"}))
    examinee = Examinee(together=4)
    assert testing.run_tests(folder, example=source, sample=2, runtime=examinee).made == 4


def test_the_two_versions_of_a_task_run_next_to_each_other_and_the_whole_split_is_no_sample(finished):
    folder, source = finished
    examinee, said = Examinee(), []
    tested = testing.run_tests(folder, example=source, parallel=1, runtime=examinee, echo=said.append)
    assert tested == testing.Tested(tasks=12, sample=False, made=24)
    tests = folder.resolve() / "tests"
    assert [project.relative_to(tests).as_posix() for project in examinee.projects] == [
        f"eval-{task}/{version}/project" for task in drawn_order(Suite.load(source / BENCHMARK), "test", 3)
        for version in ("first", "last")]
    assert not [line for line in said if "sample" in line]


def test_by_default_claude_code_runs_with_the_experiments_model_and_time_limit(finished, monkeypatch):
    folder, source = finished
    used, examinee = [], Examinee()
    monkeypatch.setenv("HONED_BENCHMARK_IMAGE", "my-image")
    monkeypatch.setattr(Docker, "image_id", lambda self: "sha256:box")
    monkeypatch.setattr(ClaudeRuntime, "version", lambda self: "2.1.0")

    def task(self, *args, **kwargs):
        used.append((self.model, self.timeout, self.sandbox.image))
        return examinee.task(*args, **kwargs)

    monkeypatch.setattr(ClaudeRuntime, "task", task)
    assert testing.run_tests(folder, example=source, sample=1).made == 2
    assert used == [("m", 3600, "my-image")] * 2
