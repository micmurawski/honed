"""A round of ``/evolve``: what a recipe is given (``Evolution``), and the commands around it.

    run      drift → the recipe's ``propose(evolution)`` → a proposal: a new version on ``proposal/<version>``,
             checked out in the workspace, with a report and a diff; nothing installed
    diff     the proposal against the installed release, with who changed what
    amend    commit the edits made in the workspace to the proposal, as the user's
    apply    release the proposal, move the workspace's ``main`` to it, install it, and push it (``--push``)
    discard  drop the proposal, and record that it was refused and why, for later curators
    ignore   leave targets out of the configuration (or stop) — see ``AgentConfig.ignore_targets``
    rollback install an earlier release again, as a new version

A project evolves one harness's configuration (``project_harness``). Its workspace is a repository of its own, a git
submodule of the project at ``.honed/workspace``; everything local lives under ``.honed/cache`` (rounds, the session
index).
"""

from __future__ import annotations

import asyncio
import fcntl
import json
import logging
import shutil
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import Any

from honed.curation.curator import CurationTools
from honed.harnesses import Harness
from honed.reflection import Prompt, Reflection, Usage
from honed.reflection.carry import carry
from honed.resources import AgentConfig, bump_version
from honed.resources.agent import RATINGS_FILE
from honed.resources.git import (
    GitError,
    _git,
    agent_at,
    branch_name,
    commit,
    commit_journal,
    record_commits,
    release_at,  # noqa: F401 -- callers import it from here
    release_refs,
    workspace_releases,
)
from honed.resources.journal import Journal, Used, load_journal
from honed.resources.ratings import RatingScale
from honed.resources.reflection import ReflectionSchema
from honed.resources.rejections import read_rejections, record_rejections, rejection
from honed.resources.workspace import JOURNAL_FILE, MANIFEST
from honed.sessions import Session, Sessions, Thread, default_index
from honed.sessions.query import quoted
from honed.sessions.reflections import Partition
from honed.sessions.uses import EVOLVE_COMMAND, USE_HARNESSES, UseFinder, find_uses

from .defaults import SCHEMA
from .estimate import Estimate, estimate
from .setup import (
    CACHE,
    WORKSPACE,
    honed_version,
    project_harness,
    project_root,
    recipe_folder,
    recipe_runtime,
    remote_of,
)
from .spending import BudgetSpent, Spending
from .strategy import load_recipe, sources

SESSION_LIMIT = 20
APPLYING = "apply.json"  # There too, while ``apply`` runs: the version, and whether to push it.
ROUNDS = "rounds.jsonl"  # In the project's cache: a line per call of ``run``.


class Batch(list[Session]):
    """The sessions a round reflects on, newest first."""


