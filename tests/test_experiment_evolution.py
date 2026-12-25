"""One group's evolution: a round on the experiment's project, applied at once. A scripted learner leaves the
reflections, and a scripted curator edits through the real tools, without a model call."""

import time

import pytest

from honed.curation import CurationError, Curator
from honed.experiment.evolution import evolve_group, read_outcome
from honed.experiment.session import import_session, run_session
from honed.resources import AgentConfig

from .test_curation import ScriptedCurator
from .test_experiment_project import QUOTE, example, git, opened  # noqa: F401 -- the fixtures
from .test_experiment_session import RULE, Learner, experiment  # noqa: F401 -- the fixture

BETTER = "Read every document twice before you draft."


def reflections(experiment, learner=None, episode=1):  # noqa: F811
    """The ids of the reflections an episode's session left in the experiment's index."""
    session = run_session(experiment, episode, "tax/learn", learner or Learner(begins=1, submits=1))
    return [found.id for found in import_session(experiment, session, experiment.release())]


def kept(experiment):  # noqa: F811
    """The ids of the reflections in the journal of the project's workspace."""
    workspace = experiment.project / ".honed" / "workspace"
    assert git(workspace, "status", "--porcelain") == ""
    return [found.id for found in AgentConfig.from_workspace(workspace).journal.reflections]


def rewriting(new):
    """A curator that puts ``new`` in the place of the example's rule."""
    def script(root, tool):
        rules = root / "context" / "CLAUDE.md"
        rules.write_text(rules.read_text().replace(RULE, new))
        tool("commit_change", message="The rule was too weak")
        tool("finish", summary="Changed the rule.")
    return ScriptedCurator(script)


def keeping():
    return ScriptedCurator(lambda root, tool: tool("finish", summary="The rule helped."))


def test_a_curated_change_is_released_and_installed_at_once(experiment):  # noqa: F811
    ids = reflections(experiment, Learner(begins=2, submits=2))
    runtime = rewriting(BETTER)
    outcome = evolve_group(experiment, 1, ids, Curator(runtime=runtime))
    assert (outcome.kind, outcome.version, outcome.reason, outcome.leaks) == ("candidate", "1.0.1", None, ())
    assert read_outcome(experiment, 1) == outcome and read_outcome(experiment, 2) is None
    assert (experiment.folder / "evolution" / "group-01.json").is_file()
    release = experiment.release()
    assert release.version == "1.0.1" and BETTER in release.context["CLAUDE.md"].content
    assert BETTER in (experiment.project / "CLAUDE.md").read_text()
    (message,) = runtime.sent
    assert all(id in message for id in ids)
    assert "Never write a matter's facts, names, figures or wording into the configuration." in message
    assert "Improve this project's agent configuration" in message  # The packaged prompt.
    assert experiment.steps() == []  # Recording the step is the caller's.


def test_a_change_that_quotes_a_test_task_is_thrown_away(experiment):  # noqa: F811
    ids, before = reflections(experiment), experiment.release()
    outcome = evolve_group(experiment, 1, ids, Curator(runtime=rewriting(f"Remember that {QUOTE}.")))
    assert (outcome.kind, outcome.version) == ("thrown away", None)
    assert [(leak.file, leak.case, leak.text) for leak in outcome.leaks] == [
        ("context/CLAUDE.md", "tax/hidden", QUOTE)]
    assert "context/CLAUDE.md quotes tax/hidden" in outcome.reason
    assert read_outcome(experiment, 1) == outcome
    assert experiment.release() == before and RULE in (experiment.project / "CLAUDE.md").read_text()
    root = experiment.project / ".honed" / "workspace"
    assert git(root, "branch", "--list", "proposal/*", "release/*") == ""
    (branch,) = git(root, "branch", "--list", "--format=%(refname:short)", "candidate/*").splitlines()
    assert QUOTE in git(root, "show", f"{branch}:context/CLAUDE.md")  # Kept to look at.


