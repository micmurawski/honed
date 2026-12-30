"""Curation: a curator edits an AgentConfig's workspace in response to reflection items, one commit per change.

The curator works in a clone of the workspace at a base commit ``B``, whose markers give every
section's lineage ID; with ``scales``, its prompt adds every section's ratings so far. It edits
files directly and commits through honed's ``commit_change`` tool — one change per commit, the
reason as its message — and ends with ``finish``. Recording the commits after ``B`` (or Kept
entries, when there are none) extends the journal; the candidate lands in the workspace as branch
``curation/<id>``. The current branch is left as it was — unless the agent is a worktree
(``agent.to_worktree``), which then moves forward to the curated result: a candidate's worktree
*is* its pipeline's outcome.
"""

from __future__ import annotations

import copy
import re
import shutil
import tempfile
import uuid
from abc import abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from honed.reflection import Reflection
from honed.reflection.carry import carried_note
from honed.reflection.mcp import ToolSpec, serve
from honed.reflection.runtimes import RUNTIMES, ReflectionError, Runtime
from honed.resources.agent import RATINGS_FILE, AgentConfig
from honed.resources.changes import detect_changes, frozen_changes
from honed.resources.files import AgentFiles
from honed.resources.git import _git, agent_at, branch_name, commit, commit_journal, is_worktree, record_commits
from honed.resources.journal import Entry, Journal, Kept, dump_journal, locate, take_out
from honed.resources.ratings import RatingPolicy, RatingScale, since_last_modification
from honed.resources.reflection import REFERENCE_PATTERN, ReflectionItem
from honed.resources.rejections import REJECTIONS_FILE, read_rejections, rejections_outline
from honed.resources.targets import STRUCTURED_KINDS, ResourceTarget
from honed.resources.views import agent_outline
from honed.resources.workspace import JOURNAL_FILE, MANIFEST, mark_new_targets, read_workspace
from honed.roles import Role
from honed.sandbox import Sandbox

PROTECTED = (JOURNAL_FILE, MANIFEST, ".gitattributes")

INSTRUCTIONS = """You are improving an AI agent's configuration — instructions, skills, hooks, prompts, and supporting
resources — in response to evidence-based reviews. Reviews use the usefulness scale: helpful guidance contributed
to the work, harmful guidance contributed to a problem, and neutral guidance made no material difference despite
being evidenced. Treat ratings as evidence to assess, not commands to change every rated line.

Make the smallest changes that address supported causes. Prefer concise, reusable procedures and decision rules
that can help across domains. Do not encode one-off answers, unexplained task details, or assumed domain knowledge
as general guidance. Preserve useful behavior outside the reported problem; do not rewrite for style alone. Keeping
the configuration unchanged is valid when evidence does not justify a change. Do not invent behavior, causes, or
requirements absent from the reviews."""

WORKSPACE = """The configuration is in `{workspace}`; edit its files there. You cannot run commands.

Every section heading, code file, and hooks/MCP entry carries a marker with the section's ID —
`<!-- res_… -->` after a heading, `# res_…` on a code file's first line, `// res_…` after a JSONC
entry's key. Keep a section's marker on its heading when you edit, move,
or rename it: that is how the section's history follows it. A new section needs no marker; deleting a
section deletes its marker; never copy a marker. `journal.jsonl` (the history of every section) may be
read but not edited; neither may `agent.json`."""

REJECTED = """## Changes rejected before

These changes were tried in earlier rounds and rejected; they are not in the configuration. Newest first, with the
verdict and what each changed. Do not make one again, reworded or moved, unless the reflections show something its
verdict does not answer; then say in the commit what is different this time.

{rejections}"""

FROZEN = """These parts are frozen: they belong to the configuration but are not yours to change, and your edits to
them are undone: {patterns}."""

COMMITTING = """Commit every change with `commit_change(message)`: it commits everything you edited since the
last commit. Make **one change per commit** — one section or resource — and write **the reason as the
message**: what was wrong, citing the ratings it answers (e.g. `reflection_…#/ratings/2`), and what the
change does. When you are done, call `finish(summary)`. If you changed nothing, the summary is your
reason for keeping the configuration as it is."""


class CurationError(ReflectionError):
    """A curation could not be completed; ``code`` classifies why."""


@dataclass(frozen=True)
class Commit:
    sha: str
    message: str
    changed: tuple[str, ...]  # The targets it changed, e.g. ``Modified skill:retry#Retry > Limits``.


