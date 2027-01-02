"""The shared contract: a Representation answers a fixed list of typed questions, or says which method can."""

from __future__ import annotations

import inspect
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Any

import numpy as np

from ...redact import Redaction
from .stats import auc, folds
from .steps import Outcomes, StepCase, Tasks, step_cases

if TYPE_CHECKING:
    from .figures import Figure

METHODS: dict[str, type[Representation]] = {}
MIN_EACH = 4  # fewest passes and fewest failures before outcomes are compared at all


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


class Representation:
    """What one method learned from a batch of sessions. Build it with ``create_representation``."""

    method = ""

    def __init_subclass__(cls, **kw: Any) -> None:
        super().__init_subclass__(**kw)
        if cls.method:
            METHODS[cls.method] = cls

    def __init__(self, sessions: list[StepCase]):
        if len({s.id for s in sessions}) != len(sessions):
            raise ValueError("session ids must be unique")
        if len(sessions) < 2:
            raise NotEnoughData("a pattern needs at least two sessions")
        self.sessions = sessions
        self.known = np.array([i for i, s in enumerate(sessions) if s.outcome is not None], int)
        self.y = np.array([bool(sessions[i].outcome) for i in self.known], float)

    # ---- the public surface -------------------------------------------------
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
            others = [m for m, c in METHODS.items() if any(q.name == name for q in c.queries())]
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

    @answers("Can these outcome predictions be trusted on sessions the method has not seen?")
    def reliability(self) -> Answer:
        self._need_outcomes()
        score = np.full(len(self.y), np.nan)
        k = int(min(5, self.y.sum(), len(self.y) - self.y.sum()))
        fold = folds(self.y, k)
        for f in range(k):
            train, test = np.where(fold != f)[0], np.where(fold == f)[0]
            score[test] = self._score(train, test)
        within = lambda y: float(np.mean([auc(score[fold == f], y[fold == f]) for f in range(k)]))
        value = within(self.y)
        rng = np.random.default_rng(0)
        null = []
        for _ in range(1000):
            y = self.y.copy()
            for f in range(k):
                y[fold == f] = rng.permutation(y[fold == f])
            null.append(within(y))
        p = (1 + sum(v >= value for v in null)) / 1001
        verdict = "better than guessing" if p < 0.05 else "not clearly better than guessing"
        return self._answer(
            "reliability",
            f"On held-out sessions the ranking scores {value:.2f} (0.5 is guessing, 1.0 is perfect), {verdict}.",
            [{"auroc": round(value, 3), "p": round(p, 4), "sessions_scored": len(self.y)}],
            self._fairness(grouped=False),
        )

    # ---- shared helpers -----------------------------------------------------
    def _score(self, train: np.ndarray, test: np.ndarray) -> np.ndarray:
        """Score labelled sessions ``test`` using only ``train`` (positions in ``self.known``)."""
        raise NotImplementedError

    def _answer(self, name: str, text: str, rows: Iterable[dict[str, Any]] = (), caveats: Iterable[str] = ()) -> Answer:
        question = getattr(type(self), name)._query[0]
        return Answer(question, self.method, text, list(rows), list(caveats))

    def _need_outcomes(self) -> None:
        good = int(self.y.sum())
        bad = len(self.y) - good
        if min(good, bad) < MIN_EACH:
            raise NotEnoughData(f"{good} passed and {bad} failed; comparing outcomes needs at least {MIN_EACH} of each")

    def _index(self, session: str) -> int:
        """The case with this ID, or the only one whose ID starts with it."""
        found = [i for i, s in enumerate(self.sessions) if s.id == session] or [
            i for i, s in enumerate(self.sessions) if session == s.session_id or s.id.startswith(session)
        ]
        if len(found) != 1:
            raise LookupError(f"{session!r} matches {len(found)} of these {len(self.sessions)} sessions")
        return found[0]

    def _grouping(self) -> tuple[np.ndarray, bool, bool]:
        """Labelled cases grouped so that like is compared with like: (group of each, by task?, by harness?).

        Harnesses differ in which tools exist at all, so a fact can go with an outcome only because it goes with a
        harness. Both task and harness are held equal when enough groups have passes and failures, else the harness,
        else the task, else neither (and ``_fairness`` says so)."""
        known = [self.sessions[i] for i in self.known]
        for task, harness in ((True, True), (False, True), (True, False)):
            keys = [(s.task if task else None, s.harness if harness else None) for s in known]
            ids = {key: n for n, key in enumerate(dict.fromkeys(keys))}
            group = np.array([ids[key] for key in keys], int)
            if self._comparable(group):
                return group, task, harness
        return np.zeros(len(known), int), False, False

    def _strata(self) -> np.ndarray:
        return self._grouping()[0]

    def _comparable(self, group: np.ndarray) -> bool:
        mixed = [g for g in np.unique(group) if 0 < self.y[group == g].sum() < (group == g).sum()]
        return sum((group == g).sum() for g in mixed) >= 2 * MIN_EACH

    def _fairness(self, *, grouped: bool = True) -> list[str]:
        """What may explain a difference besides the agent's choices. ``grouped``: the answer used ``_strata``."""
        known = [self.sessions[i] for i in self.known]
        tasks, harnesses = {s.task for s in known}, {s.harness for s in known}
        _, by_task, by_harness = self._grouping() if grouped else (None, False, False)
        notes = []
        if tasks == {None}:
            notes.append(
                "no task labels were given, so differences may come from the tasks, not from the agent's choices"
            )
        elif len(tasks) > 1 and not by_task:
            notes.append(
                "the tasks were not held equal, so differences may come from the tasks themselves"
                if not grouped
                else "too few tasks have both passes and failures, so differences may come from the tasks themselves"
            )
        if len(harnesses) > 1 and not by_harness:
            notes.append(
                f"sessions of {', '.join(sorted(str(h) for h in harnesses))} are compared with each other, so "
                "differences may come from the harness"
            )
        return notes


def create_representation(
    histories: Iterable[Any],
    method: str,
    *,
    outcomes: Outcomes = None,
    tasks: Tasks = None,
    redaction: Redaction | None = None,
    **options: Any,
) -> Representation:
    """What ``method`` (``global_cot``, ``divergent_paths`` or ``deviance``) finds across a batch of histories.

    ``histories`` are sessions or threads from the index, of any harness, or ``StepCase`` objects. ``outcomes`` and
    ``tasks`` are your labels (see ``step_cases``); ``options`` are the method's own."""
    from . import deviance, divergent_paths, global_cot  # noqa: F401  (they register themselves)

    if method not in METHODS:
        raise ValueError(f"unknown method {method!r}; choose from {', '.join(METHODS)}")
    return METHODS[method](step_cases(histories, outcomes=outcomes, tasks=tasks, redaction=redaction), **options)
