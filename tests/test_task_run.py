"""A task run: one case, one configuration, the agent once, and no grading. Without model calls."""

import json

import pytest

from honed.reflection import ReflectionError, Runtime, TaskRun, Usage
from honed.verification import (
    WITH_SKILL,
    Benchmark,
    Evals,
    LimitReached,
    SetupRecord,
    Ungraded,
    Verifier,
    run_task,
    verification_record,
)

SETUP = SetupRecord(
    configuration="sha256:aaa", harness="claude", harness_version="2.1.0", model="claude-sonnet-5", task_text=None,
    source="sha256:bbb", split=None, runs=1, image=None, protocol=1, effort=None, timeout=3600, honed="0.4.3",
    experiment="first",
)


class Agent(Runtime):
    """Notes what it was started with and leaves a file, or fails with ``error``."""

    harness = "claude"

    def __init__(self, error: Exception | None = None):
        super().__init__()
        self.error = error
        self.calls = 0
        self.env: dict[str, str] | None = None
        self.found: list[str] = []

    def conversation(self, *args, **kwargs):
        raise NotImplementedError

    def task(self, project, prompt, *, home=None, unsafe_host=False, env=None):
        self.calls += 1
        self.env, self.found = env, sorted(path.name for path in project.iterdir())
        if self.error is not None:
            raise self.error
        (project / "output" / "memo.md").write_text(prompt)
        return TaskRun("Done.", Usage(input=100, output=10), 2.0, "s1")


@pytest.fixture
def evals(tmp_path) -> Evals:
    path = tmp_path / "skill" / "evals" / "evals.json"
    path.parent.mkdir(parents=True)
    (path.parent / "sales.csv").write_text("month,total\njan,3\n")
    path.write_text(json.dumps({"skill_name": "retry", "evals": [
        {"id": 1, "prompt": "Write the memo", "files": ["evals/sales.csv"], "assertions": [{"script": "true"}],
         "folders": ["output"], "variables": {"OUTPUT_DIR": "{project}/output"}}]}))
    return Evals.load(path)


def test_a_task_run_keeps_what_the_agent_left_and_has_no_grading(agent, evals, tmp_path):
    into = tmp_path / "run"
    run = run_task(evals, evals.evals[0], agent, Agent(), into, setup=SETUP, unsafe_host=True)
    assert (into / "project" / "output" / "memo.md").read_text() == "Write the memo"
    assert (into / "project" / "evals" / "sales.csv").is_file()
    assert (into / "project" / ".claude" / "skills" / "retry" / "SKILL.md").is_file()
    assert (into / "project" / ".verifier" / "answer.md").read_text() == "Done."
    assert json.loads((into / "timing.json").read_text()) == {"total_tokens": 110, "duration_ms": 2000}
    saved = json.loads((into / "run.json").read_text())
    assert SetupRecord.from_dict(saved["setup"]) == run.setup == SETUP
    assert saved["session_id"] == "s1" and saved["error"] is None
    assert not (into / "grading.json").exists()
    assert run.graded is False and "Run(" in repr(run)
    with pytest.raises(Ungraded):
        _ = run.grading
    with pytest.raises(Ungraded):
        Benchmark("retry", [run]).summary(WITH_SKILL)


@pytest.mark.parametrize("message", ["Claude AI usage limit reached",
                                     "Claude turn failed: You've hit your 5-hour limit · resets 1:50pm (UTC)",
                                     "Claude turn failed: You've hit your weekly limit · resets 1:50pm (UTC)"])
def test_a_usage_limit_leaves_the_run_unfinished(agent, evals, tmp_path, message):
    limited = Agent(ReflectionError("incomplete", message))
    with pytest.raises(LimitReached, match="limit"):
        run_task(evals, evals.evals[0], agent, limited, tmp_path / "run", unsafe_host=True)
    assert (tmp_path / "run" / "project").is_dir() and not (tmp_path / "run" / "run.json").exists()


