"""What a round, or a loop of them, has spent, and the cap that stops it."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from honed.reflection.runtimes import Usage


class Estimated(Protocol):
    """What ``Spending.affords`` reads of an estimate (``honed.benchmark.RoundEstimate``)."""

    @property
    def cost(self) -> float | None: ...

    @property
    def tokens(self) -> int | None: ...


class BudgetSpent(ValueError):
    """The spending cap is reached, or the next runs are estimated to pass it. The round stays open: what it finished
    is kept, and running it again with more budget carries on."""


@dataclass
class Spending:
    """Tokens and USD spent so far, against a cap on either. ``add`` raises ``BudgetSpent`` once a cap is reached, so
    what goes over is at most what was under way."""

    budget: float | None = None  # USD.
    budget_tokens: int | None = None
    cost: float = 0.0
    tokens: int = 0
    _dearest: Usage = field(default_factory=Usage)  # The most one run used: what a run that did not say is counted as.

    @property
    def capped(self) -> bool:
        return self.budget is not None or self.budget_tokens is not None

    def add(self, usage: Usage, what: str, *, unknown: bool = False) -> None:
        """Count ``usage``, of ``what``. ``unknown``: a run that reported nothing though it used some (stopped by its
        time limit); it is counted as the dearest one so far. A cap in USD needs a harness that reports its cost."""
        if unknown and not usage:
            usage = self._dearest
        if usage.total and usage.cost is None and self.budget is not None:
            raise ValueError(f"{what} reported no cost, so a budget in USD cannot be kept: give one in tokens")
        self.cost += usage.cost or 0.0
        self.tokens += usage.total
        if usage.total > self._dearest.total:
            self._dearest = usage
        if self.budget is not None and self.cost >= self.budget:
            raise BudgetSpent(f"spent {self}, the budget of ${self.budget:.2f}")
        if self.budget_tokens is not None and self.tokens >= self.budget_tokens:
            raise BudgetSpent(f"spent {self}, the budget of {self.budget_tokens:,} tokens")

    def affords(self, estimate: Estimated, what: str) -> None:
        """Raise ``BudgetSpent`` when ``what`` is estimated to cost more than is left. Without an estimate (no earlier
        run to go by) it may start, and ``add`` stops it."""
        if self.budget is not None and estimate.cost is not None and self.cost + estimate.cost > self.budget:
            raise BudgetSpent(f"{what} is estimated at ${estimate.cost:.2f}, and ${self.budget - self.cost:.2f} of "
                              f"${self.budget:.2f} is left")
        if (self.budget_tokens is not None and estimate.tokens is not None
                and self.tokens + estimate.tokens > self.budget_tokens):
            raise BudgetSpent(f"{what} is estimated at {estimate.tokens:,} tokens, and "
                              f"{self.budget_tokens - self.tokens:,} of {self.budget_tokens:,} are left")

    def __str__(self) -> str:
        return f"{self.tokens:,} tokens" + (f" (${self.cost:.2f})" if self.cost else "")