@dataclass(frozen=True)
class Curation:
    """One curator run: its candidate branch, commits, and the journal entries recording them."""

    id: str
    workspace: Path
    base: str
    branch: str
    head: str
    commits: tuple[Commit, ...]
    entries: tuple[Entry, ...]
    summary: str
    curator: dict[str, Any]
    reflections: tuple[str, ...] = ()
    at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def changed(self) -> bool:
        return bool(self.commits)

    def candidate(self) -> AgentConfig:
        """The curated configuration, as committed on the candidate branch."""
        agent = agent_at(self.workspace, self.head)
        if agent is None:
            raise ValueError(f"no workspace at {self.head}")
        return agent


def readable_files(journal: Journal, scales: Sequence[RatingScale]) -> dict[str, str | None]:
    """The files an agent's clone shows differently from its commits, as the ``view`` of ``CurationTools``: the journal
    when ``Journal.readable`` leaves something out; and no ``RATINGS.md`` when a scale decays, since the last
    release's may show a rating dropped since. Empty when nothing differs."""
    view: dict[str, str | None] = {}
    readable = journal.readable(scales)
    if readable != journal:
        view[JOURNAL_FILE] = dump_journal(readable.entries, readable.reflections, readable.uses)
    if any(scale.decays for scale in scales):
        view[RATINGS_FILE] = None
    return view


def held_out_view(clone: Path) -> dict[str, str | None]:
    """``verifications.jsonl`` without its held-out runs, as a ``view`` of ``CurationTools``; empty when it has none.
    No curator or merger may work from a test score. The clone's git history still holds the file as committed."""
    from honed.verification.record import VERIFICATIONS_FILE, without_held_out

    file = clone / VERIFICATIONS_FILE
    if not file.is_file():
        return {}
    text = file.read_bytes().decode()
    readable = without_held_out(text)
    return {VERIFICATIONS_FILE: readable} if readable != text else {}


def rejections_view(clone: Path) -> dict[str, str | None]:
    """``rejections.jsonl`` as committed, as a ``view`` of ``CurationTools``: a curator may read it, not change it."""
    file = clone / REJECTIONS_FILE
    return {REJECTIONS_FILE: file.read_bytes().decode() if file.is_file() else None}


