"""Representations that compare the final branch of each selected thread as labelled steps."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import numpy as np

from ...redact import Redaction
from ..representation import (
    METHODS,
    Answer,
    NotEnoughData,
    QuerySpec,
    Representation,
    UnsupportedQuery,
    answers,
    create_representation,
)
from .stats import auc, folds
from .steps import Outcomes, StepCase, Tasks, step_cases

# Keep the original module's imports available to callers defining their own methods.
__all__ = [
    "METHODS",
    "Answer",
    "NotEnoughData",
    "QuerySpec",
    "Representation",
    "StepRepresentation",
    "UnsupportedQuery",
    "answers",
    "create_representation",
]

MIN_EACH = 4  # fewest passes and fewest failures before outcomes are compared at all


class StepRepresentation(Representation):
    """Statistical methods need a batch of steps and can score externally labelled outcomes."""

    @classmethod
    def from_histories(
        cls,
        histories: Iterable[Any],
        *,
        outcomes: Outcomes = None,
        tasks: Tasks = None,
        redaction: Redaction | None = None,
        **options: Any,
    ) -> StepRepresentation:
        return cls(step_cases(histories, outcomes=outcomes, tasks=tasks, redaction=redaction), **options)

    def __init__(self, sessions: list[StepCase]):
        if len({s.id for s in sessions}) != len(sessions):
            raise ValueError("session ids must be unique")
        if len(sessions) < 2:
            raise NotEnoughData("a pattern needs at least two sessions")
        self.sessions = sessions
        self.known = np.array([i for i, s in enumerate(sessions) if s.outcome is not None], int)
        self.y = np.array([bool(sessions[i].outcome) for i in self.known], float)

    def selection_summary(self, selected: int) -> str:
        unknown = len(self.sessions) - len(self.known)
        passed = int(self.y.sum())
        left = selected - len(self.sessions)
        empty = f", left out {left} without steps" if left > 0 else ""
        return f"{passed} passed, {len(self.known) - passed} failed, {unknown} without an outcome{empty}"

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
