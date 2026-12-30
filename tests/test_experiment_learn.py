"""Learning from end to end: every task in order, each in a new session, and an evolution after each group. A scripted
learner and a scripted curator call the real tools, without a model call."""

import json
import re
import shlex
import subprocess

import pytest
from click.testing import CliRunner

import honed.evolve
from honed.cli import main as honed_command
from honed.curation import Curator
from honed.experiment.learn import learn
from honed.experiment.settings import ExperimentError, drawn_order, open_experiment
from honed.reflection import ReflectionError
from honed.reflection.runtimes import ClaudeRuntime
from honed.resources import AgentConfig
from honed.sandbox import Docker
from honed.sessions import Sessions
from honed.verification.task import LimitReached

from .test_benchmark import RECIPE
from .test_curation import ScriptedCurator
from .test_experiment_session import Learner
from .test_experiment_settings import write_lab

RULES = "Synthetic preface.\n\n# Work\n\nRead every document before you draft.\n"


class Worker(Learner):
    """A learner that reflects in the sessions ``reflects`` names (None: in every one), and keeps what it was given. In
    the sessions ``abandons`` names it begins one more reflection and leaves it. ``stops`` holds the error that ends a
    session, by its number, after its reflection."""

    def __init__(self, log, reflects=None, abandons=(), stops=None):
        super().__init__()
        self.log, self.reflects, self.prompts, self.rules = log, reflects, [], []
        self.abandons, self.stops = abandons, stops or {}

    def task(self, project, prompt, **kwargs):
        self.log.append("session")
        self.prompts.append(prompt)
        self.rules.append((project / "CLAUDE.md").read_text())
        self.submits = int(self.reflects is None or self.sessions + 1 in self.reflects)
        self.begins = self.submits + (self.sessions + 1 in self.abandons)
        done = super().task(project, prompt, **kwargs)
        if self.sessions in self.stops:
            raise self.stops[self.sessions]
        return done


def adding(log):
    """A curator that adds a new line each time: "Lesson 1.", then "Lesson 2.", and so on."""
    def script(root, tool):
        log.append("curator")
        rules = root / "context" / "CLAUDE.md"
        rules.write_text(rules.read_text() + f"\nLesson {log.count('curator')}.\n")
        tool("commit_change", message="A lesson was missing")
        tool("finish", summary="Added a lesson.")
    return ScriptedCurator(script)


@pytest.fixture
def example(tmp_path):
    """Make an example with ``count`` tasks to learn on and ``tests`` to test; ``criteria`` are every task's."""
    def make(count, criteria=(), tests=("tax/hidden",)):
        project = tmp_path / "example" / "project"
        bench = project / "benchmarks" / "lab"
        tasks = [f"tax/learn-{number}" for number in range(1, count + 1)]
        write_lab(bench / "data", {**{task: f"Write memo {task[-1]}." for task in tasks},
                                   **{task: "Explain it." for task in tests}})
        for path in (bench / "data").rglob("task.json"):
            path.write_text(json.dumps({**json.loads(path.read_text()), "criteria": list(criteria)}))
        (bench / "benchmark.json").write_text(json.dumps({"name": "lab", "source": {"path": "data"}, "format": "lab"}))
        (bench / "split.json").write_text(json.dumps({"splits": {"dev": tasks, "test": list(tests)},
                                                      "held_out": ["test"]}))
        (project / "CLAUDE.md").write_text(RULES)
        return tmp_path / "example"
    return make


def start(folder, example, worker, curator, **given):
    return learn(folder, example=example, model="m", seed_config="bare", runtime=worker,
                 curator=Curator(runtime=curator), **given)


def test_each_episode_uses_the_version_the_one_before_released(tmp_path, example):
    log, source = [], example(3)
    worker = Worker(log)
    learned = start(tmp_path / "trial", source, worker, adding(log))
    assert learned.finished and learned.versions == ["1.0.1", "1.0.2", "1.0.3"]
    assert [(episode.number, episode.used, episode.result, episode.made, episode.reason)
            for episode in learned.episodes] == [(1, "1.0.0", "finished", "1.0.1", None),
                                                 (2, "1.0.1", "finished", "1.0.2", None),
                                                 (3, "1.0.2", "finished", "1.0.3", None)]
    assert all([(found.trigger, found.judged) for found in episode.reflections] == [("mistake", "this")]
               for episode in learned.episodes)
    first, second, third = worker.rules
    assert "Lesson" not in first and "Lesson 1." in second and "Lesson 2." not in second and "Lesson 2." in third
    with Sessions(tmp_path / "trial" / "index" / "learning.sqlite") as index:
        assert sorted(session.id for session in index.list()) == ["s1", "s2", "s3"]
    with open_experiment(tmp_path / "trial", example=source, runtime=worker) as experiment:
        assert experiment.episodes() == learned.episodes
        assert [episode.task for episode in learned.episodes] == drawn_order(experiment.suite, "dev", 0)
        assert experiment.release().version == "1.0.3"