class Evolution:
    """What a recipe's ``propose(evolution)`` is given: the round (its release, folder and log), the project's sessions
    with the reflections on them, and candidates of the release, a stopped round's if it made them. Made by ``run``."""

    def __init__(self, project: Path, release: AgentConfig, round_id: str, folder: Path, sessions: Sessions,
                 harness: str, since: datetime | None, *, progress: Path | None = None, estimate_only: bool = False,
                 spending: Spending | None = None, unattended: bool = False):
        self.project, self.release, self.round, self.folder = project, release, round_id, folder
        self._sessions, self.harness, self._since = sessions, harness, since
        self.estimate_only = estimate_only  # ``honed evolve --estimate``: the recipe stops after ``estimate``.
        self.estimated: Estimate | None = None
        self.spending = spending if spending is not None else Spending()  # What was used, and the cap on it.
        self.unattended = unattended  # In a loop: nobody reviews the proposal, so it needs ``confirm``.
        self.confirmed = False
        self._reflections_registered = False
        self.reason: str | None = None
        self.rejections: list[dict[str, Any]] = []  # By ``reject``; ``run`` records them when the round ends.
        self.reflected = 0  # Reflections made (``record``): each one used a model.
        self.found = 0  # How many sessions the last ``sessions`` call found.
        self.progress = progress or folder / "progress.html"  # The live page ``track`` writes.
        self.log_file = folder / "round.log"
        # round.log, a tab on the progress page. Its own logger: two rounds may share an ID (stamped to the second).
        self.log = logging.getLogger(f"honed.evolve.round.{round_id}.{id(self):x}")
        self.log.setLevel(logging.INFO)
        self.log.propagate = False
        handler = logging.FileHandler(self.log_file, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)-7s %(message)s", "%H:%M:%S"))
        self.log.addHandler(handler)

    def track(self, flow: Any, shared: dict[str, Any], *, title: str | None = None,
              logs: dict[str, str | Path] | None = None) -> dict[str, Any]:
        """Run ``flow`` with ``shared``, showing it live on the progress page (``self.progress``): its graph, each
        node's status, and the round's log with any other ``logs`` as tabs. Returns ``shared``."""
        from honed.flow.viz import FlowTracker

        title = title or f"/evolve round {self.round} — {self.release.name} {self.release.version}"
        tracker = FlowTracker(flow, output=str(self.progress), title=title,
                              logs={"round": self.log_file, **(logs or {})})
        if hasattr(flow, "run_async"):
            asyncio.run(tracker.run_async(shared))
        else:
            tracker.run(shared)
        return shared

    def close(self) -> None:
        """Close the round's log, and forget its logger."""
        for handler in list(self.log.handlers):
            handler.close()
            self.log.removeHandler(handler)
        logging.Logger.manager.loggerDict.pop(self.log.name, None)

    def sessions(self, *, harness: str | None = None, since: timedelta | datetime | None = None,
                 limit: int = SESSION_LIMIT) -> Batch:
        """The sessions of ``harness`` (default: the harness the project evolves) run in the project with the installed
        release, newest first: started after ``since`` (an age or a time) and after the release was installed, never
        one that ran ``/evolve``. At most ``limit``."""
        harness = harness or self.harness
        cutoff = datetime.now(UTC) - since if isinstance(since, timedelta) else since
        cutoffs = [moment for moment in (cutoff, self._since) if moment is not None]
        self._sessions.add_harness_store(harness, self.project)  # type: ignore[arg-type]
        self._register_reflections()
        terms = ["select:session", f"cwd:{quoted(str(Path(self.project).resolve()))}",
                 f'-call:{quoted(EVOLVE_COMMAND)}', f"harness:{quoted(harness)}"]
        if cutoffs:
            terms.append(f"after:{max(cutoffs).astimezone(UTC).isoformat()}")
        found = [match.session for match in self._sessions.query(" ".join(terms)) if match.session is not None]
        found = [meta for meta in found if cutoffs == [] or (meta.started_at or "") > max(cutoffs).astimezone(
            UTC).isoformat(timespec="microseconds")]  # After the cutoff, as before: strictly.
        self.found = len(found)
        return Batch(self._sessions.get(meta.id) for meta in found[:limit])

    def run_sessions(self, harness: str, runs: Sequence[Any]) -> list[Session]:
        """The sessions of benchmark runs (``honed.verification.Run``s kept with ``keep_sessions``), indexed so they
        can be handed to a reflector like the project's own; a run whose session is not found is skipped."""
        found: list[Session] = []
        for run in runs:
            if run.store is None or run.session_id is None:
                continue
            self._sessions.add_harness_store(harness, run.project.resolve(), home=run.store)  # type: ignore[arg-type]
            try:
                found.append(self._sessions.get(run.session_id))
            except (KeyError, LookupError, ValueError) as error:
                self.log.warning(f"{run.folder}: session {run.session_id} not found in its store ({error})")
        return found

    def _register_reflections(self) -> None:
        """Make the project's reflections (its files and its workspace's journals) part of the session index."""
        if not self._reflections_registered:
            self._sessions.add_reflections(self.project, workspace=self.release.workspace, sync=False)
            self._reflections_registered = True
        self._sessions.sync(source_ids=[])

    def record(self, candidate: AgentConfig, reflection: Reflection) -> None:
        """Record a new reflection in ``candidate``, and keep it in the session index beside the session it judged,
        so later rounds (a resumed or discarded one's next included) and queries find it."""
        self.reflected += 1
        self._sessions.add_reflection(reflection)
        candidate.add_reflection(reflection)

    def partition(self, histories: Sequence[Session | Thread], prompt: str | Prompt,
                  schema: ReflectionSchema | Any = SCHEMA, *, tail_min: int = 1) -> Partition:
        """``histories`` by what the reflections of the release's revision cover of them (``Sessions.partition``):
        in-session ones, and those earlier rounds handed off, a stopped or discarded one's included. Reflections made
        since the release but before a hand edit are taken for the sections it left as they were (``carry``); those of
        other releases never are."""
        self._register_reflections()
        parts = self._sessions.partition(
            histories, prompt, schema, revision=self.release.revision or "", tail_min=tail_min,
            earlier={agent.revision: partial(carry, judged=agent.files(), agent=self.release, schema=schema)
                     for agent in self._before_hand_edits()})
        for reflection in parts.sourced:
            if carried := reflection.evidence.get("carried"):
                dropped = ", ".join(carried["dropped"])
                self.log.info(f"{reflection.id}: made before a hand edit; kept for the sections it left as they were"
                              + (f" (left out: {dropped})" if dropped else ""))
        return parts

    def _before_hand_edits(self) -> list[AgentConfig]:
        """The configurations the release had before the hand edits made to it since, newest first."""
        workspace = self.release.workspace
        assert workspace is not None
        found: dict[str, AgentConfig] = {}
        for sha in _git(workspace, "rev-list", "--first-parent", _main(workspace), "--", ".",
                        f":(exclude){JOURNAL_FILE}").decode().split():
            agent = agent_at(workspace, sha)
            if agent is None or agent.version != self.release.version:
                break  # Before the release: a curator's changes, or the release before it.
            if agent.revision != self.release.revision:
                found.setdefault(agent.revision, agent)
        return list(found.values())

    def estimate(self, sessions: Sequence[Session | Thread], runtime: str, *, curations: int = 1,
                 reused: int = 0) -> Estimate:
        """What reflecting on ``sessions`` with ``runtime`` and curating ``curations`` times will cost, from the size of
        the sessions and the cost of earlier runs in this workspace (see ``estimate``); ``reused`` sessions, whose
        reflections a ``partition`` takes, cost nothing. Logged, and kept for the proposal. A recipe calls it before
        reflecting, and stops when ``estimate_only`` is set."""
        self.estimated = estimate(sessions, runtime, self.release, curations=curations, reused=reused)
        self.log.info(f"estimate: {self.estimated}")
        return self.estimated

    def candidate(self, name: str = "candidate") -> AgentConfig:
        """A candidate: a worktree of the release on ``honed/candidate/<round>/<name>``; the one a stopped round made,
        if there is one. A recipe that curates several in parallel names each, and merges them."""
        folder = self.folder / "candidates" / name
        if folder.exists():
            return AgentConfig.from_workspace(folder)
        root = self.release.workspace
        assert root is not None
        return self.release.to_worktree(folder, branch=branch_name(root, "candidate", f"{self.round}/{name}"))

    def curated(self, candidate: AgentConfig) -> bool:
        """Whether a stopped round already curated ``candidate``: its journal records a curation the release's does
        not."""
        return bool(candidate.reload().journal.curations - self.release.journal.curations)

    def reject(self, candidate: AgentConfig, reason: str, *, score: tuple[float, float] | None = None) -> None:
        """Say that ``candidate`` was refused, and why, with its ``score`` and the release's if one decided. When the
        round ends it is recorded in the workspace (``rejections.jsonl``), and later curators are shown it. Only for a
        verdict on the change itself: not when its runs failed. ``reason`` must not quote a held-out case."""
        root, workspace = candidate.workspace, self.release.workspace
        assert root is not None and workspace is not None
        commit_journal(root)
        head = _git(root, "rev-parse", "HEAD").decode().strip()
        base = _git(root, "merge-base", _git(workspace, "rev-parse", "HEAD").decode().strip(), head).decode().strip()
        self.rejections.append(rejection(candidate.reload().revision, self.release.version, reason,
                                         [vars(change) for change in _changes(root, base, head)],
                                         round_id=self.round, score=score))

    def spend(self, usage: Usage | dict[str, Any] | None, what: str, *, unknown: bool = False) -> None:
        """Count what ``what`` used, a ``Usage`` or its dict, against the round's budget; raises ``BudgetSpent`` when
        it is spent. Call it after the work is kept, so a round that stops here does not pay for it again.
        ``unknown``: it reported nothing, though it used some."""
        used = usage if isinstance(usage, Usage) else Usage.from_dict(usage)
        self.spending.add(used, what, unknown=unknown)

    def confirm(self, why: str) -> None:
        """Say that the proposal also gained on cases no round has used. A loop releases no other."""
        self.confirmed = True
        self.log.info(f"confirmed: {why}")

    def nothing(self, reason: str) -> None:
        """Say why the round proposes nothing (``propose`` then returns None)."""
        self.reason = reason


