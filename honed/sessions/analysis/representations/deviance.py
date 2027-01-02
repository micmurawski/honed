"""Deviance mining: find the few recorded facts that separate failed sessions from passed ones."""

from __future__ import annotations

import re
import shlex
from collections import Counter, defaultdict
from collections.abc import Callable, Iterator
from typing import Any

import numpy as np

from ..representation import Answer, answers
from . import figures
from .core import StepRepresentation
from .stats import max_null, stratified_z
from .steps import StepCase

Fact = tuple[str, ...]  # ("called", tool) and so on; see FACT_WORDS
FACT_WORDS = {
    "called": "used {0}",
    "ran": "ran {0}",
    "skill": "loaded the skill {0}",
    "with": "used {0} with {1} = {2}",
    "error": "{0} returned an error",
    "repeat": "used {0} more than once",
    "said": "told the user {0}",
}


def describe(fact: Fact) -> str:
    return FACT_WORDS[fact[0]].format(*fact[1:]) if fact[0] in FACT_WORDS else " ".join(map(str, fact))


def programs(command: str) -> set[str]:
    """The programs a shell command runs, with the subcommand where it matters: 'git diff', 'pytest'."""
    command = re.sub(
        r"<<-?\s*['\"]?(\w+)['\"]?.*?^\1\s*$", "", command, flags=re.DOTALL | re.MULTILINE
    )  # drop heredoc bodies
    out = set()
    try:
        lexer = shlex.shlex(command.replace("\n", " ; "), posix=True, punctuation_chars="();<>|&")
        lexer.whitespace_split = True
        words = list(lexer)
    except ValueError:
        words = command.split()
    start = True
    for i, w in enumerate(words):
        if w and set(w) <= set("();|&"):
            start = True
        elif start and not re.match(r"\w+=", w):
            name = w.rsplit("/", 1)[-1]
            rest = [x for x in words[i + 1 : i + 4]]
            if re.match(r"python[\d.]*$", name) and rest[:1] == ["-m"] and len(rest) > 1:
                name, rest = rest[1], rest[2:]
            if (
                name in {"git", "gh", "npm", "docker", "cargo", "uv", "pip"}
                and rest
                and re.match(r"[a-z][\w-]*$", rest[0])
            ):
                name += " " + rest[0]
            if re.match(r"[\w.+-]+( [\w-]+)?$", name):
                out.add(name)
            start = False
    return out