def test_a_group_evolves_when_it_is_complete_and_the_last_one_at_the_end(tmp_path, example):
    log = []
    learned = start(tmp_path / "trial", example(5), Worker(log), adding(log), tasks=5, evolve_every=2)
    assert log == ["session", "session", "curator", "session", "session", "curator", "session", "curator"]
    assert [(episode.used, episode.made, episode.reason) for episode in learned.episodes] == [
        ("1.0.0", None, "its group evolves after episode 2"), ("1.0.0", "1.0.1", None),
        ("1.0.1", None, "its group evolves after episode 4"), ("1.0.1", "1.0.2", None),
        ("1.0.2", "1.0.3", None)]


def test_a_session_without_a_reflection_calls_no_curator_and_records_none(tmp_path, example):
    log = []
    learned = start(tmp_path / "trial", example(3), Worker(log, reflects={1, 3}), adding(log))
    assert log == ["session", "curator", "session", "session", "curator"]
    second = learned.episodes[1]
    assert (second.reflections, second.made, second.reason) == ((), None, "no reflection")
    assert learned.episodes[2].used == "1.0.1" and learned.versions == ["1.0.1", "1.0.2"]


CHOOSES = """
def choose_episodes(episodes, group):
    return [] if len(episodes) == 1 else episodes


def choose_reflections(evolution, reflections):
    return reflections[:LIMIT]
"""


@pytest.mark.parametrize("limit, made", [(9, ["1.0.1", "1.0.2"]), (0, [])])
def test_a_script_chooses_the_episodes_and_reflections_a_group_curates_from(tmp_path, example, limit, made):
    """The first group is told to wait; the second curates from its own episode and the one that waited."""
    log, source, folder, recipe = [], example(3), tmp_path / "trial", tmp_path / "choose.py"
    recipe.write_text(CHOOSES.replace("LIMIT", str(limit)))
    curator = adding(log)
    learned = start(folder, source, Worker(log), curator, recipe=recipe)
    assert learned.versions == made and log.count("curator") == len(made)
    steps = [json.loads(line) for line in (folder / "steps.jsonl").read_text().splitlines()]
    evolutions = [step for step in steps if step["step"] == "evolution"]
    assert [step["chosen"] for step in evolutions] == [[], [1, 2], [1, 2, 3]]
    assert evolutions[0]["reason"] == "no reflection" and (limit or "chose no reflection" in evolutions[1]["reason"])
    if made:  # Two reflections, both on 1.0.0; then one, as the first two judged an older version.
        assert ["curating from 2" in text for text in _round_logs(folder)] == [False, True, False]


def _round_logs(folder):
    return [path.read_text() for path in sorted((folder / "project/.honed/cache/rounds").glob("*/round.log"))]


@pytest.mark.parametrize("text", [
    None, 'BASE = "benchmark"\n\n\ndef choose_reflections(evolution, reflections):\n    return reflections[:1]\n'])
def test_one_recipe_serves_a_round_and_an_experiment(tmp_path, example, text):
    log, said, recipe = [], [], tmp_path / "evolve.py"
    recipe.write_text(text or RECIPE.read_text())
    learned = start(tmp_path / "trial", example(1), Worker(log), adding(log), recipe=recipe, echo=said.append)
    assert learned.versions == ["1.0.1"]
    assert (text is None) == any("loop, propose are not used" in line for line in said)  # Named: choose_runs too.


