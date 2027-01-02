"""Global CoT: group steps with similar text, then read sessions as routes through the groups."""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from itertools import pairwise
from typing import Any

import numpy as np

from ..representation import Answer, NotEnoughData, answers
from . import figures
from .core import StepRepresentation
from .embed import Embedder
from .embed import embed as local_embed
from .stats import max_null, stratified_z
from .steps import TEXTS, Step, StepCase

Judge = Callable[[list[str], list[str]], bool]


def group_by_similarity(vectors: np.ndarray, threshold: float = 0.75) -> np.ndarray:
    """Stage 1. Complete-link grouping: every pair inside a group is at least ``threshold`` similar."""
    from sklearn.cluster import AgglomerativeClustering

    if len(vectors) == 1:
        return np.zeros(1, int)
    far = np.clip(1 - vectors @ vectors.T, 0, 2).astype(np.float16)  # float16 as in the original
    np.fill_diagonal(far, 0)
    model = AgglomerativeClustering(
        n_clusters=None, metric="precomputed", linkage="complete", distance_threshold=float(np.float32(1 - threshold))
    )
    return model.fit_predict(far)


def merge_by_meaning(
    texts: list[list[str]], centres: np.ndarray, judge: Judge, threshold: float = 0.75, gamma: float = 0.5
) -> np.ndarray:
    """Stage 2. ``judge`` says whether two similar groups mean the same; Leiden joins groups with enough yes votes."""
    try:
        import igraph
        import leidenalg
    except ImportError as e:
        raise ImportError("stage 2 needs: pip install igraph leidenalg") from e
    near = centres @ centres.T
    pairs = [(i, j) for i in range(len(texts)) for j in range(i + 1, len(texts)) if near[i, j] >= threshold]
    with ThreadPoolExecutor(8) as pool:  # a judge is usually a slow model call
        said = list(pool.map(lambda p: judge(texts[p[0]], texts[p[1]]), pairs))
    yes = [p for p, ok in zip(pairs, said) if ok]
    graph = igraph.Graph(len(texts), edges=yes)
    return np.array(
        leidenalg.find_partition(graph, leidenalg.CPMVertexPartition, resolution_parameter=gamma, seed=0).membership
    )


JUDGE_PROMPT = """Two groups of steps come from recordings of an AI agent at work.
Do ALL steps in both groups do the same thing? Different wording or detail is still the same thing.
A different operation, target or purpose is not.
Reply with one word: YES or NO.

Group 1:
{a}

Group 2:
{b}"""


def llm_judge(complete: Callable[[str], str]) -> Judge:
    """Turn any prompt-to-text function into a stage 2 judge. It is sent up to 10 steps from each group."""

    def judge(a: list[str], b: list[str]) -> bool:
        show = lambda g: "\n".join(f"- {t}" for t in g[:10])
        return complete(JUDGE_PROMPT.format(a=show(a), b=show(b))).strip().upper().startswith("YES")

    return judge


def visited(path: list) -> list:
    """The groups on a route, each counted once, in order of first visit (as the original scores them)."""
    return list(dict.fromkeys(path))


def entropy(labels: list) -> float:
    counts = Counter(labels).values()
    n = sum(counts)
    return -sum(c / n * math.log2(c / n) for c in counts) if n else 0.0


def route_score(path: list, other: list, weight: dict) -> float:
    """Best match of ``path`` in any window of ``other``: shared groups in the same order, each worth ``weight``."""
    best, m = 0.0, len(path)
    for start in range(max(1, len(other) - m + 1)):
        window = other[start : start + m]
        w = len(window)
        size = [[0] * (w + 1) for _ in range(m + 1)]
        for i in range(1, m + 1):
            for j in range(1, w + 1):
                size[i][j] = (
                    size[i - 1][j - 1] + 1 if path[i - 1] == window[j - 1] else max(size[i - 1][j], size[i][j - 1])
                )
        i, j, score = m, w, 0.0
        while i and j:
            if path[i - 1] == window[j - 1]:
                score += weight.get(path[i - 1], 1.0)
                i, j = i - 1, j - 1
            elif size[i - 1][j] >= size[i][j - 1]:
                i -= 1
            else:
                j -= 1
        best = max(best, score)
    return best


def predict_route(
    path: list, others: dict[str, list], answers: Mapping[str, object], purity: dict, top: int = 20
) -> dict:
    """The original's prediction rule: the ``top`` most similar routes vote, weighted by similarity.

    purity: 1 - entropy of the answers in each group, so groups that lead everywhere count for little.
    """
    scored = [(route_score(path, o, purity), k) for k, o in sorted(others.items()) if o]
    scored = sorted([s for s in scored if s[0] > 0], key=lambda s: (-s[0], s[1]))[:top]
    total = sum(s for s, _ in scored)
    votes: dict = defaultdict(float)
    for s, k in scored:
        votes[answers[k]] += s / total
    return dict(votes)


