"""A benchmark kept in a repository: ``benchmark.json`` (what it is and where its data comes from) and ``split.json``
(which cases a loop may learn from), committed together in one folder, e.g. ``benchmarks/lab/``.

    suite = Suite.load("benchmarks/lab")
    dev = suite.evals("dev")                             # Evals(benchmark="lab-dev"), fetched on first use
    test = suite.held_out("test", agent=release)         # refused if this configuration was tested already

``benchmark.json``:

    {"name": "lab",
     "source": {"git": "https://github.com/harveyai/harvey-labs", "commit": "<40 hex digits>",
                "paths": ["lab_core", "tasks"], "license": "MIT"},
     "format": "lab",
     "split": "split.json",
     "runs": {"dev": 3, "test": 1},
     "setup": {"model": "claude-sonnet-5-6", "judge": "claude-sonnet-5-6", "image": "honed-legal"},
     "score": {"pooled": 1.0, "all_pass": 0.0, "tokens_per_million": 0.005, "min_delta": 0.01}}
"""

from __future__ import annotations

import json
import random
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from honed.resources.agent import AgentConfig
from honed.verification.evals import Evals, Provenance, sha256

from . import formats
from .guard import Leak, held_out_runs, leaks
from .score import Weights
from .setup import RunSetup
from .source import Source, fetch
from .split import Split

MANIFEST = "benchmark.json"
FRESH = "fresh"  # What cases drawn outside every split are recorded as.


class HeldOutError(RuntimeError):
    """A held-out split asked for where only a dev split belongs, or asked for again."""


class Manifest(BaseModel):
    model_config = {"extra": "forbid"}
    name: str
    description: str = ""
    source: Source
    format: str
    split: str = "split.json"
    runs: dict[str, int] = Field(default_factory=lambda: {"dev": 3, "test": 1})
    setup: RunSetup = Field(default_factory=RunSetup)  # How the cases are run and graded, in every split.
    score: Weights = Field(default_factory=Weights)


