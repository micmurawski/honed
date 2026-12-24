"""Whether a candidate's gain holds case by case, not only on average.

A benchmark's dev split is small (LAB's is 24 cases), so a mean can move on one lucky case. Pairing each case's pass
rate with the incumbent's on the same case asks the sharper question. On how many cases did the candidate do better,
and by how much, with what uncertainty?

- The **sign test** is the chance of at least that many wins, out of the cases that changed, if the change did nothing.
  Each changed case is then a coin toss.
- The **bootstrap** interval resamples the cases to bound the mean per-case gain.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from math import comb
from statistics import fmean
from typing import Any


@dataclass(frozen=True)
class Paired:
    cases: int  # Cases run by both.
    wins: int
    losses: int
    ties: int
    mean: float  # The mean per-case gain in pass rate.
    low: float  # The bootstrap interval of the mean gain.
    high: float
    level: float  # Of the interval, e.g. 0.95.
    p_value: float  # One-sided sign test: at least ``wins`` of ``wins + losses`` by chance.

    def __str__(self) -> str:
        return (f"{self.wins} better, {self.losses} worse, {self.ties} unchanged of {self.cases} cases; mean gain "
                f"{self.mean:+.4f} ({self.level:.0%} interval {self.low:+.4f} to {self.high:+.4f}); sign test "
                f"p = {self.p_value:.3f}")

    def to_dict(self) -> dict[str, Any]:
        return {"cases": self.cases, "wins": self.wins, "losses": self.losses, "ties": self.ties,
                "mean": self.mean, "low": self.low, "high": self.high, "level": self.level,
                "p_value": self.p_value}


def sign_test(wins: int, losses: int) -> float:
    """The one-sided chance of ``wins`` or more of ``wins + losses`` fair coin tosses."""
    tosses = wins + losses
    if tosses == 0:
        return 1.0
    return sum(comb(tosses, k) for k in range(wins, tosses + 1)) / 2 ** tosses


def paired(candidate: dict[str, float], incumbent: dict[str, float], *, level: float = 0.95,
           resamples: int = 10_000, seed: int = 0, tie: float = 1e-9) -> Paired:
    """Compare two ``Benchmark.per_eval`` maps (case id → mean pass rate) on the cases both ran."""
    shared = sorted(set(candidate) & set(incumbent))
    if not shared:
        raise ValueError("the two configurations share no case")
    gains = [candidate[case] - incumbent[case] for case in shared]
    wins = sum(gain > tie for gain in gains)
    losses = sum(gain < -tie for gain in gains)
    chance = random.Random(seed)
    means = sorted(fmean(chance.choices(gains, k=len(gains))) for _ in range(resamples))
    cut = (1 - level) / 2
    low, high = means[int(cut * (resamples - 1))], means[int((1 - cut) * (resamples - 1))]
    return Paired(len(shared), wins, losses, len(shared) - wins - losses, round(fmean(gains), 4), round(low, 4),
                  round(high, 4), level, round(sign_test(wins, losses), 4))
