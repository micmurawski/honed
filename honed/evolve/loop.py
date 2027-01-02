"""A scored loop: rounds of a recipe, one after the other, without a person between them.

    loop(project, recipe="benchmarks/evolve.py", rounds=10, budget=50.0)

What the loop does is the recipe's: its ``loop(rounds)`` decides what to release, what to refuse and when to stop.
``default_loop`` is used by a recipe without one: release each proposal the recipe **confirmed** (``Evolution.confirm``;
the benchmark recipe confirms a change that also gains on cases no round has used), and stop after ``patience`` rounds
in a row that released nothing.

honed keeps to itself only what stands in for the person: the spending cap, the usage limits, the number of rounds, that
an unconfirmed proposal is released only when the recipe says so in as many words, and that nothing is pushed.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Any

from honed.reflection.runtimes import ReflectionError
from honed.verification import Incomplete, limit_reached

from .round import Proposal, Recipe, apply, discard, run
from .spending import BudgetSpent, Spending
from .strategy import load_recipe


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


class _LeftOpen(Exception):
    """A proposal was neither released nor refused, so no other round can start."""


class Rounds:
    """The rounds a recipe's ``loop(rounds)`` goes through. Iterating runs them, one per step, and gives each one's
    ``Proposal``; it ends after ``limit`` rounds. What becomes of a proposal is the loop's to say before the next step:
    ``release()`` it or ``refuse(reason)`` it. One left open ends the loop, for a person to decide.

    A spent budget and a usage limit end the loop too, whatever its code does: once one is met, no later step runs."""

    def __init__(self, project: str | Path, recipe: ModuleType | Recipe, *, limit: int, patience: int,
                 spending: Spending, echo: Callable[[str], None]) -> None:
        self.project = Path(project)
        self.limit, self.patience, self.spending, self.echo = limit, patience, spending, echo
        self.done: list[Round] = []  # Finished rounds, oldest first.
        self.open: Proposal | None = None  # The last round's proposal, until it is released or refused.
        self._recipe = recipe
        self._stop: Exception | None = None

    def __iter__(self) -> Rounds:
        return self

    def __next__(self) -> Proposal:
        if self._stop is not None:  # Also when the recipe's loop caught it and went on.
            raise self._stop
        if self.open is not None:
            self._stop = _LeftOpen()
            raise self._stop
        if len(self.done) >= self.limit:
            raise StopIteration
        try:
            proposal = run(self.project, recipe=self._recipe, spending=self.spending, unattended=True)
        except Exception as error:
            if isinstance(error, BudgetSpent | Incomplete) or (isinstance(error, ReflectionError)
                                                              and limit_reached(error)):
                self._stop = error
            raise
        number = len(self.done) + 1
        if proposal.uncounted and self.spending.capped:
            self.echo(f"Round {number} used a model and reported nothing spent, so the cap does not hold: the "
                      "recipe must call evolution.spend (one copied from an earlier honed does not)")
        if proposal.version is None:
            self.done.append(Round(number, None, proposal.reason))
            self.echo(f"Round {number}: nothing released: {proposal.reason}")
        else:
            self.done.append(Round(number, None, f"{proposal.version} is left open"))
            self.open = proposal
        return proposal

    def release(self, *, unconfirmed: bool = False) -> str:
        """Release and install the open proposal, and return its version. Never pushes. A proposal its recipe did not
        confirm (``Evolution.confirm``) is refused with a ``ValueError``, unless ``unconfirmed`` says that it is meant.
        """
        proposal = self._proposal()
        if not (proposal.confirmed or unconfirmed):
            raise ValueError(f"{proposal.version} did not gain on cases no round has used: refuse it, leave it open, "
                             "or release it with unconfirmed=True")
        applied = apply(self.project, push=False)
        self.open = None
        self.done[-1] = Round(len(self.done), applied.version, None)
        how = "" if proposal.confirmed else " (unconfirmed)"
        self.echo(f"Round {len(self.done)}: released {applied.version}{how}: "
                  + "; ".join(f"{change.kind} {change.target}" for change in proposal.changes))
        return applied.version

    def refuse(self, reason: str) -> None:
        """Drop the open proposal; later curators are told ``reason``, which must quote no held-out case."""
        self._proposal()
        discard(self.project, reason)
        self.open = None
        self.done[-1] = Round(len(self.done), None, reason)
        self.echo(f"Round {len(self.done)}: nothing released: {reason}")

    def _proposal(self) -> Proposal:
        if self.open is None:
            raise ValueError("no proposal is open: the last round made none, or it was released or refused already")
        return self.open


def default_loop(rounds: Rounds) -> str | None:
    """What a recipe without a ``loop`` of its own does; the benchmark recipe has the same one, to be edited. Release
    what is confirmed, and stop after ``rounds.patience`` rounds in a row that released nothing."""
    idle = 0
    for proposal in rounds:
        if proposal.confirmed:
            rounds.release()
            idle = 0
        else:
            idle += 1
        if idle >= rounds.patience:
            return f"{idle} round(s) in a row released nothing"
    return None


def loop(project: str | Path = ".", *, recipe: str | Path | Recipe | ModuleType, rounds: int = 10,
         budget: float | None = None, budget_tokens: int | None = None, patience: int = 3,
         echo: Callable[[str], None] = print) -> Looped:
    """Run the ``loop(rounds)`` that ``recipe`` defines, or ``default_loop``, over at most ``rounds`` rounds of it
    (``Rounds``). What it returns says why it ended.

    ``budget`` (USD) or ``budget_tokens`` is required, and caps what this call spends: the recipe reports what it uses
    (``Evolution.spend``). Once it is reached no new run starts; the runs under way finish, so a little more may be
    spent. The round then stays open, as it does at a usage limit, and the same call carries on with it. The recipe is
    loaded once, so what its code changes in one round holds in the next."""
    if budget is None and budget_tokens is None:
        raise ValueError("a loop spends without asking: give it a budget (USD) or budget_tokens")
    if (budget is not None and budget <= 0) or (budget_tokens is not None and budget_tokens <= 0):
        raise ValueError("the budget must be more than 0")
    if rounds < 1 or patience < 1:
        raise ValueError("rounds and patience must be at least 1")
    module = recipe if callable(recipe) or isinstance(recipe, ModuleType) else load_recipe(Path(recipe))
    going = Rounds(project, module, limit=rounds, patience=patience, spending=Spending(budget, budget_tokens),
                   echo=echo)
    stopped: object = None
    try:
        stopped = getattr(module, "loop", default_loop)(going)
    except Exception as error:
        if error is not going._stop:  # A failure, not one of the ways a loop ends.
            raise
    unfinished = going._stop is not None and not isinstance(going._stop, _LeftOpen)
    if unfinished:
        stopped = f"a limit was hit ({going._stop})" if isinstance(going._stop, ReflectionError) else going._stop
    else:
        stopped = stopped or (None if going.open else f"{len(going.done)} round(s) made")
        if going.open is not None:
            left = (f"round {len(going.done)} proposed {going.open.version}"
                    + ("" if going.open.confirmed else " without confirming it on cases no round has used")
                    + ", and it is left open for you: apply or discard it")
            stopped = f"{stopped}; {left}" if stopped else left
    looped = Looped(tuple(going.done), str(stopped), going.spending, unfinished)
    echo(f"Stopped: {looped.stopped}. Released {', '.join(looped.released) or 'nothing'}; spent {going.spending}.")
    return looped