class GlobalCoT(StepRepresentation):
    method = "global_cot"

    def __init__(
        self,
        sessions: list[StepCase],
        text: str | Callable[[Step], str | None] = "actions",
        threshold: float = 0.75,
        judge: Judge | None = None,
        merge_threshold: float = 0.75,
        gamma: float = 0.5,
        top: int = 20,
        embed: Embedder | None = None,
    ):
        """text: which words to group: 'actions', 'messages', 'all', 'thinking', 'skills', or your own function.
        judge: turns on stage 2. Without it only stage 1 runs and nothing leaves this computer."""
        super().__init__(sessions)
        self._embed = embed or local_embed
        pick = TEXTS[text] if isinstance(text, str) else text
        words = [[(i, t) for i, s in enumerate(x.steps) if (t := pick(s))] for x in sessions]
        flat = [t for w in words for _, t in w]
        if not flat:
            raise ValueError(f"no session has any {text!r} text")
        unique = list(dict.fromkeys(flat))
        if len(unique) > 20_000:
            raise ValueError(f"{len(unique)} different steps need too much memory; use fewer sessions")
        if text == "skills":  # names, not sentences: similar names (code-review, codebase-design) are different skills
            if judge:
                raise ValueError("skill names are already exact groups, so stage 2 has nothing to merge")
            vectors, group = np.empty((0, 0)), np.arange(len(unique))
        else:
            vectors = self._embed(unique)
            group = group_by_similarity(vectors, threshold)
        self.stage1_groups = int(np.max(group)) + 1
        count = Counter(flat)
        if judge:
            members = [[t for t, g in zip(unique, group) if g == k] for k in range(self.stage1_groups)]
            centres = np.array(
                [np.average(vectors[group == k], axis=0, weights=[count[t] for t in m]) for k, m in enumerate(members)]
            )
            group = merge_by_meaning(members, centres, judge, merge_threshold, gamma)[group]
        self.stages = 2 if judge else 1
        self.exact = text == "skills"
        self.top = top
        of = dict(zip(unique, map(int, group)))
        self.paths = [[of[t] for _, t in w] for w in words]
        self._steps = [[i for i, _ in w] for w in words]
        self.examples = {
            k: [t for t, _ in Counter({t: c for t, c in count.items() if of[t] == k}).most_common(5)]
            for k in set(of.values())
        }
        self.visitors: dict[int, set[int]] = defaultdict(set)
        for i, path in enumerate(self.paths):
            for g in path:
                self.visitors[g].add(i)

    def _row(self, g: int) -> dict[str, Any]:
        who = sorted(self.visitors[g])
        row: dict[str, Any] = {"group": g, "step": self.examples[g][0][:160], "in_sessions": len(who)}
        known = [bool(self.sessions[i].outcome) for i in who if self.sessions[i].outcome is not None]
        if known:
            row |= {"passed": sum(known), "failed": len(known) - sum(known)}
        return row | {"sessions": [self.sessions[i].id for i in who]}

    @answers("Which steps are the most popular?", best=True)
    def popular_steps(self, top: int = 10) -> Answer:
        order = sorted(self.visitors, key=lambda g: (-len(self.visitors[g]), g))
        single = sum(len(v) == 1 for v in self.visitors.values())
        return self._answer(
            "popular_steps",
            f"{len(order)} groups of similar steps; the most popular is in {len(self.visitors[order[0]])} of "
            f"{len(self.sessions)} sessions.",
            [self._row(g) for g in order[:top]],
            [f"{single} of {len(order)} groups occur in only one session"]
            + (
                []
                if self.stages == 2 or self.exact
                else ["stage 1 only: steps that mean the same in different words stay apart"]
            ),
        )

    @answers("Which stretches of consecutive steps do many sessions share?", best=True)
    def popular_paths(self, length: int = 3, top: int = 10) -> Answer:
        who: dict[tuple, set[int]] = defaultdict(set)
        for i, path in enumerate(self.paths):
            flat = [g for n, g in enumerate(path) if n == 0 or path[n - 1] != g]
            for n in range(len(flat) - length + 1):
                who[tuple(flat[n : n + length])].add(i)
        rows: list[dict[str, Any]] = []
        for p, s in sorted(who.items(), key=lambda q: (-len(q[1]), q[0])):
            if len(s) < 2 or len(rows) == top:
                break
            known = [bool(self.sessions[i].outcome) for i in s if self.sessions[i].outcome is not None]
            row = {"path": " → ".join(self.examples[g][0][:60] for g in p), "in_sessions": len(s)}
            rows.append(
                row
                | ({"passed": sum(known), "failed": len(known) - sum(known)} if known else {})
                | {"sessions": [self.sessions[i].id for i in sorted(s)]}
            )
        text = (
            f"The most shared run of {length} steps is in {rows[0]['in_sessions']} of {len(self.sessions)} sessions."
            if rows
            else f"No run of {length} steps is shared by two sessions."
        )
        return self._answer("popular_paths", text, rows)

    @answers("What usually comes right after a given step?")
    def next_steps(self, group: int, top: int = 5) -> Answer:
        if group not in self.visitors:
            raise KeyError(f"no group {group}")
        after = Counter(b for p in self.paths for a, b in pairwise(p) if a == group and b != group)
        rows = [{"step": self.examples[g][0][:160], "group": g, "times": c} for g, c in after.most_common(top)]
        return self._answer("next_steps", f"After “{self.examples[group][0][:80]}”.", rows)

    @answers("Which kinds of step occur more in sessions that failed or passed?")
    def outcome_steps(self, top: int = 10) -> Answer:
        self._need_outcomes()
        n = len(self.y)
        groups: list[int] = []
        have: list[np.ndarray] = []
        for g, who in sorted(self.visitors.items()):
            v = np.array([i in who for i in self.known], float)
            if 4 <= v.sum() <= n - 4:
                groups.append(g)
                have.append(v)
        if not groups:
            return self._answer("outcome_steps", "No group is in enough sessions to compare.", (), self._fairness())
        V, strata = np.array(have), self._strata()
        z = stratified_z(V, self.y[:, None], strata)[:, 0]
        null = max_null(V, self.y, strata, 2000, np.random.default_rng(0))
        rows: list[dict[str, Any]] = []
        for i in np.argsort(-np.abs(z)):
            p = (1 + (null >= abs(z[i]) - 1e-9).sum()) / 2001
            if p >= 0.05 or len(rows) == top:
                break
            rows.append(self._row(groups[i]) | {"leans": "passed" if z[i] > 0 else "failed", "p": round(float(p), 4)})
        text = (
            f"{len(rows)} of {len(groups)} comparable groups lean clearly to one outcome."
            if rows
            else f"None of {len(groups)} comparable groups leans clearly to one outcome."
        )
        return self._answer("outcome_steps", text, rows, self._fairness())

    @answers("Will this session pass, judging by the most similar routes?")
    def predict(self, session: str) -> Answer:
        self._need_outcomes()
        i = self._index(session)
        train = np.array([n for n, k in enumerate(self.known) if k != i])
        p = float(self._vote(i, train))
        return self._answer(
            "predict",
            f"{p:.0%} of the weighted vote from similar sessions passed.",
            [{"session": session, "chance_of_passing": round(p, 3)}],
            ["the session's own outcome was not used"],
        )

    def _vote(self, i: int, train: np.ndarray) -> float:
        ids = {str(n): visited(self.paths[self.known[n]]) for n in train}
        answers = {str(n): bool(self.y[n]) for n in train}
        seen = defaultdict(list)
        for k, p in ids.items():
            for g in p:
                seen[g].append(answers[k])
        purity = {g: 1 - entropy(v) for g, v in seen.items()}
        votes = predict_route(visited(self.paths[i]), ids, answers, purity, self.top)
        return votes.get(True, 0.0) if votes else float(self.y[train].mean())

    def _score(self, train: np.ndarray, test: np.ndarray) -> np.ndarray:
        return np.array([self._vote(self.known[t], train) for t in test])

    def plot(self, title: str | None = None, top: int = 12) -> figures.Figure:
        """The most popular groups in their usual order, with the share of passed and failed sessions that took each."""
        pick = sorted(self.visitors, key=lambda g: (-len(self.visitors[g]), g))[:top]
        pick.sort(key=lambda g: np.median([p.index(g) / max(1, len(p) - 1) for p in self.paths if g in p]))
        kinds = [o for o in (True, False, None) if any(s.outcome is o for s in self.sessions)]
        try:
            leans = {r["group"]: r["leans"] for r in self.query("outcome_steps", top=1000).rows}
        except NotEnoughData:
            leans = {}
        rows = []
        for g in pick:
            bars = [
                (
                    o,
                    sum(self.sessions[i].outcome is o for i in self.visitors[g]),
                    sum(s.outcome is o for s in self.sessions),
                )
                for o in kinds
            ]
            rows.append(
                {
                    "label": self.examples[g][0][:160],
                    "note": f"clearly more common in sessions that {leans[g]}" if g in leans else "",
                    "bars": bars,
                }
            )
        single = sum(len(v) == 1 for v in self.visitors.values())
        return figures.shares(
            title or f"The {len(rows)} most popular steps",
            "Steps with similar text are one group, shown by its most common wording, "
            "from first to last in the usual order. Bars show how many sessions took it.",
            rows,
            notes=[
                f"{len(self.visitors)} groups in all; {single} occur in only one session.",
                *(
                    []
                    if self.stages == 2 or self.exact
                    else ["Stage 1 only: the same step in different words can appear as two groups."]
                ),
            ],
        )