class CurationTools:
    """``commit_change`` and ``finish``, acting on the curator's clone. A person amending a workspace uses them too,
    with ``frozen_allowed``: frozen parts are only kept from curators and mergers.

    ``view`` gives files that the clone shows differently from its commits: the text of each, or ``None`` for one that
    must be absent. They are written now and kept that way until ``end_view``; git is told to skip them, so every
    commit has them as its parent does."""

    def __init__(self, clone: Path, author: str, *, email: str = "curator@honed.local", frozen_allowed: bool = False,
                 view: Mapping[str, str | None] | None = None):
        self.clone, self.author, self.email, self.frozen_allowed = clone, author, email, frozen_allowed
        self.view = dict(view or {})
        self.commits: list[Commit] = []
        self.summary: str | None = None
        self._skipped = _git(clone, "ls-files", "--", *self.view).decode().splitlines() if self.view else []
        if self._skipped:
            _git(clone, "update-index", "--skip-worktree", "--", *self._skipped)
        self._restore_view()

    def _restore_view(self) -> list[str]:
        """Write the viewed files that are not as in the view; returns their paths."""
        restored = []
        for path, text in self.view.items():
            file = self.clone / path
            if file.is_dir() and not file.is_symlink():
                shutil.rmtree(file)
            elif file.is_file() and text is not None and file.read_bytes() == text.encode():
                continue
            elif file.exists() or file.is_symlink():
                file.unlink()
            elif text is None:
                continue
            if text is not None:
                file.write_bytes(text.encode())
            restored.append(path)
        return restored

    def end_view(self) -> None:
        """Put the committed files back in place of the view, once the agent's work is over."""
        self._restore_view()
        if self._skipped:
            _git(self.clone, "update-index", "--no-skip-worktree", "--", *self._skipped)
            _git(self.clone, "checkout", "-q", "HEAD", "--", *self._skipped)
        self.view, self._skipped = {}, []

    def _pending(self) -> list[str]:
        status = _git(self.clone, "status", "--porcelain", "-uall").decode()
        return [line[3:].split(" -> ")[-1].strip('"') for line in status.splitlines() if line.strip()]

    def _discard_protected(self) -> list[str]:
        restored = self._restore_view()
        touched = [path for path in self._pending() if path in PROTECTED]
        for path in touched:
            _git(self.clone, "checkout", "-q", "HEAD", "--", path)
        return restored + touched

    def _discard_frozen(self) -> list[str]:
        """Restore the files of frozen resources the edits touched; refuse edits to frozen sections of other files."""
        before = agent_at(self.clone, "HEAD")
        if before is None or not before.frozen or self.frozen_allowed:
            return []
        try:
            after = read_workspace(self.clone, journal=False)
        except ValueError:
            return []  # The read-back check reports it.
        restored: list[str] = []
        for entry in frozen_changes(before, after):
            resource = entry.target.resource
            if not before.is_frozen(resource) or resource.kind in STRUCTURED_KINDS:
                continue
            owner = before if resource in before.files().targets else after
            path = owner.files().span(resource).path
            if path in restored:
                continue
            if path in before.files().files:
                _git(self.clone, "checkout", "-q", "HEAD", "--", path)
            else:
                (self.clone / path).unlink(missing_ok=True)
            restored.append(path)
        if left := frozen_changes(before, read_workspace(self.clone, journal=False)):
            raise ValueError("Nothing was committed: these are frozen and may not be changed; undo your edits to "
                             "them: " + ", ".join(str(entry.target) for entry in left))
        return restored

    def commit_change(self, message: str) -> str:
        if not message.strip():
            raise ValueError("The message must give the reason for the change.")
        discarded = self._discard_protected() + self._discard_frozen()
        note = f"{', '.join(discarded)} may not be edited; your edits to it were discarded. " if discarded else ""
        if not self._pending():
            raise ValueError(note + "There are no edits to commit.")
        try:
            read_workspace(self.clone, journal=False)
        except ValueError as exc:
            raise ValueError(f"{note}Nothing was committed: the configuration does not read back ({exc}). Fix it "
                             "and commit again.") from None
        if marked := mark_new_targets(self.clone):  # So a later rename is a move, not a new history.
            note += ("Marked " + ", ".join(f"{target} as {identifier}" for target, identifier in marked.items())
                     + "; keep these markers. ")
        before = agent_at(self.clone, "HEAD")
        _git(self.clone, "add", "-A")
        sha = commit(self.clone, message.strip(), author=self.author, email=self.email)
        after = agent_at(self.clone, sha)
        changed = tuple(f"{entry.kind.capitalize()} {entry.target}"
                        for entry in (detect_changes(before, after) if after is not None else []))
        self.commits.append(Commit(sha, message.strip(), changed))
        reply = f"{note}Committed {sha[:10]}: " + ("; ".join(changed) or "no configuration change (markers only)")
        if len(changed) > 1:
            reply += (". This commit changed several targets; make one change per commit unless they are one "
                      "change.")
        return reply

    def finish(self, summary: str) -> str:
        if not summary.strip():
            raise ValueError("The summary must not be empty.")
        self._discard_protected()
        if pending := self._pending():
            raise ValueError("Commit or undo your remaining edits first: " + ", ".join(pending))
        self.summary = summary.strip()
        return "Curation finished. End your turn."

    def specs(self) -> list[ToolSpec]:
        return [
            ToolSpec(self.commit_change, "Commit everything edited since the last commit as one change. "
                     "`message` is the reason for the change.", read_only=False),
            ToolSpec(self.finish, "Finish the curation once every change is committed. `summary` sums up what "
                     "you changed, or why you kept the configuration as it is.", read_only=False),
        ]


@dataclass
class CurationContext:
    """What a curator works with: its clone of the workspace (on the candidate branch), the reflections and where
    their ratings landed, and the tools that commit its edits. A procedural curator edits files in ``clone`` and
    calls ``tools.commit_change(reason)`` per change; its return value is the summary."""

    prompt: str
    agent: AgentConfig
    reflections: Sequence[Reflection]
    items: list[_Item]
    clone: Path
    tools: CurationTools
    outline: str | None
    frozen: Sequence[str]
    rejections: str = ""  # The changes refused in earlier rounds (``rejections_outline``); "" when there are none.

    @property
    def rejected(self) -> str:
        """The prompt's section on the changes refused before, or "" without any."""
        return REJECTED.format(rejections=self.rejections) if self.rejections else ""

    @property
    def files(self) -> AgentFiles:
        """The clone's configuration as it stands now (after the edits committed so far)."""
        return read_workspace(self.clone, journal=False).files()

    def message(self) -> str:
        """The task as an agentic curator is given it."""
        return _message(self.prompt, self.reflections, self.items, self.clone, self.outline, self.frozen,
                        self.rejected)


