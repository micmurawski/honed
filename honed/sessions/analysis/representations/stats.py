"""Small statistics shared by the methods."""

from __future__ import annotations

from collections.abc import Hashable, Sequence

import numpy as np


def auc(score: np.ndarray, y: np.ndarray) -> float:
    """Chance that a random pass is scored above a random failure."""
    good, bad = score[y == 1][:, None], score[y == 0][None]
    return float(((good > bad) + 0.5 * (good == bad)).mean())


def folds(y: np.ndarray, k: int, seed: int = 0, *, groups: Sequence[Hashable] | None = None) -> np.ndarray:
    """Stratify by outcome while keeping all threads of each session in one fold."""
    rng = np.random.default_rng(seed)
    if groups is None:
        groups = range(len(y))
    outcomes: dict[Hashable, set[int]] = {}
    for group, outcome in zip(groups, y, strict=True):
        outcomes.setdefault(group, set()).add(int(outcome))
    # Place mixed sessions first. Both single-outcome classes start at the next fold, so each
    # fold has both outcomes whenever k is bounded by the distinct sessions in each class.
    assigned: dict[Hashable, int] = {}
    offset = 0
    for labels in ({0, 1}, {0}, {1}):
        members = [group for group, values in outcomes.items() if values == labels]
        rng.shuffle(members)
        assigned.update({group: (i + offset) % k for i, group in enumerate(members)})
        if len(labels) == 2:
            offset = len(members)
    return np.array([assigned[group] for group in groups], int)


def stratified_z(have: np.ndarray, y: np.ndarray, strata: np.ndarray) -> np.ndarray:
    """How far each row of ``have`` (0/1 per session) splits outcomes, comparing only inside each stratum.

    have: (features, sessions); y: (sessions, draws). The 0.25 keeps tiny groups from looking extreme.
    """
    top = np.zeros((have.shape[0], y.shape[1]))
    var = np.zeros_like(top)
    for s in np.unique(strata):
        ix = strata == s
        m = ix.sum()
        if m < 2:
            continue
        v, w = have[:, ix], y[ix]
        a, b = v.sum(1)[:, None], w.sum(0)[None]
        top += v @ w - a * b / m
        var += a * (m - a) * b * (m - b) / (m * m * (m - 1))
    return top / np.sqrt(var + 0.25)


def max_null(have: np.ndarray, y: np.ndarray, strata: np.ndarray, draws: int, rng: np.random.Generator) -> np.ndarray:
    """Largest |z| over all features when outcomes are shuffled inside strata: corrects for trying many features."""
    shuffled = np.empty((len(y), draws))
    for s in np.unique(strata):
        ix = np.where(strata == s)[0]
        order = np.argsort(rng.random((len(ix), draws)), 0)
        shuffled[ix] = y[ix][order]
    return np.abs(stratified_z(have, shuffled, strata)).max(0)