def test_a_run_that_times_out_is_finished_with_its_error_and_is_still_ungraded(agent, evals, tmp_path):
    late = Agent(ReflectionError("timeout", "did not finish"))
    run = run_task(evals, evals.evals[0], agent, late, tmp_path / "run", unsafe_host=True)
    saved = json.loads((tmp_path / "run" / "run.json").read_text())
    assert run.error == saved["error"] == "timeout: did not finish" and not run.graded
    assert "setup" not in saved  # None was given.


def test_the_project_is_prepared_last_and_the_variables_are_added(agent, evals, tmp_path):
    def prepare(project):
        assert (project / ".claude" / "skills" / "retry" / "SKILL.md").is_file()
        (project / "prepared").touch()

    runtime = Agent()
    run = run_task(evals, evals.evals[0], agent, runtime, tmp_path / "run", unsafe_host=True, prepare=prepare,
                   variables={"HONED_INDEX": "/tmp/index", "NOTES": "{project}/notes"}, finish=False)
    project = run.project.resolve()
    assert "prepared" in runtime.found
    assert runtime.env == {"OUTPUT_DIR": f"{project}/output", "HONED_INDEX": "/tmp/index", "NOTES": f"{project}/notes"}
    assert not (tmp_path / "run" / "run.json").exists()  # The caller finishes it.


def test_a_task_run_needs_a_sandbox_unless_allowed(agent, evals, tmp_path):
    with pytest.raises(ReflectionError, match="sandbox"):
        run_task(evals, evals.evals[0], agent, Agent(), tmp_path / "run")
    assert not (tmp_path / "run").exists()


@pytest.mark.parametrize("error", [None, ReflectionError("timeout", "did not finish")])
def test_what_needs_a_grading_refuses_an_ungraded_run(agent, evals, tmp_path, error):
    run = run_task(evals, evals.evals[0], agent, Agent(error), tmp_path / "run", unsafe_host=True)
    benchmark = Benchmark("retry", [run])
    for asked in (lambda: benchmark.summary(WITH_SKILL), lambda: benchmark.per_eval(WITH_SKILL), benchmark.assertions,
                  benchmark.to_dict,
                  lambda: verification_record(benchmark, agent, None, harness="claude", model="m", sandbox="host",
                                              isolated=False, runs=1)):
        with pytest.raises(Ungraded, match="has no grading"):
            asked()


@pytest.mark.parametrize("error", [None, ReflectionError("timeout", "did not finish")])
def test_a_resumed_verification_grades_a_run_made_without_grading(agent, evals, tmp_path, error):
    into = tmp_path / "out"
    folder = into / "eval-1" / WITH_SKILL / "run-1"
    run_task(evals, evals.evals[0], agent, Agent(error), folder, setup=SETUP, unsafe_host=True)
    worker = Agent()
    run = Verifier(runtime=worker, unsafe_host=True).verify(
        agent, evals, into=into, configurations=(True, False), record=False, resume=True).runs[0]
    assert worker.calls == 0 and run.setup == SETUP
    assert (run.grading.pass_rate, run.error) == ((1.0, None) if error is None else (0.0, "timeout: did not finish"))
    loaded = Benchmark.load(into).runs[0]
    assert loaded.graded and loaded.setup == SETUP


@pytest.mark.parametrize("reflects", [True, False])
def test_a_learning_index_is_kept_from_the_runs_home_also_outside_a_sandbox(agent, evals, tmp_path, reflects):
    class Reflecting(Agent):
        def task(self, project, prompt, *, home=None, unsafe_host=False, env=None):
            index = home / ".honed" / "learning.sqlite"
            assert env["HONED_INDEX"] == str(index)
            if reflects:
                index.parent.mkdir()
                index.write_text("index")
                index.with_name("learning.sqlite-wal").write_text("last writes")  # As a killed process leaves it.
            return super().task(project, prompt, home=home, unsafe_host=unsafe_host, env=env)

    into = tmp_path / "run"
    run = run_task(evals, evals.evals[0], agent, Reflecting(), into, unsafe_host=True, learning_index=True)
    assert run.error is None and run.store is None and not (into / "home").exists()
    kept = {path.name: path.read_text() for path in (into / "index").glob("*")}
    assert kept == ({"learning.sqlite": "index", "learning.sqlite-wal": "last writes"} if reflects else {})
