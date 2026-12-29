"""What a benchmark round will cost, before it runs: from what earlier runs of the same benchmark cost.

A round runs each case of a split ``runs`` times for each candidate. Each run costs what the agent under test used,
plus what grading it used. Both come from earlier benchmarks (each run's ``timing.json`` and ``grading.json``): the
mean per run in USD where the harness reported a cost, and in tokens otherwise. A first round has no history: it gets
the number of runs and criteria alone, and its own runs price the next one.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import fmean

from honed.reflection.runtimes import Usage
from honed.verification import WITH_SKILL, Benchmark, Evals, Run


@dataclass(frozen=True)
class RoundEstimate:
    runs: int  # Agent runs the round makes.
    criteria: int  # Criteria a grader judges (not checked in code).
    tokens: int | None  # Expected tokens, agent and grader; None without history.
    cost: float | None  # Expected USD; None without a cost history.
    basis: str  # Where the figures came from.

    def __str__(self) -> str:
        size = f"{self.runs} run(s), {self.criteria:,} criteria to judge"
        if self.cost is not None:
            return f"{size}; about ${self.cost:.2f} ({self.basis})"
        if self.tokens is not None:
            return f"{size}; about {self.tokens:,} tokens ({self.basis})"
        return f"{size}; {self.basis}"

    def over(self, budget: float | None = None, *, tokens: int | None = None) -> str | None:
        """Why the round is over ``budget`` (USD) or ``tokens``, or None when it is not (or cannot be told)."""
        if budget is not None and self.cost is not None and self.cost > budget:
            return f"estimated at ${self.cost:.2f}, over the budget of ${budget:.2f}"
        if tokens is not None and self.tokens is not None and self.tokens > tokens:
            return f"estimated at {self.tokens:,} tokens, over the budget of {tokens:,}"
        return None

    def to_dict(self) -> dict[str, object]:
        return {"runs": self.runs, "criteria": self.criteria, "tokens": self.tokens, "cost": self.cost,
                "basis": self.basis}


def judged_criteria(evals: Evals) -> int:
    """The assertions a grader judges per run of every case: those code does not check."""
    return sum(1 for case in evals.evals for assertion in case.assertions
               if assertion.script is None and assertion.contains is None and assertion.pattern is None)


def _grading_usage(run: Run) -> Usage:
    """What grading ``run`` used; nothing when it has no result to grade."""
    return Usage() if run.no_result and not run.graded else run.grading.usage


def estimate_round(evals: Evals, runs: int, history: Sequence[Benchmark], *, candidates: int = 1,
                   configuration: str = WITH_SKILL) -> RoundEstimate:
    """The cost of running ``evals`` ``runs`` times for each of ``candidates``, priced from the ``configuration``
    runs of earlier benchmarks in ``history`` (failed runs included: a round pays for them too)."""
    count = len(evals.evals) * runs * candidates
    criteria = judged_criteria(evals) * runs * candidates
    done = [run for benchmark in history for run in benchmark.runs if run.configuration == configuration]
    if not done:
        return RoundEstimate(count, criteria, None, None, "no earlier runs yet: the next round is priced from this one")
    counted = [run.tokens + _grading_usage(run).total for run in done if run.tokens is not None]
    tokens = round(fmean(counted) * count) if counted else None  # A run stopped early reports none: not 0.
    costed = [run for run in done if run.usage.cost is not None]
    basis = f"from {len(done)} earlier run(s)" + (
        f", {len(done) - len(counted)} without token counts" if len(counted) < len(done) else "")
    if not costed:
        return RoundEstimate(count, criteria, tokens, None, basis + ", without costs (the harness reported none)")
    per_run = fmean((run.usage.cost or 0.0) + (_grading_usage(run).cost or 0.0) for run in costed)
    graded = [run for run in costed if _grading_usage(run).cost is not None]
    if not graded:
        basis += ", grading not included (its cost was not reported)"
    return RoundEstimate(count, criteria, tokens, per_run * count, basis)


def history(folder: Path) -> list[Benchmark]:
    """Every benchmark written under ``folder`` (one per configuration, as the recipe keeps them), oldest first."""
    found = sorted(folder.glob("*/benchmark.json"), key=lambda path: path.stat().st_mtime) if folder.is_dir() else []
    return [Benchmark.load(path.parent) for path in found]
