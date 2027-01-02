"""A scored loop: rounds of a benchmark recipe, one after the other, each winner released before the next starts.

    loop(project, recipe="benchmarks/evolve.py", rounds=10, budget=50.0)

Nobody reviews a change between rounds, so two things stand in for the person. The loop only releases a proposal its
recipe **confirmed** (``Evolution.confirm``): the benchmark recipe does when the change also gains on cases no round
has used, outside every split. And it stops: after ``rounds``, after ``patience`` rounds in a row that released nothing,
or when the ``budget`` is spent. It never pushes, and never reads the test split.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from honed.reflection.runtimes import ReflectionError
from honed.verification import Incomplete, limit_reached

from .round import Recipe, apply, run
from .spending import BudgetSpent, Spending


@dataclass(frozen=True)
class Round:
    number: int
    released: str | None  # The version, or None when nothing was released.
    reason: str | None  # Why nothing was.

    def to_dict(self) -> dict[str, Any]:
        return {"round": self.number, "released": self.released, "reason": self.reason}


@dataclass(frozen=True)
class Looped:
    """What a loop did, and why it ended."""

    rounds: tuple[Round, ...]
    stopped: str
    spending: Spending
    unfinished: bool = False  # A round is still open: the same call carries on with it.

    @property
    def released(self) -> tuple[str, ...]:
        return tuple(done.released for done in self.rounds if done.released is not None)

    def to_dict(self) -> dict[str, Any]:
        return {"rounds": [done.to_dict() for done in self.rounds], "released": list(self.released),
                "stopped": self.stopped, "unfinished": self.unfinished,
                "spent": {"tokens": self.spending.tokens, "cost": round(self.spending.cost, 4)}}


def loop(project: str | Path = ".", *, recipe: str | Path | Recipe, rounds: int = 10, budget: float | None = None,
         budget_tokens: int | None = None, patience: int = 3, echo: Callable[[str], None] = print) -> Looped:
    """Run up to ``rounds`` rounds of ``recipe``, releasing and installing each confirmed proposal (see the module).

    ``budget`` (USD) or ``budget_tokens`` is required, and caps what this call spends: the recipe reports what it uses
    (``Evolution.spend``). Once it is reached no new run starts; the runs under way finish, so a little more may be
    spent. The round then stays open, as it does at a usage limit, and the same call carries on with it."""
    if budget is None and budget_tokens is None:
        raise ValueError("a loop spends without asking: give it a budget (USD) or budget_tokens")
    if (budget is not None and budget <= 0) or (budget_tokens is not None and budget_tokens <= 0):
        raise ValueError("the budget must be more than 0")
    if rounds < 1 or patience < 1:
        raise ValueError("rounds and patience must be at least 1")
    spending = Spending(budget, budget_tokens)
    done: list[Round] = []
    idle = 0  # Rounds in a row that released nothing.

    def ended(stopped: str, *, unfinished: bool = False) -> Looped:
        looped = Looped(tuple(done), stopped, spending, unfinished)
        echo(f"Stopped: {stopped}. Released {', '.join(looped.released) or 'nothing'}; spent {spending}.")
        return looped

    for number in range(1, rounds + 1):
        try:
            proposal = run(project, recipe=recipe, spending=spending, unattended=True)
        except (BudgetSpent, Incomplete) as stop:
            return ended(str(stop), unfinished=True)
        except ReflectionError as error:
            if not limit_reached(error):
                raise
            return ended(f"a limit was hit ({error})", unfinished=True)
        if proposal.version is not None and not proposal.confirmed:
            return ended(f"round {number} proposed {proposal.version} without confirming it on cases no round has "
                         "used, so it is left open for you: apply or discard it")
        if proposal.version is None:
            idle += 1
            done.append(Round(number, None, proposal.reason))
            echo(f"Round {number}: nothing released: {proposal.reason}")
        else:
            idle = 0
            applied = apply(project, push=False)
            done.append(Round(number, applied.version, None))
            echo(f"Round {number}: released {applied.version}: "
                 + "; ".join(f"{change.kind} {change.target}" for change in proposal.changes))
        if idle >= patience:
            return ended(f"{idle} round(s) in a row released nothing")
    return ended(f"{rounds} round(s) made")
