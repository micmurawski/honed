"""A group's evolution: one ``/evolve`` round on the experiment's project, with a recipe that curates from the group's
reflections alone, and whose proposal is applied at once. No score is involved."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

import honed.evolve
from honed.benchmark import Leak
from honed.curation import BaseCurator
from honed.evolve import FAILURE_MODES, USEFULNESS, Evolution
from honed.evolve.round import _pending, _proposal_version
from honed.evolve.setup import CACHE, WORKSPACE
from honed.reflection import Prompt, Reflection
from honed.resources import AgentConfig, bump_version
from honed.resources.git import _git, agent_at, branch_name, commit_journal
from honed.resources.harness import installed_agents
from honed.resources.journal import Kept
from honed.verification.record import same_content

from .session import curatable
from .settings import HARNESS, TEST_SPLIT, Experiment, _write

# What an experiment adds to the packaged prompt: its configuration is judged on tasks it has never seen, while a
# project's own keeps what is particular to the project.
CURATE_INSTRUCTION = """\
These sessions are unrelated tasks, and the configuration is judged on tasks it has never seen. This goes before
anything above:
- Never write a task's own facts, names, figures, paths, commands or wording into the configuration, also when they are
  called the project's own above. A tool's command that any task could need is not one of them.
- Write rules, not cases: when a rule applies, what to do, and how to tell that it was done. If it would help only tasks
  like the one it came from, leave it out.
- Before you decide, group the problems that one change would remove and count the sessions in each group, earlier ones
  too. A group is one problem with one cause: do not join different ones to reach two. Act on a group seen in
  two or more sessions. Act on one session, also on a correction, only when it shows that a line is false, or a tool
  failure that would come back identically, with a fix that worked.
- Make at most four edits, the most useful for the finished work first.
- In your summary, give the groups with their counts, and the ones you left alone."""
_PACKAGED = Path(honed.evolve.__file__).parent / "skills" / "evolve" / "prompts" / "curate.md"
CURATE = f"{Prompt.load(_PACKAGED).text.strip()}\n\n{CURATE_INSTRUCTION}"
SCALES = (USEFULNESS, FAILURE_MODES)
Choose = Callable[[Evolution, list[Reflection]], Iterable[Reflection]]


@dataclass(frozen=True)
class Outcome:
    """What a group's evolution came to."""

    kind: Literal["candidate", "no change", "thrown away"]
    version: str | None = None  # The candidate's.
    reason: str | None = None  # Why there is no candidate.
    leaks: tuple[Leak, ...] = ()  # What a change that was thrown away quotes.


def _path(experiment: Experiment, group: int) -> Path:
    return experiment.folder / "evolution" / f"group-{group:02d}.json"


def read_outcome(experiment: Experiment, group: int) -> Outcome | None:
    """The recorded outcome of ``group``, or None. A candidate's says what was proposed, not that it was applied."""
    path = _path(experiment, group)
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return Outcome(**{**data, "leaks": tuple(Leak(**leak) for leak in data["leaks"])})


def _record(experiment: Experiment, group: int, outcome: Outcome) -> None:
    path = _path(experiment, group)
    path.parent.mkdir(exist_ok=True)
    _write(path, json.dumps(asdict(outcome), indent=2) + "\n")


@dataclass(frozen=True)
class Unfinished:
    """What a stopped evolution left in the project's workspace that a person has to finish or drop."""

    what: str
    ways: dict[str, list[str]]  # What each way to go on does, and its commands, run in the experiment's project.


def unfinished(experiment: Experiment) -> Unfinished | None:
    """An open proposal, a release stopped before ``main`` moved to it, or uncommitted changes, with commands that work
    in that state: ``apply`` and ``discard`` only do with a proposal open, and ``apply`` only from where the release
    began. None when there is nothing."""
    workspace, in_workspace = experiment.project / WORKSPACE, f"git -C {WORKSPACE.as_posix()}"
    pending, version = _pending(workspace), _proposal_version(workspace)
    # A release's branch is made before main moves. Left behind, it blocks every later release: they get its number.
    following = version or bump_version(experiment.release().version, "patch")
    branch = branch_name(workspace, "release", following)
    left = bool(_git(workspace, "branch", "--list", branch).strip())
    remove = [f"{in_workspace} branch -D {branch}"] if left else []
    clean = [f"{in_workspace} clean -fd"] if pending else []
    if version is not None:
        head = agent_at(workspace, "HEAD")
        committed = head is not None and head.version == version  # By the release's commit, which apply makes.
        reset = ([f"{in_workspace} reset --hard HEAD~1"] if committed
                 else [f"{in_workspace} reset --hard"] if pending else [])
        half = ", and its release is half made" if remove or reset else ""
        return Unfinished(f"proposal {version} is open{half}", {
            "to release it": [*remove, *reset, *clean, "honed evolve apply"],
            "to drop it": ["honed evolve discard", *remove]})
    if pending:
        return Unfinished(f"the workspace has uncommitted changes: {pending}",
                          {"to undo them": [f"{in_workspace} reset --hard", *clean]})
    if left:
        return Unfinished(f"the branch {branch} is left from a release that was not finished", {"to remove it": remove})
    return None


def install_release(experiment: Experiment) -> str | None:
    """Install the workspace's release when it is not the version installed: ``apply`` stopped after ``main`` had moved
    to it. Returns its version, or None when it is installed already. Call it when nothing is ``unfinished``."""
    release = experiment.release()
    if installed_agents(experiment.project).get(release.name, {}).get(HARNESS) == release.version:
        return None
    release.install(HARNESS, experiment.project, force=True)  # As apply does.
    return release.version