# --- results ------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Change:
    target: str
    kind: str
    reason: str | None
    author: str | None


@dataclass(frozen=True)
class Proposal:
    version: str | None  # None when the round proposes nothing.
    base: str | None
    reason: str | None = None
    changes: tuple[Change, ...] = ()
    diff: str = ""
    report: str | None = None
    drift: tuple[str, ...] = ()  # Hand edits committed before the round.
    conflicts: tuple[str, ...] = ()
    sessions: int = 0
    progress: str | None = None  # The round's flow, as it ran.
    estimate: Estimate | None = None  # What the recipe expected the round to cost, if it asked.
    confirmed: bool = False  # It also gained on cases no round has used (``Evolution.confirm``).
    uncounted: bool = False  # The round used a model and reported nothing spent (``Evolution.spend``): no cap holds.

    def to_dict(self) -> dict[str, Any]:
        return {"version": self.version, "base": self.base, "reason": self.reason,
                "changes": [change.__dict__ for change in self.changes], "diff": self.diff, "report": self.report,
                "drift": list(self.drift), "conflicts": list(self.conflicts), "sessions": self.sessions,
                "progress": self.progress, "estimate": self.estimate.to_dict() if self.estimate else None,
                "confirmed": self.confirmed, "uncounted": self.uncounted}


@dataclass(frozen=True)
class Applied:
    version: str
    harnesses: tuple[str, ...]
    installed: tuple[str, ...] = field(default=())
    pushed: str | None = None  # The remote the workspace was pushed to.

    def to_dict(self) -> dict[str, Any]:
        return {"version": self.version, "harnesses": list(self.harnesses), "installed": list(self.installed),
                "pushed": self.pushed}


# --- the workspace ------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Place:
    """Where one harness's evolution lives in a project."""

    root: Path
    harness: Harness
    workspace: Path
    cache: Path


def _place(project: str | Path) -> Place:
    harness = project_harness(project)
    root = project_root(project)
    return Place(root, harness, root / WORKSPACE, root / CACHE)


def _current_branch(workspace: Path) -> str:
    return _git(workspace, "rev-parse", "--abbrev-ref", "HEAD").decode().strip()


def _proposal_version(workspace: Path) -> str | None:
    """The version of the open proposal, if the workspace is on one."""
    prefix = branch_name(workspace, "proposal", "")
    branch = _current_branch(workspace)
    return branch.removeprefix(prefix) if branch.startswith(prefix) else None


def _main(workspace: Path) -> str:
    return branch_name(workspace, "main", "").rstrip("/")


def _pending(workspace: Path) -> list[str]:
    return [line for line in _git(workspace, "status", "--porcelain").decode().splitlines() if line.strip()]