class Suite:
    """A benchmark folder: its manifest, its split, and its cases once fetched."""

    def __init__(self, folder: Path, manifest: Manifest, split: Split | None):
        self.folder, self.manifest, self.split = folder, manifest, split
        self._all: Evals | None = None

    @classmethod
    def load(cls, folder: str | Path) -> Suite:
        folder = Path(folder).resolve()
        manifest = Manifest.model_validate(json.loads((folder / MANIFEST).read_text(encoding="utf-8")))
        split_file = folder / manifest.split
        split = Split.model_validate(json.loads(split_file.read_text(encoding="utf-8"))) \
            if split_file.is_file() else None
        return cls(folder, manifest, split)

    @property
    def name(self) -> str:
        return self.manifest.name

    def subject(self, split: str) -> str:
        """What a verification on ``split`` is recorded as: ``<name>-<split>``."""
        return f"{self.name}-{split}"

    def fetch(self, *, cache: Path | None = None) -> Path:
        """The source's folder, fetched into the cache first if needed."""
        return fetch(self.manifest.source, self.folder, cache=cache)

    def all(self, *, cache: Path | None = None) -> Evals:
        """Every case of the benchmark, in no split."""
        if self._all is None:
            root = self.fetch(cache=cache)
            loaded = formats.load(self.manifest.format, root, self.name)
            text, source = formats.task_text(self.manifest.format, root), self.manifest.source
            self._all = loaded.with_provenance(Provenance(
                task_text=sha256(text) if text is not None else None,
                # No commit pins a benchmark committed with the project: a hash of all of it does.
                source=f"{source.git}@{source.commit}" if source.git is not None else loaded.provenance.source,
                split=None))
        return self._all

    def _select(self, split: str) -> Evals:
        """The cases of ``split``, which say that they come from it."""
        chosen = self.all().select(self._ids(split), benchmark=self.subject(split))
        assert self.split is not None  # ``_ids`` found the split in it.
        return chosen.with_provenance(replace(chosen.provenance, split=self.split.fingerprint(split)))

    def cases(self) -> list[dict[str, Any]]:
        """Each case's id and metadata: what ``split.build`` draws from."""
        return [formats.describe(case) for case in self.all().evals]

    def check(self) -> list[str]:
        """What is wrong with the split against the source: ids it lacks, a source other than the one pinned."""
        if self.split is None:
            return [f"no {self.manifest.split}"]
        problems = []
        if self.split.source and self.split.source != self.manifest.source.describe():
            problems.append(f"the split was drawn from {self.split.source}, not {self.manifest.source.describe()}")
        known = {str(case.id) for case in self.all().evals}
        for name, ids in self.split.splits.items():
            missing = [case_id for case_id in ids if case_id not in known]
            if missing:
                problems.append(f"{name}: {len(missing)} id(s) not in the source, e.g. {missing[0]}")
        return problems

    def _ids(self, split: str) -> list[str]:
        if self.split is None or split not in self.split.splits:
            raise ValueError(f"{self.name} has no split {split!r}")
        return self.split.splits[split]

    def evals(self, split: str = "dev") -> Evals:
        """The cases of a split a loop may learn from. A held-out split is refused: use ``held_out``."""
        if self.split is not None and split in self.split.held_out:
            raise HeldOutError(f"{split!r} is held out: a loop never reads it; report on it with held_out()")
        return self._select(split)

    def held_out(self, split: str = "test", *, agent: AgentConfig, again: bool = False) -> Evals:
        """The cases of a held-out split, to report on ``agent``: refused when the workspace records a run of it on
        this configuration already, unless ``again`` (say why in the report: a test split run twice is a test split
        being tuned on). One with runs that have no result does not count: running it again makes only those."""
        from honed.verification.record import same_content

        done = [record for record in held_out_runs(agent, self.subject(split))
                if same_content(record.get("revision"), agent.revision) and not record.get("no_result")]
        if done and not again:
            raise HeldOutError(f"{agent.version} was run on {split!r} already ({done[-1]['at']}); pass again=True "
                               "to run it once more")
        return self._select(split)

    def unused(self, agent: AgentConfig) -> list[str]:
        """The ids of the cases outside every split that no round of ``agent``'s workspace has drawn (``fresh``)."""
        from honed.verification.record import all_verifications

        taken = {case_id for ids in (self.split.splits.values() if self.split is not None else ()) for case_id in ids}
        for record in all_verifications(agent):
            labels = record.get("benchmark") or {}
            if labels.get("name") == self.name:
                taken.update(labels.get("cases") or ())
        return [str(case.id) for case in self.all().evals if case.unsupported is None and str(case.id) not in taken]

    def fresh(self, count: int, *, agent: AgentConfig, seed: str, ids: Sequence[str] | None = None) -> Evals:
        """``count`` cases outside every split, each used once: a change that won on dev must also gain on cases that
        neither it nor an earlier decision was fitted to. Drawn at random by ``seed`` from the ``unused`` ones;
        ``ids`` takes an earlier draw again, to carry on a verification that stopped. Record the verification with
        ``fresh_labels``, or a later draw may take the same cases."""
        if ids is None:
            pool = sorted(self.unused(agent))
            if len(pool) < count:
                raise ValueError(f"{self.name} has {len(pool)} case(s) left that no split or round has used; {count} "
                                 "needed")
            ids = random.Random(seed).sample(pool, count)
        chosen = self.all().select(list(ids), benchmark=self.subject(FRESH))
        return chosen.with_provenance(replace(chosen.provenance, split=sha256("\n".join(ids))))

    def fresh_labels(self, evals: Evals) -> dict[str, Any]:
        """``labels`` for a verification on ``fresh`` cases: which they were, and held out, so no curator reads the
        result and the report places no node by it."""
        return {"name": self.name, "split": FRESH, "held_out": True, "weights": self.manifest.score.model_dump(),
                "cases": [str(case.id) for case in evals.evals]}

    def leaks(self, agent: AgentConfig, split: str = "test", *, words: int = 8) -> list[Leak]:
        """Text of ``split``'s cases that ``agent``'s files contain (see ``guard.leaks``)."""
        return leaks(agent, self.all().select(self._ids(split)), words=words, background=self.all())

    def runs(self, split: str) -> int:
        return self.manifest.runs.get(split, 1)

    def labels(self, split: str) -> dict[str, Any]:
        """What a verification on ``split`` records of the benchmark (``Verifier.verify(benchmark=...)``), so the
        report's Lineage view scores it as the loop does: its name, the split, whether it is held out, and the weights
        of the score."""
        held = self.split is not None and split in self.split.held_out
        return {"name": self.name, "split": split, "held_out": held, "weights": self.manifest.score.model_dump()}