def test_an_experiment_keeps_its_script_and_refuses_another(tmp_path, example):
    source, folder, recipe = example(1), tmp_path / "trial", tmp_path / "choose.py"
    recipe.write_text("def chose_episodes(episodes, group):\n    return group\n")
    with pytest.raises(ExperimentError, match="defines neither choose_episodes nor choose_reflections"):
        start(folder, source, Worker([]), adding([]), recipe=recipe)
    recipe.write_text("def choose_reflections(reflections):\n    return reflections\n")
    with pytest.raises(ExperimentError, match=r"called as choose_reflections\(evolution, reflections\)"):
        start(folder, source, Worker([]), adding([]), recipe=recipe)
    recipe.write_text('BASE = "other.py"\n')
    with pytest.raises(ExperimentError, match="another script as its BASE"):
        start(folder, source, Worker([]), adding([]), recipe=recipe)
    assert not folder.exists()
    recipe.write_text(CHOOSES.replace("LIMIT", "9"))
    start(folder, source, Worker([]), adding([]), recipe=recipe)
    recipe.write_text(CHOOSES.replace("LIMIT", "1"))
    with pytest.raises(ExperimentError, match="recipe is"):
        start(folder, source, Worker([]), adding([]), recipe=recipe)
    start(folder, source, Worker([]), adding([]))  # Left out: the stored one.
    (folder / "recipe.py").write_text("changed = True\n")
    with (open_experiment(folder, example=source, runtime=Worker([])) as experiment,
          pytest.raises(ExperimentError, match="not the script")):
        experiment.recipe()


def test_learning_never_sees_the_criteria_and_needs_no_judges_keys(tmp_path, example, monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "HONED_JUDGES_ENV", "HONED_JUDGE_MODEL"):
        monkeypatch.delenv(name, raising=False)
    secret, log = "zanzibar-criterion-4711", []
    worker, curator = Worker(log), adding(log)
    edit = curator.script

    def reading(root, tool):
        curator.sent += [path.read_text() for path in root.rglob("*") if path.is_file() and ".git" not in path.parts]
        edit(root, tool)

    curator.script = reading
    source = example(2, criteria=[{"id": "C1", "title": secret, "match_criteria": f"Mentions {secret}"}])
    assert start(tmp_path / "trial", source, worker, curator).finished
    assert len(worker.prompts) == 2 and any("Lesson 1." in text for text in curator.sent)
    assert not [text for text in worker.prompts + curator.sent if secret in text]
    projects = sorted((tmp_path / "trial" / "learning").glob("*/project"))
    assert len(projects) == 2
    for project in projects:
        assert not list(project.rglob("task.json"))
        assert not [path for path in project.rglob("*") if path.is_file() and secret.encode() in path.read_bytes()]


def test_finished_learning_is_frozen(tmp_path, example):
    folder, source, log, said = tmp_path / "trial", example(2), [], []
    learned = start(folder, source, Worker(log, reflects={1}), adding(log))

    def files():
        return {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}

    before = files()
    again = learn(folder, example=source, runtime=Worker(log), curator=Curator(runtime=adding(log)), echo=said.append)
    assert again == learned and files() == before and log == ["session", "curator", "session"]
    assert said == ["learning is finished. Episodes: 2, with a reflection: 1, new versions: 1. Last version: 1.0.1"]


@pytest.mark.parametrize("submits", [0, 1])
def test_a_session_that_did_not_finish_is_no_episode(tmp_path, example, submits):
    class Failing(Learner):
        def task(self, project, prompt, **kwargs):
            done = super().task(project, prompt, **kwargs)
            if submits:
                raise ReflectionError("timeout", "claude did not finish")
            return done

    source, log = example(1), []
    with pytest.raises(ExperimentError, match="session of episode 1 .*(timeout|never accepted)"):
        start(tmp_path / "trial", source, Failing(begins=1, submits=submits), adding(log))
    with open_experiment(tmp_path / "trial", example=source, runtime=Learner()) as experiment:
        assert experiment.episodes() == [] and log == []


def reflections_in(folder):
    with Sessions(folder / "index" / "learning.sqlite") as index:
        return sorted(match.reflection["id"] for match in index.query("select:reflection"))