@contextmanager
def _locked(cache: Path) -> Iterator[None]:
    cache.mkdir(parents=True, exist_ok=True)
    with (cache / "evolve.lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("another `honed evolve` is running in this project") from None
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def _no_proposal(place: Place) -> None:
    if (version := _proposal_version(place.workspace)) is not None:
        raise ValueError(f"proposal {version} is open: apply or discard it first")
    if (version := _not_installed(place)) is not None:  # Its old files would be taken for hand edits, undoing it.
        raise ValueError(f"{version} was released but not installed: run `honed evolve apply` to finish it")


def _not_installed(place: Place) -> str | None:
    """The version of the workspace's release when the project has another one: ``apply`` stopped before installing."""
    from honed.resources.harness import installed_agents

    release = AgentConfig.from_workspace(place.workspace, journal=False)
    installed = installed_agents(place.root).get(release.name, {}).get(place.harness)
    return release.version if installed != release.version else None


def _behind_remote(workspace: Path) -> bool:
    main = _main(workspace)
    try:
        remote = _git(workspace, "rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{main}").decode().strip()
    except GitError:
        return False
    try:
        _git(workspace, "merge-base", "--is-ancestor", remote, main)
    except GitError:
        return True
    return False


def _installed_at(workspace: Path, release: AgentConfig) -> datetime | None:
    """When ``release`` was released (its branch's commit), or None for the adopted first version."""
    try:
        at = _git(workspace, "log", "-1", "--format=%cI", branch_name(workspace, "release", release.version or "")
                  ).decode().strip()
    except GitError:
        return None
    return datetime.fromisoformat(at) if at else None


def releases(project: str | Path = ".") -> list[tuple[datetime, str]]:
    """Every release of the project's evolved configuration with when it was released, oldest first."""
    return workspace_releases(_place(project).workspace)


def recipe_scales(module: ModuleType) -> list[RatingScale]:
    """The scales a recipe rates on: its ``SCALES``, or else those at its module level, then its ``SCHEMA``'s others."""
    if (declared := getattr(module, "SCALES", None)) is not None:
        return list(declared)
    scales: dict[str, RatingScale] = {}
    for attribute, scale in vars(module).items():
        if not isinstance(scale, RatingScale) or (other := scales.setdefault(scale.name, scale)) is scale:
            continue
        if scale.decays or other.decays:
            raise ValueError(f"the recipe has two different scales named {scale.name!r}, and one decays: set SCALES "
                             "to the scales it rates on")
        if attribute in ("USEFULNESS", "FAILURE_MODES"):  # The names reports took their scales from before SCALES.
            scales[scale.name] = scale
    if (schema := getattr(module, "SCHEMA", None)) is not None:
        for name, scale in ReflectionSchema.of(schema).scales.items():
            scales.setdefault(name, scale)
    return list(scales.values())


def _installed_scales(place: Place) -> list[RatingScale]:
    """The scales of the project's installed recipe; none when it is missing or does not load."""
    try:
        return recipe_scales(load_recipe(recipe_folder(place.root, place.harness) / "evolve.py"))
    except Exception:  # noqa: BLE001 -- a recipe is the user's code: importing it can raise anything
        return []


def record_uses(sessions: Sessions, project: Path, workspace: Path, harness: str, *,
                finder: UseFinder | None = None) -> int:
    """Record in ``workspace``'s journal what the project's sessions of ``harness`` used (``find_uses``), and commit it
    on the current branch; returns how many sessions were recorded, without a commit when none was. A session recorded
    before with the same end adds nothing, and one without a recorded end is left out. The index is read as it is."""
    found = find_uses(sessions, project, workspace, harnesses=[harness], finder=finder)
    lines = [Used(session=item.session, revision=item.revision, ended_at=datetime.fromisoformat(item.ended_at),
                  uses=item.uses) for item in found if item.ended_at is not None]
    new = Journal.load(workspace / JOURNAL_FILE).record_uses(*lines)
    if new:
        Journal.append(workspace / JOURNAL_FILE, new)
        commit_journal(workspace, f"Record the uses of {len(new)} session(s)")
    return len(new)


def _record_project_uses(place: Place) -> str:
    """Index the project's sessions and record their uses in its workspace; returns what the round's log says."""
    if place.harness not in USE_HARNESSES:
        return f"no uses recorded: they are not detected in {place.harness} sessions yet"
    with Sessions(default_index()) as sessions:
        sessions.add_harness_store(place.harness, place.root)
        sessions.add_reflections(place.root, workspace=place.workspace)  # They say which version a session used.
        return f"recorded the uses of {record_uses(sessions, place.root, place.workspace, place.harness)} session(s)"


def _changes(workspace: Path, base: str, head: str) -> tuple[Change, ...]:
    """The changes recorded between ``base`` and ``head``, with who made each."""
    commits = set(_git(workspace, "rev-list", f"{base}..{head}").decode().split())
    text = _git(workspace, "show", f"{head}:{JOURNAL_FILE}").decode()
    return tuple(Change(str(entry.target), entry.kind, getattr(entry, "reason", None), entry.extra.get("author"))
                 for entry in load_journal(text) if entry.commit in commits and entry.kind != "rated")


# --- commands -----------------------------------------------------------------------------------------------------


Recipe = Callable[[Evolution], AgentConfig | None]


def progress_page(project: str | Path) -> Path:
    """The page showing the current round live: ``.honed/cache/progress.html``."""
    return project_root(project) / CACHE / "progress.html"


def write_waiting_page(path: Path, message: str) -> None:
    """A page that says ``message`` and reloads itself, until the round's flow replaces it."""
    from honed.ui import FONTS, THEME_CSS, THEME_JS

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f'<meta http-equiv="refresh" content="2"><title>/evolve</title>\n{FONTS}<style>{THEME_CSS}</style></head>'
        '<body><div class="page"><header class="top"><div><div class="eyebrow">/evolve</div>'
        f'<h1>{message}</h1><div class="meta"><span>this page reloads itself</span></div></div>'
        '<div class="topright"><button id="theme" type="button" class="theme-toggle">◐ light</button></div></header>'
        f'</div><script id="honed-theme">{THEME_JS}</script></body></html>\n', encoding="utf-8")


