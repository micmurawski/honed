"""Learning: one episode per task, in the drawn order, and an evolution after every ``evolve_every`` of them. No score
is involved: nothing here grades a run."""

from __future__ import annotations

import os
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass
from pathlib import Path

from honed.curation import BaseCurator, Curator
from honed.evolve.strategy import defined_names
from honed.reflection.runtimes import ClaudeRuntime, Runtime
from honed.sandbox import Docker
from honed.verification.task import LimitReached

from .evolution import evolve_group, install_release, settled, unfinished
from .session import EpisodeReflection, import_session, run_session, set_aside
from .settings import (
    DEFAULTS,
    HARNESS,
    HOOKS,
    IGNORED,
    LEARNING_SPLIT,
    RECIPE,
    Experiment,
    ExperimentError,
    drawn_order,
    open_experiment,
    stored_settings,
)

FINISHED = "finished"  # A session's result.


@dataclass(frozen=True)
class Episode:
    """A task, the session that worked on it, and the evolution that followed."""

    number: int  # From 1.
    task: str
    used: str  # The version installed in the session's project.
    result: str  # How the session ended.
    reflections: tuple[EpisodeReflection, ...]
    made: str | None  # The version its group's evolution released, on the group's last episode.
    reason: str | None  # Why it made none. None too while the evolution is still to come.


@dataclass(frozen=True)
class Learned:
    """What learning came to."""

    finished: bool
    episodes: list[Episode]
    versions: list[str]  # The versions made, oldest first, without the starting one.


def _group(experiment: Experiment, episode: int) -> tuple[int, int]:
    """The group ``episode`` is in, and that group's last episode."""
    every = experiment.settings.evolve_every
    group = (episode - 1) // every + 1
    return group, min(group * every, experiment.settings.tasks)


def read_episodes(experiment: Experiment) -> list[Episode]:
    """The episodes whose session is finished, from the experiment's steps."""
    steps = experiment.steps()
    evolutions = {step["group"]: step for step in steps if step["step"] == "evolution"}
    episodes = []
    for step in steps:
        if step["step"] != "session":
            continue
        number = step["episode"]
        group, last = _group(experiment, number)
        if number == last:
            evolution = evolutions.get(group, {})
            made, reason = evolution.get("made"), evolution.get("reason")
        else:
            made, reason = None, f"its group evolves after episode {last}"
        reflections = tuple(EpisodeReflection(**found) for found in step["reflections"])
        episodes.append(Episode(number, step["task"], step["used"], step["result"], reflections, made, reason))
    return episodes


def learned(experiment: Experiment) -> Learned:
    """What learning has come to so far. It is finished once the last group's evolution is."""
    evolutions = [step for step in experiment.steps() if step["step"] == "evolution"]
    last, _ = _group(experiment, experiment.settings.tasks)
    return Learned(any(step["group"] == last for step in evolutions), experiment.episodes(),
                   [step["made"] for step in evolutions if step["made"] is not None])


def _stopped(number: int, task: str, why: str) -> ExperimentError:
    return ExperimentError(f"session of episode {number} ({task}): {why}. The same command continues: it starts this "
                           "task again from the beginning, with the same version")


def _session(experiment: Experiment, number: int, task: str, runtime: Runtime, echo: Callable[[str], None]) -> None:
    set_aside(experiment, number)  # Its session is not recorded, so a run that is there was stopped.
    used = experiment.release()
    echo(f"episode {number}/{experiment.settings.tasks}: {task}, with version {used.version}")
    try:
        session = run_session(experiment, number, task, runtime)
    except LimitReached as exc:
        raise _stopped(number, task, str(exc)) from exc
    if session.run.error is not None or session.failed:  # Never counted as an episode.
        raise _stopped(number, task, session.run.error
                       or f"reflection begun and never accepted: {', '.join(session.failed)}")
    reflections = import_session(experiment, session, used)
    echo(f"  {len(reflections) or 'no'} reflection{'' if len(reflections) == 1 else 's'}")
    experiment.finish_step({"step": "session", "episode": number, "task": task, "used": used.version,
                            "result": FINISHED, "reflections": [asdict(found) for found in reflections]})


def _reflections(episodes: Iterable[Episode]) -> list[str]:
    return list(dict.fromkeys(found.id for episode in episodes for found in episode.reflections))


