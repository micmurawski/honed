"""An experiment's folder and its settings.

``experiment.json`` holds the settings, written at the first start. Later commands keep them: an option left out means
its stored value, and one given with another value is refused. ``steps.jsonl`` lists the steps already finished.
"""

from __future__ import annotations

import fcntl
import hashlib
import inspect
import json
import os
import random
import tomllib
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any

from honed.benchmark import Suite
from honed.evolve.setup import WORKSPACE, honed_version
from honed.evolve.strategy import BASES, base_of, defined_names, load_script
from honed.harnesses import Harness
from honed.reflection.runtimes import Runtime
from honed.resources import AgentConfig
from honed.resources.git import _git, agent_at
from honed.sandbox import UNKNOWN
from honed.sessions.sessions import INDEX_VARIABLE

if TYPE_CHECKING:
    from .learn import Episode

SETTINGS = "experiment.json"
STEPS = "steps.jsonl"
LOCK = ".lock"
RECIPE = "recipe.py"  # The experiment's copy of the script that chooses what a group curates from.
HOOKS = ("choose_episodes", "choose_reflections")
IGNORED = ("propose", "loop", "choose_runs", "choose_sessions")  # What a recipe may define that no experiment calls.
BENCHMARK = Path("project/benchmarks/lab")  # In the example's folder.
LEARNING_SPLIT = "dev"
TEST_SPLIT = "test"
MAIN = "main"  # The workspace's branch that holds the installed version.
HARNESS: Harness = "claude"  # The only one the example, its image and its in-session reflection are made for.
# What an option left out at the first start means. ``tasks``: the size of the split.
DEFAULTS: dict[str, Any] = {"tasks": None, "evolve_every": 1, "seed": 0, "seed_config": "lab-parity", "timeout": 3600,
                            "recipe": None}


class ExperimentError(RuntimeError):
    """An experiment that cannot start or go on as asked."""


@dataclass(frozen=True)
class Settings:
    """What an experiment was started with."""

    model: str
    seed: int
    tasks: int  # How many tasks of the learning split, in the drawn order.
    evolve_every: int  # Episodes per evolution.
    seed_config: str  # The starting configuration.
    image: str  # The local image's ID.
    timeout: float  # Seconds per task.
    harness_version: str
    lab_commit: str  # A hash of the benchmark when no commit pins it.
    split: str  # The fingerprint of every split: learning reads one, testing another.
    name: str
    honed: str  # Recorded, never compared.
    recipe: str | None = None  # The hash of the script in RECIPE; None without one, as in older experiments.


@dataclass(frozen=True)
class Experiment:
    """An open experiment: its folder, its settings and its benchmark."""

    folder: Path
    settings: Settings
    suite: Suite

    @property
    def project(self) -> Path:
        """The git repository with the configuration as installed, and its evolution workspace."""
        return self.folder / "project"

    @property
    def index(self) -> Path:
        """The session index of the experiment's sessions and reflections."""
        return self.folder / "index" / "learning.sqlite"

    @property
    def learning(self) -> Path:
        """The learning runs, one folder per episode."""
        return self.folder / "learning"

    @property
    def tests(self) -> Path:
        """The test runs, one folder per task and version."""
        return self.folder / "tests"

    def _version_at(self, commit: str) -> AgentConfig:
        agent = agent_at(self.project / WORKSPACE, commit)
        assert agent is not None  # Every commit of a workspace holds its configuration.
        return agent

    def first(self) -> AgentConfig:
        """The first version, 1.0.0: the starting configuration, as the workspace's first commit holds it."""
        first = _git(self.project / WORKSPACE, "rev-list", "--max-parents=0", MAIN).decode().strip()
        return self._version_at(first)

    def release(self) -> AgentConfig:
        """The installed version: what the workspace's ``main`` holds, also while a proposal is open."""
        return self._version_at(MAIN)

    def recipe(self) -> ModuleType | None:
        """The script that chooses what each group curates from, or None. A copy that was edited is refused."""
        if self.settings.recipe is None:
            return None
        path = self.folder / RECIPE
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != self.settings.recipe:
            raise ExperimentError(f"recipe: {path} is not the script the experiment was started with")
        return load_script(path)

    def steps(self) -> list[dict[str, Any]]:
        """The finished steps, oldest first."""
        path = self.folder / STEPS
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

    def episodes(self) -> list[Episode]:
        """The episodes whose session is finished, in order."""
        from .learn import read_episodes

        return read_episodes(self)

    def finish_step(self, step: dict[str, Any]) -> None:
        """Record ``step`` as finished: call it only when the step's results are on disk."""
        path = self.folder / STEPS
        before = path.read_text(encoding="utf-8") if path.is_file() else ""
        _write(path, before + json.dumps(step) + "\n")