def test_a_stopped_session_starts_again_with_the_same_version(tmp_path, example):
    source, folder, log = example(3), tmp_path / "trial", []
    whole = start(tmp_path / "whole", source, Worker(log), adding(log))
    log.clear()
    curator = adding(log)
    worker = Worker(log, stops={2: ReflectionError("runtime_failed", "claude failed: exit 1"),
                                3: ReflectionError("timeout", "claude did not finish within 60s"),
                                4: ReflectionError("incomplete", "Claude turn failed: usage limit reached")})
    for why in ("claude failed", "did not finish", "usage limit reached"):
        with pytest.raises(ExperimentError, match=f"session of episode 2 .*{why}.*same command continues"):
            start(folder, source, worker, curator)
    learned = start(folder, source, worker, curator)
    assert learned.finished and learned.versions == whole.versions == ["1.0.1", "1.0.2", "1.0.3"]
    assert [(episode.number, episode.task, episode.used, episode.made) for episode in learned.episodes] == [
        (episode.number, episode.task, episode.used, episode.made) for episode in whole.episodes]
    assert log == ["session", "curator", "session", "session", "session", "session", "curator", "session", "curator"]
    assert len(set(worker.rules[1:5])) == 1 and "Lesson 1." in worker.rules[1]
    assert sorted(path.name for path in (folder / "learning").iterdir()) == [
        "episode-01", "episode-02", "episode-02.aside-1", "episode-02.aside-2", "episode-02.aside-3", "episode-03"]
    assert reflections_in(folder) == sorted(found.id for episode in learned.episodes for found in episode.reflections)


def test_a_failed_reflection_repeats_the_session_and_imports_nothing_of_it(tmp_path, example):
    source, folder, log = example(2), tmp_path / "trial", []
    worker, curator = Worker(log, abandons={2}), adding(log)
    with pytest.raises(ExperimentError, match="session of episode 2 .*never accepted.*same command cont") as stopped:
        start(folder, source, worker, curator)
    accepted, abandoned = worker.markers
    assert abandoned in str(stopped.value) and accepted not in str(stopped.value)
    learned = start(folder, source, worker, curator)
    assert learned.finished and [episode.used for episode in learned.episodes] == ["1.0.0", "1.0.1"]
    assert (folder / "learning" / "episode-02.aside-1" / "run.json").is_file()
    (first,), (second,) = (episode.reflections for episode in learned.episodes)
    assert reflections_in(folder) == sorted([first.id, second.id])
    with Sessions(folder / "index" / "learning.sqlite") as index:
        assert sorted(session.id for session in index.list()) == ["s1", "s3"]  # s2 is the one set aside.


def summary(learned):
    return learned.versions, [(episode.task, episode.used, episode.result, episode.made, episode.reason)
                              for episode in learned.episodes]


def failing_once(log, error=None):
    """``adding``, but the second curation fails: with ``error``, or by ending without a result."""
    curator = adding(log)
    whole = curator.script

    def script(root, tool):
        if log.count("curator") != 1 or "failed curator" in log:
            return whole(root, tool)
        log.append("failed curator")
        if error is not None:
            raise error

    curator.script = script
    return curator


@pytest.mark.parametrize("error, why", [
    (None, "without calling finish"),
    (ReflectionError("incomplete", "Claude turn failed: usage limit reached"), "usage limit reached"),
    (LimitReached("credit limit reached"), "credit limit reached")])
def test_a_failed_evolution_runs_again_without_a_session(tmp_path, example, error, why):
    source, folder, log = example(4), tmp_path / "trial", []
    whole = start(tmp_path / "whole", source, Worker([]), adding([]), evolve_every=2)
    worker, curator = Worker(log), failing_once(log, error)
    with pytest.raises(ExperimentError, match=f"evolution of group 2: .*{why}.*same command continues"):
        start(folder, source, worker, curator, evolve_every=2)
    assert log == ["session", "session", "curator", "session", "session", "failed curator"]
    learned = start(folder, source, worker, curator)
    assert log[6:] == ["curator"] and learned.finished and summary(learned) == summary(whole)


def stop(monkeypatch, module, name, after=False):
    """Stop the command where it calls ``module.name``, or once that has returned."""
    whole = getattr(module, name)

    def stopped(*args, **kwargs):
        if after:
            whole(*args, **kwargs)
        raise KeyboardInterrupt

    monkeypatch.setattr(module, name, stopped)


@pytest.mark.parametrize("name, after", [("commit_journal", False), ("_finish_round", False), ("_finish_round", True)])
def test_a_stop_before_the_proposal_is_open_loses_no_version(tmp_path, example, monkeypatch, name, after):
    source, folder, log = example(2), tmp_path / "trial", []
    whole = start(tmp_path / "whole", source, Worker([]), adding([]))
    worker, curator = Worker(log), adding(log)
    with monkeypatch.context() as patched, pytest.raises(KeyboardInterrupt):
        stop(patched, honed.evolve.round, name, after)  # The outcome is written, the proposal not checked out.
        start(folder, source, worker, curator)
    assert json.loads((folder / "evolution" / "group-01.json").read_text())["kind"] == "candidate"
    assert summary(start(folder, source, worker, curator)) == summary(whole)
    assert log.count("session") == 2


