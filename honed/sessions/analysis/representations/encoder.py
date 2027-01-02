"""The Precog-RM encoder and its training loop, reimplemented from alexgill321/precog-rm.

Copyright (c) 2026 Alexander Gill, Guram Gogia, Francisco Guzmán. MIT License; the notice is in LICENSE-precog-rm.
Reads the authors' released checkpoints. Defaults follow scripts/pool_traj_worker.py.
"""

from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import torch
from torch import nn


class Encoder:
    def __init__(
        self, width: int, hidden: int = 128, heads: int = 4, layers: int = 2, feed: int = 512, dropout: float = 0.3
    ):
        self.config = {
            "width": width,
            "hidden": hidden,
            "heads": heads,
            "layers": layers,
            "feed": feed,
            "dropout": dropout,
        }
        self.project = nn.Linear(width, hidden)
        layer = nn.TransformerEncoderLayer(hidden, heads, feed, dropout, batch_first=True)
        self.body = nn.TransformerEncoder(layer, layers, enable_nested_tensor=False)

    def _mode(self, train: bool) -> None:
        self.project.train(train)
        self.body.train(train)

    def forward(self, sessions: list[tuple[np.ndarray, np.ndarray]]) -> torch.Tensor:
        """Action, observation, action, observation... through the transformer, then averaged. No step positions."""
        tokens = [np.stack([a, o], 1).reshape(-1, a.shape[1]).astype(np.float32) for a, o in sessions]
        longest = max(map(len, tokens))
        x = torch.zeros(len(tokens), longest, tokens[0].shape[1])
        empty = torch.ones(len(tokens), longest, dtype=torch.bool)
        for i, t in enumerate(tokens):
            x[i, : len(t)] = torch.from_numpy(t)
            empty[i, : len(t)] = False
        h = self.body(self.project(x), src_key_padding_mask=empty)
        real = (~empty).unsqueeze(-1).float()
        return (h * real).sum(1) / real.sum(1)

    def encode(self, sessions: list[tuple[np.ndarray, np.ndarray]], batch: int = 64) -> np.ndarray:
        self._mode(False)
        with torch.no_grad():
            return np.concatenate(
                [self.forward(sessions[i : i + batch]).numpy() for i in range(0, len(sessions), batch)]
            )

    def prefixes(self, action: np.ndarray, observation: np.ndarray) -> np.ndarray:
        return self.encode([(action[:t], observation[:t]) for t in range(1, len(action) + 1)])

    def save(self, path: str | Path) -> None:
        torch.save({"config": self.config, "proj": self.project.state_dict(), "encoder": self.body.state_dict()}, path)

    @classmethod
    def load(cls, path: str | Path) -> Encoder:
        """Load an encoder saved here, or one released with the paper."""
        saved = torch.load(str(path), map_location="cpu", weights_only=True)
        c = saved["config"]
        if "d_emb" in c:  # the authors' format
            if (
                not c.get("no_pos")
                or c.get("use_type_flag")
                or c.get("pooling", "mean") != "mean"
                or c.get("input_mode", "both") != "both"
            ):
                raise ValueError(f"{path} uses a variant of the encoder that is not supported here")
            new = cls(c["d_emb"], c["hidden_dim"], c["n_heads"], c["n_layers"], c["ffn_dim"], c["dropout"])
        else:
            new = cls(**c)
        new.project.load_state_dict(saved["proj"])
        new.body.load_state_dict(saved["encoder"])
        return new


def train_encoder(
    groups: list[tuple[list, np.ndarray]],
    episodes: int = 4000,
    support: int = 4,
    queries: int = 4,
    lr: float = 1e-4,
    seed: int = 0,
) -> Encoder:
    """Learn an encoder from many tasks. groups: per task, its (action, observation) pairs and 0/1 outcomes.

    Each episode takes one task, averages a few passes and a few failures into two centres, and teaches the encoder
    to place other sessions of that task near the right one. It learns what failing looks like across tasks.
    """
    usable = [(s, np.asarray(y)) for s, y in groups if len(set(np.asarray(y).tolist())) == 2]
    if len(usable) < 2:
        raise ValueError("training needs at least two tasks that each have passes and failures")
    torch.manual_seed(seed)
    rng = np.random.RandomState(seed)
    model = Encoder(usable[0][0][0][0].shape[1])
    weights = [*model.project.parameters(), *model.body.parameters()]
    best = torch.optim.AdamW(weights, lr=lr, weight_decay=1e-2)
    warm = max(1, int(episodes * 0.05))
    rate = lambda n: n / warm if n < warm else 0.5 * (1 + math.cos(math.pi * (n - warm) / max(1, episodes - warm)))
    schedule = torch.optim.lr_scheduler.LambdaLR(best, rate)
    model._mode(True)
    for _ in range(episodes):
        sessions, y = usable[rng.randint(len(usable))]
        near, ask = [], []
        for c in (0, 1):
            pool = np.where(y == c)[0]
            take = rng.choice(pool, support + queries, replace=len(pool) < support + queries)
            near += list(take[:support])
            ask += list(take[support:])
        h = model.forward([sessions[i] for i in near + ask])
        centres = torch.stack([h[:support].mean(0), h[support : 2 * support].mean(0)])
        gap = h[2 * support :].unsqueeze(1) - centres.unsqueeze(0)
        loss = nn.functional.cross_entropy(
            -((gap**2).sum(-1) + 1e-8).sqrt(), torch.tensor([0] * queries + [1] * queries)
        )
        best.zero_grad()
        loss.backward()
        best.step()
        schedule.step()
    model._mode(False)
    return model