class BaseCurator(Role):
    """Curates a workspace in response to reflections. Every kind works the same way around its own ``work``: a clone
    on a new ``curation/…`` branch, commits checked by ``CurationTools`` (protected and frozen files kept), the journal
    recording each change with its reason (or what was kept, and why), and the branch fetched back."""

    @property
    @abstractmethod
    def author(self) -> str:
        """Who the commits are by, e.g. ``curator (codex)``."""

    @abstractmethod
    def stamp(self) -> dict[str, Any]:
        """What every journal entry records about the curator."""

    @abstractmethod
    def work(self, context: CurationContext) -> tuple[str | None, dict[str, Any]]:
        """Make and commit the changes; return the summary (None: the curator did not finish) and what to record
        about the work (its session, its usage)."""

    def curate(
        self,
        prompt: str,
        reflections: Sequence[Reflection],
        agent: AgentConfig,
        *,
        scales: RatingScale | Sequence[RatingScale] = (),
        policy: RatingPolicy | None = None,
        **extra: Any,
    ) -> Curation:
        """Curate ``agent``'s workspace in response to ``reflections`` (already added to its journal).

        With ``scales``, the prompt lists every section with its ratings so far on them (under
        ``policy``, default ``since_last_modification``), and neither the reflections (``shown``) nor the
        clone's files (``readable_files``) show a rating dropped by their decay; nor do
        the files show a held-out run (``held_out_view``). Uncommitted
        journal entries are committed, so the curator reads the current journal. The prompt also lists the changes
        refused before (``rejections.jsonl``), so they are not made again. ``extra`` is stored on every entry.
        """
        root = agent.checked_workspace("curate")
        policy = policy or since_last_modification
        outline = agent_outline(agent, scales, ids=True, policy=policy) if scales else None
        commit_journal(root)
        if dirty := [line for line in _git(root, "status", "--porcelain").decode().splitlines() if line.strip()]:
            raise ValueError(f"commit or undo the workspace's pending edits first: {dirty}")
        base = _git(root, "rev-parse", "HEAD").decode().strip()
        journal = Journal.load(root / JOURNAL_FILE)
        rated_on = [scales] if isinstance(scales, RatingScale) else scales
        given, items = shown(reflections, _items(reflections, journal), journal, rated_on)
        identifier = "curation_" + uuid.uuid4().hex
        branch = branch_name(root, "curation", identifier.removeprefix("curation_")[:12])
        stamp = {"curation": identifier, **self.stamp(), **extra}
        with tempfile.TemporaryDirectory(prefix="honed-curation-") as directory:
            clone = Path(directory).resolve() / "agent"
            _git(Path(directory), "clone", "-q", "--no-checkout", str(root), str(clone))
            _git(clone, "checkout", "-q", "-b", branch, base)
            tools = CurationTools(clone, self.author, view={
                **readable_files(journal, rated_on), **held_out_view(clone), **rejections_view(clone)})
            refused = rejections_outline(read_rejections(clone), current=agent.revision)
            context = CurationContext(prompt, agent, given, items, clone, tools, outline, agent.frozen, refused)
            summary, record = self.work(context)
            if summary is None:
                raise CurationError("no_finish", f"The curator ended without calling finish "
                                    f"({len(tools.commits)} commit(s) made)")
            tools.end_view()
            if record.get("usage"):  # On every entry; the curation's ID tells readers to count it once.
                stamp["usage"] = record["usage"]
            recorded: list[Entry] = list(record_commits(clone, journal, since=base, **stamp))
            if not recorded:
                revision = read_workspace(clone, journal=False).revision
                recorded = [Kept(target=target, revision=revision, reason=summary, extra=stamp)
                            for target in _kept_targets(items, journal)]
                journal.record(*recorded)
            if recorded:
                Journal.append(clone / JOURNAL_FILE, recorded)
                _git(clone, "add", JOURNAL_FILE)
                commit(clone, f"Record {identifier}")
            head = _git(clone, "rev-parse", "HEAD").decode().strip()
            _git(root, "fetch", "-q", str(clone), f"{branch}:{branch}")
            if is_worktree(root):  # A candidate's worktree becomes the curated result.
                _git(root, "merge", "-q", "--ff-only", branch)
        return Curation(identifier, root, base, branch, head, tuple(tools.commits), tuple(recorded), summary,
                        {**self.describe(), **record}, tuple(reflection.id for reflection in reflections))


