"""honed's own measure: the helpful and harmful ratings per episode and per version. A scripted learner gives known
ratings through the real tools, without a model call."""

import pytest

from honed.experiment.measure import measure
from honed.experiment.settings import ExperimentError, open_experiment
from honed.resources import FileReference

from .test_experiment_learn import Worker, adding, example, start  # noqa: F401 -- the fixture

WORK = "CLAUDE.md#L5"  # A line of one section of the example's CLAUDE.md.


class Rater(Worker):
    """A worker that reflects in the sessions ``rated`` names, and gives there the ratings it holds: pairs of a ref
    and a usefulness."""

    def __init__(self, rated, **kwargs):
        super().__init__([], reflects=set(rated), **kwargs)
        self.rated = rated

    def ratings(self, project):
        return [{"ref": ref, "usefulness": usefulness} for ref, usefulness in self.rated[self.sessions]]


def measured(folder, source, worker):
    with open_experiment(folder, example=source, runtime=worker) as experiment:
        return measure(experiment)


def rows(found):
    return [line.split() for line in str(found).splitlines()]


def test_the_ratings_are_counted_per_episode_and_per_version(tmp_path, example):  # noqa: F811
    source = example(3)
    worker = Rater({1: [(WORK, "helpful"), (WORK, "harmful"), (WORK, "neutral"), (WORK, "helpful")],
                    2: [(WORK, "helpful")],
                    3: [(WORK, "harmful"), (WORK, "harmful")]})
    start(tmp_path / "trial", source, worker, adding([]), evolve_every=2)
    found = measured(tmp_path / "trial", source, worker)
    assert found.episodes == [(1, 2, 1), (2, 1, 0), (3, 0, 2)]
    assert found.versions == {"1.0.0": (3, 1), "1.0.1": (0, 2)}
    assert rows(found) == [
        ["episode", "helpful", "harmful", "difference"], ["1", "2", "1", "1"], ["2", "1", "0", "1"],
        ["3", "0", "2", "-2"], [],
        ["version", "helpful", "harmful", "difference"], ["1.0.0", "3", "1", "2"], ["1.0.1", "0", "2", "-2"]]


def test_an_episode_without_a_reflection_shows_none(tmp_path, example):  # noqa: F811
    source = example(2)
    worker = Rater({2: [(WORK, "neutral")]})
    start(tmp_path / "trial", source, worker, adding([]))
    found = measured(tmp_path / "trial", source, worker)
    assert found.episodes == [(1, None, None), (2, 0, 0)]  # A reflection that found neither is not "none".
    assert found.versions == {"1.0.0": (0, 0)}
    assert rows(found)[1:3] == [["1", "none", "none", "none"], ["2", "0", "0", "0"]]


def test_a_judgment_that_cites_two_sections_counts_once(tmp_path, example):  # noqa: F811
    source, both = example(1), "CLAUDE.md#L1-L5"
    worker = Rater({1: [(both, "helpful")]})
    start(tmp_path / "trial", source, worker, adding([]))
    with open_experiment(tmp_path / "trial", example=source, runtime=worker) as experiment:
        assert len(experiment.first().files().resolve(FileReference.parse(f"context/{both}"))) == 2
        found = measure(experiment)
    assert (found.episodes, found.versions) == ([(1, 1, 0)], {"1.0.0": (1, 0)})


def test_a_run_that_was_set_aside_is_not_counted(tmp_path, example):  # noqa: F811
    source, folder = example(2), tmp_path / "trial"
    worker = Rater({1: [(WORK, "helpful")], 2: [(WORK, "harmful")], 3: [(WORK, "helpful")]}, abandons={2})
    with pytest.raises(ExperimentError, match="never accepted"):
        start(folder, source, worker, adding([]), evolve_every=2)
    assert measured(folder, source, worker).episodes == [(1, 1, 0)]  # Not session 2's, though one was accepted.
    start(folder, source, worker, adding([]), evolve_every=2)
    assert (folder / "learning" / "episode-02.aside-1").is_dir()
    found = measured(folder, source, worker)
    assert (found.episodes, found.versions) == ([(1, 1, 0), (2, 1, 0)], {"1.0.0": (2, 0)})


def test_a_reflection_on_edited_content_counts_for_its_episode_alone(tmp_path, example):  # noqa: F811
    source = example(1)
    worker = Rater({1: [(WORK, "harmful")]})
    worker.edit = "\nAlways hurry.\n"
    start(tmp_path / "trial", source, worker, adding([]))
    found = measured(tmp_path / "trial", source, worker)
    assert (found.episodes, found.versions) == ([(1, 0, 1)], {})
