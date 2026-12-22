"""Learning from end to end: every task in order, each in a new session, and an evolution after each group. A scripted
learner and a scripted curator call the real tools, without a model call."""

import json

import pytest

from honed.curation import Curator
from honed.experiment.learn import learn
from honed.experiment.settings import ExperimentError, drawn_order, open_experiment
from honed.reflection import ReflectionError
from honed.reflection.runtimes import ClaudeRuntime
from honed.sandbox import Docker
from honed.sessions import Sessions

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