def run(project: str | Path = ".", *, recipe: str | Path | Recipe | ModuleType | None = None,
        scales: Sequence[Any] = (), estimate_only: bool = False, spending: Spending | None = None,
        unattended: bool = False) -> Proposal:
    """Run a round (see the module): returns the proposal, or why there is none. ``recipe`` replaces the installed
    evolve skill's ``evolve.py``: another script (or one loaded already), or a ``propose`` function. ``scales`` replace
    the recipe's (``recipe_scales``); a function has only these. With ``estimate_only`` the recipe stops once it has
    estimated the round's cost (``Evolution.estimate``), before any model call. ``spending`` counts what the round
    uses and may cap it, and ``unattended`` says that nobody will review the proposal: a loop (``honed.evolve.loop``)
    gives both."""
    place = _place(project)
    root, workspace, cache = place.root, place.workspace, place.cache
    with _locked(cache):
        write_waiting_page(progress_page(root), "Preparing the round…")
        _settle(place.workspace)
        _no_proposal(place)
        if _pending(workspace):
            raise ValueError(f"the workspace has uncommitted edits: {_pending(workspace)}")
        if _behind_remote(workspace):
            raise ValueError(f"{_main(workspace)} is behind origin; fetch and fast-forward it first")
        if isinstance(recipe, ModuleType):
            module = recipe
        elif callable(recipe):
            module = ModuleType("honed_recipe")
            module.propose = recipe  # type: ignore[attr-defined]
        else:
            module = load_recipe(Path(recipe) if recipe is not None
                                 else recipe_folder(root, place.harness) / "evolve.py")
        rated_on: list[RatingScale] = list(scales) or recipe_scales(module)  # Before anything is recorded.
        drift = AgentConfig.from_workspace(workspace).sync_installation(root, [place.harness])
        release = drift.agent
        base = _git(workspace, "rev-parse", "HEAD").decode().strip()

        state_file = cache / "round.json"
        state = json.loads(state_file.read_text()) if state_file.is_file() else {}
        stamp = datetime.now(UTC).astimezone().strftime("%Y%m%d-%H%M%S")
        resumed = state.get("base") == base
        recorded = None  # What was recorded; a resumed round's candidates branched from what it recorded before.
        if not resumed and not estimate_only and any(scale.decays for scale in rated_on):
            recorded = _record_project_uses(place)
            release = release.reload()
            base = _git(workspace, "rev-parse", "HEAD").decode().strip()
        round_id = state["round"] if resumed else stamp
        if not resumed:  # A new round: never one an earlier round in the same second named.
            taken = _git(workspace, "branch", "--list", branch_name(workspace, "candidate", f"{stamp}*")).decode()
            suffix = 1
            while (cache / "rounds" / round_id).exists() or f"{round_id}/" in taken:
                suffix += 1
                round_id = f"{stamp}-{suffix}"
        folder = cache / "rounds" / round_id
        folder.mkdir(parents=True, exist_ok=True)
        state_file.write_text(json.dumps({"round": round_id, "base": base}))

        with Sessions(default_index()) as sessions:  # Where sessions and their reflections are kept.
            evolution = Evolution(root, release, round_id, folder, sessions, place.harness,
                                  _installed_at(workspace, release), progress=progress_page(root),
                                  estimate_only=estimate_only, spending=spending, unattended=unattended)
            evolution.log.info(f"round {round_id} on {release.name} {release.version} ({place.harness})")
            for entry in drift.entries:
                evolution.log.info(f"hand edit committed first: {entry.kind} {entry.target}")
            if recorded:
                evolution.log.info(recorded)
            before = (evolution.spending.tokens, evolution.spending.cost)
            stopped: str | None = "interrupted"
            try:
                result = module.propose(evolution)
                stopped = None
            except BudgetSpent as stop:
                stopped = str(stop)
                evolution.log.warning(f"stopped: {stop}")
                raise
            except Exception as error:
                stopped = f"{type(error).__name__}: {error}"
                evolution.log.exception("the round failed")
                raise
            finally:
                evolution.close()
                spent = (evolution.spending.tokens - before[0], evolution.spending.cost - before[1])
                made = {"at": datetime.now(UTC).isoformat(timespec="seconds"), "round": round_id,
                        "release": release.version, "recipe": sources(module), "honed": honed_version(),
                        "loop": unattended, "spent": {"tokens": spent[0], "cost": round(spent[1], 6)}}
                if stopped is not None and not estimate_only:
                    _keep_round(cache, {**made, "stopped": stopped})
                if evolution.progress.is_file():
                    shutil.copy(evolution.progress, folder / "progress.html")
            found, estimated = evolution.found, evolution.estimated
        drifted = tuple(f"{entry.kind} {entry.target}" for entry in drift.entries)
        uncounted = spent == (0, 0.0) and bool(evolution.reflected)
        if result is None or result.revision == release.revision:
            if not estimate_only:
                _keep_round(cache, {**made, "proposed": None, "reason": evolution.reason})
            _finish_round(workspace, folder, state_file)
            record_rejections(workspace, evolution.rejections)
            return Proposal(None, release.version, evolution.reason or "the recipe proposed no change",
                            drift=drifted, conflicts=drift.conflicts, sessions=found,
                            progress=str(folder / "progress.html"), estimate=estimated, uncounted=uncounted)

        root_of_result = result.workspace
        assert root_of_result is not None
        commit_journal(root_of_result)
        # With the proposal, not on main: apply only moves main forward. A discarded proposal's are carried over.
        record_rejections(root_of_result, evolution.rejections)
        head = _git(root_of_result, "rev-parse", "HEAD").decode().strip()
        version = bump_version(release.version, "patch")
        _keep_round(cache, {**made, "proposed": version, "confirmed": evolution.confirmed})
        _git(workspace, "branch", "-f", branch_name(workspace, "proposal", version), head)
        _finish_round(workspace, folder, state_file)
        _git(workspace, "checkout", "-q", branch_name(workspace, "proposal", version))
        report = folder / "report.html"
        _write_report(workspace, report, rated_on)
        proposed = AgentConfig.from_workspace(workspace)
        diff = release.diff(proposed)
        (folder / "diff.patch").write_text(diff, encoding="utf-8")
        return Proposal(version, release.version, None, _changes(workspace, base, head), diff, str(report),
                        drifted, drift.conflicts, found, str(folder / "progress.html"), estimated, evolution.confirmed,
                        uncounted)


