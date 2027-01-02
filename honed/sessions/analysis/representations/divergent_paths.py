"""Divergent Paths: place each session, step by step, between typical passes and typical failures."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from ..representation import Answer, answers
from . import figures
from .core import StepRepresentation
from .embed import Embedder
from .embed import embed as local_embed
from .stats import auc
from .steps import Step, StepCase, step_text

if TYPE_CHECKING:
    from .encoder import Encoder


def _turns(session: StepCase) -> list[Step]:
    return [s for s in session.steps if s.kind != "thinking"]


class Divergent(StepRepresentation):
    method = "divergent_paths"

    def __init__(
        self,
        sessions: list[StepCase],
        encoder: str | Path | list | None = None,
        embed: Embedder | None = None,
        embeddings: dict[str, tuple[np.ndarray, np.ndarray]] | None = None,
        max_steps: int = 400,
    ):
        """encoder: trained encoder file(s) or ``Encoder`` objects; their scores are averaged. Without one, a
        session is the plain average of its steps, which is the paper's nearest-centroid baseline.
        embeddings: ready-made (action, observation) vectors by session id, one row per step."""
        super().__init__(sessions)
        self.trained = encoder is not None
        embed = embed or local_embed
        self.pairs = []
        if embeddings is None:
            texts = []
            for s in sessions:
                steps = _turns(s)[:max_steps]
                if not steps:
                    raise ValueError(f"session {s.id} has no actions or messages")
                texts.append(([step_text(x) for x in steps], [x.output.strip()[:600] or "-" for x in steps]))
            flat = embed([t for a, o in texts for t in a + o])
            at = 0
            for a, _ in texts:
                n = len(a)
                self.pairs.append((flat[at : at + n], flat[at + n : at + 2 * n]))
                at += 2 * n
        else:
            self.pairs = [embeddings[s.id] for s in sessions]
        if encoder is not None:
            from .encoder import Encoder

            items = encoder if isinstance(encoder, list) else [encoder]
            self.encoders: list[Encoder | None] = [e if isinstance(e, Encoder) else Encoder.load(e) for e in items]
        else:
            self.encoders = [None]
        # prefixes[e][i] holds session i after 1, 2, 3... steps, as seen by encoder e
        self.prefixes = [[self._encode(e, a, o) for a, o in self.pairs] for e in self.encoders]

    @staticmethod
    def _encode(encoder: Encoder | None, action: np.ndarray, observation: np.ndarray) -> np.ndarray:
        if encoder is None:
            both = (action + observation) / 2
            return np.cumsum(both, 0) / np.arange(1, len(both) + 1)[:, None]
        return encoder.prefixes(action, observation)

    def _chance(self, i: int, train: np.ndarray, step: int | None = None) -> float:
        """Chance of passing after ``step`` steps, against known sessions cut at the same step."""
        logits = []
        for per in self.prefixes:
            cut = lambda k, per=per: per[k][-1 if step is None else min(step, len(per[k])) - 1]
            good = np.mean([cut(self.known[t]) for t in train if self.y[t]], 0)
            bad = np.mean([cut(self.known[t]) for t in train if not self.y[t]], 0)
            logits.append(np.linalg.norm(cut(i) - bad) - np.linalg.norm(cut(i) - good))
        return float(1 / (1 + np.exp(-np.mean(logits))))

    def _others(self, i: int) -> np.ndarray:
        self._need_outcomes()
        return np.array([n for n, k in enumerate(self.known) if k != i])

    def _score(self, train: np.ndarray, test: np.ndarray) -> np.ndarray:
        return np.array([self._chance(self.known[t], train) for t in test])

    def _notes(self) -> list[str]:
        note = "no trained encoder: this is the paper's simpler nearest-centroid baseline, and scores stay close to 50%"
        return [] if self.trained else [note]

    def _curves(self) -> tuple[dict[int, list[float]], list[float]]:
        if not hasattr(self, "_cached"):
            size = [len(self.pairs[i][0]) for i in self.known]
            cap = int(np.quantile(size, 0.9))
            values = {
                i: [self._chance(i, self._others(i), t) for t in range(1, min(cap, len(self.pairs[i][0])) + 1)]
                for i in self.known
            }
            ranking = [
                auc(np.array([values[i][min(t, len(values[i]) - 1)] for i in self.known]), self.y) for t in range(cap)
            ]
            self._cached = values, ranking
        return self._cached

    @answers("Will this session pass?", best=True)
    def predict(self, session: str) -> Answer:
        i = self._index(session)
        p = self._chance(i, self._others(i))
        return self._answer(
            "predict",
            f"{p:.0%} chance of passing.",
            [{"session": session, "chance_of_passing": round(p, 3)}],
            ["the session's own outcome was not used", *self._notes()],
        )

    @answers("How did the chance of passing change during this session, and where did it turn?", best=True)
    def timeline(self, session: str) -> Answer:
        i = self._index(session)
        train = self._others(i)
        steps = _turns(self.sessions[i])
        p = [self._chance(i, train, t) for t in range(1, len(self.pairs[i][0]) + 1)]
        rows = [
            {
                "step": t + 1,
                "chance_of_passing": round(v, 3),
                "change": round(v - p[t - 1], 3) if t else 0.0,
                "what": step_text(steps[t], 100) if t < len(steps) else "",
            }
            for t, v in enumerate(p)
        ]
        change = np.diff(p, prepend=p[0])
        text = f"From {p[0]:.0%} to {p[-1]:.0%}."
        if np.min(change) < 0:
            text += f" The largest drop is at step {int(np.argmin(change)) + 1}."
        return self._answer("timeline", text, rows, self._notes())

    @answers("How early can passes and failures be told apart?", best=True)
    def early_warning(self) -> Answer:
        self._need_outcomes()
        _, ranking = self._curves()
        rows = [
            {
                "step": t + 1,
                "auroc": round(a, 3),
                "sessions_still_running": sum(len(self.pairs[i][0]) > t for i in self.known),
            }
            for t, a in enumerate(ranking)
        ]
        good = next((t + 1 for t in range(len(ranking)) if min(ranking[t:]) >= 0.75), None)
        text = (
            f"From step {good} on, scores rank passes above failures at least 75% of the time."
            if good
            else "At no point do scores stay above 75% at ranking passes over failures."
        )
        return self._answer("early_warning", text, rows, self._fairness(grouped=False) + self._notes())

    @answers("Which sessions went most like this one?", best=True)
    def similar(self, session: str, top: int = 5) -> Answer:
        i = self._index(session)
        far = [
            float(np.mean([np.linalg.norm(per[i][-1] - per[k][-1]) for per in self.prefixes]))
            for k in range(len(self.sessions))
        ]
        order = [k for k in np.argsort(far) if k != i][:top]
        word = {True: "passed", False: "failed", None: "unknown"}
        return self._answer(
            "similar",
            f"The closest is {self.sessions[order[0]].id}.",
            [
                {
                    "session": self.sessions[k].id,
                    "distance": round(far[k], 3),
                    "outcome": word[self.sessions[k].outcome],
                }
                for k in order
            ],
        )

    def plot(self, title: str | None = None) -> figures.Figure:
        """Each session's chance of passing over its steps, and how well each step separates outcomes."""
        self._need_outcomes()
        values, ranking = self._curves()
        good = next((t + 1 for t in range(len(ranking)) if min(ranking[t:]) >= 0.75), None)
        cap = len(ranking)
        return figures.outlook(
            title
            or (
                f"From step {good}, scores mostly rank passes above failures"
                if good
                else "Passes and failures never separate clearly"
            ),
            f"Each line is one session. Height is its chance of passing, "
            f"judged by {len(self.known) - 1} other sessions at the same step.",
            [
                {"name": self.sessions[i].id, "outcome": self.sessions[i].outcome, "values": v}
                for i, v in values.items()
            ],
            ranking,
            notes=[
                f"Cut at step {cap}, where nine in ten sessions have ended.",
                *self._fairness(grouped=False),
                *self._notes(),
            ],
        )
