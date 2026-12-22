"""honed's own measure of learning: how often the reflections found the configuration helpful, and how often harmful.
It is not the benchmark's score, and nothing here grades a run."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from honed.evolve.defaults import USEFULNESS
from honed.sessions import Sessions

from .settings import Experiment


@dataclass(frozen=True)
class Measure:
    """The ratings on the usefulness scale, counted as ``helpful, harmful``. As text: both tables, with the
    difference."""

    episodes: list[tuple[int, int | None, int | None]]  # Number, helpful, harmful; None without a reflection.
    versions: dict[str, tuple[int, int]]  # Those a reflection judged, in the order the episodes used them.

    def __str__(self) -> str:
        versions = [(version, *counts) for version, counts in self.versions.items()]
        return f"{_table('episode', self.episodes)}\n\n{_table('version', versions)}"


def _table(name: str, rows: Iterable[tuple[int | str, int | None, int | None]]) -> str:
    lines = [f"{name:<10}{'helpful':>10}{'harmful':>10}{'difference':>12}"]
    for key, helpful, harmful in rows:
        counts = ("none",) * 3 if helpful is None or harmful is None else (helpful, harmful, helpful - harmful)
        lines.append("{:<10}{:>10}{:>10}{:>12}".format(key, *counts))
    return "\n".join(lines)


def _judgments(experiment: Experiment) -> dict[str, list[str]]:
    """The usefulness ratings of each reflection in the experiment's index, by its id. A reflection's item is one
    judgment, however many sections its reference covers."""
    with Sessions(experiment.index) as index:
        found = [match.reflection["data"] for match in index.query("select:reflection") if match.reflection is not None]
    return {data["id"]: [item["rating"] for item in data["items"] if item["scale"] == USEFULNESS.name]
            for data in found}


def measure(experiment: Experiment) -> Measure:
    """Count the helpful and the harmful judgments of each episode and of each version. An episode counts all its
    reflections; a version only those that judged it, not those on content the agent had edited. A run that was set
    aside is no episode, so it counts for neither."""
    judgments = _judgments(experiment)
    episodes: list[tuple[int, int | None, int | None]] = []
    judged: dict[str, list[str]] = {}
    for episode in experiment.episodes():
        if not episode.reflections:
            episodes.append((episode.number, None, None))
            continue
        ratings: list[str] = []
        for reflection in episode.reflections:
            ratings += judgments[reflection.id]
            if reflection.judged == "this":
                judged.setdefault(episode.used, []).extend(judgments[reflection.id])
        episodes.append((episode.number, ratings.count("helpful"), ratings.count("harmful")))
    return Measure(episodes, {version: (given.count("helpful"), given.count("harmful"))
                              for version, given in judged.items()})
