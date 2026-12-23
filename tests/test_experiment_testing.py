"""The before-and-after test: the first and the last version on the same tasks, without learning. A scripted runtime
stands in for the agent, without a model call."""

import json
import signal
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


class Failing(Examinee):
    """An examinee whose calls raise what ``error`` returns for their run (``<task>/<version>``), if anything."""

    def __init__(self, error):
        super().__init__()
        self.error, self.calls = error, []

    def task(self, project, prompt, **kwargs):
        run = worked_on(project)
        with self.lock:
            self.calls.append(run)
        if (error := self.error(run)) is not None:
            raise error
        return super().task(project, prompt, **kwargs)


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


def worked_on(project):
    """The run ``project`` belongs to: ``<task>/<version>``."""
    return project.parent.as_posix().split("/tests/eval-")[1]


def drawn(source, count):
    """The runs of the first ``count`` tasks, in the order they are started."""
    return [f"{task}/{version}" for task in drawn_order(Suite.load(source / BENCHMARK), "test", 3)[:count]
            for version in ("first", "last")]


def results(folder, source):
    """The finished test runs, by ``<task>/<version>``."""
    with open_experiment(folder, example=source, runtime=Agent()) as experiment:
        return {f"{found.task}/{found.version}": found.run for found in testing.test_runs(experiment)}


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


def test_a_run_that_reaches_its_time_limit_is_a_result_and_is_not_run_again(finished):
    folder, source = finished
    late, in_time = drawn(source, 1)
    examinee = Failing(lambda run: ReflectionError("timeout", "claude did not finish within 3600s")
                       if run == late else None)
    assert testing.run_tests(folder, example=source, sample=1, runtime=examinee).made == 2
    assert sorted(examinee.calls) == [late, in_time]
    runs = results(folder, source)
    assert (runs[late].error, runs[in_time].error) == ("timeout: claude did not finish within 3600s", None)
    assert json.loads((runs[late].folder / "run.json").read_text())["error"] == runs[late].error
    again = Examinee()
    assert testing.run_tests(folder, example=source, sample=1, runtime=again).made == 0
    assert again.projects == []


def test_a_run_that_always_fails_is_tried_three_times_then_named_and_only_the_missing_runs_are_made_later(finished):
    folder, source = finished
    runs = drawn(source, 3)
    broken = runs[3]  # The second task, last version.
    examinee = Failing(lambda run: ReflectionError("runtime_failed", "claude failed: no route") if run == broken
                       else None)
    task = broken.removesuffix("/last")
    with pytest.raises(ExperimentError, match=rf"^sample, .*{task}, last version.*runtime_failed: claude failed: no"):
        testing.run_tests(folder, example=source, sample=3, parallel=1, runtime=examinee)
    assert examinee.calls == [*runs[:3], broken, broken, broken]
    assert list(results(folder, source)) == runs[:3]
    again = Examinee()
    assert testing.run_tests(folder, example=source, sample=3, parallel=1, runtime=again).made == 3
    assert [worked_on(project) for project in again.projects] == runs[3:]
    assert list(results(folder, source)) == runs


@pytest.mark.parametrize(("error", "tries"), [(ReflectionError("limit", "You've hit your limit"), 1),
                                              (ReflectionError("runtime_failed", "claude failed: no route"), 3)])
def test_a_stopped_test_starts_no_other_run_and_keeps_those_under_way(finished, error, tries):
    folder, source = finished
    runs = drawn(source, 2)
    stopping, another = threading.Event(), threading.Event()

    def fail(run):
        if run == runs[0]:  # Under way while the other one fails; it goes on a little longer.
            assert stopping.wait(20)
            another.wait(1)
        elif run == runs[1]:
            if examinee.calls.count(run) == tries:
                stopping.set()
            return error
        else:
            another.set()
        return None

    examinee = Failing(fail)
    with pytest.raises(ExperimentError, match=rf"^sample, .*{error}.*same command continues"):
        testing.run_tests(folder, example=source, sample=2, parallel=2, runtime=examinee)
    assert sorted(examinee.calls) == [runs[0]] + [runs[1]] * tries
    assert list(results(folder, source)) == [runs[0]]
    again = Examinee()
    assert testing.run_tests(folder, example=source, sample=2, parallel=1, runtime=again).made == 3
    assert [worked_on(project) for project in again.projects] == runs[1:]
    with pytest.raises(ExperimentError, match=f"{error}") as whole:  # The whole split is no sample.
        testing.run_tests(folder, example=source, parallel=1, runtime=Failing(lambda run: error))
    assert "sample" not in str(whole.value)