@pytest.fixture
def left_open(tmp_path, example, monkeypatch):
    """An experiment of two tasks stopped with its first proposal open: its folder, how to go on, and the log."""
    source, folder, log = example(2), tmp_path / "trial", []
    worker, curator = Worker(log), adding(log)
    with monkeypatch.context() as patched, pytest.raises(KeyboardInterrupt):
        stop(patched, honed.evolve, "apply")
        start(folder, source, worker, curator)
    return folder, lambda: start(folder, source, worker, curator), log


def refused_by_hand(folder, go_on, log):
    """Going on is refused with what to do by hand, and runs and records nothing. Returns the ways to go on, each with
    its commands."""
    before, steps = list(log), (folder / "steps.jsonl").read_text()
    with pytest.raises(ExperimentError, match="evolution of group 1: ") as refused:
        go_on()
    assert log == before and (folder / "steps.jsonl").read_text() == steps
    lines = [line.strip().split(": ", 1) for line in str(refused.value).splitlines()[1:]]
    return {way: re.findall("`([^`]+)`", commands) for way, commands in lines}


def carry_out(folder, commands, monkeypatch):
    """Run the commands in the experiment's project, as a person would."""
    with monkeypatch.context() as patched:
        patched.chdir(folder / "project")
        for command in commands:
            program, *arguments = shlex.split(command)
            if program == "honed":
                done = CliRunner().invoke(honed_command, arguments)
                assert done.exit_code == 0, done.output
            else:
                subprocess.run([program, *arguments], check=True, capture_output=True)


def stop_in_release(folder, monkeypatch):
    """Apply the open proposal, stopped once its release has a commit and a branch, but ``main`` has not moved."""
    with monkeypatch.context() as patched, pytest.raises(KeyboardInterrupt):
        stop(patched, AgentConfig, "release", after=True)
        honed.evolve.apply(folder / "project")


def workspace_git(folder, *arguments):
    subprocess.run(["git", "-C", folder / "project" / ".honed" / "workspace", *arguments], check=True,
                   capture_output=True)


RELEASED = ["1.0.1", "1.0.2"]  # What both episodes made, when the first proposal was released.
DROPPED = [None, "1.0.1"]  # When it was dropped: the second proposal gets the same number.


def finishes(learned, made, log, curations):
    """Learning finished with these versions made, one session per task and this many curations in all."""
    assert learned.finished and [episode.made for episode in learned.episodes] == made
    assert learned.versions == [version for version in made if version is not None]
    assert (log.count("session"), log.count("curator")) == (2, curations)


@pytest.mark.parametrize(("way", "made"), [("to release it", RELEASED), ("to drop it", DROPPED)])
@pytest.mark.parametrize("stopped", ["before", "while its files are written", "before its branch", "before main moves"])
def test_an_open_proposal_is_finished_by_hand_first(left_open, monkeypatch, stopped, way, made):
    folder, go_on, log = left_open
    if stopped == "while its files are written":
        workspace = folder / "project" / ".honed" / "workspace"
        (workspace / "agent.json").write_text((workspace / "agent.json").read_text().replace("1.0.0", "1.0.1"))
        (workspace / "RATINGS.md").write_text("Half an outline.\n")
    elif stopped != "before":
        stop_in_release(folder, monkeypatch)
        if stopped == "before its branch":
            workspace_git(folder, "branch", "-D", "release/1.0.1")
    ways = refused_by_hand(*left_open)
    assert list(ways) == ["to release it", "to drop it"]
    carry_out(folder, ways[way], monkeypatch)
    finishes(go_on(), made, log, 2)


def test_a_release_left_by_a_discarded_proposal_is_removed_by_hand_first(left_open, monkeypatch):
    folder, go_on, log = left_open
    stop_in_release(folder, monkeypatch)
    honed.evolve.discard(folder / "project")
    ways = refused_by_hand(*left_open)
    assert list(ways) == ["to remove it"]
    carry_out(folder, ways["to remove it"], monkeypatch)
    finishes(go_on(), DROPPED, log, 2)


def test_a_release_stopped_just_before_main_moved_is_removed_by_hand_and_made_again(left_open, monkeypatch):
    folder, go_on, log = left_open
    stop_in_release(folder, monkeypatch)
    workspace_git(folder, "checkout", "-q", "main")
    carry_out(folder, refused_by_hand(*left_open)["to remove it"], monkeypatch)
    finishes(go_on(), RELEASED, log, 3)  # The proposal was never dropped, so its group is curated again.


