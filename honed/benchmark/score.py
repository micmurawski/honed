"""One number to compare configurations on a benchmark, and the rule that promotes one over another.

The harness-optimization study optimised ``pooled + 0.5 × all_pass − 0.005 × tokens per task (in millions)``: the
pooled criterion pass rate is dense, the all-pass rate is the benchmark's headline but sparse (one more all-passing
run on 24 tasks × 3 trials moves it 1.4 points), and tokens cost money. A candidate is promoted only when it beats the
incumbent by ``min_delta``. Both scores are computed from the raw summaries every time, with today's weights: the
study once promoted a worse candidate because the incumbent's score was stored under older weights.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel


class Weights(BaseModel):
    model_config = {"extra": "forbid"}
    pooled: float = 1.0
    all_pass: float = 0.5
    tokens_per_million: float = 0.005
    min_delta: float = 0.01


def _mean(summary: dict[str, Any], key: str) -> float:
    return float(summary.get(key, {}).get("mean", 0.0))


def score(summary: dict[str, Any], weights: Weights) -> float:
    """``summary`` is one configuration's ``Benchmark.summary``."""
    return round(weights.pooled * _mean(summary, "pooled_pass_rate")
                 + weights.all_pass * _mean(summary, "all_pass_rate")
                 - weights.tokens_per_million * _mean(summary, "tokens") / 1e6, 4)


@dataclass(frozen=True)
class Decision:
    promote: bool
    candidate: float
    incumbent: float
    noise: float  # The larger spread of the pooled pass rate between trials, of the two.
    reason: str

    @property
    def margin(self) -> float:
        return round(self.candidate - self.incumbent, 4)

    def to_dict(self) -> dict[str, Any]:
        return {"promote": self.promote, "candidate": self.candidate, "incumbent": self.incumbent,
                "margin": self.margin, "noise": self.noise, "reason": self.reason}


def decide(candidate: dict[str, Any], incumbent: dict[str, Any], weights: Weights) -> Decision:
    """Whether ``candidate`` beats ``incumbent`` (two ``Benchmark.summary``s) by ``weights.min_delta``."""
    ours, theirs = score(candidate, weights), score(incumbent, weights)
    noise = max(float(candidate.get("pooled_pass_rate", {}).get("stddev", 0.0)),
                float(incumbent.get("pooled_pass_rate", {}).get("stddev", 0.0)))
    margin = ours - theirs
    if margin < weights.min_delta:
        return Decision(False, ours, theirs, noise, f"{margin:+.4f} is under the {weights.min_delta:.4f} needed")
    note = f"; within the spread between trials ({noise:.4f})" if margin < noise else ""
    return Decision(True, ours, theirs, noise, f"{margin:+.4f} beats {weights.min_delta:.4f}{note}")
