"""Sessions as immutable values: events, trajectories, prefixes, search, and exports.

A ``Session`` either holds its events directly (``Session.from_events``) or reads
them lazily from a read-only snapshot of the session index (``Sessions.get``).
Its events are immutable records; nothing here writes to an index or a source.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import weakref
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace
from functools import cached_property
from itertools import groupby
from pathlib import Path
from typing import TYPE_CHECKING, Any

from .events import EventLike, immutable_events
from .export import Export, export_events
from .immutable import Record
from .index import SCHEMA, SessionIndex, _utc_timestamp
from .markdown import evidence_to_markdown
from .models import Event, Run, SearchFilters, SessionMetadata
from .reflections import tagged
from .trajectories import _stream, split_trajectories

if TYPE_CHECKING:
    from .install import InstalledSession
    from .query import QueryMatch
    from .scanner import BehavioralPattern, PatternMatch
    from .threads import Thread


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def session_source_key(harness: str, source_id: str) -> str:
    """Scope a source by harness without exporting a potentially private path."""
    return _hash((harness, source_id))


class Snapshot:
    """A copy of the index, as large as the index itself: its file is deleted once nothing refers to it any more,
    or when the process ends."""

    def __init__(self, path: Path) -> None:
        self.path = path
        weakref.finalize(self, _delete, path, os.getpid())


def _delete(path: Path, owner: int) -> None:
    if os.getpid() == owner:  # Not a forked child, whose parent may still read the file.
        with suppress(OSError):
            path.unlink(missing_ok=True)


def read_only_index(path: str | Path) -> SessionIndex:
    """A query-only connection to an index snapshot; it never migrates or writes."""
    index = SessionIndex.__new__(SessionIndex)
    index.connection = sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)
    index.connection.row_factory = sqlite3.Row
    index.connection.create_function("utc_timestamp", 1, _utc_timestamp, deterministic=True)
    return index


def search_filters(options: Mapping[str, Any]) -> SearchFilters:
    """Keyword filters such as ``kind="tool_call"`` or ``status=["failure"]`` as ``SearchFilters``."""
    aliases = {
        "kind": "kinds",
        "role": "roles",
        "status": "statuses",
        "tool_name": "tool_names",
        "action_kind": "action_kinds",
        "session_id": "session_ids",
        "source_id": "source_ids",
        "run_id": "run_ids",
        "harness": "harnesses",
    }
    data = {}
    for key, value in options.items():
        if key in aliases:
            key = aliases[key]
            value = [value] if isinstance(value, str) else value
        if key not in SearchFilters.model_fields:
            raise TypeError(f"Unknown search filter: {key}")
        data[key] = value
    return SearchFilters(**data)


def query_events(
    index: SessionIndex,
    text: str | None,
    filters: SearchFilters,
    mode: str,
    sensitive: bool,
    ids: list[str] | None = None,
) -> Iterator[sqlite3.Row]:
    """Matching ``(id, session_id)`` rows in recorded order."""
    if mode not in {"literal", "lexical"}:
        raise ValueError("mode must be literal or lexical")
    if text is not None and (not isinstance(text, str) or not text):
        raise ValueError("Search text must be nonempty or None")
    conditions, params = index._filters(filters)
    if ids is not None:
        conditions.append("e.id IN (SELECT value FROM json_each(?))")
        params.append(json.dumps(ids))
    if text is not None:
        if mode == "lexical":
            if sensitive:
                raise ValueError("Lexical search is case-insensitive; set case_sensitive=False")
            conditions.append("e.id IN (SELECT event_id FROM event_text WHERE event_text MATCH ?)")
            params.append('"' + text.replace('"', '""') + '"')
        else:
            index.connection.create_function("matches", 2, lambda a, b: int(b.casefold() in a.casefold()))
            conditions.append("instr(e.text,?)>0" if sensitive else "matches(e.text,?)=1")
            params.append(text)
    where = " AND ".join(conditions) or "1"
    cursor = index.connection.execute(
        f"SELECT e.id,e.session_id FROM events e WHERE {where} "
        "ORDER BY e.source_id,e.session_id,e.path,e.byte_offset,e.subrecord,e.id",
        params,
    )
    try:
        yield from cursor
    finally:
        cursor.close()


class Results(Sequence):
    """Reusable lazy results. Membership is pinned on first evaluation."""

    def __init__(self, factory: Callable[[], Iterator[Any]]):
        self._factory = factory
        self._iterator: Iterator[Any] | None = None
        self._cache: list[Any] = []
        self._done = False

    def _next(self) -> bool:
        if self._done:
            return False
        if self._iterator is None:
            self._iterator = iter(self._factory())
        try:
            self._cache.append(next(self._iterator))
            return True
        except StopIteration:
            self._done = True
            return False

    def __iter__(self) -> Iterator[Any]:
        position = 0
        while position < len(self._cache) or self._next():
            yield self._cache[position]
            position += 1

    def __getitem__(self, position: Any) -> Any:
        if isinstance(position, slice) or position < 0:
            return self.collect()[position]
        while len(self._cache) <= position and self._next():
            pass
        return self._cache[position]

    def __len__(self) -> int:
        return len(self.collect())

    def collect(self) -> list[Any]:
        while self._next():
            pass
        return list(self._cache)

    def __repr__(self) -> str:
        return f"Results(cached={len(self._cache)}, complete={self._done})"


@dataclass(frozen=True)
class SearchHit:
    """A matching event, the session it belongs to, and where the text matched."""

    event: Record
    session: Session
    match_ranges: tuple[tuple[int, int], ...] = ()

    @property
    def trajectory(self) -> Trajectory | None:
        return next(
            (t for t in self.session.trajectories if any(e.id == self.event.id for e in t.selected_events)), None
        )


class EventSequence:
    """Selected events with common rendering, export, search, and matching behavior."""

    @property
    def selected_events(self) -> tuple[Any, ...]:  # Records of a session or trajectory, Events of a thread.
        raise NotImplementedError

    def to_markdown(self) -> str:
        return evidence_to_markdown(self.selected_events)

    def export(self, format: str = "honed", *, strict: bool = True, session_id: str | None = None) -> Export:
        """These events in ``format`` (see ``export.FORMATS``); ``strict=False`` labels what it cannot hold."""
        return export_events(self.selected_events, format, strict=strict, session_id=session_id)

    def install(
        self,
        harness: str,
        *,
        home: str | Path | None = None,
        overwrite: bool = False,
        strict: bool = True,
        keep_id: bool = False,
    ) -> InstalledSession:
        """Install these events into ``harness`` as a session it can resume or fork; see ``sessions.install``."""
        from .install import install_events

        return install_events(
            self.selected_events, harness, home=home, overwrite=overwrite, strict=strict, keep_id=keep_id
        )

    def _session(self) -> Session:
        session = self if isinstance(self, Session) else getattr(self, "session", None)
        if session is None:
            raise ValueError("This event sequence is detached from a Session and cannot search its index")
        return session

    def search(
        self, text: str | None = None, *, mode: str = "literal", case_sensitive: bool | None = None, **filters: Any
    ) -> Results:
        selection = search_filters(filters)
        sensitive = (mode == "literal") if case_sensitive is None else case_sensitive

        def generate() -> Iterator[SearchHit]:
            session = self._session()
            index = session._index()
            try:
                by_id = {e.id: e for e in self.selected_events}
                matching = {row["id"] for row in query_events(index, text, selection, mode, sensitive, list(by_id))}
                for event in self.selected_events:
                    if event.id not in matching:
                        continue
                    ranges = (
                        SessionIndex._literal_ranges(event.text, text, sensitive) if text and mode == "literal" else []
                    )
                    yield SearchHit(event, session, tuple(ranges))
            finally:
                index.close()

        return Results(generate)

    def query(self, text: str, *, limit: int | None = None, offset: int = 0) -> list[QueryMatch]:
        """Results of a Sourcegraph-style query (see ``honed.sessions.query``) within these events only:
        ``session.query("shell.startswith:pytest status:failure")``, ``trajectory.query("def fun(")``."""
        from .query import execute

        session = self._session()
        index = session._index()
        try:
            return execute(
                index,
                text,
                limit=limit,
                offset=offset,
                scope=[e.id for e in self.selected_events],
                loader=lambda _: session,
            )
        finally:
            index.close()

    def match(self, pattern: BehavioralPattern) -> tuple[PatternMatch, ...]:
        results = []
        events = [Event.model_validate(e.model_dump()) for e in self.selected_events]
        offset = 0
        for _, stream in groupby(events, key=_stream):
            group = list(stream)
            for match in pattern.find_matches(group):
                results.append(
                    replace(
                        match,
                        start_index=match.start_index + offset,
                        end_index=match.end_index + offset,
                        events=immutable_events(match.events),
                    )
                )
            offset += len(group)
        return tuple(results)


@dataclass(frozen=True, repr=False)
class Trajectory(EventSequence):
    """The activity triggered by one user prompt: the prompt events and the response events that follow.

    ``boundary`` says why it ended: ``completed`` or ``interrupted`` (recorded by the
    harness), or ``next_prompt``, ``end_of_stream``, ``stream_boundary`` (where the
    recording stops, not whether the work succeeded). ``session`` is set when the
    trajectory comes from a ``Session``; trajectories split from loose events have none.
    """

    prompt_events: tuple
    events: tuple
    boundary: str
    native_turn_id: str | None = None
    session: Session | None = field(default=None, compare=False)

    @property
    def id(self) -> str:
        """The ID of the first prompt event: stable within the indexed transcript generation."""
        return self.prompt_events[0].id

    @property
    def session_id(self) -> str:
        return self.prompt_events[0].session_id

    @property
    def run_id(self) -> str:
        return self.prompt_events[0].run_id

    @property
    def prompt_text(self) -> str:
        return "\n".join(e.text for e in self.prompt_events)

    @property
    def event_ids(self) -> list[str]:
        """Response events only; excludes the prompt."""
        return [e.id for e in self.events]

    @property
    def selected_events(self) -> tuple:
        return self.prompt_events + self.events

    def __repr__(self) -> str:
        return f"Trajectory(id={self.id!r}, session_id={self.session_id!r}, boundary={self.boundary!r})"


@dataclass(frozen=True)
class TrajectorySplit(Sequence):
    """Lossless partition of events: every event is in a trajectory's prompt or response, or unassigned."""

    trajectories: tuple[Trajectory, ...] = ()
    unassigned_events: tuple = ()

    def __getitem__(self, index: Any) -> Any:
        return self.trajectories[index]

    def __len__(self) -> int:
        return len(self.trajectories)