def test_a_release_that_was_not_installed_is_installed(left_open, monkeypatch):
    folder, go_on, log = left_open
    with monkeypatch.context() as patched, pytest.raises(KeyboardInterrupt):
        stop(patched, AgentConfig, "install")  # The workspace has the release, the project not yet.
        honed.evolve.apply(folder / "project")
    assert "Lesson 1." not in (folder / "project" / "CLAUDE.md").read_text()
    finishes(go_on(), RELEASED, log, 2)
    assert "Lesson 1." in (folder / "project" / "CLAUDE.md").read_text()


def test_uncommitted_changes_in_the_workspace_are_undone_by_hand_first(left_open, monkeypatch):
    folder, go_on, log = left_open
    honed.evolve.discard(folder / "project")
    workspace = folder / "project" / ".honed" / "workspace"
    (workspace / "context" / "CLAUDE.md").write_text("Half a change.\n")
    (workspace / "context" / "new.md").write_text("Another.\n")
    ways = refused_by_hand(*left_open)
    assert list(ways) == ["to undo them"]
    carry_out(folder, ways["to undo them"], monkeypatch)
    finishes(go_on(), DROPPED, log, 2)


def test_a_proposal_applied_by_hand_is_the_version_made(left_open):
    folder, go_on, log = left_open
    assert honed.evolve.apply(folder / "project").version == "1.0.1"
    learned = go_on()
    assert log == ["session", "curator", "session", "curator"]  # The last two are the second episode's.
    assert learned.finished and learned.versions == ["1.0.1", "1.0.2"]
    assert [(episode.used, episode.made, episode.reason) for episode in learned.episodes] == [
        ("1.0.0", "1.0.1", None), ("1.0.1", "1.0.2", None)]


def test_a_proposal_discarded_by_hand_makes_no_version(left_open):
    folder, go_on, log = left_open
    honed.evolve.discard(folder / "project")
    learned = go_on()
    assert log == ["session", "curator", "session", "curator"]
    assert [(episode.used, episode.made, episode.reason) for episode in learned.episodes] == [
        ("1.0.0", None, "the proposal was not applied (discarded by hand)"), ("1.0.0", "1.0.1", None)]


def test_an_outcome_without_a_proposal_is_recorded_without_a_second_curation(tmp_path, example, monkeypatch):
    source, folder, log = example(1), tmp_path / "trial", []

    def keep(root, tool):
        log.append("curator")
        tool("finish", summary="The rules helped.")

    worker, curator = Worker(log), ScriptedCurator(keep)
    with monkeypatch.context() as patched, pytest.raises(KeyboardInterrupt):
        stop(patched, honed.evolve.round, "_finish_round", after=True)
        start(folder, source, worker, curator)
    (episode,) = start(folder, source, worker, curator).episodes
    assert (episode.made, episode.reason, log) == (None, "The rules helped.", ["session", "curator"])


def test_by_default_claude_code_works_and_curates_in_the_benchmarks_image(tmp_path, example, monkeypatch):
    log, used = [], []
    worker, curator = Worker(log), adding(log)
    monkeypatch.setenv("HONED_BENCHMARK_IMAGE", "my-image")
    monkeypatch.setenv("HONED_BENCHMARK_ENV", "/Users/alice/claude.env")
    monkeypatch.setattr(Docker, "image_id", lambda self: "sha256:box")

    def seen(name, result):
        def call(self, *args, **kwargs):
            used.append((name, self.model, self.timeout, self.sandbox))
            return result(*args, **kwargs)
        return call

    monkeypatch.setattr(ClaudeRuntime, "version", seen("version", lambda: "2.1.0"))
    monkeypatch.setattr(ClaudeRuntime, "task", seen("task", worker.task))
    monkeypatch.setattr(ClaudeRuntime, "conversation", seen("curate", curator.conversation))
    source, box = example(1), Docker("my-image", env_file="/Users/alice/claude.env")
    learn(tmp_path / "trial", example=source, model="m", seed_config="bare", timeout=60)
    assert [call for call in used if call[0] != "version"] == [("task", "m", 60, box), ("curate", "m", 1800, box)]
    used.clear()
    assert learn(tmp_path / "trial", example=source).finished  # The stored model and time limit.
    assert used == [("version", "m", 60, box)]
