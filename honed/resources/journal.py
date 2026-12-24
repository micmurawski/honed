"""The journal: an AgentConfig's append-only history of targets and ratings."""

from __future__ import annotations

import copy
import difflib
import hashlib
import json
import os
import secrets
import threading
import time
import warnings
from collections import OrderedDict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StrictFloat, StrictStr, TypeAdapter, ValidationError, field_validator

from honed.resources.ratings import RatingPolicy, RatingScale, Summary, count_all
from honed.resources.targets import ResourceTarget

_clock = threading.Lock()
_last_ns = 0


def new_entry_id() -> str:
    """Time-ordered ID; sorting IDs reproduces recording order, even within one batch."""
    global _last_ns
    with _clock:
        _last_ns = max(time.time_ns(), _last_ns + 1)
        stamp = _last_ns
    return f"{stamp:020d}-{secrets.token_hex(4)}"


def derived_entry_id(at: datetime, *parts: object) -> str:
    """Time-ordered ID derived from content: recording the same thing twice gives the same ID."""
    stamp = int(at.timestamp() * 1_000_000) * 1_000
    return f"{stamp:020d}-{hashlib.sha256(json.dumps(parts, default=str).encode()).hexdigest()[:8]}"


def _now() -> datetime:
    return datetime.now(UTC)


def _utc(value: datetime) -> datetime:
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


class _Entry(BaseModel):
    """Common fields. ``extra`` holds whatever the caller passed as keyword arguments
    (e.g. who caused the entry, or the session a rating came from); it must be JSON."""

    model_config = {"frozen": True, "extra": "forbid"}
    id: str = Field(default_factory=new_entry_id)
    target: ResourceTarget
    revision: str
    at: datetime = Field(default_factory=_now)
    commit: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)

    @field_validator("extra")
    @classmethod
    def _json(cls, value: dict[str, Any]) -> dict[str, Any]:
        try:
            return json.loads(json.dumps(value, allow_nan=False))
        except (TypeError, ValueError):
            raise ValueError("extra must be JSON-serialisable") from None


class _Change(_Entry):
    """A change to the configuration. ``reason`` says why (e.g. the commit message).

    Texts are what the target owns: a section's own lines without its heading and
    subsections, a whole resource's lines outside its sections, or a hook/MCP entry.
    """

    reason: str | None = None
    parent: str | None = None  # The commit's parent, so a diff can start at a commit that recorded nothing.
    touched: list[str] = Field(default_factory=list)  # IDs of every target the same commit changed.


class Added(_Change):
    kind: Literal["added"] = "added"
    content_hash: str
    content: str = ""


class Modified(_Change):
    kind: Literal["modified"] = "modified"
    before_hash: str
    after_hash: str
    before: str = ""
    after: str = ""

    def diff(self, *, context_lines: int = 3) -> str:
        """Unified diff of this section's text, headed by its address."""
        return _unified(self.before, self.after, self.target, self.target, context_lines)


class Moved(_Change):
    """``target`` is the new address; ``previous`` the old one. History carries over."""

    kind: Literal["moved"] = "moved"
    previous: ResourceTarget


class Removed(_Change):
    kind: Literal["removed"] = "removed"
    content_hash: str
    content: str = ""


Change = Added | Modified | Moved | Removed


class Kept(_Entry):
    """A curator looked at a target its reflection items rated and left it unchanged; ``reason`` says why."""

    kind: Literal["kept"] = "kept"
    reason: str


def _unified(
    before: str | None,
    after: str | None,
    old: ResourceTarget | None,
    new: ResourceTarget | None,
    context_lines: int = 3,
) -> str:
    lines = difflib.unified_diff(
        [] if before is None else before.splitlines(),
        [] if after is None else after.splitlines(),
        fromfile=f"a/{old}" if old else "/dev/null",
        tofile=f"b/{new}" if new else "/dev/null",
        lineterm="",
        n=context_lines,
    )
    return "\n".join(lines)


class Rated(_Entry):
    """One validated reflection item, resolved to one target."""

    kind: Literal["rated"] = "rated"
    scale: str
    value: StrictStr | StrictFloat
    ref: str
    item_id: str
    metadata: dict[str, Any] = Field(default_factory=dict)


