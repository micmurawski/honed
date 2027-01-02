"""Typed questions shared by the session analyses. Importing the contract never loads a numerical model."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterable, Mapping
from dataclasses import asdict, dataclass, field
from importlib import import_module
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal, Protocol, Self, TypeVar, overload, runtime_checkable

if TYPE_CHECKING:
    from ..redact import Redaction
    from ..session import Session
    from ..threads import Thread
    from .aeg import ExecutionGraphView
    from .representations.deviance import Deviance
    from .representations.divergent_paths import Divergent
    from .representations.figures import Figure
    from .representations.global_cot import GlobalCoT
    from .representations.steps import Outcomes, Tasks
    from .session_graphs import DecisionTraceView, WorkGraphView
    from .weighted_patterns import WeightedPatternView


@dataclass(frozen=True)
class Method:
    """Resolve just the requested method. Listing CLI choices needs no numerical imports."""

    implementation: str
    flags: tuple[str, ...] = ()

    def load(self) -> type[Representation]:
        module, _, name = self.implementation.rpartition(".")
        return getattr(import_module(module, __package__), name)


CATALOG = MappingProxyType({
    "global_cot": Method(".representations.global_cot.GlobalCoT", ("text", "llm")),
    "divergent_paths": Method(".representations.divergent_paths.Divergent", ("encoder",)),
    "deviance": Method(".representations.deviance.Deviance"),
    "aeg": Method(".aeg.ExecutionGraphView", ("abstraction",)),
    "weighted": Method(".weighted_patterns.WeightedPatternView", ("pattern-length", "case-scope")),
    "workgraph": Method(".session_graphs.WorkGraphView"),
    "decision-trace": Method(".session_graphs.DecisionTraceView"),
})
METHODS = tuple(CATALOG)


def _count(number: int, unit: str) -> str:
    plural = "branches" if unit == "branch" else unit + "s"
    return f"{number} {unit if number == 1 else plural}"


class UnsupportedQuery(ValueError):
    """This method cannot answer this question."""


class NotEnoughData(ValueError):
    """The question is right for the method, but these sessions cannot answer it."""


@dataclass
class Answer:
    question: str
    method: str
    text: str  # the answer in one or two sentences
    rows: list[dict[str, Any]] = field(default_factory=list)
    caveats: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def __str__(self) -> str:
        out = [self.text]
        for row in self.rows:
            out.append("  " + " | ".join(f"{k}: {v}" for k, v in row.items() if k != "sessions"))
        return "\n".join(out + [f"Note: {c}" for c in self.caveats])


@dataclass(frozen=True)
class QuerySpec:
    name: str
    question: str
    best: bool  # is this the method to use for this question?
    params: dict[str, dict[str, Any]]


_Question = TypeVar("_Question", bound=Callable[..., Answer])


def answers(
    question: str, best: bool = False, **parameters: dict[str, Any]
) -> Callable[[_Question], _Question]:
    """Expose a method as a typed question under its Python name."""

    def mark(fn: _Question) -> _Question:
        fn._query = (question, best, parameters)  # type: ignore[attr-defined]
        return fn

    return mark


@runtime_checkable
class Analysis(Protocol):
    """What a caller that discovers and asks questions needs to know about a method."""

    method: str

    def queries(self) -> list[QuerySpec]: ...

    def query(self, name: str, /, **params: Any) -> Answer: ...


class Representation(Analysis):
    """A session analysis with a named construction method, typed questions and a picture."""

    method = ""

    @classmethod
    def from_histories(
        cls,
        histories: Iterable[Any],
        *,
        outcomes: Outcomes = None,
        tasks: Tasks = None,
        redaction: Redaction | None = None,
        **options: Any,
    ) -> Representation:
        """Project the original selection into the evidence this particular method needs."""
        raise NotImplementedError

    def selection_summary(self, selected: int) -> str:
        """Describe the cases the method built from the selection."""
        raise NotImplementedError

    @classmethod
    def query_specs(cls, **options: Any) -> list[QuerySpec]:
        """Discover questions from configuration alone, before reading any sessions."""
        found = []
        for name, fn in inspect.getmembers(cls, inspect.isfunction):
            if not hasattr(fn, "_query"):
                continue
            question, best, metadata = fn._query
            params: dict[str, dict[str, Any]] = {}
            for p in list(inspect.signature(fn).parameters.values())[1:]:
                kind = "integer" if p.annotation in (int, "int", int | None, "int | None") else "string"
                params[p.name] = {"type": kind, "required": p.default is p.empty, **metadata.get(p.name, {})}
                if p.name == "top":
                    params[p.name]["minimum"] = 1
            found.append(QuerySpec(name, question, best, params))
        return found

    def queries(self) -> list[QuerySpec]:
        """Questions available on this particular view, for Python and agent tools."""
        return self.query_specs()

    def query(self, name: str, /, **params: Any) -> Answer:
        """Run one typed question. The same sessions and question always give the same answer."""
        specs = {q.name: q for q in self.query_specs()}
        if name not in specs:
            others = [m for m, c in methods().items() if any(q.name == name for q in c.query_specs())]
            hint = f"use {' or '.join(others)}" if others else f"known questions: {', '.join(specs)}"
            raise UnsupportedQuery(f"{self.method} cannot answer {name!r}; {hint}")
        unknown = set(params) - set(specs[name].params)
        if unknown:
            raise TypeError(f"{name} takes {list(specs[name].params) or 'no parameters'}, not {sorted(unknown)}")
        missing = [key for key, spec in specs[name].params.items() if spec["required"] and key not in params]
        if missing:
            raise TypeError(f"{name} needs {', '.join(missing)}")
        for key, value in params.items():
            param = specs[name].params[key]
            if param["type"] == "integer":
                try:
                    if type(value) not in (int, str):
                        raise ValueError
                    params[key] = int(value)
                except ValueError:
                    raise TypeError(f"{name}: {key} must be a whole number, not {value!r}") from None
                if "minimum" in param and params[key] < param["minimum"]:
                    raise ValueError(f"{key} must be positive")
            elif not isinstance(value, str):
                raise TypeError(f"{name}: {key} must be a string")
        return getattr(self, name)(**params)

    def plot(self, title: str | None = None) -> Figure:
        """The method's own picture, as a Figure with .html(path) and .png(path)."""
        raise NotImplementedError

    def _answer(self, name: str, text: str, rows: Iterable[dict[str, Any]] = (), caveats: Iterable[str] = ()) -> Answer:
        question = getattr(type(self), name)._query[0]
        return Answer(question, self.method, text, list(rows), list(caveats))


