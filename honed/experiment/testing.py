"""Testing: the first and the last version each run the same held-out tasks once, without the reflect skill and without
learning. The runs are not graded here."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from honed.reflection.runtimes import Runtime
from honed.resources import AgentConfig
from honed.verification import Eval, Run, run_task, setup_record
from honed.verification.record import same_content
from honed.verification.task import check_supported, load_run

from .learn import default_runtime, learned
from .settings import TEST_SPLIT, Experiment, ExperimentError, _write, drawn_order, open_experiment

RUNS = "runs.jsonl"  # In the experiment's ``tests`` folder: one line per finished test run.
Version = Literal["first", "last"]


@dataclass(frozen=True)
class TestRun:
    """A finished test run: a task of the test split, worked on once by the first or the last version."""

    task: str
    version: Version
    folder: Path
    run: Run


@dataclass(frozen=True)
class Tested:
    """What a call of ``run_tests`` came to."""

    tasks: int  # How many tasks were asked for; both versions run each.
    sample: bool  # Whether they are only a part of the split.
    made: int  # The runs this call made.


def test_runs(experiment: Experiment) -> list[TestRun]:
    """The experiment's finished test runs, in the order they finished."""
    path = experiment.tests / RUNS
    if not path.is_file():
        return []
    runs = []
    for line in path.read_text(encoding="utf-8").splitlines():
        data = json.loads(line)
        folder = experiment.tests / data["folder"]
        runs.append(TestRun(data["task"], data["version"], folder, load_run(folder / "run.json")))
    return runs


def _record(experiment: Experiment, case: Eval, version: Version) -> None:
    """List a run as finished: call it only when its folder is complete, and one call at a time."""
    path = experiment.tests / RUNS
    before = path.read_text(encoding="utf-8") if path.is_file() else ""
    line = {"task": str(case.id), "version": version, "folder": f"{case.name}/{version}"}
    _write(path, before + json.dumps(line) + "\n")


def run_tests(folder: Path, *, example: Path, sample: int | None = None, parallel: int = 4,
              runtime: Runtime | None = None, echo: Callable[[str], None] = print) -> Tested:
    """Run the test split's tasks once with the first and once with the last version of the experiment in ``folder``,
    on the benchmark in ``example``, ``parallel`` runs at once. ``sample`` takes only the first tasks of the order
    drawn from the experiment's seed, so a larger sample contains a smaller one.

    By default Claude Code runs, with the experiment's model and time limit, in the image and with the credentials
    ``learn`` uses. ``echo`` is given the progress, line by line."""
    runtime = runtime or default_runtime(folder)
    with open_experiment(folder, example=example, runtime=runtime) as experiment:
        learning = learned(experiment)
        if not learning.finished:
            raise ExperimentError(f"learning is not finished: {len(learning.episodes)} of {experiment.settings.tasks} "
                                  "episodes have a finished session. Finish it before the test")
        first, last = experiment.first(), experiment.release()
        if same_content(first.revision, last.revision):
            raise ExperimentError(f"nothing was learned: the last version, {last.version}, has the content of the "
                                  f"first, {first.version}, so there is nothing to compare")
        order = drawn_order(experiment.suite, TEST_SPLIT, experiment.settings.seed)
        if sample is not None and not 1 <= sample <= len(order):
            raise ExperimentError(f"sample: {sample} given; it must be from 1 to {len(order)}, the size of the "
                                  f"{TEST_SPLIT} split")
        if parallel < 1:
            raise ExperimentError(f"parallel: {parallel} given; it must be at least 1")
        chosen = order[:sample]
        sampled = len(chosen) < len(order)
        evals = experiment.suite.held_out(TEST_SPLIT, agent=last)
        cases = {str(case.id): case for case in evals.evals}
        for task in chosen:  # All of them before the first run, so none is spent on a test that cannot end.
            check_supported(cases[task])
        agents: dict[Version, AgentConfig] = {"first": first, "last": last}
        setups = {version: setup_record(agent, evals, runtime, runs=1, experiment=experiment.settings.name)
                  for version, agent in agents.items()}
        # The versions of a task next to each other, so a change at the provider during the test affects both.
        work = [(task, version) for task in chosen for version in agents]
        label = f"sample of {len(chosen)} of {len(order)} tasks" if sampled else f"all {len(order)} tasks"
        echo(f"test, {label}: versions {first.version} (first) and {last.version} (last), {len(work)} runs")
        lock, done = threading.Lock(), 0

        def one(item: tuple[str, Version]) -> None:
            nonlocal done
            task, version = item
            case = cases[task]
            run = run_task(evals, case, agents[version], runtime, experiment.tests / case.name / version,
                           configuration=version, setup=setups[version], keep_sessions=True)
            with lock:
                _record(experiment, case, version)
                done += 1
                echo(f"{'sample, ' if sampled else ''}run {done}/{len(work)}: {task}, {version} version"
                     + (f": {run.error}" if run.error is not None else ""))

        with ThreadPoolExecutor(parallel) as pool:
            for _ in pool.map(one, work):  # A run that raises keeps those not started yet from starting.
                pass
        echo(f"the test is finished, {label}: {done} runs made")
        return Tested(len(chosen), sampled, done)