Entry = Annotated[Added | Modified | Moved | Removed | Rated | Kept, Field(discriminator="kind")]


class Reflected(BaseModel):
    """A whole reflection, as ``Reflection.to_dict`` gives it: what the reflector answered, on which revision, from
    which evidence. Its ratings are recorded apart, as Rated entries; this keeps the rest of what it said.

    Kept in the journal file next to the entries, but not one of them: it has no target.
    """

    kind: Literal["reflected"] = "reflected"
    id: str
    revision: str
    at: datetime
    reflector: dict[str, Any] = Field(default_factory=dict)
    evidence: dict[str, Any] = Field(default_factory=dict)
    attempts: int = 1
    notes: list[str] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)
    mode: str | None = None  # handoff, in-session or attached; None in reflections recorded before modes.
    trigger: str | None = None
    prompt: dict[str, Any] | None = None  # {"name", "version", "hash"} of what it was asked.
    schema_: str | None = Field(default=None, alias="schema")  # The schema's hash.
    items: list[dict[str, Any]] = Field(default_factory=list)  # Where each rating is, for the session index.
    output: Any = None

    model_config = {"frozen": True, "extra": "forbid", "populate_by_name": True, "serialize_by_alias": True}

    @property
    def session(self) -> str | None:
        """The indexed ID of the session it reviewed, when it was handed one."""
        return self.evidence.get("session")


class Used(BaseModel):
    """Which targets one session used, and by which signals: ``uses`` maps a lineage ID to its sorted signals.

    Kept in the journal file next to the entries, but not one of them: it has no target and no ID. The session and
    its end identify it; a session that went on after it was recorded gets another line.
    """

    kind: Literal["used"] = "used"
    session: str
    revision: str | None  # The revision the session used; None when it is unknown.
    ended_at: datetime
    uses: dict[str, list[str]]

    model_config = {"frozen": True, "extra": "forbid"}

    @field_validator("ended_at")
    @classmethod
    def _ended_at_utc(cls, value: datetime) -> datetime:
        return _utc(value)

    @field_validator("uses")
    @classmethod
    def _sorted(cls, value: dict[str, list[str]]) -> dict[str, list[str]]:
        return {identifier: sorted(set(signals)) for identifier, signals in sorted(value.items())}


def _in_order(lines: Iterable[Used]) -> list[Used]:
    """The distinct lines by end. Their text breaks ties, so the order never depends on the file's."""
    distinct = {line.model_dump_json(): line for line in lines}
    return [line for _, line in sorted(distinct.items(), key=lambda item: (item[1].ended_at, item[0]))]


@dataclass(frozen=True)
class Decayed:
    """What a rating weighs by its scale's decay, and the number of uses of its section since that it follows from."""

    uses: int
    weight: float


@dataclass(frozen=True)
class Lineage:
    """One target's history across moves, oldest entry first. ``id`` is the ID the target had when the
    lineage began; it stays the same through renames."""

    target: ResourceTarget
    entries: tuple[Entry, ...]
    removed: bool
    id: str


# Grouped lineages per entry list. Each value keeps its list alive, so an object ID is never reused while cached.
_LINEAGE_CACHE_SIZE = 16
_LINEAGES: OrderedDict[int, tuple[list[Any], int, list[Lineage]]] = OrderedDict()


