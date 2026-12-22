"""A learning session: the agent works on one task with the installed version, and reflects when it sees fit. Nothing
asks it to: the prompt is the task's alone."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from honed.evolve.live import PENDING
from honed.evolve.setup import install_reflect_skill
from honed.reflection.runtimes import Runtime
from honed.resources.git import _git
from honed.sessions.reflections import MARKER
from honed.verification import Run, run_task, setup_record

from .settings import HARNESS, LEARNING_SPLIT, Experiment, ExperimentError


@dataclass(frozen=True)
class Session:
    """A learning run, and what became of its reflections."""

    run: Run
    folder: Path
    failed: tuple[str, ...]  # The markers of reflections begun and not accepted.


def _prepare(project: Path) -> None:
    """Make the run's project a git repository with the reflect skill, as a project that only reflects has it. It gets
    no evolution workspace: the journal holds earlier ratings, which the agent must not see."""
    _git(project, "init", "-q")
    install_reflect_skill(project, [HARNESS])


def _failed(project: Path) -> tuple[str, ...]:
    """The markers still pending in ``project``: an accepted reflection's file is removed."""
    return tuple(sorted(MARKER + path.stem for path in (project / PENDING).glob("*.json")))


def run_session(experiment: Experiment, episode: int, task: str, runtime: Runtime) -> Session:
    """Run ``task`` (an id of the learning split) once with the installed version, as ``episode``'s session, in a new
    folder of the experiment's learning runs. The run's reflections stay in its own index (``index/learning.sqlite``).
    A run that failed has its ``error``; a usage limit raises ``LimitReached``, as ``run_task`` says."""
    evals = experiment.suite.evals(LEARNING_SPLIT)
    case = next((case for case in evals.evals if str(case.id) == task), None)
    if case is None:
        raise ExperimentError(f"no task {task!r} in the {LEARNING_SPLIT} split")
    agent = experiment.release()
    setup = setup_record(agent, evals, runtime, runs=1, experiment=experiment.settings.name)
    folder = experiment.learning / f"episode-{episode:02d}"
    run = run_task(evals, case, agent, runtime, folder, setup=setup, keep_sessions=True, prepare=_prepare,
                   learning_index=True)
    return Session(run, folder, _failed(run.project))
