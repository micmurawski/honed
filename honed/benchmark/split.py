"""Splits: which of a benchmark's cases a loop may learn from, and which are held out to report on.

``split.json``, committed beside the benchmark, is the contract: explicit case ids per split, the source they were
drawn from, and how. A loop optimises on ``dev``; the ``held_out`` splits (``test``) are for final reporting only.

``build`` draws one, as the harness-optimization study did for LAB
(https://huggingface.co/spaces/joelniklaus/harness-optimization#a-held-out-test-split):

- ``dev``: one case per value of ``by`` (e.g. each practice area), spread over the size quartiles, so a small gate
  still sees every kind of case;
- ``test``: first the hardest case along every ``harder`` dimension (most criteria, most documents…), then at least
  one case per value of ``by``, then the case that most reduces the gap to the whole benchmark's proportions, summed
  over the ``balance`` dimensions, until it has ``test`` cases. Ties fall by ``seed``.
"""

from __future__ import annotations

import hashlib
import random
from collections import Counter
from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel, Field, model_validator

QUARTILES = ("S", "M", "L", "XL")


class Split(BaseModel):
    """``split.json``."""

    model_config = {"extra": "forbid"}
    splits: dict[str, list[str]]
    held_out: list[str] = Field(default_factory=lambda: ["test"])
    source: dict[str, str] = Field(default_factory=dict)
    seed: int | None = None
    built_by: str = ""
    note: str = ""

    @model_validator(mode="after")
    def _disjoint(self) -> Split:
        seen: dict[str, str] = {}
        for name, ids in self.splits.items():
            if len(set(ids)) != len(ids):
                raise ValueError(f"split {name!r} lists a case twice")
            for case_id in ids:
                if case_id in seen:
                    raise ValueError(f"{case_id} is in both {seen[case_id]!r} and {name!r}")
                seen[case_id] = name
        unknown = [name for name in self.held_out if name not in self.splits]
        if unknown:
            raise ValueError(f"held out, but no such split: {', '.join(unknown)}")
        return self

    def fingerprint(self, name: str) -> str:
        """A short hash of the split's ids, in order: two loops on the same split say the same fingerprint."""
        return hashlib.sha256("\n".join(self.splits[name]).encode()).hexdigest()[:12]


def _value(case: dict[str, Any], key: str) -> str:
    value = case.get(key)
    return ",".join(map(str, value)) if isinstance(value, list) else str(value)


def quartiles(cases: Sequence[dict[str, Any]], key: str) -> dict[str, str]:
    """Each case's quartile (S, M, L, XL) of the numeric ``key``, over ``cases``."""
    ordered = sorted(cases, key=lambda case: (case.get(key) or 0, case["id"]))
    return {case["id"]: QUARTILES[min(3, index * 4 // max(1, len(ordered)))] for index, case in enumerate(ordered)}


def build(cases: Sequence[dict[str, Any]], *, by: str, test: int, harder: Sequence[str] = (),
          balance: Sequence[str] = (), size: str | None = None, seed: int = 0,
          dev: Sequence[str] | None = None) -> dict[str, list[str]]:
    """Draw ``dev`` and ``test`` from ``cases`` (each a dict with ``id`` and the metadata keys named; see
    ``formats.describe``). ``size`` is the numeric key whose quartiles ``dev`` spreads over and ``balance`` may name as
    ``<size>_quartile``. ``dev`` given keeps those ids as the dev split (a frozen gate) and draws only ``test``."""
    rng = random.Random(seed)
    by_id = {case["id"]: case for case in cases}
    sizes = quartiles(cases, size) if size else {}
    rows = [{**case, f"{size}_quartile": sizes.get(case["id"])} if size else dict(case) for case in cases]
    rows_by_id = {row["id"]: row for row in rows}
    groups = sorted({_value(case, by) for case in cases})

    if dev is None:
        chosen: list[str] = []
        for index, group in enumerate(groups):
            members = sorted(case["id"] for case in cases if _value(case, by) == group)
            wanted = QUARTILES[index % 4]
            fitting = [case_id for case_id in members if sizes.get(case_id) == wanted] or members
            chosen.append(rng.choice(fitting))
        dev = chosen
    missing = [case_id for case_id in dev if case_id not in by_id]
    if missing:
        raise ValueError(f"dev names cases the benchmark does not have: {', '.join(missing[:5])}")
    pool = [case_id for case_id in sorted(by_id) if case_id not in set(dev)]
    if test > len(pool):
        raise ValueError(f"test wants {test} cases; {len(pool)} are left after dev")

    picked: list[str] = []
    for key in harder:  # The hardest case along each dimension, so the hardest regime is measured at all.
        hardest = max(pool, key=lambda case_id: (by_id[case_id].get(key) or 0, case_id))
        if hardest not in picked:
            picked.append(hardest)
    for group in groups:  # Every group at least once.
        if not any(_value(by_id[case_id], by) == group for case_id in picked):
            members = [case_id for case_id in pool if _value(by_id[case_id], by) == group and case_id not in picked]
            if members:
                picked.append(rng.choice(members))
    if len(picked) > test:
        raise ValueError(f"test needs at least {len(picked)} cases to cover the forced ones")

    dimensions = [by, *balance]
    targets = {key: {value: count / len(rows) for value, count in Counter(_value(row, key) for row in rows).items()}
               for key in dimensions}
    counts = {key: Counter(_value(rows_by_id[case_id], key) for case_id in picked) for key in dimensions}

    def gap_after(case_id: str) -> float:
        size_after = len(picked) + 1
        total = 0.0
        for key in dimensions:
            value = _value(rows_by_id[case_id], key)
            for target_value, share in targets[key].items():
                have = counts[key][target_value] + (target_value == value)
                total += abs(have / size_after - share)
        return total

    left = [case_id for case_id in pool if case_id not in picked]
    rng.shuffle(left)  # Ties fall by the seed.
    while len(picked) < test:
        best = min(left, key=gap_after)
        left.remove(best)
        picked.append(best)
        for key in dimensions:
            counts[key][_value(rows_by_id[best], key)] += 1
    return {"dev": list(dev), "test": sorted(picked)}


def proportions(cases: Sequence[dict[str, Any]], ids: Sequence[str], key: str) -> dict[str, float]:
    """The share of each value of ``key`` among ``ids``: to compare a split with the whole benchmark."""
    wanted = set(ids)
    values = Counter(_value(case, key) for case in cases if case["id"] in wanted)
    return {value: round(count / max(1, len(wanted)), 3) for value, count in sorted(values.items())}
