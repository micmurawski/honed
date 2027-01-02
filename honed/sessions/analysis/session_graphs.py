"""A WorkGraph or DecisionTrace per selection, with questions that retain each graph's source identity."""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from difflib import get_close_matches
from itertools import islice
from typing import TYPE_CHECKING, Any, Self

from ..redact import Redaction
from ..session import Session
from ..threads import Thread
from .decisiontrace import DecisionTrace
from .representation import Answer, GraphRepresentation, _count, answers
from .workgraph import WorkGraph

if TYPE_CHECKING:
    from .representations.figures import Figure

_STATUSES = ("failure", "success", "unreported", "error")
_KINDS = ("tool_call", "tool_progress", "tool_result", "message", "thinking", "signal", "unknown", "compaction")
_STATUS_PARAM = {"examples": list(_STATUSES), "description": "Use unreported when the recording has no status."}


def session_graph(
    history: Session | Thread, representation: str = "workgraph", *, redaction: Redaction | None = None
) -> WorkGraph | DecisionTrace:
    """The same per-session projection for graph exports and typed questions."""
    redaction = redaction or Redaction()
    metadata = redaction.graph_metadata(history.metadata)
    if representation == "workgraph":
        return WorkGraph.from_events(
            history.selected_events, session_id=history.session_id, redactor=redaction.graph_event, metadata=metadata
        )
    if representation == "decision-trace":
        return DecisionTrace.from_events(
            history.selected_events, session_id=history.session_id, redaction=redaction, metadata=metadata
        )
    raise ValueError("representation must be workgraph or decision-trace")


@dataclass(frozen=True)
class _Case:
    harness: str
    session_id: str
    native_id: str
    thread_id: str | None
    graph: WorkGraph | DecisionTrace

    @property
    def identity(self) -> dict[str, str | None]:
        return {"harness": self.harness, "session_id": self.session_id, "thread_id": self.thread_id}


