"""One learning session: the agent works on a task and reflects when it sees fit. A scripted runtime works in the run's
project and calls the real ``honed reflect`` functions, without a model call."""

import json
from pathlib import Path

import pytest

from honed.evolve import live
from honed.experiment.session import curatable, import_session, run_session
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
    """Works on a task in its project: adds ``edit`` to its CLAUDE.md, begins ``begins`` reflections, submits the first
    ``submits`` of them, and records its session as Claude Code does. Each task is a new session: s1, s2 and so on."""

    def __init__(self, begins=0, submits=0, edit=""):
        super().__init__()
        self.begins, self.submits, self.edit = begins, submits, edit
        self.markers, self.sessions = [], 0

    def task(self, project, prompt, *, home=None, unsafe_host=False, env=None):
        self.prompt, self.env = prompt, env
        self.sessions += 1
        session = f"s{self.sessions}"
        store = home / ".claude" / "projects" / claude_project_folder(project)
        store.mkdir(parents=True)
        with pytest.MonkeyPatch.context() as process:  # The agent's process has the run's home and variables.
            process.setenv("CLAUDE_CONFIG_DIR", str(home / ".claude"))
            for name, value in env.items():
                process.setenv(name, value)
            with (project / "CLAUDE.md").open("a") as rules:
                rules.write(self.edit)
            begun = [live.begin(project, trigger="mistake") for _ in range(self.begins)]
            self.markers = [item.marker for item in begun]
            said = [("user", prompt)]
            for number, item in enumerate(begun):
                said += [("assistant", [{"type": "tool_use", "id": f"b{number}", "name": "Bash",
                                         "input": {"command": "honed reflect begin --trigger mistake"}}]),
                         ("user", [{"type": "tool_result", "tool_use_id": f"b{number}", "content": str(item)}])]
            (store / f"{session}.jsonl").write_text("".join(json.dumps(
                {"type": role, "message": {"role": role, "content": text}, "sessionId": session, "cwd": str(project),
                 "timestamp": f"2099-01-01T11:00:0{number}Z", "uuid": f"u{number}"}) + "\n"
                for number, (role, text) in enumerate(said)))
            for marker in self.markers[:self.submits]:
                live.submit(project, marker, {**LESSON, "ratings": self.ratings(project)})
        return TaskRun(ANSWER, Usage(input=100, output=10), 2.0, session)

    def ratings(self, project):
        """What each reflection of the session rates."""
        line = (project / "CLAUDE.md").read_text().splitlines().index(RULE) + 1
        return [{"ref": f"CLAUDE.md#L{line}", "usefulness": "helpful"}]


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


def test_an_imported_session_brings_its_reflection_on_the_installed_version(experiment):
    session = run_session(experiment, 1, "tax/learn", Learner(begins=1, submits=1))
    used = experiment.release()
    (found,) = import_session(experiment, session, used)
    assert (found.trigger, found.revision, found.judged) == ("mistake", used.revision, "this")
    assert found.revision.startswith("1.0.0@rev_")
    with Sessions(experiment.index) as index:
        assert [kept.id for kept in index.list()] == ["s1"]
        (match,) = index.query("select:reflection")
    assert match.session.id == "s1"
    assert match.reflection["id"] == match.reflection["data"]["id"] == found.id
    assert match.reflection["revision"] == match.reflection["data"]["revision"] == used.revision


def test_a_reflection_on_the_installed_version_can_be_curated_from(experiment):
    session = run_session(experiment, 1, "tax/learn", Learner(begins=2, submits=2))
    release = experiment.release()
    ids = [found.id for found in import_session(experiment, session, release)]
    assert [reflection.id for reflection in curatable(experiment, ids)] == ids
    (last,) = curatable(experiment, ids[1:])  # Only those asked for.
    assert last.id == ids[1] and last.evidence["session"] == "s1"
    assert [entry.value for entry in release.add_reflection(last)] == ["helpful"]  # As the curator needs it.


def test_a_reflection_on_content_the_agent_edited_is_kept_and_not_curated_from(experiment):
    session = run_session(experiment, 1, "tax/learn", Learner(begins=1, submits=1, edit="\nAlways hurry.\n"))
    used = experiment.release()
    (found,) = import_session(experiment, session, used)
    assert found.judged == "other" and found.trigger == "mistake"
    assert found.revision.rsplit("@")[-1] != used.revision.rsplit("@")[-1]
    with Sessions(experiment.index) as index:
        (match,) = index.query("select:reflection")
    assert (match.reflection["id"], match.reflection["revision"]) == (found.id, found.revision)
    assert match.session.id == "s1"
    assert curatable(experiment, [found.id]) == []


def test_importing_a_session_twice_leaves_one_copy(experiment):
    session = run_session(experiment, 1, "tax/learn", Learner(begins=2, submits=2))
    counts = []
    for _ in range(2):
        found = import_session(experiment, session, experiment.release())
        with Sessions(experiment.index) as index:
            counts.append([index.count(f"select:{unit}") for unit in ("session", "reflection", "event")])
            assert len(index.sources()) == 1
        assert len(found) == 2
    assert counts[0] == counts[1] and counts[0][:2] == [1, 2]


def test_a_session_without_a_reflection_is_imported_alone(experiment):
    session = run_session(experiment, 1, "tax/learn", Learner())
    assert import_session(experiment, session, experiment.release()) == []
    with Sessions(experiment.index) as index:
        assert (index.count("select:session"), index.count("select:reflection")) == (1, 0)


def test_a_version_with_skills_is_recognized_in_the_run(opened):  # noqa: F811
    with opened(seed_config="lab-parity") as experiment:
        session = run_session(experiment, 1, "tax/learn", Learner(begins=1, submits=1))
        (found,) = import_session(experiment, session, experiment.release())
        assert (found.judged, found.revision) == ("this", experiment.release().revision)