def _keep_round(cache: Path, record: dict[str, Any]) -> None:
    """Add a line to ``rounds.jsonl``: which recipe a call of ``run`` ran (its files' hashes) with which honed, what
    came of it and what that call spent. A round that stopped and was carried on has a line for each call."""
    with (cache / ROUNDS).open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, ensure_ascii=False) + "\n")


def _finish_round(workspace: Path, folder: Path, state_file: Path) -> None:
    """Remove the round's worktrees (their branches stay, for the report) and its resume state."""
    for kind in ("candidates", "merged"):
        base = folder / kind
        worktrees = [base] if kind == "merged" else (sorted(base.iterdir()) if base.is_dir() else [])
        for tree in worktrees:
            if (tree / ".git").exists():
                _git(workspace, "worktree", "remove", "--force", str(tree))
    state_file.unlink(missing_ok=True)


def _write_report(workspace: Path, path: Path, scales: list[RatingScale]) -> None:
    from honed.resources.report import write_report

    write_report(workspace, path, scales=scales)


def diff(project: str | Path = ".") -> Proposal:
    """The open proposal, edits not yet amended included, against the installed release."""
    workspace = _place(project).workspace
    version = _proposal_version(workspace)
    if version is None:
        raise ValueError("no proposal is open; run `honed evolve` first")
    main = _main(workspace)
    release = agent_at(workspace, main)
    assert release is not None
    current = AgentConfig.from_workspace(workspace)
    base = _git(workspace, "merge-base", main, "HEAD").decode().strip()
    head = _git(workspace, "rev-parse", "HEAD").decode().strip()
    return Proposal(version, release.version, None, _changes(workspace, base, head), release.diff(current))


def amend(project: str | Path = ".", message: str = "", *, author: str = "user") -> tuple[str, ...]:
    """Commit the edits made in the workspace to the open proposal as one change with ``message`` as its reason,
    checked as a curator's commit is; returns what changed."""
    place = _place(project)
    workspace = place.workspace
    with _locked(place.cache):
        if _proposal_version(workspace) is None:
            raise ValueError("no proposal is open; amend one after `honed evolve` proposes it")
        before = _git(workspace, "rev-parse", "HEAD").decode().strip()
        tools = CurationTools(workspace, author, email="user@honed.local", frozen_allowed=True)
        tools.commit_change(message)
        journal = Journal.load(workspace / JOURNAL_FILE)
        entries = record_commits(workspace, journal, since=before, amendment=True)
        if entries:
            Journal.append(workspace / JOURNAL_FILE, entries)
            _git(workspace, "add", JOURNAL_FILE)
            commit(workspace, f"Record amendment: {message.strip().splitlines()[0]}")
        return tools.commits[-1].changed


def _half_release(workspace: Path) -> list[str]:
    """The files a release wrote and did not commit, because it stopped: ``agent.json`` with another version and nothing
    else changed, and ``RATINGS.md``, a view. Empty when anything else is uncommitted: those are someone's edits."""
    pending = {line[3:] for line in _pending(workspace)}
    if MANIFEST not in pending or pending - {MANIFEST, RATINGS_FILE}:
        return []
    try:
        now = json.loads((workspace / MANIFEST).read_text(encoding="utf-8"))
    except ValueError:
        return []
    before = json.loads(_git(workspace, "show", f"HEAD:{MANIFEST}"))
    return sorted(pending) if {**now, "version": None} == {**before, "version": None} else []


def _merged(workspace: Path, ref: str) -> bool:
    """Whether ``main`` has ``ref``."""
    try:
        _git(workspace, "merge-base", "--is-ancestor", ref, _main(workspace))
    except GitError:
        return False
    return True


def _is_release(workspace: Path, version: str) -> bool:
    """Whether the workspace's last commit is the one that released ``version``."""
    head = agent_at(workspace, "HEAD")
    if head is None or head.version != version:
        return False
    try:
        before = agent_at(workspace, "HEAD~1")
    except GitError:  # The first commit.
        return False
    return before is None or before.version != version


def _has(workspace: Path, ref: str) -> bool:
    try:
        _git(workspace, "rev-parse", "--verify", "--quiet", ref)
    except GitError:
        return False
    return True


def _settle(workspace: Path) -> None:
    """Bring what a stopped release left to one of two states: the proposal is open, or it is released and its branch
    is gone. Only what the release itself wrote is undone."""
    if half := _half_release(workspace):
        _git(workspace, "reset", "-q", "--", *half)
        kept = [name for name in half if _has(workspace, f"HEAD:{name}")]
        _git(workspace, "checkout", "-q", "--", *kept)
        for name in set(half) - set(kept):
            (workspace / name).unlink(missing_ok=True)
    main = _main(workspace)
    if _proposal_version(workspace) is not None and _merged(workspace, "HEAD"):
        _git(workspace, "checkout", "-q", main)
    if _current_branch(workspace) != main:
        return
    prefix = branch_name(workspace, "proposal", "")
    for ref in _git(workspace, "for-each-ref", "--format=%(refname)", f"refs/heads/{prefix}").decode().split():
        branch = ref.removeprefix("refs/heads/")
        if _merged(workspace, ref):
            _git(workspace, "branch", "-q", "-D", branch)
        elif not _pending(workspace) and (made := agent_at(workspace, ref)) is not None and (
                made.version == branch.removeprefix(prefix)):  # Released, and main not moved to it yet.
            _git(workspace, "checkout", "-q", branch)
            return