def test_an_interrupted_test_starts_no_other_try_or_run(finished, monkeypatch):
    folder, source = finished
    runs = drawn(source, 2)
    under_way, leaving = threading.Barrier(2), threading.Event()

    class Pool(testing.ThreadPoolExecutor):
        def shutdown(self, *args, **kwargs):  # The interrupted main thread waits here for the runs under way.
            leaving.set()
            super().shutdown(*args, **kwargs)

    def fail(run):
        if not leaving.is_set() and under_way.wait(20) == 0:  # Both runs are under way; interrupted once.
            signal.pthread_kill(threading.main_thread().ident, signal.SIGINT)
        assert leaving.wait(20)
        return ReflectionError("runtime_failed", "docker failed: ")

    monkeypatch.setattr(testing, "ThreadPoolExecutor", Pool)
    examinee = Failing(fail)
    with pytest.raises(KeyboardInterrupt):
        testing.run_tests(folder, example=source, sample=2, parallel=2, runtime=examinee)
    assert sorted(examinee.calls) == sorted(runs[:2])
    assert results(folder, source) == {}
    again = Examinee()
    assert testing.run_tests(folder, example=source, sample=2, parallel=1, runtime=again).made == 4
    assert [worked_on(project) for project in again.projects] == runs


def test_a_run_that_fails_twice_and_then_finishes_is_a_result_of_its_last_try(finished):
    folder, source = finished
    first, last = drawn(source, 1)
    examinee = Failing(lambda run: ReflectionError("incomplete", "Claude turn failed")
                       if examinee.calls.count(first) < 3 else None)
    assert testing.run_tests(folder, example=source, sample=1, parallel=1, runtime=examinee).made == 2
    assert examinee.calls == [first, first, first, last]
    assert [(run.error, run.attempts) for run in results(folder, source).values()] == [(None, 3), (None, 1)]


def test_a_finished_test_says_that_every_run_exists_and_makes_none(finished):
    folder, source = finished
    assert testing.run_tests(folder, example=source, runtime=Examinee()).made == 24
    for sample, tasks in ((None, 12), (5, 5)):
        again, said = Examinee(), []
        tested = testing.run_tests(folder, example=source, sample=sample, runtime=again, echo=said.append)
        assert tested == testing.Tested(tasks=tasks, sample=sample is not None, made=0)
        assert again.projects == []
        assert len(said) == 1 and f"every run exists ({2 * tasks})" in said[0]
        assert ("sample" in said[0]) == (sample is not None)


def test_a_larger_sample_and_the_full_test_make_only_the_missing_runs(tmp_path, example):  # noqa: F811
    source, log = example(1, tests=tuple(f"tax/test-{number:02d}" for number in range(1, 26))), []
    folder = tmp_path / "trial"
    start(folder, source, Worker(log), adding(log), seed=3)
    runs = drawn(source, 25)
    testing.run_tests(folder, example=source, sample=10, runtime=Examinee())

    def contents():
        """Every file of the first 10 tasks' runs, with the time it was written."""
        return {path: (path.read_bytes(), path.stat().st_mtime_ns) for run in runs[:20]
                for path in (folder / "tests" / f"eval-{run}").rglob("*") if path.is_file()}

    before = contents()
    assert before
    for sample, missing in ((20, runs[20:40]), (None, runs[40:])):
        examinee = Examinee()
        tested = testing.run_tests(folder, example=source, sample=sample, runtime=examinee)
        assert tested == testing.Tested(tasks=sample or 25, sample=sample is not None, made=len(missing))
        assert sorted(worked_on(project) for project in examinee.projects) == sorted(missing)
    assert contents() == before
    assert sorted(results(folder, source)) == sorted(runs)


@pytest.mark.parametrize(("field", "value", "sample"), [("protocol", 0, 2), ("configuration", "rev_other", 1)])
def test_finished_runs_of_another_setup_are_refused_and_named(finished, field, value, sample):
    folder, source = finished
    testing.run_tests(folder, example=source, sample=1, runtime=Examinee())
    path = results(folder, source)[drawn(source, 1)[1]].folder / "run.json"
    kept = json.loads(path.read_text())
    path.write_text(json.dumps({**kept, "setup": {**kept["setup"], field: value}}))
    examinee, listed = Examinee(), (folder / "tests" / "runs.jsonl").read_text()
    with pytest.raises(ExperimentError, match=rf"another setup.*last version: {field}\b"):
        testing.run_tests(folder, example=source, sample=sample, runtime=examinee)
    assert examinee.projects == [] and (folder / "tests" / "runs.jsonl").read_text() == listed
    path.write_text(json.dumps({**kept, "setup": {**kept["setup"], "honed": "0.0.1"}}))  # Only recorded.
    assert testing.run_tests(folder, example=source, sample=2, runtime=examinee).made == 2


def test_a_test_stopped_halfway_says_how_many_runs_are_missing_before_it_makes_them(finished):
    folder, source = finished
    runs = drawn(source, 4)
    examinee = Failing(lambda run: ReflectionError("limit", "You've hit your limit") if run == runs[3] else None)
    with pytest.raises(ExperimentError, match="You've hit your limit"):
        testing.run_tests(folder, example=source, sample=4, parallel=1, runtime=examinee)
    assert list(results(folder, source)) == runs[:3]
    again, said = Examinee(), []
    tested = testing.run_tests(folder, example=source, sample=4, parallel=1, runtime=again,
                               echo=lambda line: said.append((line, len(again.projects))))
    assert tested.made == 5
    assert [worked_on(project) for project in again.projects] == runs[3:]
    first, calls = said[0]
    assert "5 new runs" in first and calls == 0
    assert list(results(folder, source)) == runs
