"""An experiment's folder and its settings.

``experiment.json`` holds the settings, written at the first start. Later commands keep them: an option left out means
its stored value, and one given with another value is refused. ``steps.jsonl`` lists the steps already finished.
"""

from __future__ import annotations

import json
import os
import random
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from honed.benchmark import Suite
from honed.evolve.setup import honed_version
from honed.reflection.runtimes import Runtime
from honed.sandbox import UNKNOWN
from honed.sessions.sessions import INDEX_VARIABLE

SETTINGS = "experiment.json"
STEPS = "steps.jsonl"
BENCHMARK = Path("project/benchmarks/lab")  # In the example's folder.
LEARNING_SPLIT = "dev"
# What an option left out at the first start means. ``tasks``: the size of the split.
DEFAULTS: dict[str, Any] = {"tasks": None, "evolve_every": 1, "seed": 0, "seed_config": "lab-parity", "timeout": 3600}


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

    def steps(self) -> list[dict[str, Any]]:
        """The finished steps, oldest first."""
        path = self.folder / STEPS
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]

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


def _of_runtime(runtime: Runtime) -> dict[str, str]:
    """The settings the runtime decides, each asked once: with Docker, the version takes a container."""
    image, version = runtime.sandbox.image_id(), runtime.version()
    if image is None:
        raise ExperimentError("image: the runtime has none; an experiment runs its tasks in a sandbox with an image")
    for name, value in (("image", image), ("harness_version", version)):
        if value == UNKNOWN:
            raise ExperimentError(f"{name}: honed cannot tell it for this runtime ({runtime.sandbox.describe()}), so "
                                  "its runs could not be compared")
    return {"image": image, "harness_version": version}


def check_runtime(runtime: Runtime) -> None:
    """Refuse a runtime whose image or harness version is not known: its runs could not be compared."""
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


@contextmanager
def open_experiment(folder: Path, *, example: Path, runtime: Runtime, given: Mapping[str, Any] = {},
                    create: bool = False) -> Iterator[Experiment]:
    """Open the experiment in ``folder``, on the benchmark in ``example``, to run its tasks with ``runtime``.

    ``given`` holds the options of the command: ``model``, ``arm`` (the experiment's name, by default the folder's)
    and those in ``DEFAULTS``; one that is missing or ``None`` was left out. With ``create``, a folder without an
    experiment gets one, whose settings are written once everything is checked. While the experiment is open, its
    session index is this process's.
    """
    folder = Path(folder).resolve()
    path = folder / SETTINGS
    if not create and not path.is_file():
        raise ExperimentError(f"no experiment in {folder}")
    options = {name: value for name, value in given.items() if value is not None}
    if unknown := sorted(options.keys() - {"model", "arm", *DEFAULTS}):
        raise ExperimentError(f"no such setting: {', '.join(unknown)}")
    suite = Suite.load(Path(example) / BENCHMARK)
    found = {**_of_runtime(runtime), **_of_suite(suite)}
    if path.is_file():
        settings = Settings(**json.loads(path.read_text(encoding="utf-8")))
        _check_same(settings, options, found)
    else:
        settings = _first_settings(folder, suite, options, found)
        folder.mkdir(parents=True, exist_ok=True)
        _write(path, json.dumps(asdict(settings), indent=2) + "\n")
    experiment = Experiment(folder, settings, suite)
    with _using_index(experiment.index):
        yield experiment