class Curator(BaseCurator):
    """The agentic curator: a harness and a model, editing the clone and committing through MCP tools.

        curator = Curator("codex")
        curation = curator.curate(PROMPT, reflections, agent, scales=[usefulness])
        curation.branch, curation.commits, curation.entries
    """

    kind = "agentic"

    def __init__(self, harness: str = "codex", *, model: str | None = None, effort: str | None = None,
                 timeout: float = 1800, runtime: Runtime | None = None, sandbox: Sandbox | None = None):
        """``sandbox`` is where the harness runs (default: on this machine; see ``honed.sandbox``)."""
        if runtime is None:
            if harness not in RUNTIMES or harness == "antigravity":
                raise ValueError(f"no curator runtime for {harness!r}; available: codex, claude, pi, opencode")
            runtime = RUNTIMES[harness](model=model, effort=effort, timeout=timeout, sandbox=sandbox)
        elif sandbox is not None:
            raise ValueError("give the sandbox to the runtime, not to the curator")
        self.runtime = runtime

    @property
    def harness(self) -> str:
        return self.runtime.harness

    @property
    def author(self) -> str:
        return f"curator ({self.harness})"

    def describe(self) -> dict[str, Any]:
        return {"harness": self.harness, "model": self.runtime.model}

    def stamp(self) -> dict[str, Any]:
        return {"curator": self.harness, **({"model": self.runtime.model} if self.runtime.model else {})}

    def work(self, context: CurationContext) -> tuple[str | None, dict[str, Any]]:
        with serve(context.tools.specs()) as endpoint, \
                self.runtime.conversation(context.clone, endpoint, edit=True) as talk:
            talk.send(context.message())
        return context.tools.summary, {"session": talk.id, **({"usage": talk.usage.to_dict()} if talk.usage else {})}


AgenticCurator = Curator


@dataclass(frozen=True)
class _Item:
    reflection: Reflection
    item: ReflectionItem
    targets: tuple[tuple[ResourceTarget, str, bool], ...]  # (current address, lineage ID, removed since)


def _items(reflections: Sequence[Reflection], journal: Journal) -> list[_Item]:
    """Each reflection item with the targets its ratings landed on, followed to their current addresses."""
    where: dict[str, tuple[ResourceTarget, str, bool]] = {}
    for lineage in journal.lineages():
        for entry in lineage.entries:
            where[entry.id] = (lineage.target, lineage.id, lineage.removed)
    by_item: dict[tuple[str, str], list[tuple[ResourceTarget, str, bool]]] = {}
    for rating in journal.ratings():
        by_item.setdefault((rating.item_id, rating.scale), []).append(where[rating.id])
    items = []
    for reflection in reflections:
        for item in reflection.items:
            targets = by_item.get((reflection.item_id(item), item.scale))
            if targets is None:
                raise ValueError(f"{reflection.id} is not in the journal; add it with agent.add_reflection first")
            items.append(_Item(reflection, item, tuple(dict.fromkeys(targets))))
    return items


def shown(reflections: Sequence[Reflection], items: Sequence[_Item], journal: Journal,
          scales: Sequence[RatingScale]) -> tuple[list[Reflection], list[_Item]]:
    """The reflections and items a curator is given: without the ratings dropped on ``scales``.

    A rating still counted on some of its sections keeps only those; one dropped on all of them is taken out of its
    reflection's output. A reflection whose ratings are all gone is left out. Items keep their IDs."""
    dropped = journal.dropped(scales)
    if not dropped:
        return list(reflections), list(items)
    counted = {(entry.item_id, entry.scale, lineage.id) for lineage in journal.lineages() for entry in lineage.entries
               if entry.kind == "rated" and entry.id not in dropped}
    left: list[Reflection] = []
    left_items: list[_Item] = []
    for reflection in reflections:
        targets = [(entry.item, tuple(target for target in entry.targets if
                                      (reflection.item_id(entry.item), entry.item.scale, target[1]) in counted))
                   for entry in items if entry.reflection is reflection]
        live = [(item, landed) for item, landed in targets if landed]
        if targets and not live:
            continue
        if len(live) < len(targets):
            reflection = _without(reflection, [item for item, landed in targets if not landed])
            live = list(zip(reflection.items, (landed for _, landed in live), strict=True))
        left.append(reflection)
        left_items += [_Item(reflection, item, landed) for item, landed in live]
    return left, left_items