class Journal(BaseModel):
    """Append-only. Entries are kept in ID order, which is recording order."""

    model_config = {"extra": "forbid"}
    entries: list[Entry] = Field(default_factory=list)
    reflections: list[Reflected] = Field(default_factory=list)  # Whole reflections, in the order they came.
    uses: list[Used] = Field(default_factory=list)  # What each session used, in the order the sessions ended.

    def record_reflection(self, reflection: Reflected) -> bool:
        """Keep a whole reflection; False when it is already kept (by ID). Never rewritten."""
        for known in self.reflections:
            if known.id == reflection.id:
                if known != reflection:
                    raise ValueError(f"reflection {reflection.id} differs from the recorded one")
                return False
        self.reflections = sorted([*self.reflections, reflection], key=lambda r: (r.at, r.id))
        return True

    def reflection(self, identifier: str) -> Reflected | None:
        return next((r for r in self.reflections if r.id == identifier), None)

    def record_uses(self, *lines: Used) -> tuple[Used, ...]:
        """Keep what sessions used; returns the lines that were new. A session already recorded with the same end
        adds nothing, even when its uses differ."""
        known = {(line.session, line.ended_at) for line in self.uses}
        new = []
        for line in lines:
            if (line.session, line.ended_at) not in known:
                known.add((line.session, line.ended_at))
                new.append(line)
        self.uses = _in_order([*self.uses, *new])
        return tuple(new)

    def current_uses(self) -> dict[str, Used]:
        """Each session's current line, by session ID: the one with the latest end."""
        return {line.session: line for line in _in_order(self.uses)}

    @property
    def curations(self) -> set[str]:
        """The IDs of the curations whose changes (or decisions to keep) the journal records."""
        return {entry.extra["curation"] for entry in self.entries if entry.extra.get("curation")}

    def record(self, *entries: Entry) -> None:
        known = {entry.id for entry in self.entries}
        for entry in entries:
            if entry.id in known:
                raise ValueError(f"duplicate journal entry: {entry.id}")
            known.add(entry.id)
        self.entries = sorted([*self.entries, *entries], key=lambda entry: entry.id)

    def merge(self, *entries: Entry) -> tuple[Entry, ...]:
        """Record the entries not already in the journal (by ID); returns those. A known ID with different
        content is an error, since entries are never rewritten."""
        known = {entry.id: entry for entry in self.entries}
        new = []
        for entry in entries:
            if entry.id in known:
                if known[entry.id] != entry:
                    raise ValueError(f"journal entry {entry.id} differs from the recorded one")
                continue
            known[entry.id] = entry
            new.append(entry)
        self.record(*new)
        return tuple(new)

    @classmethod
    def load(cls, path: str | Path) -> Journal:
        """Read a journal file; a missing file is an empty journal."""
        path = Path(path)
        if not path.is_file():
            return cls()
        entries, reflections, uses = load_journal_lines(path.read_text(encoding="utf-8"), name=path.name)
        return cls(entries=entries, reflections=reflections, uses=uses)

    def dump(self, path: str | Path) -> None:
        """Write the whole journal, sorted by ID, replacing the file at once (never half-written)."""
        path = Path(path)
        temporary = path.with_name(f".{path.name}.tmp")
        temporary.write_text(dump_journal(self.entries, self.reflections, self.uses), encoding="utf-8")
        temporary.replace(path)

    @staticmethod
    def append(path: str | Path, entries: Iterable[Entry | Reflected | Used]) -> None:
        """Add entries to the end of a journal file without reading it; one write, one line per entry.

        Appending an entry that is already there is harmless: reading collapses repeated lines.
        """
        text = "".join(entry.model_dump_json() + "\n" for entry in entries)
        if not text:
            return
        with Path(path).open("a", encoding="utf-8") as stream:
            stream.write(text)
            stream.flush()
            os.fsync(stream.fileno())

    def __len__(self) -> int:
        return len(self.entries)

    def lineages(self) -> list[Lineage]:
        """Group entries by target, following Moved entries. A target added again after removal starts anew.

        The grouping is cached until the entries change (``record`` replaces the list), so queries that look at
        many targets — such as a roll-up over subsections — group the journal once instead of once per target.
        """
        cached = _LINEAGES.get(id(self.entries))
        if cached is not None and cached[0] is self.entries and cached[1] == len(self.entries):
            _LINEAGES.move_to_end(id(self.entries))
            return list(cached[2])
        result = self._group()
        _LINEAGES[id(self.entries)] = (self.entries, len(self.entries), result)
        while len(_LINEAGES) > _LINEAGE_CACHE_SIZE:
            _LINEAGES.popitem(last=False)
        return list(result)

    def _group(self) -> list[Lineage]:
        current: dict[str, int] = {}
        groups: list[list[Any]] = []

        def open_group(target: ResourceTarget) -> int:
            groups.append([target, [], False, target.id])
            current[target.id] = len(groups) - 1
            return current[target.id]

        for entry in self.entries:
            if entry.kind == "moved":
                if entry.previous.id not in current:
                    open_group(entry.previous)
                index = current.pop(entry.previous.id)
                current[entry.target.id] = index
                groups[index][0] = entry.target
            elif entry.target.id not in current:  # Added again while live continues the same history.
                index = open_group(entry.target)
            else:
                index = current[entry.target.id]
            groups[index][1].append(entry)
            if entry.kind == "removed":
                groups[index][2] = True
                current.pop(entry.target.id, None)
        return [Lineage(target, tuple(entries), removed, origin) for target, entries, removed, origin in groups]

    def ids(self) -> dict[ResourceTarget, str]:
        """The lineage ID of every live target: its ID when first recorded, kept through moves."""
        return {lineage.target: lineage.id for lineage in self.lineages() if not lineage.removed}

    def history(self, target: ResourceTarget) -> tuple[Entry, ...]:
        """Entries of the live target at this address, including those recorded under earlier addresses."""
        for lineage in reversed(self.lineages()):
            if lineage.target == target and not lineage.removed:
                return lineage.entries
        return ()

    def changes(self, target: ResourceTarget | None = None, *, subsections: bool = False) -> list[Change]:
        """Change entries, oldest first: of everything, of one live target across its moves, or with
        ``subsections`` of the target and every section under it (removed ones included)."""
        if target is None:
            entries: Sequence[Entry] = self.entries
        elif subsections:
            entries = sorted(
                (entry for lineage in self.lineages() if target.contains(lineage.target) for entry in lineage.entries),
                key=lambda entry: entry.id,
            )
        else:
            entries = self.history(target)
        return [entry for entry in entries if isinstance(entry, _Change)]

    def diff(
        self,
        commit: str | None = None,
        head: str = "HEAD",
        *,
        under: ResourceTarget | None = None,
        context_lines: int = 3,
    ) -> str:
        """Net change of every section between two recorded commits, from the journal alone (no repository).

        Covers the change entries recorded after ``commit`` (exclusive; ``None`` = from the
        start) up to ``head`` (inclusive; ``"HEAD"`` = everything recorded). Commits may be
        abbreviated. Each changed section appears once, under its latest address, with the
        reasons of the commits that changed it and a diff from its first to its last text.
        ``under`` limits the diff to a resource or section and everything under it.
        """
        start = self._position(commit) + 1 if commit is not None else 0
        end = len(self.entries) if head == "HEAD" else self._position(head) + 1
        lineages = self.lineages()
        lineage_of = {entry.id: index for index, lineage in enumerate(lineages) for entry in lineage.entries}
        groups: dict[int, list[Change]] = {}
        for entry in self.entries[start:end]:
            if isinstance(entry, _Change) and (under is None or under.contains(lineages[lineage_of[entry.id]].target)):
                groups.setdefault(lineage_of[entry.id], []).append(entry)
        blocks = []
        for changes in groups.values():
            first, last = changes[0], changes[-1]
            if first.kind == "added" and last.kind == "removed":
                continue
            texts = [change for change in changes if change.kind != "moved"]
            old = first.previous if first.kind == "moved" else None if first.kind == "added" else first.target
            new = None if last.kind == "removed" else last.target
            header = f"=== {new or old}" + (f"  (was {old})" if old and new and old != new else "")
            reasons = [
                f"    {(change.commit or '-')[:8]} {(change.reason or '-').splitlines()[0]}" for change in changes
            ]
            body = ""
            if texts:
                before = (
                    None
                    if texts[0].kind == "added"
                    else (texts[0].before if texts[0].kind == "modified" else texts[0].content)
                )
                after = (
                    None
                    if texts[-1].kind == "removed"
                    else (texts[-1].after if texts[-1].kind == "modified" else texts[-1].content)
                )
                body = _unified(before, after, old, new, context_lines)
            blocks.append("\n".join(part for part in (header, *reasons, body) if part))
        return "\n\n".join(blocks) + ("\n" if blocks else "")

    def _position(self, commit: str) -> int:
        """Index of the last entry at or before ``commit`` (a full or abbreviated hash).

        A commit that recorded nothing itself is found as the parent of a later one.
        """
        known = {entry.commit for entry in self.entries if entry.commit} | {
            entry.parent for entry in self.entries if isinstance(entry, _Change) and entry.parent
        }
        matches = {sha for sha in known if sha.startswith(commit)}
        if len(commit) < 4 or len(matches) != 1:
            raise ValueError(f"{commit!r} does not name exactly one commit known to the journal")
        (sha,) = matches
        recorded = [index for index, entry in enumerate(self.entries) if entry.commit == sha]
        if recorded:
            return recorded[-1]
        return (
            min(index for index, entry in enumerate(self.entries) if isinstance(entry, _Change) and entry.parent == sha)
            - 1
        )

    def recorded_commits(self) -> set[str]:
        return {entry.commit for entry in self.entries if entry.commit is not None}

    def kept(self) -> list[Kept]:
        return [entry for entry in self.entries if isinstance(entry, Kept)]

    def ratings(self, scale: str | None = None) -> list[Rated]:
        return [entry for entry in self.entries if entry.kind == "rated" and scale in {None, entry.scale}]

    def decayed(self, scale: RatingScale) -> dict[str, Decayed]:
        """The uses since and the weight of each rating on ``scale`` that has a decay rule, by entry ID.

        A session counts when it ended after the judged one and used the rating's section by a signal of the rule.
        """
        result: dict[str, Decayed] = {}
        if not scale.decays:
            return result
        current = self.current_uses()
        for lineage in self.lineages():
            lines = [line for line in current.values() if lineage.id in line.uses]
            for entry in lineage.entries:
                if entry.kind != "rated" or entry.scale != scale.name or (rule := scale.decay_of(entry.value)) is None:
                    continue
                reflection = self.reflection(entry.extra.get("reflection", ""))
                judged = current.get(reflection.session) if reflection and reflection.session else None
                since = judged.ended_at if judged else _utc(entry.at)  # Its own end is not after it: never counted.
                uses = sum(line.ended_at > since and rule.counts(line.uses[lineage.id]) for line in lines)
                result[entry.id] = Decayed(uses, rule.weight(uses))
        return result

    def dropped(self, scales: Iterable[RatingScale]) -> set[str]:
        """The IDs of the ratings whose decay weight on one of ``scales`` is 0, whatever the policy."""
        return {identifier for scale in scales for identifier, decayed in self.decayed(scale).items()
                if decayed.weight == 0}

    def readable(self, scales: Iterable[RatingScale] = ()) -> Journal:
        """What an agent working on the configuration may read: the journal without the ratings dropped on
        ``scales``, the whole reflections that contain one, and what sessions used. A rating's metadata may hold the
        objects of ratings further inside: those of ratings dropped on every section they landed on are taken out."""
        dropped, ratings = self.dropped(scales), self.ratings()
        hidden = {rating.extra.get("reflection") for rating in ratings if rating.id in dropped}
        counted = {(rating.item_id, rating.scale) for rating in ratings if rating.id not in dropped}
        gone = sorted({rating.item_id for rating in ratings
                       if rating.id in dropped and (rating.item_id, rating.scale) not in counted})
        return Journal(entries=[_without_inside(entry, gone) if entry.kind == "rated" else entry
                                for entry in self.entries if entry.id not in dropped],
                       reflections=[reflection for reflection in self.reflections if reflection.id not in hidden])

    def summaries(self, scale: RatingScale, policy: RatingPolicy = count_all) -> dict[ResourceTarget, Summary]:
        """Summary per live target for ``scale``; targets with no counted ratings have none.

        The weight ``policy`` gives a rating is multiplied by its decay weight; a dropped rating is left out."""
        result = {}
        decay = {identifier: decayed.weight for identifier, decayed in self.decayed(scale).items()}
        live = {lineage.target: lineage for lineage in self.lineages() if not lineage.removed}
        # Enclosing sections may hold no entries themselves, yet a roll-up policy gives them a summary.
        for ancestor in {a for target in live for a in target.ancestors()} - live.keys():
            live[ancestor] = Lineage(ancestor, (), removed=False, id=ancestor.id)
        for lineage in live.values():
            weighted = ((rated.value, weight * decay.get(rated.id, 1.0)) for rated, weight in policy(lineage, self)
                        if rated.scale == scale.name and decay.get(rated.id) != 0)
            summary = scale.summarize(weighted)
            if summary is not None:
                result[lineage.target] = summary
        return result


