"""A group's evolution: one ``/evolve`` round on the experiment's project, with a recipe that curates from the group's
reflections alone, and whose proposal is applied at once. No score is involved."""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Literal

import honed.evolve
from honed.benchmark import Leak
from honed.curation import BaseCurator
from honed.evolve import FAILURE_MODES, USEFULNESS, Evolution
from honed.reflection import Prompt
from honed.resources import AgentConfig, bump_version
from honed.resources.journal import Kept
from honed.verification.record import same_content

from .session import curatable
from .settings import TEST_SPLIT, Experiment, _write

CURATE_INSTRUCTION = "Never write a matter's facts, names, figures or wording into the configuration."
_PACKAGED = Path(honed.evolve.__file__).parent / "skills" / "evolve" / "prompts" / "curate.md"
CURATE = f"{Prompt.load(_PACKAGED).text.strip()}\n\n{CURATE_INSTRUCTION}"
SCALES = (USEFULNESS, FAILURE_MODES)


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


def _kept_reason(evolution: Evolution, candidate: AgentConfig) -> str:
    """Why the curator kept the configuration, from the journal of a candidate curated before the round stopped."""
    new = candidate.journal.curations - evolution.release.journal.curations
    reasons = (entry.reason for entry in candidate.journal.entries
               if isinstance(entry, Kept) and entry.extra.get("curation") in new)
    return next(reasons, "the curator changed nothing")


def _curate(experiment: Experiment, group: int, ids: Sequence[str], curator: BaseCurator,
            evolution: Evolution) -> tuple[Outcome, AgentConfig | None]:
    """The group's outcome, and the candidate to propose, if there is one."""
    if not ids:
        return Outcome("no change", reason="no reflection"), None
    reflections = curatable(experiment, ids)
    if not reflections:
        return Outcome("no change", reason=f"no reflection on the installed version: {len(ids)} judged content the "
                                           "agent had edited"), None
    # Named after the group, so a round that stopped late in one group never lends its candidate to the next.
    candidate = evolution.candidate(f"group-{group:02d}")
    if evolution.curated(candidate):
        candidate = candidate.reload()
        summary = _kept_reason(evolution, candidate)
    else:
        refused = candidate.add_reflections(reflections)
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


def evolve_group(experiment: Experiment, group: int, reflections: Sequence[str], curator: BaseCurator) -> Outcome:
    """Evolve the installed version from ``group``'s ``reflections`` (ids in the experiment's index) with ``curator``,
    and release and install what it changed. The outcome is recorded before anything is proposed; that the group is
    finished is the caller's to record."""

    def propose(evolution: Evolution) -> AgentConfig | None:
        outcome, proposal = _curate(experiment, group, reflections, curator, evolution)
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
