"""Which targets of a configuration a session used, and by which signal, read from its recorded activity.

Detectors only look at what they are given: they read no files and call no model. See ``docs/concepts.md``.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from honed.resources.agent import SKILL_FILE, AgentConfig
from honed.resources.git import (
    GitError,
    _git,
    branch_name,
    branch_prefix,
    release_at,
    snapshot_at,
    workspace_commits,
    workspace_releases,
)
from honed.resources.harness import HARNESSES
from honed.resources.journal import Journal, load_journal
from honed.resources.targets import ResourceTarget
from honed.resources.workspace import JOURNAL_FILE
from honed.sessions.models import Event
from honed.sessions.query import any_of, quoted
from honed.sessions.scanner import SkillUsage
from honed.sessions.scanner.skills import _absolute, _arguments, _normalize, _resolve

if TYPE_CHECKING:
    from honed.sessions.session import Session
    from honed.sessions.sessions import Sessions

# The harnesses whose recorded tool calls the built-in detectors read.
USE_HARNESSES: tuple[str, ...] = ("claude",)
EVOLVE_COMMAND = "honed evolve"  # A session that ran it worked on the configuration: it is no evidence about it.

# How Claude Code records a typed command. Only at the start of a message: further in, it is quoted text.
_TYPED_COMMAND = re.compile(
    r"\s*(?:<command-message>[^<]*</command-message>\s*)?<command-name>\s*/([^<]+?)\s*</command-name>")
# The home folder, variables, substitutions and globs: what they stood for is not recorded.
_NOT_LITERAL = re.compile(r"[~$`*?\[]")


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


class ReadDetector:
    """Files of the configuration read whole with Claude Code's ``Read`` tool; a read of some lines is missed."""

    name = "read"

    def find(self, activity: Activity) -> Iterable[Use]:
        for call in activity.calls:
            if call.event.tool_name != "Read" or call.failed:
                continue
            arguments = _arguments(call.event)
            path = arguments.get("file_path")
            if not isinstance(path, str) or any(arguments.get(key) is not None for key in ("offset", "limit")):
                continue
            target = activity.resolve(path, call.cwd)
            if target is not None:
                yield Use(target)


def installed_target(path: str, cwd: str | None, *, project: Path, harness: str,
                     agent: AgentConfig | None) -> ResourceTarget | None:
    """The target of ``agent`` that ``harness`` has installed in ``project`` at a recorded path, relative to ``cwd``.

    None for a path outside the harness's skills folder that is not one of its context documents, and for one that is
    not literal. The file system is not consulted.
    """
    layout = HARNESSES.get(harness)
    root = _normalize(str(project)) + "/"
    # The project's own folder may have such characters in its name.
    if agent is None or layout is None or _NOT_LITERAL.search(path.removeprefix(root)):
        return None
    resolved = _resolve(path, cwd)
    if not _absolute(resolved) or not resolved.startswith(root):
        return None
    installed = resolved.removeprefix(root)
    if installed in layout.context_files and installed in agent.context:
        return ResourceTarget(kind="context", name=installed)
    skills = layout.location("skills") + "/"
    if not installed.startswith(skills):
        return None
    name, _, file = installed.removeprefix(skills).partition("/")
    if name not in agent.skills:
        return None
    if file == SKILL_FILE:
        return ResourceTarget(kind="skill", name=name)
    return ResourceTarget(kind="skill_file", name=f"{name}/{file}") if file in agent.skills[name].files else None


class UseFinder:
    """Runs detectors over a session's activity and combines their signals; by default, the built-in detectors."""

    def __init__(self, detectors: Iterable[Detector] | None = None):
        self.detectors: tuple[Detector, ...] = (
            (SkillDetector(), ReadDetector()) if detectors is None else tuple(detectors))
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


@dataclass(frozen=True)
class SessionUses:
    """What one session used: ``uses`` maps the lineage ID of each target of ``revision`` it used to its sorted
    signals."""

    session: str
    harness: str
    started_at: str | None
    ended_at: str | None
    revision: str | None
    uses: dict[str, list[str]]


@dataclass(frozen=True)
class _Version:
    """A configuration a workspace held, with the lineage IDs its targets had then."""

    agent: AgentConfig
    ids: Mapping[ResourceTarget, str]