def locate(output: Any, path: str) -> tuple[Any, Any]:
    """The value at a JSON pointer into a reflection's output, and the list or object that holds it (``None`` for the
    output itself)."""
    holder: Any = None
    value = output
    for part in path.split("/")[1:]:
        key = part.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list) and key.isdigit():
            holder, value = value, value[int(key)]
        elif isinstance(value, dict) and key in value:
            holder, value = value, value[key]
        elif key != "root":  # A Pydantic root model's field, which its JSON does not have.
            raise ValueError(f"the reflection's output has nothing at {path}")
    return holder, value


def take_out(holder: Any, held: Any) -> None:
    """Remove ``held``, as ``locate`` found it, from the list or object that holds it."""
    if isinstance(holder, list):
        holder[:] = [element for element in holder if element is not held]
    else:
        for key in [key for key, value in holder.items() if value is held]:
            del holder[key]


def _without_inside(rating: Rated, gone: Iterable[str]) -> Rated:
    """``rating`` without the objects in its metadata that are the items ``gone`` (by item ID). Other ratings in such
    an object have entries of their own."""
    inside = [item.removeprefix(rating.item_id) for item in gone if item.startswith(f"{rating.item_id}/")]
    if not inside:
        return rating
    metadata = copy.deepcopy(rating.metadata)
    try:
        # All found before any is removed, while their paths are still positions.
        for holder, held in [locate(metadata, path) for path in inside]:
            take_out(holder, held)
    except (ValueError, IndexError):  # Not where the item's ID says: better no metadata than a dropped rating.
        metadata = {}
    return rating.model_copy(update={"metadata": metadata})


