"""Small statistics shared by the methods."""

from __future__ import annotations

import numpy as np


def auc(score: np.ndarray, y: np.ndarray) -> float:
    """Chance that a random pass is scored above a random failure."""
    good, bad = score[y == 1][:, None], score[y == 0][None]
    return float(((good > bad) + 0.5 * (good == bad)).mean())


def folds(y: np.ndarray, k: int, seed: int = 0) -> np.ndarray:
    """Split into k parts that each hold a fair share of passes and failures."""
    rng = np.random.default_rng(seed)
    out = np.zeros(len(y), int)
    for c in (0, 1):
        where = np.where(y == c)[0]
        rng.shuffle(where)
        out[where] = np.arange(len(where)) % k
    return out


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