def _write(path: Path, text: str) -> None:
    """Replace the file as a whole, so a stop never leaves half of it."""
    partial = path.with_name(path.name + ".partial")
    partial.write_text(text, encoding="utf-8")
    partial.replace(path)


def stored_settings(folder: Path) -> Settings | None:
    """The settings of the experiment in ``folder``, or None when it has none yet."""
    path = Path(folder) / SETTINGS
    return Settings(**json.loads(path.read_text(encoding="utf-8"))) if path.is_file() else None


def _of_runtime(runtime: Runtime) -> dict[str, str]:
    """The settings the runtime decides, each asked once: with Docker, the version takes a container."""
    if runtime.harness != HARNESS:
        raise ExperimentError(f"harness: {runtime.harness} given; an experiment runs only with Claude Code")
    image, version = runtime.sandbox.image_id(), runtime.version()
    if image is None:
        raise ExperimentError("image: the runtime has none; an experiment runs its tasks in a sandbox with an image")
    for name, value in (("image", image), ("harness_version", version)):
        if value == UNKNOWN:
            raise ExperimentError(f"{name}: honed cannot tell it for this runtime ({runtime.sandbox.describe()}), so "
                                  "its runs could not be compared")
    return {"image": image, "harness_version": version}


def check_runtime(runtime: Runtime) -> None:
    """Refuse a harness other than Claude Code, and an image or harness version that is not known: such runs could not
    be compared."""
    _of_runtime(runtime)


def _ids(suite: Suite, split: str) -> list[str]:
    if suite.split is None or split not in suite.split.splits:
        raise ExperimentError(f"the benchmark {suite.name} has no split {split!r}")
    return suite.split.splits[split]


def drawn_order(suite: Suite, split: str, seed: int) -> list[str]:
    """The ids of ``split``'s tasks, shuffled by ``seed``."""
    order = list(_ids(suite, split))
    random.Random(seed).shuffle(order)
    return order


def _of_suite(suite: Suite) -> dict[str, str]:
    """The settings the benchmark decides."""
    split = suite.split
    prints = [f"{name}={split.fingerprint(name)}" for name in sorted(split.splits)] if split is not None else []
    return {"lab_commit": suite.manifest.source.commit or suite.all().provenance.source, "split": " ".join(prints)}


def _first_settings(folder: Path, suite: Suite, options: Mapping[str, Any], found: Mapping[str, str]) -> Settings:
    size = len(_ids(suite, LEARNING_SPLIT))
    chosen: dict[str, Any] = {**DEFAULTS, "tasks": size, "arm": folder.name, **options, **found}
    if not chosen.get("model"):
        raise ExperimentError("model: name one to start an experiment")
    if not 1 <= chosen["tasks"] <= size:
        raise ExperimentError(f"tasks: {chosen['tasks']} given; it must be from 1 to {size}, the size of the "
                              f"{LEARNING_SPLIT} split")
    for name in ("evolve_every", "timeout"):
        if chosen[name] <= 0:
            raise ExperimentError(f"{name}: {chosen[name]} given; it must be more than 0")
    return Settings(name=chosen.pop("arm"), honed=honed_version(), **chosen)


def _check_same(settings: Settings, options: Mapping[str, Any], found: Mapping[str, str]) -> None:
    """Refuse values other than the stored ones, naming each setting."""
    differ = []
    for name, value in {**options, **found}.items():
        stored = getattr(settings, "name" if name == "arm" else name)
        if stored != value:
            differ.append(f"{name} is {stored!r}, not {value!r}")
    if differ:
        raise ExperimentError(f"the experiment has other settings: {'; '.join(differ)}. It was started with honed "
                              f"{settings.honed} and keeps the settings of its first start")


def _check_outside_honed(folder: Path) -> None:
    """Refuse a folder inside a git checkout of honed, where the benchmark's texts could be committed by accident."""
    for parent in (folder, *folder.parents):
        project = parent / "pyproject.toml"
        # In a worktree ``.git`` is a file.
        if not ((parent / ".git").exists() and (parent / "honed").is_dir() and project.is_file()):
            continue
        if tomllib.loads(project.read_text(encoding="utf-8")).get("project", {}).get("name") == "honed":
            raise ExperimentError(f"{folder} is inside honed's own repository ({parent}), where the benchmark's texts "
                                  "could be committed by accident: choose a folder outside it")


