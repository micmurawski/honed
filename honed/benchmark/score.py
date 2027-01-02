"""One number to compare configurations on a benchmark, and the rule that promotes one over another.

The score is ``pooled − 0.005 × tokens per task (in millions)``: the pooled criterion pass rate is dense, and tokens
cost money. The harness-optimization study added ``0.5 × all_pass``. That rate is the headline, but sparse: one
more all-passing run on 24 tasks × 3 trials moves it 1.4 points, which at that weight is most of the margin. So it is
reported and not scored, unless a benchmark gives it a weight. A candidate is promoted only when it beats the incumbent
by ``min_delta``. Both scores are computed from the raw summaries every time, with today's weights: the
study once promoted a worse candidate because the incumbent's score was stored under older weights.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from .stats import Paired


class Weights(BaseModel):
    model_config = {"extra": "forbid"}
    pooled: float = 1.0
    all_pass: float = 0.0  # Too sparse to decide on; a benchmark may still weigh it.
    tokens_per_million: float = 0.005
    min_delta: float = 0.01
    # With a significance (e.g. 0.1), a candidate must also win case by case: a one-sided sign test over the cases
    # whose pass rate changed must reach it (``honed.benchmark.stats``). None: the margin alone decides.
    significance: float | None = None


def _mean(summary: dict[str, Any], key: str) -> float:
    return float(summary.get(key, {}).get("mean", 0.0))


def score(summary: dict[str, Any], weights: Weights) -> float:
    """``summary`` is one configuration's ``Benchmark.summary``."""
    return round(weights.pooled * _mean(summary, "pooled_pass_rate")
                 + weights.all_pass * _mean(summary, "all_pass_rate")
                 - weights.tokens_per_million * _mean(summary, "tokens") / 1e6, 4) + 0.0  # Never -0.0.


@dataclass(frozen=True)
class Decision:
    promote: bool
    candidate: float
    incumbent: float
    noise: float  # The larger spread of the pooled pass rate between trials, of the two.
    reason: str
    paired: Paired | None = None  # Case by case, when the per-case rates were given.

    @property
    def margin(self) -> float:
        return round(self.candidate - self.incumbent, 4)

    def to_dict(self) -> dict[str, Any]:
        return {"promote": self.promote, "candidate": self.candidate, "incumbent": self.incumbent,
                "margin": self.margin, "noise": self.noise, "reason": self.reason,
                **({"paired": self.paired.to_dict()} if self.paired else {})}


def decide(candidate: dict[str, Any], incumbent: dict[str, Any], weights: Weights, *,
           cases: tuple[dict[str, float], dict[str, float]] | None = None,
           no_result: tuple[int, int] = (0, 0)) -> Decision:
    """Whether ``candidate`` beats ``incumbent`` (two ``Benchmark.summary``s) by ``weights.min_delta``. With ``cases``
    (the candidate's and the incumbent's ``Benchmark.per_eval``), the decision also compares them case by case, and,
    when ``weights.significance`` is set, promotes only a gain the sign test finds significant. ``no_result`` is how
    many runs of the candidate and of the incumbent have none: with any, nothing is promoted, since a hard case that
    is missing from one side raises its score. Tokens count only when both sides reported some: a side without counts
    is not a free one."""
    from .stats import paired as compare

    counted = [_mean(side, "tokens") > 0 for side in (candidate, incumbent)]
    if any(counted) and not all(counted):
        weights = weights.model_copy(update={"tokens_per_million": 0.0})
    ours, theirs = score(candidate, weights), score(incumbent, weights)
    noise = max(float(candidate.get("pooled_pass_rate", {}).get("stddev", 0.0)),
                float(incumbent.get("pooled_pass_rate", {}).get("stddev", 0.0)))
    if any(no_result):
        return Decision(False, ours, theirs, noise, f"{no_result[0]} run(s) of the candidate and {no_result[1]} of the "
                        "incumbent have no result: see their errors, and run them again")
    pairs = compare(*cases) if cases is not None else None
    margin = round(ours - theirs, 4)  # Both are rounded to 4 places: 0.58 - 0.57 must clear a 0.01 margin.
    if margin < weights.min_delta:
        return Decision(False, ours, theirs, noise, f"{margin:+.4f} is under the {weights.min_delta:.4f} needed",
                        pairs)
    note = f"; within the spread between trials ({noise:.4f})" if margin < noise else ""
    if weights.significance is not None:
        if pairs is None:
            raise ValueError("weights.significance needs the per-case rates: pass cases=")
        if pairs.p_value > weights.significance:
            return Decision(False, ours, theirs, noise, f"{margin:+.4f} beats {weights.min_delta:.4f}{note}, but not "
                            f"case by case: {pairs}, over the {weights.significance} needed", pairs)
        note += f"; case by case, {pairs}"
    return Decision(True, ours, theirs, noise, f"{margin:+.4f} beats {weights.min_delta:.4f}{note}", pairs)