def test_a_curator_that_changes_nothing_gives_its_reason(experiment):  # noqa: F811
    ids, before = reflections(experiment), experiment.release()
    outcome = evolve_group(experiment, 1, ids, Curator(runtime=keeping()))
    assert (outcome.kind, outcome.version, outcome.reason) == ("no change", None, "The rule helped.")
    assert read_outcome(experiment, 1) == outcome and experiment.release() == before


@pytest.mark.parametrize("learner, reason", [
    (Learner(), "no reflection"),
    (Learner(begins=1, submits=1, edit="\nAlways hurry.\n"),
     "no reflection on the installed version: 1 judged content the agent had edited")])
def test_a_group_without_curatable_reflections_calls_no_curator(experiment, learner, reason):  # noqa: F811
    ids, runtime = reflections(experiment, learner), rewriting(BETTER)
    outcome = evolve_group(experiment, 1, ids, Curator(runtime=runtime))
    assert (outcome.kind, outcome.version, outcome.reason) == ("no change", None, reason)
    assert runtime.sent == [] and read_outcome(experiment, 1) == outcome
    assert experiment.release().version == "1.0.0"


def test_a_later_group_does_not_see_a_change_thrown_away(experiment):  # noqa: F811
    first = reflections(experiment)
    evolve_group(experiment, 1, first, Curator(runtime=rewriting(f"Remember that {QUOTE}.")))
    second, runtime = reflections(experiment, episode=2), rewriting(BETTER)
    assert evolve_group(experiment, 2, second, Curator(runtime=runtime)).version == "1.0.1"
    (message,) = runtime.sent
    assert second[0] in message and first[0] not in message and QUOTE not in message


@pytest.mark.parametrize("first", [keeping(), rewriting(f"Remember that {QUOTE}.")], ids=["no change", "thrown away"])
def test_a_later_curator_can_read_the_reflections_of_a_round_that_released_nothing(experiment, first):  # noqa: F811
    earlier = reflections(experiment)
    assert evolve_group(experiment, 1, earlier, Curator(runtime=first)).version is None
    assert kept(experiment) == earlier
    later, seen = reflections(experiment, episode=2), []

    def script(root, tool):
        seen.append((root / "journal.jsonl").read_text())
        tool("finish", summary="Nothing yet.")

    evolve_group(experiment, 2, later, Curator(runtime=ScriptedCurator(script)))
    assert earlier[0] in seen[0] and later[0] in seen[0]
    assert kept(experiment) == earlier + later


def test_an_evolution_whose_curator_failed_runs_again(experiment):  # noqa: F811
    ids = reflections(experiment)
    with pytest.raises(CurationError):
        evolve_group(experiment, 1, ids, Curator(runtime=ScriptedCurator(lambda root, tool: None)))
    time.sleep(1)  # So the same round goes on.
    assert read_outcome(experiment, 1) is None
    assert evolve_group(experiment, 1, ids, Curator(runtime=rewriting(BETTER))).version == "1.0.1"
    assert kept(experiment) == ids  # Once, not once per try.


@pytest.mark.parametrize("change, kind, reason", [(True, "candidate", None), (False, "no change", "The rule helped.")])
def test_a_stop_after_the_curation_keeps_what_was_curated(experiment, monkeypatch, change, kind, reason):  # noqa: F811
    ids, runtime = reflections(experiment), rewriting(BETTER) if change else keeping()
    whole = Curator.curate

    def stopped(self, *args, **kwargs):
        whole(self, *args, **kwargs)
        raise KeyboardInterrupt

    with monkeypatch.context() as patched, pytest.raises(KeyboardInterrupt):
        patched.setattr(Curator, "curate", stopped)
        evolve_group(experiment, 1, ids, Curator(runtime=runtime))
    time.sleep(1)  # A round is named to the second, and one started in the same second is a new one.
    outcome = evolve_group(experiment, 1, ids, Curator(runtime=runtime))
    assert (outcome.kind, outcome.reason, len(runtime.sent)) == (kind, reason, 1)