def settled(experiment: Experiment, group: int, used: str) -> tuple[str | None, str | None] | None:
    """The version ``group``'s evolution made and why it made none, when it only has to be recorded; None when it has
    to run. ``used`` is the version the group's sessions had. Call it when nothing is ``unfinished``."""
    outcome = read_outcome(experiment, group)
    if outcome is None:
        return None
    installed = experiment.release().version
    if installed != used:
        return installed, None
    if outcome.kind != "candidate":
        return None, outcome.reason
    # Discarding a proposal leaves neither of these: the round stopped before it opened the proposal.
    workspace = experiment.project / WORKSPACE
    proposal = branch_name(workspace, "proposal", outcome.version or "")
    if (experiment.project / CACHE / "round.json").is_file() or _git(workspace, "branch", "--list", proposal):
        return None
    return None, "the proposal was not applied (discarded by hand)"


def _kept_reason(evolution: Evolution, candidate: AgentConfig) -> str:
    """Why the curator kept the configuration, from the journal of a candidate curated before the round stopped."""
    new = candidate.journal.curations - evolution.release.journal.curations
    reasons = (entry.reason for entry in candidate.journal.entries
               if isinstance(entry, Kept) and entry.extra.get("curation") in new)
    return next(reasons, "the curator changed nothing")


def _curate(experiment: Experiment, group: int, ids: Sequence[str], curator: BaseCurator,
            evolution: Evolution, choose: Choose | None = None) -> tuple[Outcome, AgentConfig | None]:
    """The group's outcome, and the candidate to propose, if there is one."""
    if not ids:
        return Outcome("no change", reason="no reflection"), None
    reflections = curatable(experiment, ids)
    if not reflections:
        return Outcome("no change", reason=f"no reflection on the installed version: {len(ids)} judged content the "
                                           "agent had edited"), None
    if choose is not None and not (reflections := list(choose(evolution, reflections))):
        return Outcome("no change", reason="the recipe chose no reflection"), None
    # Named after the group, so a round that stopped late in one group never lends its candidate to the next.
    candidate = evolution.candidate(f"group-{group:02d}")
    if evolution.curated(candidate):
        candidate = candidate.reload()
        summary = _kept_reason(evolution, candidate)
    else:
        kept = {reflection.id for reflection in candidate.journal.reflections}  # By _keep_reflections.
        refused = candidate.add_reflections(found for found in reflections if found.id not in kept)
        for identifier, why in refused.items():
            evolution.log.warning(f"{identifier}: not curated from ({why})")
        reflections = [reflection for reflection in reflections if reflection.id not in refused]
        if not reflections:
            return Outcome("no change", reason=f"no reflection could be recorded: {'; '.join(refused.values())}"), None
        evolution.log.info(f"group {group}: curating from {len(reflections)} reflection(s)…")
        summary = curator.curate(CURATE, reflections, candidate, scales=SCALES).summary
        evolution.log.info(f"curator: {summary}")
        candidate = candidate.reload()
    if same_content(candidate.revision, evolution.release.revision):
        return Outcome("no change", reason=summary), None
    if found := experiment.suite.leaks(candidate, TEST_SPLIT):
        quotes = "; ".join(f"{leak.file} quotes {leak.case}: {leak.text!r}" for leak in found)
        return Outcome("thrown away", reason=quotes, leaks=tuple(found)), None
    return Outcome("candidate", version=bump_version(evolution.release.version, "patch")), candidate


def _keep_reflections(experiment: Experiment, ids: Sequence[str]) -> None:
    """Record the group's reflections in the release's own journal, before anything is made from them. A candidate's
    journal goes with the candidate, so a later curator would never see what a round that released nothing had read,
    and a problem that comes back in every group would look new each time."""
    release = AgentConfig.from_workspace(experiment.project / WORKSPACE)
    kept = {reflection.id for reflection in release.journal.reflections}
    release.add_reflections(found for found in curatable(experiment, ids) if found.id not in kept)
    commit_journal(experiment.project / WORKSPACE)


def evolve_group(experiment: Experiment, group: int, reflections: Sequence[str], curator: BaseCurator, *,
                 curate_from: Sequence[str] | None = None, choose: Choose | None = None) -> Outcome:
    """Evolve the installed version from ``group``'s ``reflections`` (ids in the experiment's index) with ``curator``,
    and release and install what it changed. The reflections stay in the journal whatever comes of them. The outcome is
    recorded before anything is proposed; that the group is finished is the caller's to record.

    ``curate_from`` are the ids to curate from instead of the group's, and ``choose`` picks among those that judged
    the installed version."""
    _keep_reflections(experiment, reflections)

    def propose(evolution: Evolution) -> AgentConfig | None:
        outcome, proposal = _curate(experiment, group, reflections if curate_from is None else curate_from, curator,
                                    evolution, choose)
        _record(experiment, group, outcome)
        if outcome.reason is not None:
            evolution.log.info(f"{outcome.kind}: {outcome.reason}")
            evolution.nothing(outcome.reason)
        return proposal

    if honed.evolve.run(experiment.project, recipe=propose, scales=SCALES).version is not None:
        honed.evolve.apply(experiment.project, push=False)
    outcome = read_outcome(experiment, group)
    assert outcome is not None  # The recipe recorded it.
    return outcome