class SessionGraphView(GraphRepresentation):
    """Keep separate graphs for sessions and explicit threads, including their original stream boundaries."""

    def __init__(self, histories: list[Session | Thread], redaction: Redaction | None) -> None:
        self.cases = tuple(
            _Case(
                h.metadata.harness,
                h.id if isinstance(h, Session) else h.session_id,
                h.metadata.native_id,
                h.id if isinstance(h, Thread) else None,
                session_graph(h, self.method, redaction=redaction),
            )
            for h in histories
        )

    @classmethod
    def _from_selection(cls, histories: list[Session | Thread], *, redaction: Redaction | None, **options: Any) -> Self:
        return cls(histories, redaction, **options)

    @property
    def graphs(self) -> tuple[WorkGraph | DecisionTrace, ...]:
        """The individual graphs in input order, with their original diagram and evidence APIs."""
        return tuple(case.graph for case in self.cases)

    def selection_summary(self, selected: int) -> str:
        threads = sum(case.thread_id is not None for case in self.cases)
        sources = [_count(len(self.cases) - threads, "session")] if threads < len(self.cases) else []
        if threads:
            sources.append(_count(threads, "explicit thread"))
        return f"{_count(len(self.cases), 'graph')} from {' and '.join(sources)}"

    def _select(self, session: str) -> tuple[_Case, ...]:
        if not session:
            return self.cases
        found = tuple(c for c in self.cases
                      if session in (c.session_id, c.native_id, c.thread_id, f"{c.harness}:{c.session_id}"))
        if not found:
            raise LookupError(f"no selected session or thread matches {session!r}")
        if len({(case.harness, case.session_id) for case in found}) > 1:
            raise LookupError(f"ambiguous session or thread {session!r}, use HARNESS:SESSION_ID")
        return found

    def _matches(self, name: str, text: str, rows: Iterator[dict[str, Any]], top: int) -> Answer:
        # Read one extra match so the caller can tell a complete answer from a sample.
        found = list(islice(rows, self._limit(top) + 1))
        if not found:
            text = f"No matching {name} in the selection."
        notes = [f"Results limited to {top}. Increase top to see more matches."] if len(found) > top else []
        return self._answer(name, text, found[:top], notes)

    def _overview(self, session: str) -> Iterator[dict[str, Any]]:
        for case in self._select(session):
            graph = case.graph
            source = graph.source_graph if isinstance(graph, DecisionTrace) else graph
            yield case.identity | {
                "streams": source.event_stream_count,
                "events": source.source_event_count,
                "omitted": source.omitted_event_count,
                "nodes": len(graph.nodes),
                "edges": len(graph.edges),
                "signals": sum(node.kind == "signal" for node in graph.nodes),
            }

    @answers("How many events, streams and signals are in each selected graph?")
    def overview(self, session: str = "", top: int = 20) -> Answer:
        return self._matches(
            "overview", "Each row describes one selected session or thread.", self._overview(session), top
        )

    def _nodes(self, session: str, kind: str, status: str) -> Iterator[dict[str, Any]]:
        cases = self._select(session)
        for key, value, common in (("kind", kind, _KINDS), ("status", status, _STATUSES)):
            if not value or value in common or (key == "kind" and self.method == "decision-trace"):
                continue
            # A harness may add a value. Accept recorded extensions without exposing session data to tools().
            if any(getattr(node, key) == value for case in self.cases for node in case.graph.nodes):
                continue
            closest = get_close_matches(value, common, n=1)
            hint = f"Did you mean {key}={closest[0]}?" if closest else f"Common values are {', '.join(common)}."
            raise ValueError(f"unknown {key} {value!r}. {hint}")
        for case in cases:
            for node in case.graph.nodes:
                if kind and node.kind != kind:
                    continue
                if status and status != (node.status or "unreported"):
                    continue
                yield case.identity | {
                    "kind": node.kind,
                    "status": node.status,
                    "summary": node.summary,
                    "event_ids": list(node.event_ids),
                }

    @answers("Which behavioral signals were detected and which events support them?")
    def signals(self, session: str = "", top: int = 20) -> Answer:
        rows = self._nodes(session, "signal", "")
        return self._matches("signals", "Each signal links to evidence in one recorded stream.", rows, top)

    def plot(self, title: str | None = None) -> Figure:
        from .representations.figures import shares

        counts: Counter[str] = Counter()
        coverage: Counter[str] = Counter()
        for case in self.cases:
            labels = Counter(node.kind + (f" · {node.status}" if node.status else "") for node in case.graph.nodes)
            coverage.update(labels.keys())
            counts.update(labels)
        rows = [
            {"label": label, "note": f"Occurrences {counts[label]}", "bars": [(None, count, len(self.cases))]}
            for label, count in coverage.most_common(15)
        ]
        return shares(
            title or f"Node coverage by graph ({self.method})",
            "Each selected graph counts once per kind and recorded status.",
            rows,
            unit="graph" if len(self.cases) == 1 else "graphs",
        )


class WorkGraphView(SessionGraphView):
    method = "workgraph"

    @answers("Which events and signals were recorded, optionally filtered by kind and status?", best=True,
             kind={"examples": list(_KINDS)}, status=_STATUS_PARAM)
    def events(self, session: str = "", kind: str = "", status: str = "", top: int = 20) -> Answer:
        rows = self._nodes(session, kind, status)
        return self._matches("events", "Calls and results retain their separate event IDs.", rows, top)


class DecisionTraceView(SessionGraphView):
    method = "decision-trace"

    @answers("Which tool actions were taken and what results were recorded for them?", best=True, status=_STATUS_PARAM)
    def actions(self, session: str = "", status: str = "", top: int = 20) -> Answer:
        rows = self._nodes(session, "action", status)
        return self._matches("actions", "Each action includes its result when the recording links the two.", rows, top)