class _Versions:
    """The configurations in a workspace's history, each read once."""

    def __init__(self, workspace: Path):
        self._workspace = workspace
        self._releases = workspace_releases(workspace)
        self._read: dict[str, _Version | None] = {}
        self._first = next((commit for commit in workspace_commits(workspace) if self._snapshot(commit.sha)), None)
        # Newest first: a change's journal entries are in a later commit of the same revision.
        self._unseen = iter(_git(workspace, "log", "--topo-order", "--format=%H", "HEAD",
                                 f"--branches={branch_prefix(workspace)}*").decode().split())
        self._commits: dict[str, str] = {}  # Of the revisions seen so far.

    def of(self, started_at: str | None, judged: str | None) -> _Version | None:
        """The version of a session that started at ``started_at`` and whose latest reflection judged ``judged``;
        None when it is unknown, or the session is older than the workspace."""
        if self._first is None or (started_at and datetime.fromisoformat(started_at) < self._first.at):
            return None
        if judged and (commit := self._holding(judged)):
            return self._at(commit)
        version = release_at(self._releases, started_at)
        if version is None:
            return None
        released = any(name == version for _, name in self._releases)
        return self._at(branch_name(self._workspace, "release", version) if released else self._first.sha)

    def _holding(self, revision: str) -> str | None:
        """The newest commit on the workspace's branches that holds ``revision``."""
        while revision not in self._commits and (commit := next(self._unseen, None)):
            if snapshot := self._snapshot(commit):
                self._commits.setdefault(snapshot[0].revision, commit)
        return self._commits.get(revision)

    def _snapshot(self, ref: str) -> tuple[AgentConfig, dict[ResourceTarget, str]] | None:
        """The configuration in a commit or branch, with its markers' IDs; None when it holds no readable one."""
        try:
            return snapshot_at(self._workspace, ref)
        except (GitError, ValueError):
            return None

    def _at(self, ref: str) -> _Version | None:
        if ref not in self._read:
            self._read[ref] = self._load(ref)
        return self._read[ref]

    def _load(self, ref: str) -> _Version | None:
        snapshot = self._snapshot(ref)
        if snapshot is None:
            return None
        agent, marked = snapshot
        try:
            text = _git(self._workspace, "show", f"{ref}:{JOURNAL_FILE}").decode()
        except GitError:
            text = ""
        # A whole Markdown file has no marker, so only the journal knows the ID it kept through a rename.
        ids = {**marked, **Journal(entries=load_journal(text)).ids()}
        return _Version(agent, {target: ids.get(target, target.id) for target in agent.files().targets})


def project_of(workspace: Path) -> Path | None:
    """The project ``workspace`` belongs to: the one that keeps it where ``honed setup`` does, or None."""
    from honed.evolve.setup import WORKSPACE

    root = Path(workspace).resolve()
    project = root.parents[len(WORKSPACE.parts) - 1] if len(root.parents) >= len(WORKSPACE.parts) else None
    return project if project is not None and project / WORKSPACE == root else None


def find_uses(sessions: Sessions, project: Path, workspace: Path, *, harnesses: Sequence[str] = USE_HARNESSES,
              finder: UseFinder | None = None) -> list[SessionUses]:
    """What each session run in ``project`` or below it used of the configuration version it ran with, oldest first.

    The version is the revision its latest reflection judged, when ``workspace`` holds it, else the release that was
    current when the session started. A session is left out when its version is unknown, when it is older than the
    workspace, and when it ran ``honed evolve``. The index is read as it is, without synchronizing.
    """
    project, finder = Path(project).resolve(), finder or UseFinder()
    asked = [harness for harness in USE_HARNESSES if harness in harnesses]
    if not asked:
        return []
    versions, judged = _Versions(Path(workspace)), _judged(sessions, project)
    result = []
    matches = sessions.query(f"select:session cwd:{quoted(str(project))} {any_of('harness', asked)} "
                             f"-call:{quoted(EVOLVE_COMMAND)}")
    found = [match.session for match in matches if match.session is not None]
    for metadata in sorted(found, key=lambda item: (item.started_at or "", item.id)):
        version = versions.of(metadata.started_at, judged.get(metadata.id))
        if version is None:
            continue
        uses = finder.find(_activity(sessions.get(metadata.id), project, version))
        by_id = {target if isinstance(target, str) else target.id: sorted(signals) for target, signals in uses.items()}
        result.append(SessionUses(metadata.id, metadata.harness, metadata.started_at, metadata.ended_at,
                                  version.agent.revision, dict(sorted(by_id.items()))))
    return result


def _judged(sessions: Sessions, project: Path) -> dict[str, str]:
    """The revision that the latest reflection on each of the project's sessions judged, by session ID."""
    matches = sessions.query(f"select:reflection bound:yes cwd:{quoted(str(project))}")
    rows = [match.reflection for match in matches if match.reflection is not None and match.reflection["at"]]

    def order(row: dict[str, Any]) -> tuple[datetime, str]:
        at = datetime.fromisoformat(row["at"])
        return at if at.tzinfo else at.replace(tzinfo=UTC), row["id"]

    return {row["session_id"]: row["revision"] for row in sorted(rows, key=order)}


def _activity(session: Session, project: Path, version: _Version) -> Activity:
    """``session``'s activity, its subagents' included and the turns of in-session reflections left out."""
    events = tuple(Event.model_validate(event.model_dump()) for event in session.events)
    results: dict[tuple[str, str | None], Event] = {
        (event.run_id, event.call_id): event for event in events
        if event.kind == "tool_result" and event.call_id is not None}
    harness = session.metadata.harness

    def resolve(path: str, cwd: str | None) -> ResourceTarget | None:
        return installed_target(path, cwd, project=project, harness=harness, agent=version.agent)

    calls = tuple(Call(event, results.get((event.run_id, event.call_id)), event.cwd) for event in events
                  if event.kind == "tool_call")
    return Activity(events, calls, harness, project, version.agent, version.ids, resolve)
