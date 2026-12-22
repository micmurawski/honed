"""One learning session: the agent works on a task and reflects when it sees fit. A scripted runtime works in the run's
project and calls the real ``honed reflect`` functions, without a model call."""

import json
from pathlib import Path

import pytest

from honed.evolve import live
from honed.experiment.session import run_session
from honed.experiment.settings import ExperimentError
from honed.reflection import TaskRun, Usage
from honed.sessions import Sessions
from honed.sessions.stores import claude_project_folder

from .test_experiment_project import example, git, opened  # noqa: F401 -- the fixtures
from .test_experiment_settings import Agent

LESSON = {"reasoning": "r", "error_identification": "e", "root_cause_analysis": "c", "correct_approach": "a",
          "key_insight": "k"}
RULE = "Read every document before you draft."  # A line of the example's CLAUDE.md.
ANSWER = "the memo is in output/"


class Learner(Agent):
    """Works on a task in its project: begins ``begins`` reflections, submits the first ``submits`` of them, and
    records its session as Claude Code does."""

    def __init__(self, begins=0, submits=0):
        super().__init__()
        self.begins, self.submits = begins, submits
        self.markers = []

    def task(self, project, prompt, *, home=None, unsafe_host=False, env=None):
        self.prompt, self.env = prompt, env
        store = home / ".claude" / "projects" / claude_project_folder(project)
        store.mkdir(parents=True)
        with pytest.MonkeyPatch.context() as process:  # The agent's process has the run's home and variables.
            process.setenv("CLAUDE_CONFIG_DIR", str(home / ".claude"))
            for name, value in env.items():
                process.setenv(name, value)
            begun = [live.begin(project, trigger="mistake") for _ in range(self.begins)]
            self.markers = [item.marker for item in begun]
            said = [("user", prompt), *(("assistant", str(item)) for item in begun)]
            (store / "s1.jsonl").write_text("".join(json.dumps(
                {"type": role, "message": {"role": role, "content": text}, "sessionId": "s1", "cwd": str(project),
                 "timestamp": f"2099-01-01T11:00:0{number}Z", "uuid": f"u{number}"}) + "\n"
                for number, (role, text) in enumerate(said)))
            line = (project / "CLAUDE.md").read_text().splitlines().index(RULE) + 1
            for marker in self.markers[:self.submits]:
                live.submit(project, marker, {**LESSON, "ratings": [
                    {"ref": f"CLAUDE.md#L{line}", "usefulness": "helpful"}]})
        return TaskRun(ANSWER, Usage(input=100, output=10), 2.0, "s1")


@pytest.fixture
def experiment(opened):  # noqa: F811
    with opened(seed_config="bare") as experiment:
        yield experiment


def test_a_session_keeps_its_reflection_its_answer_and_its_transcript(experiment):
    learner = Learner(begins=1, submits=1)
    session = run_session(experiment, 1, "tax/learn", learner)
    folder = session.folder
    assert folder == session.run.folder == experiment.learning / "episode-01"
    assert session.run.error is None and session.failed == ()
    with Sessions(folder / "index" / "learning.sqlite") as index:
        (match,) = index.query("select:reflection")
        kept = match.reflection["data"]
    assert kept["trigger"] == "mistake" and kept["evidence"]["marker"] == learner.markers[0]
    assert (folder / "project" / ".verifier" / "answer.md").read_text() == ANSWER
    (transcript,) = (folder / "store").rglob("*.jsonl")
    assert learner.markers[0] in transcript.read_text()
    assert not experiment.index.exists() and not (folder / "home").exists()


def test_a_session_gets_the_tasks_prompt_alone_and_a_project_without_a_workspace(experiment):
    learner = Learner()
    session = run_session(experiment, 2, "tax/learn", learner)
    assert learner.prompt == "Synthetic system prompt.\n\nWrite the memo."
    assert learner.env["HONED_INDEX"] == str(session.folder / "home" / ".honed" / "learning.sqlite")
    project = session.run.project
    assert Path(git(project, "rev-parse", "--show-toplevel")) == project
    assert "honed reflect begin" in (project / ".claude" / "skills" / "reflect" / "SKILL.md").read_text()
    assert RULE in (project / "CLAUDE.md").read_text()
    assert not (project / ".honed" / "workspace").exists()
    setup = json.loads((session.folder / "run.json").read_text())["setup"]
    assert setup["configuration"] == experiment.release().files().revision
    assert (setup["experiment"], setup["runs"]) == ("trial", 1)


def test_a_reflection_begun_and_never_accepted_is_a_failed_one(experiment):
    learner = Learner(begins=2, submits=1)
    session = run_session(experiment, 1, "tax/learn", learner)
    assert session.failed == (learner.markers[1],)  # Also when another one was accepted.


def test_a_task_outside_the_learning_split_is_refused(experiment):
    with pytest.raises(ExperimentError, match="tax/hidden"):
        run_session(experiment, 1, "tax/hidden", Learner())
    assert not experiment.learning.exists()