@dataclass(frozen=True, repr=False)
class Session(EventSequence):
    """One recorded conversation: its metadata and its events in recorded order.

    ``artifact_id`` identifies exactly these events: it changes when the session
    is re-indexed with different content.
    """

    _metadata: Record
    artifact_id: str
    _archive: Path | None = None
    _captured: tuple | None = None
    _snapshot: Snapshot | None = field(default=None, compare=False)  # Keeps the file at ``_archive`` while in use.

    @property
    def id(self) -> str:
        return self._metadata.id

    @property
    def session_id(self) -> str:
        """The normalized session identity, for use as an event-sequence source."""
        return self.id

    @cached_property
    def source_key(self) -> str:
        """A harness-scoped source ID safe to include in exports even when the source ID is a path."""
        return session_source_key(self.metadata.harness, self.metadata.source_id)

    @property
    def session(self) -> Session:
        """This session itself: what a ``Thread``'s ``session`` is, so either can be handed where a history is."""
        return self

    @property
    def metadata(self) -> Record:
        return self._metadata

    def __repr__(self) -> str:
        return f"Session(id={self.id!r}, artifact_id={self.artifact_id!r})"

    @classmethod
    def from_events(
        cls, events: EventLike, *, metadata: SessionMetadata | Record | Mapping[str, Any] | None = None
    ) -> Session:
        captured = immutable_events(events)
        if metadata is None:
            if not captured:
                raise ValueError("Empty sessions require explicit session metadata")
            first = captured[0]
            metadata = SessionMetadata(
                id=first.session_id,
                source_id=first.source_id,
                harness=first.harness,
                native_id=first.session_native_id or first.session_id,
            )
        metadata = SessionMetadata.model_validate(
            metadata.model_dump() if hasattr(metadata, "model_dump") else metadata
        )
        if any(
            e.session_id != metadata.id or e.source_id != metadata.source_id or e.harness != metadata.harness
            for e in captured
        ):
            raise ValueError("Events must belong to the supplied session")
        if len({e.id for e in captured}) != len(captured):
            raise ValueError("Duplicate event identity")
        data = metadata.model_dump(mode="json")
        data["event_count"] = len(captured)
        data["run_count"] = len({e.run_id for e in captured})
        identity = _hash({"session": data, "events": [e.model_dump() for e in captured]})
        return cls(Record(data), identity, _captured=captured)

    @classmethod
    def open(cls, path: str | Path) -> Session:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        if data.get("version") != 1:
            raise ValueError("Unsupported session artifact version")
        result = cls.from_events(data["events"], metadata=data["session"])
        if result.artifact_id != data["sha256"]:
            raise ValueError("Session artifact checksum mismatch")
        return result

    def save(self, path: str | Path) -> Path:
        detached = Session.from_events(self.events, metadata=self.metadata)
        data = {
            "version": 1,
            "session": detached.metadata.model_dump(),
            "events": [e.model_dump() for e in detached.events],
            "sha256": detached.artifact_id,
        }
        with Path(path).open("x", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False)
        return Path(path)

    @cached_property
    def events(self) -> tuple[Record, ...]:
        if self._captured is not None:
            return self._captured
        assert self._archive is not None, "a session has either captured events or an index snapshot"
        index = read_only_index(self._archive)
        try:
            # An in-session reflection's own turns are not part of the session's work (``sessions.reflections``).
            skipped = tagged(index.connection, self.id)
            return immutable_events([event for event in index.iter_events(SearchFilters(session_ids=[self.id]))
                                     if event.id not in skipped])
        finally:
            index.close()

    @property
    def selected_events(self) -> tuple:
        return self.events

    @cached_property
    def threads(self) -> tuple[Thread, ...]:
        """Execution threads recorded inside this session, grouped by ``run_id``."""
        from .threads import Thread

        records = [Event.model_validate(event.model_dump()) for event in self.events]
        events_by_run: dict[str, list[Event]] = {}
        for event in records:
            events_by_run.setdefault(event.run_id, []).append(event)
        metadata = SessionMetadata.model_validate(self.metadata.model_dump())
        parent_by_run = {
            run_id: next((event.parent_run_id for event in events if event.parent_run_id), None)
            for run_id, events in events_by_run.items()
        }
        children_by_run: dict[str, list[str]] = {}
        all_parent_links: Iterable[tuple[str, str | None]]
        if self._archive is not None:
            index = read_only_index(self._archive)
            try:
                links = index.connection.execute("SELECT id,parent_run_id FROM runs").fetchall()
            finally:
                index.close()
            all_parent_links = ((row["id"], row["parent_run_id"]) for row in links)
        else:
            all_parent_links = parent_by_run.items()
        for run_id, parent_id in all_parent_links:
            if parent_id:
                children_by_run.setdefault(parent_id, []).append(run_id)
        return tuple(
            Thread(
                run=Run(
                    id=run_id,
                    session_id=self.id,
                    source_id=metadata.source_id,
                    harness=metadata.harness,
                    parent_run_id=parent_by_run[run_id],
                    event_count=len(events),
                ),
                session=self,
                events=tuple(events),
                parent_id=parent_by_run[run_id],
                child_ids=tuple(sorted(children_by_run.get(run_id, ()))),
            )
            for run_id, events in sorted(events_by_run.items())
        )

    @property
    def root_threads(self) -> tuple[Thread, ...]:
        """Threads in this session with no recorded parent link."""
        return tuple(thread for thread in self.threads if thread.parent_id is None)

    @property
    def root_thread(self) -> Thread:
        """Return the sole root thread, or raise when the session has zero or multiple roots."""
        if len(self.root_threads) != 1:
            raise LookupError(f"Session {self.id!r} has {len(self.root_threads)} root threads")
        return self.root_threads[0]

    def thread(self, reference: str) -> Thread:
        """Select one thread by run ID or unique run-ID prefix."""
        matches = [thread for thread in self.threads if thread.id == reference or thread.id.startswith(reference)]
        if len(matches) != 1:
            reason = "matches no thread" if not matches else f"is ambiguous ({len(matches)} threads)"
            raise LookupError(f"Thread reference {reference!r} {reason}")
        return matches[0]

    def _index(self) -> SessionIndex:
        if self._archive is not None:
            return read_only_index(self._archive)
        index = SessionIndex.__new__(SessionIndex)
        index.connection = sqlite3.connect(":memory:")
        index.connection.row_factory = sqlite3.Row
        index.connection.create_function("utc_timestamp", 1, _utc_timestamp, deterministic=True)
        index.connection.executescript(SCHEMA)
        for i, event in enumerate(self.events):
            index._insert(Event.model_validate(event.model_dump()), i)
        index._refresh_projections()
        return index

    @cached_property
    def trajectories(self) -> TrajectorySplit:
        """The session split at user prompts; see ``Trajectory``."""
        split = split_trajectories([Event.model_validate(e.model_dump()) for e in self.events])
        by_id = {e.id: e for e in self.events}
        return TrajectorySplit(
            tuple(
                replace(
                    t,
                    session=self,
                    prompt_events=tuple(by_id[e.id] for e in t.prompt_events),
                    events=tuple(by_id[e.id] for e in t.events),
                )
                for t in split
            ),
            tuple(by_id[e.id] for e in split.unassigned_events),
        )

    def through(self, trajectory: Trajectory) -> SessionView:
        """The session up to and including ``trajectory``: what the agent had seen when it finished."""
        if trajectory.session is None or (trajectory.session.artifact_id, trajectory.session.id) != (
            self.artifact_id,
            self.id,
        ):
            raise ValueError("Trajectory belongs to a different session artifact")
        if not any(t.id == trajectory.id for t in self.trajectories):
            raise ValueError("Unknown trajectory")
        streams = {(e.run_id, e.reference.path, e.reference.generation) for e in self.events}
        if len(streams) > 1:
            raise ValueError("Ambiguous prefix across multiple runs or artifacts")
        last = trajectory.selected_events[-1].id
        endpoint = next(i for i, event in enumerate(self.events) if event.id == last)
        return SessionView(self, endpoint + 1, trajectory.native_turn_id)


@dataclass(frozen=True, repr=False)
class SessionView(EventSequence):
    """A session prefix ending at a trajectory boundary; earlier trajectories included."""

    session: Session
    stop: int
    native_turn_id: str | None = None

    @property
    def session_id(self) -> str:
        return self.session.id

    def __post_init__(self) -> None:
        if type(self.stop) is not int or not 0 < self.stop <= len(self.session.events):
            raise ValueError("A session prefix requires a valid positive endpoint")
        endings = [
            t for t in self.session.trajectories if t.selected_events[-1].id == self.session.events[self.stop - 1].id
        ]
        if not endings or endings[0].native_turn_id != self.native_turn_id:
            raise ValueError("A prefix must end at a recorded trajectory boundary")

    @property
    def selected_events(self) -> tuple:
        return self.session.events[: self.stop]

    @property
    def events(self) -> tuple:
        return self.selected_events

    def __repr__(self) -> str:
        return f"SessionView(session_id={self.session.id!r}, stop={self.stop})"
