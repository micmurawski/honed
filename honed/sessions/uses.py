"""Which targets of a configuration a session used, and by which signal, read from its recorded activity.

Detectors only look at what they are given: they read no files and call no model. See ``docs/concepts.md``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from honed.resources.agent import AgentConfig
from honed.resources.targets import ResourceTarget
from honed.sessions.models import Event
from honed.sessions.scanner import SkillUsage

# How Claude Code records a typed command. Only at the start of a message: further in, it is quoted text.
_TYPED_COMMAND = re.compile(
    r"\s*(?:<command-message>[^<]*</command-message>\s*)?<command-name>\s*/([^<]+?)\s*</command-name>")


@dataclass(frozen=True)
class Use:
    """A target a session used: all of it, or only ``lines`` (first and last) of its installed file."""

    target: ResourceTarget
    lines: tuple[int, int] | None = None


@dataclass(frozen=True)
class Call:
    """A tool call with its result, when one was recorded, and the working folder it ran in."""

    event: Event
    result: Event | None
    cwd: str | None

    @property
    def failed(self) -> bool:
        """Whether the result is recorded as failed; a call with an unknown outcome is not."""
        return self.result is not None and self.result.status in {"failure", "error"}


@dataclass(frozen=True)
class Activity:
    """What a detector is given: a session's activity and the configuration it ran with.

    ``events`` are in order, subagents' included. ``agent`` is None when the version used is unknown. ``ids`` are the
    lineage IDs of its targets, and ``resolve(path, cwd)`` maps a recorded path to a target.
    """

    events: tuple[Event, ...]
    calls: tuple[Call, ...]
    harness: str
    project: Path
    agent: AgentConfig | None
    ids: Mapping[ResourceTarget, str]
    resolve: Callable[[str, str | None], ResourceTarget | None]


class Detector(Protocol):
    """Finds the uses of one signal, which is its ``name``."""

    name: str

    def find(self, activity: Activity) -> Iterable[Use]: ...


class SkillDetector:
    """Skills loaded with the harness's skill tool or by a typed ``/<name>``. A use is of ``SKILL.md``."""

    name = "skill"

    def find(self, activity: Activity) -> Iterable[Use]:
        if activity.agent is None:
            return
        failed = {call.event.id for call in activity.calls if call.failed}
        for match in SkillUsage(agent=activity.agent).find_matches(list(activity.events)):
            if match.context["usage"] in {"invoked", "requested"} and match.events[0].id not in failed:
                yield Use(ResourceTarget(kind="skill", name=match.context["skill"]))
        for event in activity.events:
            typed = _TYPED_COMMAND.match(event.text) if event.kind == "message" and event.role == "user" else None
            if typed and typed[1] in activity.agent.skills:
                yield Use(ResourceTarget(kind="skill", name=typed[1]))


class UseFinder:
    """Runs detectors over a session's activity and combines their signals; by default, the built-in detectors."""

    def __init__(self, detectors: Iterable[Detector] | None = None):
        self.detectors: tuple[Detector, ...] = (SkillDetector(),) if detectors is None else tuple(detectors)
        names: set[str] = set()
        for detector in self.detectors:
            if not detector.name.strip():
                raise ValueError(f"a detector's name cannot be blank: {detector!r}")
            if detector.name in names:
                raise ValueError(f"two detectors have the name {detector.name!r}")
            names.add(detector.name)

    def find(self, activity: Activity) -> dict[str | ResourceTarget, set[str]]:
        """The signals of every target used, by its lineage ID, or by the target when it has none.

        A use of a target is a use of every section inside it.
        """
        targets = activity.agent.files().targets if activity.agent is not None else []
        found: dict[str | ResourceTarget, set[str]] = {}
        for detector in self.detectors:
            for use in detector.find(activity):
                if use.lines is not None:
                    raise ValueError(f"detector {detector.name!r}: a use of lines is not supported yet ({use.target})")
                for target in {use.target, *filter(use.target.contains, targets)}:
                    found.setdefault(activity.ids.get(target, target), set()).add(detector.name)
        return found