_RECORD: TypeAdapter[Any] = TypeAdapter(
    Annotated[Added | Modified | Moved | Removed | Rated | Kept | Reflected | Used, Field(discriminator="kind")])


def dump_journal(entries: Iterable[Entry], reflections: Iterable[Reflected] = (), uses: Iterable[Used] = ()) -> str:
    """One compact JSON entry per line, sorted by ID, then the whole reflections in the order they came, then what
    each session used in the order the sessions ended."""
    lines = [entry.model_dump_json() for entry in sorted(entries, key=lambda entry: entry.id)]
    lines += [reflection.model_dump_json() for reflection in sorted(reflections, key=lambda r: (r.at, r.id))]
    lines += [line.model_dump_json() for line in _in_order(uses)]
    return "".join(line + "\n" for line in lines)


def load_journal(text: str, *, name: str = "journal.jsonl") -> list[Entry]:
    """Parse journal lines into entries (see ``load_journal_lines``; everything else is left out)."""
    return load_journal_lines(text, name=name)[0]


def load_journal_records(text: str, *, name: str = "journal.jsonl") -> tuple[list[Entry], list[Reflected]]:
    """Parse journal lines: the entries, and the whole reflections (see ``load_journal_lines``; what sessions used is
    left out)."""
    entries, reflections, _ = load_journal_lines(text, name=name)
    return entries, reflections