def _without(reflection: Reflection, hidden: Sequence[ReflectionItem]) -> Reflection:
    """``reflection`` without the ``hidden`` ratings. Their object goes too, unless it holds another rating: then
    only the value goes, and the reference when that other rating is further inside."""
    output = copy.deepcopy(reflection.output)
    kept = [item for item in reflection.items if not any(item is other for other in hidden)]
    # Found before anything is removed, while the items' paths are still positions in the output.
    found = {item.path: locate(output, item.path) for item in reflection.items}
    for path in dict.fromkeys(item.path for item in hidden):
        holder, held = found[path]
        beside = any(item.path == path for item in kept)
        if beside or any(item.path.startswith(f"{path}/") for item in kept):
            here = [item for item in reflection.items if item.path == path]
            # The fields that are no metadata: the reference, and the ratings in the order of their items.
            fields = [key for key, value in held.items() if key not in here[0].metadata and value is not None]
            reference = next(key for key in fields if re.match(REFERENCE_PATTERN, str(held[key])))
            fields.remove(reference)
            for key, item in zip(fields, here, strict=False):
                if any(item is other for other in hidden):
                    del held[key]
            if not beside:
                del held[reference]
        else:
            take_out(holder, held)
    # An item's metadata may hold rated objects itself, so it is read again from what is left.
    items = tuple(replace(item, metadata={key: found[item.path][1][key] for key in item.metadata
                                          if key in found[item.path][1]}) for item in kept)
    return replace(reflection, output=output, items=items)


def _kept_targets(items: list[_Item], journal: Journal) -> list[ResourceTarget]:
    live = set(journal.ids())
    return list(dict.fromkeys(target for item in items for target, _, removed in item.targets
                              if not removed and target in live))


def _message(prompt: str, reflections: Sequence[Reflection], items: list[_Item], workspace: Path,
             outline: str | None = None, frozen: Sequence[str] = (), rejected: str = "") -> str:
    listed, ratings = reviews(reflections, items, outline)
    return (f"{INSTRUCTIONS}\n\n## Task\n\n{prompt}\n\n## Reflections\n\n{listed}\n\n## The configuration\n\n"
            f"{WORKSPACE.format(workspace=workspace)}{frozen_note(frozen)}{ratings}"
            f"{chr(10) * 2 + rejected if rejected else ''}\n\n## Committing\n\n{COMMITTING}")


def reviews(reflections: Sequence[Reflection], items: list[_Item], outline: str | None = None) -> tuple[str, str]:
    """The reflections, each with where its ratings landed; and the "Ratings so far" section (empty without an
    outline)."""
    blocks = []
    for reflection in reflections:
        made = {"in-session": "by the session's own agent, in the session",
                "handoff": "by a reviewer handed the session",
                "rendered": "by a model reading the session's record"}.get(reflection.mode, reflection.mode)
        note = carried_note(reflection.evidence)
        lines = [f"### `{reflection.id}` (on revision {reflection.revision}; {made})", "",
                 *([note, ""] if note else []), reflection.to_markdown(level=4).rstrip()]
        rated = [item for item in items if item.reflection is reflection]
        if rated:
            lines += ["", "Its ratings landed on these sections (ID, current address):"]
        for entry in rated:
            where = ", ".join(f"{identifier} {target}" + (" (since removed)" if removed else "")
                              for target, identifier, removed in entry.targets)
            lines.append(f"- `{reflection.item_id(entry.item)}` {entry.item.scale} **{entry.item.rating}** "
                         f"(`{entry.item.ref}`): {where}")
        blocks.append("\n".join(lines))
    listed = "\n\n".join(blocks) or "(no reflections)"
    ratings = (f"\n\n## Ratings so far\n\nEvery section with its ID and the ratings of its current text:\n\n"
               f"{outline.rstrip()}") if outline else ""
    return listed, ratings


def frozen_note(frozen: Sequence[str]) -> str:
    return "\n\n" + FROZEN.format(patterns=", ".join(f"`{pattern}`" for pattern in frozen)) if frozen else ""
