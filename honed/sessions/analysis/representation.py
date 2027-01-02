"""Typed questions shared by the session analyses. Importing the contract never loads a numerical model."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

if TYPE_CHECKING:
    from ..redact import Redaction
    from .representations.figures import Figure
    from .representations.steps import Outcomes, Tasks

# The CLI can show its choices without loading the methods or their dependencies.
METHOD_NAMES = ("global_cot", "divergent_paths", "deviance", "aeg")
METHODS: dict[str, type[Representation]] = {}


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


def answers(question: str, best: bool = False) -> Callable:
    """Mark a method as a question the representation can answer."""

    def mark(fn: Callable[..., Answer]) -> Callable[..., Answer]:
        fn._query = (question, best)  # type: ignore[attr-defined]
        return fn

    return mark


@runtime_checkable
class Analysis(Protocol):
    """What a caller that discovers and asks questions needs to know about a method."""

    method: str

    @classmethod
    def queries(cls) -> list[QuerySpec]: ...

    def query(self, name: str, /, **params: Any) -> Answer: ...


class Representation(Analysis):
    """A session analysis with a named construction method, typed questions and a picture."""

    method = ""

    def __init_subclass__(cls, **kw: Any) -> None:
        super().__init_subclass__(**kw)
        if cls.method:
            METHODS[cls.method] = cls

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
    def queries(cls) -> list[QuerySpec]:
        found = []
        for name, fn in inspect.getmembers(cls, inspect.isfunction):
            if hasattr(fn, "_query"):
                params = {}
                for p in list(inspect.signature(fn).parameters.values())[1:]:
                    kind = "integer" if p.annotation in (int, "int") else "string"
                    params[p.name] = {"type": kind, "required": p.default is p.empty}
                question, best = fn._query
                found.append(QuerySpec(name, question, best, params))
        return found

    def query(self, name: str, /, **params: Any) -> Answer:
        """Run one typed question. The same sessions and question always give the same answer."""
        specs = {q.name: q for q in self.queries()}
        if name not in specs:
            others = [m for m, c in methods().items() if any(q.name == name for q in c.queries())]
            hint = f"use {' or '.join(others)}" if others else f"known questions: {', '.join(specs)}"
            raise UnsupportedQuery(f"{self.method} cannot answer {name!r}; {hint}")
        unknown = set(params) - set(specs[name].params)
        if unknown:
            raise TypeError(f"{name} takes {list(specs[name].params) or 'no parameters'}, not {sorted(unknown)}")
        missing = [key for key, spec in specs[name].params.items() if spec["required"] and key not in params]
        if missing:
            raise TypeError(f"{name} needs {', '.join(missing)}")
        for key, value in params.items():
            if specs[name].params[key]["type"] == "integer" and not isinstance(value, int):
                try:
                    params[key] = int(value)
                except ValueError:
                    raise TypeError(f"{name}: {key} must be a whole number, not {value!r}") from None
        return getattr(self, name)(**params)

    def plot(self, title: str | None = None) -> Figure:
        """The method's own picture, as a Figure with .html(path) and .png(path)."""
        raise NotImplementedError

    def _answer(self, name: str, text: str, rows: Iterable[dict[str, Any]] = (), caveats: Iterable[str] = ()) -> Answer:
        question = getattr(type(self), name)._query[0]
        return Answer(question, self.method, text, list(rows), list(caveats))


def methods() -> dict[str, type[Representation]]:
    """Load the registered methods only when a caller wants to build or discover one."""
    from . import aeg  # noqa: F401
    from .representations import deviance, divergent_paths, global_cot  # noqa: F401

    return METHODS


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
    registered = methods()
    if method not in registered:
        raise ValueError(f"unknown method {method!r}; choose from {', '.join(registered)}")
    return registered[method].from_histories(histories, outcomes=outcomes, tasks=tasks, redaction=redaction, **options)