def _values(value: Any, key: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _values(v, f"{key}.{k}" if key else str(k))
    elif isinstance(value, list):
        if value and all(not isinstance(v, (dict, list)) for v in value):
            yield key, " + ".join(sorted(map(str, value)))
        else:
            for v in value:
                yield from _values(v, key)
    else:
        yield key, str(value)


def session_facts(session: StepCase) -> dict[Fact, int]:
    """Exact facts and the step where each first became true. Nothing here is guessed from wording."""
    facts: dict[Fact, int] = {}
    times: Counter[str] = Counter()
    add = lambda fact, i: facts.setdefault(fact, i)
    for i, s in enumerate(session.steps):
        if s.kind == "message":  # only long numbers and codes: they can be compared exactly
            for code in re.findall(
                r"(?<![\w.])#?[A-Z]{0,3}\d{6,}\b|\b(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{6}\b", s.text
            ):
                add(("said", code), i)
        if s.kind != "tool":
            continue
        times[s.name] += 1
        add(("called", s.name), i)
        if s.error:
            add(("error", s.name), i)
        if times[s.name] == 2:
            add(("repeat", s.name), i)
        for command in s.commands:
            for p in programs(command):
                add(("ran", p), i)
        for skill in s.skills:
            add(("skill", skill), i)
        for path in s.paths:
            add(("with", s.name, "path", path), i)
        for k, v in _values(s.input):
            if len(v) <= 60 and "\n" not in v:
                add(("with", s.name, k, v), i)
    return facts


SIMPLEST = {"called": 0, "skill": 1, "ran": 2, "with": 3, "repeat": 4, "error": 5, "said": 6}


def choose(
    have: np.ndarray,
    y: np.ndarray,
    strata: np.ndarray,
    rng: np.random.Generator,
    draws: int = 2000,
    most: int = 7,
    alpha: float = 0.05,
) -> list[tuple[int, float]]:
    """Take the clearest fact, then the clearest among sessions alike on it, until chance explains the rest."""
    strata = strata.copy()
    found: list[tuple[int, float]] = []
    while len(found) < most and len(have):
        z = np.abs(stratified_z(have, y[:, None], strata)[:, 0])
        best = int(z.argmax())
        p = (1 + (max_null(have, y, strata, draws, rng) >= z[best] - 1e-9).sum()) / (draws + 1)
        if p >= alpha:
            break
        found.append((best, float(p)))
        strata = np.unique(strata * 2 + have[best].astype(int), return_inverse=True)[1]
    return found


class Deviance(StepRepresentation):
    method = "deviance"

    def __init__(
        self,
        sessions: list[StepCase],
        facts: Callable[[StepCase], dict[Fact, int]] = session_facts,
        min_sessions: int = 4,
    ):
        """facts: how to read a session as {fact: first step}. min_sessions: rarer facts are not compared."""
        super().__init__(sessions)
        self.min_sessions = min_sessions
        self.facts = [facts(s) for s in sessions]
        n = len(self.known)
        same: dict[tuple, list[Fact]] = defaultdict(list)
        for f in sorted({f for i in self.known for f in self.facts[i]}, key=str):
            column = tuple(int(f in self.facts[i]) for i in self.known)
            if min_sessions <= sum(column) <= n - min_sessions:
                same[column].append(f)
        # facts true in exactly the same sessions cannot be told apart, so they are tested once and shown together
        self.names = [
            sorted(v, key=lambda f: (SIMPLEST.get(f[0], 9), len(str(f)), str(f)))
            for _, v in sorted(same.items(), reverse=True)
        ]
        self.have = np.array([k for k, _ in sorted(same.items(), reverse=True)], float).reshape(len(same), n)
        self._chosen: list[tuple[int, float]] | None = None

    @property
    def chosen(self) -> list[tuple[int, float]]:
        if self._chosen is None:
            self._need_outcomes()
            self._chosen = choose(self.have, self.y, self._strata(), np.random.default_rng(0))
        return self._chosen

    def _split(self, b: int) -> tuple[int, int, int, int]:
        v = self.have[b]
        return int(v.sum()), int(v @ self.y), int(len(v) - v.sum()), int((1 - v) @ self.y)

    @answers("What did failed sessions do differently from passed ones?", best=True)
    def explain_failure(self) -> Answer:
        rows = []
        for b, p in self.chosen:
            n1, g1, n0, g0 = self._split(b)
            facts = self.names[b]
            who = [self.sessions[i].id for i, v in zip(self.known, self.have[b]) if v]
            rows.append(
                {
                    "fact": describe(facts[0]),
                    "passed_with": f"{g1} of {n1}",
                    "passed_without": f"{g0} of {n0}",
                    "p": round(p, 4),
                    "same_sessions_as": "; ".join(map(describe, facts[1:4]))
                    + (f"; and {len(facts) - 4} more" if len(facts) > 4 else ""),
                    "sessions": who,
                }
            )
        text = (
            f"{len(rows)} of {len(self.names)} facts separate passes from failures."
            if rows
            else f"None of {len(self.names)} facts separates passes from failures more than chance would."
        )
        return self._answer(
            "explain_failure",
            text,
            rows,
            self._fairness()
            + (["a fact that goes with failure is a lead to check, not proof that it causes it"] if rows else []),
        )

    @answers("How did sessions with and without one exact tool, program or skill turn out?", best=True)
    def compare(self, name: str) -> Answer:
        """name: a tool ('Bash'), program ('git diff') or skill, or any words from a described fact."""
        rows: list[dict[str, Any]] = []
        for f in sorted({f for x in self.facts for f in x}, key=lambda f: (SIMPLEST.get(f[0], 9), str(f))):
            if (
                name.lower() in (str(f[1]).lower(), str(f[1]).lower().split(":")[-1])
                and f[0] in ("called", "ran", "skill")
                or name.lower() in describe(f).lower()
                and len(name) > 3
            ):
                has = np.array([f in self.facts[i] for i in range(len(self.sessions))])
                row = {"fact": describe(f), "in_sessions": int(has.sum())}
                if len(self.known):
                    v = has[self.known]
                    row |= {
                        "passed_with": f"{int(self.y[v].sum())} of {int(v.sum())}",
                        "passed_without": f"{int(self.y[~v].sum())} of {int((~v).sum())}",
                    }
                rows.append(row)
        rows = sorted(rows, key=lambda r: -r["in_sessions"])[:20]
        return self._answer(
            "compare",
            f"{len(rows)} matching facts." if rows else f"No session has a fact matching {name!r}.",
            rows,
            self._fairness(grouped=False) + ["counts only: no correction for looking at many facts"],
        )

    @answers("Which exact tools, programs and skills are used in the most sessions?")
    def popular_facts(self, top: int = 15) -> Answer:
        count = Counter(f for x in self.facts for f in x if f[0] in ("called", "ran", "skill"))
        rows = [
            {"fact": describe(f), "in_sessions": c}
            for f, c in sorted(count.items(), key=lambda q: (-q[1], str(q[0])))[:top]
        ]
        return self._answer(
            "popular_facts",
            f"The most used is in {rows[0]['in_sessions']} of {len(self.sessions)} sessions."
            if rows
            else "No tools were used.",
            rows,
        )

    @answers("Where did this one session leave the road that passing sessions take?", best=True)
    def check_session(self, session: str) -> Answer:
        i = self._index(session)
        rows = []
        for b, _ in self.chosen:
            n1, g1, n0, g0 = self._split(b)
            good, fact = g1 / n1 >= g0 / n0, self.names[b][0]
            has = fact in self.facts[i]
            step = self.facts[i].get(fact)
            rows.append(
                {
                    "fact": describe(fact),
                    "passing_road": "did" if good else "did not",
                    "this_session": "did" if has else "did not",
                    "at_step": "" if step is None else step + 1,
                }
            )
        off = sum(r["passing_road"] != r["this_session"] for r in rows)
        return self._answer(
            "check_session", f"This session left the passing road at {off} of {len(rows)} points.", rows
        )

    def _score(self, train: np.ndarray, test: np.ndarray) -> np.ndarray:
        have = self.have[:, train]
        enough = (have.sum(1) >= self.min_sessions) & (have.sum(1) <= len(train) - self.min_sessions)
        strata = self._strata()
        rows = np.where(enough)[0]
        found = (
            [rows[b] for b, _ in choose(have[rows], self.y[train], strata[train], np.random.default_rng(0), 300)]
            if len(rows)
            else []
        )
        out = []
        for t in test:  # pass rate among training sessions alike on every chosen fact, falling back to fewer facts
            pool, p = train, self.y[train].mean()
            for b in found:
                alike = pool[self.have[b, pool] == self.have[b, t]]
                if not len(alike):
                    break
                pool, p = alike, (self.y[alike].sum() + p) / (len(alike) + 1)
            out.append(p)
        return np.array(out)

    def plot(self, title: str | None = None) -> figures.Figure:
        """One column per separating fact, phrased as the passing side; a string drops where a session left it."""
        if not self.chosen:
            raise ValueError("no fact separates passes from failures here, so there is nothing to draw")
        cols = []
        for b, _ in self.chosen:
            n1, g1, n0, g0 = self._split(b)
            fact, good = self.names[b][0], g1 / n1 >= g0 / n0
            first = np.median([x[fact] for x in self.facts if fact in x])
            who = {self.known[k] for k in range(len(self.known)) if bool(self.have[b, k]) == good}
            words = describe(fact)
            cols.append(
                (
                    first,
                    {
                        "label": words[0].upper() + words[1:] if good else f"Never {words}",
                        "sub": f"{g1 if good else g0} of {n1 if good else n0} passed",
                    },
                    who,
                )
            )
        cols.sort(key=lambda c: c[0])
        rows: list[dict[str, Any]] = [
            {"name": self.sessions[i].id, "outcome": self.sessions[i].outcome, "on": [i in w for _, _, w in cols]}
            for i in self.known
        ]
        clean = [r for r in rows if all(r["on"])]
        kept = sum(bool(r["outcome"]) for r in clean)
        return figures.strings(
            title or f"{kept} of the {len(clean)} sessions that stayed on this road passed",
            "Each string is one session. It drops where it left the road. "
            f"The other {len(rows) - len(clean)} sessions passed {int(self.y.sum()) - kept} times.",
            [c for _, c, _ in cols],
            rows,
            notes=[
                *self._fairness(),
                "The facts were picked because they separate these sessions, so check them on new ones.",
            ],
        )