def _drop_unfinished_release(workspace: Path, version: str) -> None:
    """Remove the branch of a release of ``version`` that never got to ``main``: it would block the next one, which gets
    the same number. One the remote has is not this workspace's to remove."""
    branch = branch_name(workspace, "release", version)
    if (_has(workspace, f"refs/heads/{branch}") and not _merged(workspace, f"refs/heads/{branch}")
            and not _has(workspace, f"refs/remotes/origin/{branch}")):
        _git(workspace, "branch", "-q", "-D", branch)


def _unpushed(workspace: Path) -> bool:
    """Whether the remote lacks something of ``main``, as far as the last push or fetch tells."""
    remote = f"refs/remotes/origin/{_main(workspace)}"
    return not _has(workspace, remote) or bool(
        _git(workspace, "rev-list", "-1", f"{remote}..{_main(workspace)}").strip())


def _push(workspace: Path, version: str) -> None:
    """Push ``main`` and the releases on it, those held back earlier included."""
    main, releases = _main(workspace), f"refs/heads/{branch_name(workspace, 'release', '')}"
    branches = _git(workspace, "for-each-ref", "--format=%(refname)", f"--merged={main}", releases).decode().split()
    try:
        _git(workspace, "push", "-q", "origin", main, *branches)
    except GitError as error:
        raise ValueError(f"{version} is released and installed, but not pushed: {error}. `honed evolve apply` tries "
                         "again") from error


def apply(project: str | Path = ".", *, push: bool | None = None) -> Applied:
    """Release the open proposal, move the workspace's ``main`` to it, and install it. With ``push`` (by default,
    when the workspace has a remote), ``main`` and the releases on it are pushed to the workspace's ``origin``. The
    project then shows the submodule moved, next to the installed files: commit them together.

    Called again after it stopped, or after its push failed, it does what was left, pushing if that call was to. Without
    a proposal, ``push=True`` pushes what was held back."""
    place = _place(project)
    workspace, marker = place.workspace, place.cache / APPLYING
    with _locked(place.cache):
        _settle(workspace)
        main, version, remote = _main(workspace), _proposal_version(workspace), remote_of(place.root)
        going_on = version is None
        if version is None:
            version = AgentConfig.from_workspace(workspace, journal=False).version or ""
        started = json.loads(marker.read_text(encoding="utf-8")) if marker.is_file() else {}
        if started.get("version") != version or not (going_on or _is_release(workspace, version)):
            started = {}  # Of another release.
        if going_on and _not_installed(place) is None and not started.get("push") and not (
                push and remote is not None and _unpushed(workspace)):
            held = remote is not None and _unpushed(workspace)
            raise ValueError("no proposal is open; run `honed evolve` first"
                             + (", or push what the remote lacks with `honed evolve apply --push`" if held else ""))
        if not going_on and (pending := _pending(workspace)):
            raise ValueError(f"amend or undo the workspace's edits first: {pending}")
        if push is None:
            push = remote is not None and started.get("push", True)
        if push and remote is None:
            raise ValueError("the workspace has no remote to push to: run `honed evolve remote URL` first")
        release_branch = branch_name(workspace, "release", version)
        if not going_on:
            proposal_branch = _current_branch(workspace)
            try:  # Before the release is made.
                _git(workspace, "merge-base", "--is-ancestor", main, "HEAD")
            except GitError:
                raise ValueError(f"{main} moved since the proposal was made; discard it and run again") from None
        marker.write_text(json.dumps({"version": version, "push": push}), encoding="utf-8")
        if not going_on:
            if not _is_release(workspace, version):
                _drop_unfinished_release(workspace, version)
                AgentConfig.from_workspace(workspace).release(version, include_scales=True,
                                                              scales=_installed_scales(place))
            elif not _has(workspace, f"refs/heads/{release_branch}"):
                _git(workspace, "branch", release_branch)
            _git(workspace, "branch", "-f", main, "HEAD")  # Forward only: main is an ancestor.
            _git(workspace, "checkout", "-q", main)
            _git(workspace, "branch", "-q", "-D", proposal_branch)
        elif _is_release(workspace, version) and not _has(workspace, f"refs/heads/{release_branch}"):
            _git(workspace, "branch", release_branch)  # A rollback stopped before it.
        released = AgentConfig.from_workspace(workspace)
        installed = released.install(place.harness, place.root, force=True).files
        if push:
            _push(workspace, version)
        marker.unlink()
        return Applied(version, (place.harness,), tuple(installed), remote if push else None)