@contextmanager
def _locked(folder: Path) -> Iterator[None]:
    """Hold the folder's lock, or refuse when another command holds it. A command that ends in any way frees it."""
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / LOCK).open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ExperimentError(f"another command is working on {folder}") from None
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


@contextmanager
def _using_index(index: Path) -> Iterator[None]:
    """Make ``index`` this process's session index, so the user's own is never opened."""
    before = os.environ.get(INDEX_VARIABLE)
    os.environ[INDEX_VARIABLE] = str(index)
    try:
        yield
    finally:
        if before is None:
            os.environ.pop(INDEX_VARIABLE, None)
        else:
            os.environ[INDEX_VARIABLE] = before


def _recipe_text(path: Path) -> str:
    """The script at ``path``, which must define one of ``HOOKS``: a misspelled one would change nothing unnoticed. What
    would fail only after sessions are paid for is refused here."""
    if (base := base_of(path)) is not None and base not in BASES:
        raise ExperimentError(f"recipe: {path} has another script as its BASE, which the experiment would not keep")
    module, named = load_script(path), defined_names(path)
    if not named & set(HOOKS):
        raise ExperimentError(f"recipe: {path} defines neither {' nor '.join(HOOKS)}")
    for name, given in (("choose_episodes", "(episodes, group)"), ("choose_reflections", "(evolution, reflections)")):
        if name in named:
            try:
                inspect.signature(getattr(module, name)).bind(None, None)
            except TypeError as error:
                raise ExperimentError(f"recipe: {name} is called as {name}{given}: {error}") from error
    return path.read_text(encoding="utf-8")


@contextmanager
def open_experiment(folder: Path, *, example: Path, runtime: Runtime, given: Mapping[str, Any] = {},
                    create: bool = False) -> Iterator[Experiment]:
    """Open the experiment in ``folder``, on the benchmark in ``example``, to run its tasks with ``runtime``.

    ``given`` holds the options of the command: ``model``, ``arm`` (the experiment's name, by default the folder's)
    and those in ``DEFAULTS``; one that is missing or ``None`` was left out. ``recipe`` is a script's path: the
    experiment keeps a copy and its hash, so another script is refused like any other changed setting.

    With ``create``, a folder without an experiment gets one, whose settings are written once everything is checked,
    the starting configuration for text of the test split included. Then its project is made; one that a stop left
    half-made is made again. While the experiment is open, its session index is this process's, and no other command
    can open it. A folder inside honed's own repository is refused.
    """
    from .project import first_version, is_made, make_project

    folder = Path(folder).resolve()
    _check_outside_honed(folder)
    path = folder / SETTINGS
    if not create and not path.is_file():
        raise ExperimentError(f"no experiment in {folder}")
    options = {name: value for name, value in given.items() if value is not None}
    recipe = _recipe_text(Path(options["recipe"])) if "recipe" in options else None
    if recipe is not None:
        options["recipe"] = hashlib.sha256(recipe.encode()).hexdigest()
    if unknown := sorted(options.keys() - {"model", "arm", *DEFAULTS}):
        raise ExperimentError(f"no such setting: {', '.join(unknown)}")
    suite = Suite.load(Path(example) / BENCHMARK)
    found = {**_of_runtime(runtime), **_of_suite(suite)}
    first: AgentConfig | None = None
    if not path.is_file():  # Refuses what cannot start before the folder is made.
        chosen = _first_settings(folder, suite, options, found)
        if (folder / "project").exists():
            raise ExperimentError(f"{folder / 'project'} exists already, but {folder} has no experiment: choose "
                                  "another folder")
        first = first_version(chosen.seed_config, suite, example)
    with _locked(folder):
        settings = stored_settings(folder)  # Another command may have started the experiment meanwhile.
        if settings is not None:
            _check_same(settings, options, found)
            first = None  # That command's starting configuration may be another.
        else:
            settings = _first_settings(folder, suite, options, found)
            if recipe is not None:
                _write(folder / RECIPE, recipe)
            _write(path, json.dumps(asdict(settings), indent=2) + "\n")
        experiment = Experiment(folder, settings, suite)
        if not is_made(experiment.project):
            make_project(experiment.project, first or first_version(settings.seed_config, suite, example))
        with _using_index(experiment.index):
            yield experiment