def load_journal_lines(text: str, *, name: str = "journal.jsonl") -> tuple[list[Entry], list[Reflected], list[Used]]:
    """Parse journal lines: the entries, the whole reflections, and what each session used. Lines may be out of order
    or repeated (as after a union merge or a replayed append); the same ID with different content is an error, since
    entries are never rewritten. Lines of kind ``used`` have no ID, so different ones for one session are all kept.
    An unfinished last line — an append cut short — is skipped with a warning."""
    entries: dict[str, Entry] = {}
    reflections: dict[str, Reflected] = {}
    uses: list[Used] = []
    lines = text.removesuffix("\n").split("\n")  # Not splitlines(): a JSON string may hold U+2028 and the like.
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            record = _RECORD.validate_json(line)
        except ValidationError as error:
            if number == len(lines) and not text.endswith("\n"):
                warnings.warn(f"{name}:{number}: skipping an unfinished last line", stacklevel=2)
                continue
            raise ValueError(f"{name}:{number}: invalid entry: {error}") from None
        if isinstance(record, Used):
            uses.append(record)
            continue
        found: dict[str, Any] = reflections if isinstance(record, Reflected) else entries
        if record.id in found and found[record.id] != record:
            raise ValueError(f"{name}:{number}: entry {record.id} differs from an earlier line")
        found[record.id] = record
    return (sorted(entries.values(), key=lambda entry: entry.id),
            sorted(reflections.values(), key=lambda r: (r.at, r.id)),
            _in_order(uses))