def discard(project: str | Path = ".", reason: str | None = None) -> str:
    """Drop the open proposal and its edits; the workspace goes back to the installed release. That it was refused, and
    ``reason``, is recorded there (``rejections.jsonl``), so later curators do not propose it again."""
    place = _place(project)
    workspace = place.workspace
    with _locked(place.cache):
        _settle(workspace)
        version = _proposal_version(workspace)
        if version is None:
            if (made := _not_installed(place)) is not None:
                raise ValueError(f"{made} is released already, but not installed: `honed evolve apply` finishes it, "
                                 "and `honed evolve rollback VERSION` then goes back")
            raise ValueError("no proposal is open")
        proposal_branch, main = _current_branch(workspace), _main(workspace)
        head = _git(workspace, "rev-parse", "HEAD").decode().strip()
        base = _git(workspace, "merge-base", main, head).decode().strip()
        proposed, release = agent_at(workspace, head), agent_at(workspace, main)
        why = (reason or "").strip()
        _git(workspace, "checkout", "-q", "--force", proposal_branch)  # Its edits go, its own records are read.
        refused = [*read_rejections(workspace), rejection(
            proposed.revision if proposed else None, release.version if release else None,
            f"discarded by the user: {why}" if why else "discarded by the user, who gave no reason",
            [vars(change) for change in _changes(workspace, base, head)])]
        _git(workspace, "checkout", "-q", "--force", main)
        _git(workspace, "clean", "-q", "-fd", "--", ".")
        _drop_unfinished_release(workspace, version)
        (place.cache / APPLYING).unlink(missing_ok=True)
        record_rejections(workspace, refused)
        _git(workspace, "branch", "-D", proposal_branch)
        return version


def ignore(project: str | Path, patterns: Sequence[str], *, remove: bool = False) -> AgentConfig:
    """Ignore ``patterns`` (or stop) in the installed release, and install it so their files are left alone."""
    place = _place(project)
    with _locked(place.cache):
        _settle(place.workspace)
        _no_proposal(place)
        agent = AgentConfig.from_workspace(place.workspace).ignore_targets(patterns, remove=remove)
        if remove:
            agent = agent.sync_installation(place.root, [place.harness],
                                            message="Adopt what is no longer ignored").agent
        agent.install(place.harness, place.root, force=True)
        return agent


def _released(workspace: Path, version: str) -> AgentConfig:
    """The configuration of release ``version``. The first version was adopted, not released: it has no branch."""
    refs = {name: ref for name, (_, ref) in release_refs(workspace).items()}
    found = agent_at(workspace, refs[version]) if version in refs else None
    if found is None:
        for commit_id in _git(workspace, "rev-list", "--reverse", _main(workspace)).decode().split():
            if (first := agent_at(workspace, commit_id)) is not None:
                refs, found = {first.version or "": "", **refs}, first if first.version == version else None
                break
    if found is None:
        raise ValueError(f"no release {version}; there are {', '.join(refs)}")
    return found


def rollback(project: str | Path, version: str) -> Applied:
    """Install release ``version`` again, as a new version on top of the installed one (history is kept)."""
    place = _place(project)
    workspace = place.workspace
    with _locked(place.cache):
        _settle(place.workspace)
        _no_proposal(place)
        old = _released(workspace, version)
        current = AgentConfig.from_workspace(workspace)
        restored = current.model_copy(update={key: getattr(old, key) for key in (
            "skills", "context", "resources", "extensions", "hooks", "mcps", "owns_hooks")})
        restored._workspace = workspace
        from honed.resources.git import commit_configuration

        commit_configuration(restored, f"Roll back to {version}", author="user")
        following = bump_version(current.version, "patch")
        _drop_unfinished_release(workspace, following)
        marker = place.cache / APPLYING  # If this stops, ``apply`` finishes it, and does not push it either.
        marker.write_text(json.dumps({"version": following, "push": False}), encoding="utf-8")
        released = AgentConfig.from_workspace(workspace).release(following, include_scales=True)
        released.install(place.harness, place.root, force=True)
        marker.unlink()
        return Applied(released.version or "", (place.harness,))


def status(project: str | Path = ".") -> dict[str, Any]:
    """Where the project's evolution stands."""
    place = _place(project)
    agent = AgentConfig.from_workspace(place.workspace)
    main = agent_at(place.workspace, _main(place.workspace))
    recipe = recipe_folder(place.root, place.harness) / "evolve.py"
    return {"project": str(place.root), "harness": place.harness, "agent": agent.name,
            "installed": main.version if main else None, "proposal": _proposal_version(place.workspace),
            "unfinished": _not_installed(place),  # Released, and not installed: ``apply`` finishes it.
            "runtime": recipe_runtime(recipe), "recipe": str(recipe), "remote": remote_of(place.root),
            "ignored": agent.ignore,
            "skills": sorted(agent.skills), "context": sorted(agent.context), "hooks": sorted(agent.hooks),
            **_reflection_status(place, main)}


def _reflection_status(place: Place, release: AgentConfig | None) -> dict[str, Any]:
    """The reflect skill, and the reflections kept in the session index for the project: how many, how many not yet
    joined to their session, and how many of its indexed sessions have one on the installed release."""
    from honed.resources.harness import installed_agents

    from .setup import EVOLVE_AGENT, REFLECT

    skill = recipe_folder(place.root, place.harness).parent / REFLECT / "SKILL.md"
    state: dict[str, Any] = {
        "reflect": skill.is_file() and place.harness in installed_agents(place.root).get(EVOLVE_AGENT, {}),
        "index": str(default_index()),
    }
    with Sessions(default_index()) as sessions:
        project = f"cwd:{quoted(str(place.root))}"
        state["unbound"] = sessions.count(f"select:reflection {project} bound:no")
        state["reflections"] = sessions.count(f"select:reflection {project}")
        if release is not None:
            ours = f"select:session {project} harness:{quoted(place.harness)}"
            total = sessions.count(ours)
            reflected = sessions.count(f"{ours} revision:{quoted(release.revision or '')}")
            state["sessions_reflected"] = f"{reflected} of {total} indexed session(s) on {release.version}"
    return state
