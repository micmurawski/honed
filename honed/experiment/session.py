"""A learning session: the agent works on one task with the installed version, and reflects when it sees fit. Nothing
asks it to: the prompt is the task's alone."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from honed.evolve.defaults import SCHEMA
from honed.evolve.live import PENDING
from honed.evolve.setup import install_reflect_skill
from honed.reflection import Reflection
from honed.reflection.runtimes import Runtime
from honed.resources import AgentConfig
from honed.resources.git import _git
from honed.sessions import Sessions
from honed.sessions.query import quoted
from honed.sessions.reflections import MARKER
from honed.verification import Run, run_task, setup_record
from honed.verification.record import same_content

from .settings import HARNESS, LEARNING_SPLIT, Experiment, ExperimentError

RUN_INDEX = Path("index/learning.sqlite")  # In a learning run's folder.


@dataclass(frozen=True)
class Session:
    """A learning run, and what became of its reflections."""

    run: Run
    folder: Path
    failed: tuple[str, ...]  # The markers of reflections begun and not accepted.


@dataclass(frozen=True)
class EpisodeReflection:
    """A reflection of an episode's session, in the experiment's index."""

    id: str
    trigger: str | None
    revision: str
    judged: Literal["this", "other"]  # The version the episode used, or content the agent had edited.


def _prepare(project: Path) -> None:
    """Make the run's project a git repository with the reflect skill, as a project that only reflects has it. It gets
    no evolution workspace: the journal holds earlier ratings, which the agent must not see."""
    _git(project, "init", "-q")
    install_reflect_skill(project, [HARNESS])


def _failed(project: Path) -> tuple[str, ...]:
    """The markers still pending in ``project``: an accepted reflection's file is removed."""
    return tuple(sorted(MARKER + path.stem for path in (project / PENDING).glob("*.json")))


def _run_folder(experiment: Experiment, episode: int) -> Path:
    return experiment.learning / f"episode-{episode:02d}"


def set_aside(experiment: Experiment, episode: int) -> None:
    """Rename the folder of ``episode``'s run, if there is one, to ``episode-NN.aside-K``, with the first free K from
    1: the run is kept, and never counted."""
    folder = _run_folder(experiment, episode)
    if not folder.exists():
        return
    count = 1
    while (aside := folder.with_name(f"{folder.name}.aside-{count}")).exists():
        count += 1
    folder.rename(aside)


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
    folder = _run_folder(experiment, episode)
    run = run_task(evals, case, agent, runtime, folder, setup=setup, keep_sessions=True, prepare=_prepare,
                   learning_index=True)
    return Session(run, folder, _failed(run.project))


def _reflections_of(session: Session) -> list[dict[str, Any]]:
    """The reflections (``Reflection.to_dict()``) in the run's own index, oldest first."""
    path = session.folder / RUN_INDEX
    if not path.is_file():  # The agent never reflected.
        return []
    with Sessions(path) as index:
        kept = [match.reflection["data"] for match in index.query("select:reflection") if match.reflection is not None]
    return sorted(kept, key=lambda data: (data["at"], data["id"]))


def import_session(experiment: Experiment, session: Session, used: AgentConfig) -> list[EpisodeReflection]:
    """Copy a finished session and its reflections from its run into the experiment's index, and return the
    reflections, oldest first. ``used`` is the version the run had installed: a reflection on the same content gets
    its full revision, one on other content keeps the revision it has. Importing a session again adds nothing."""
    imported = []
    with Sessions(experiment.index) as index:
        if session.run.store is not None:
            index.add_harness_store(HARNESS, session.run.project, home=session.run.store)
        for data in _reflections_of(session):
            this = same_content(data["revision"], used.revision)
            revision = used.revision if this else data["revision"]
            index.add_reflection({**data, "revision": revision})
            imported.append(EpisodeReflection(data["id"], data.get("trigger"), revision, "this" if this else "other"))
    return imported


def curatable(experiment: Experiment, ids: Sequence[str]) -> list[Reflection]:
    """Those of the imported reflections ``ids`` that judged the installed version, in that order. The others' citations
    are of other lines, so they are left out."""
    revision = experiment.release().revision
    with Sessions(experiment.index) as index:
        found = {match.reflection["id"]: match.reflection["data"]
                 for match in index.query(f"select:reflection revision:{quoted(revision)}")
                 if match.reflection is not None}
    return [Reflection.from_dict(found[id], SCHEMA) for id in ids if id in found]