def _session_key(session: Session, snapshots: dict[tuple[str, str], tuple[str, str]]) -> tuple[str, str]:
    """Reject conflicting copies before they can share grades, evidence IDs or graph walks."""
    key = (session.metadata.harness, session.id)
    snapshot = (session.source_key, session.artifact_id)
    if snapshots.setdefault(key, snapshot) != snapshot:
        raise ValueError(f"ambiguous session {session.id!r} from different sources or snapshots")
    return key


class GraphRepresentation(Representation):
    """A graph built from recorded evidence, preserving each method's selection and counting rules."""

    @classmethod
    def from_histories(
        cls,
        histories: Iterable[Any],
        *,
        outcomes: Outcomes = None,
        tasks: Tasks = None,
        redaction: Redaction | None = None,
        **options: Any,
    ) -> Self:
        from ..session import Session
        from ..threads import Thread

        if outcomes is not None or tasks is not None:
            raise ValueError(f"{cls.method} describes recorded activity and cannot use outcome or task labels")
        selected: dict[tuple[str, str, str | None], Session | Thread] = {}
        snapshots: dict[tuple[str, str], tuple[str, str]] = {}
        for item in histories:
            if not isinstance(item, (Session, Thread)):
                raise TypeError(f"{cls.method} expected a Session or a Thread, got {type(item).__name__}")
            key = _session_key(item.session, snapshots)
            selected.setdefault((*key, item.id if isinstance(item, Thread) else None), item)
        if not selected:
            raise NotEnoughData(f"{cls.method} needs at least one session or thread")
        return cls._from_selection(list(selected.values()), redaction=redaction, **options)

    @classmethod
    def _from_selection(cls, histories: list[Session | Thread], *, redaction: Redaction | None, **options: Any) -> Self:
        raise NotImplementedError

    @staticmethod
    def _limit(top: int) -> int:
        if type(top) is not int:
            raise TypeError("top must be a whole number")
        if top < 1:
            raise ValueError("top must be positive")
        return top


def methods() -> Mapping[str, type[Representation]]:
    """A read-only view of the built-ins. Deriving a class does not register it."""
    return MappingProxyType({name: method.load() for name, method in CATALOG.items()})


@overload
def create_representation(
    histories: Iterable[Any], method: Literal["global_cot"], **options: Any
) -> GlobalCoT: ...


@overload
def create_representation(
    histories: Iterable[Any], method: Literal["divergent_paths"], **options: Any
) -> Divergent: ...


@overload
def create_representation(
    histories: Iterable[Any], method: Literal["deviance"], **options: Any
) -> Deviance: ...


@overload
def create_representation(
    histories: Iterable[Any], method: Literal["aeg"], **options: Any
) -> ExecutionGraphView: ...


@overload
def create_representation(
    histories: Iterable[Any], method: Literal["weighted"], **options: Any
) -> WeightedPatternView: ...


@overload
def create_representation(
    histories: Iterable[Any], method: Literal["workgraph"], **options: Any
) -> WorkGraphView: ...


@overload
def create_representation(
    histories: Iterable[Any], method: Literal["decision-trace"], **options: Any
) -> DecisionTraceView: ...


@overload
def create_representation(histories: Iterable[Any], method: str, **options: Any) -> Representation: ...


def create_representation(
    histories: Iterable[Any],
    method: str,
    *,
    outcomes: Outcomes = None,
    tasks: Tasks = None,
    redaction: Redaction | None = None,
    **options: Any,
) -> Representation:
    """Build a representation of sessions or threads. Step-based methods also accept prepared StepCase inputs.

    The method selects its own projection. Caller-supplied grades and tasks belong to the step-based methods.
    """
    if method not in CATALOG:
        raise ValueError(f"unknown method {method!r}; choose from {', '.join(METHODS)}")
    cls = CATALOG[method].load()
    return cls.from_histories(histories, outcomes=outcomes, tasks=tasks, redaction=redaction, **options)