def _evolution(experiment: Experiment, group: int, curator: BaseCurator, echo: Callable[[str], None]) -> None:
    if left := unfinished(experiment):
        ways = "".join(f"\n  {way}: {', '.join(f'`{command}`' for command in commands)}"
                       for way, commands in left.ways.items())
        raise ExperimentError(f"evolution of group {group}: {left.what}. In {experiment.project}, run these commands "
                              f"in order{' (choose one line)' if len(left.ways) > 1 else ''}, then the same command "
                              f"again:{ways}")
    if (installed := install_release(experiment)) is not None:
        echo(f"  installed version {installed}, whose release had stopped before that")
    before = experiment.episodes()
    episodes = [episode for episode in before if _group(experiment, episode.number)[0] == group]
    done = settled(experiment, group, episodes[-1].used)
    chosen: list[int] | None = None
    if done is None:
        try:
            recipe, picked = experiment.recipe(), episodes
            if recipe is not None and hasattr(recipe, "choose_episodes"):
                picked = list(recipe.choose_episodes(before, episodes))
                chosen = [episode.number for episode in picked]
                echo(f"  chosen to curate from: episodes {', '.join(map(str, chosen)) or 'none'}")
            outcome = evolve_group(experiment, group, _reflections(episodes), curator,
                                   curate_from=_reflections(picked), choose=getattr(recipe, "choose_reflections", None))
        except Exception as exc:  # Whatever a curator raises.
            raise ExperimentError(f"evolution of group {group}: {exc}. The same command continues: it goes on with "
                                  "this evolution, and repeats no session") from exc
        done = outcome.version, outcome.reason
    made, reason = done
    echo(f"  released version {made}" if made else f"  no new version: {reason}")
    experiment.finish_step({"step": "evolution", "group": group, "made": made, "reason": reason,
                            **({} if chosen is None else {"chosen": chosen})})


def _sandbox() -> Docker:
    return Docker(os.environ.get("HONED_BENCHMARK_IMAGE", "honed-legal"),
                  env_file=os.environ.get("HONED_BENCHMARK_ENV", "~/.config/honed/claude.env"))


def default_runtime(folder: Path, *, model: str | None = None, timeout: float | None = None) -> ClaudeRuntime:
    """Claude Code in the benchmark's image; a model or time limit left out is the stored one of the experiment in
    ``folder``."""
    stored = stored_settings(folder)
    return ClaudeRuntime(model=model or (stored.model if stored else None), sandbox=_sandbox(),
                         timeout=timeout or (stored.timeout if stored else DEFAULTS["timeout"]))


def learn(folder: Path, *, example: Path, model: str | None = None, tasks: int | None = None,
          evolve_every: int | None = None, seed: int | None = None, seed_config: str | None = None,
          timeout: float | None = None, arm: str | None = None, recipe: Path | None = None,
          runtime: Runtime | None = None, curator: BaseCurator | None = None,
          echo: Callable[[str], None] = print) -> Learned:
    """Learn in the experiment in ``folder``, made if there is none, on the benchmark in ``example``: a new session for
    each task, with the installed version, and after each group of episodes an evolution, whose version the next
    session uses. After the last episode the configuration is frozen: called again, it changes nothing.

    A session that fails, reaches its time limit or a usage limit, or leaves a failed reflection raises
    ``ExperimentError``. The same call again sets its run aside and starts the task from the beginning. An
    evolution that fails raises it too, and the same call again runs it from the reflections already kept, without a
    new session. One that stopped with its proposal open, its release half made or not, is first finished or dropped by
    hand, with the commands the error gives; a release that only was not installed yet is installed.

    ``recipe`` is a script that chooses what each group's evolution curates from, with either of two functions:
    ``choose_episodes(episodes, group)`` is given every finished episode and the group's, and returns those whose
    reflections are used (none: no evolution this time); ``choose_reflections(evolution, reflections)`` picks among
    them, as in a recipe. Only reflections on the installed version can be curated from. By default, all
    of the group's are.

    An option left out has its stored value, or at the first start its default (``settings.DEFAULTS``). By default
    Claude Code works on the tasks and curates, with ``model``, in the image ``HONED_BENCHMARK_IMAGE`` with the
    credentials in ``HONED_BENCHMARK_ENV``. ``echo`` is given the progress, line by line."""
    runtime = runtime or default_runtime(folder, model=model, timeout=timeout)
    given = {"model": model, "tasks": tasks, "evolve_every": evolve_every, "seed": seed, "seed_config": seed_config,
             "timeout": timeout, "arm": arm, "recipe": recipe}
    with open_experiment(folder, example=example, runtime=runtime, given=given, create=True) as experiment:
        settings = experiment.settings
        if settings.recipe is not None and (unused := defined_names(experiment.folder / RECIPE) & set(IGNORED)):
            echo(f"the recipe's {', '.join(sorted(unused))} are not used: an experiment learns from sessions without a "
                 f"score, and asks a recipe only for {' and '.join(HOOKS)}")
        curator = curator or Curator(HARNESS, model=settings.model, sandbox=_sandbox())
        order = drawn_order(experiment.suite, LEARNING_SPLIT, settings.seed)[:settings.tasks]
        steps = experiment.steps()
        sessions = {step["episode"] for step in steps if step["step"] == "session"}
        evolutions = {step["group"] for step in steps if step["step"] == "evolution"}
        for number, task in enumerate(order, 1):
            if number not in sessions:
                _session(experiment, number, task, runtime, echo)
            group, last = _group(experiment, number)
            if number == last and group not in evolutions:
                _evolution(experiment, group, curator, echo)
        result = learned(experiment)
        reflected = sum(bool(episode.reflections) for episode in result.episodes)
        echo(f"learning is finished. Episodes: {len(result.episodes)}, with a reflection: {reflected}, "
             f"new versions: {len(result.versions)}. Last version: {experiment.release().version}")
        return result
