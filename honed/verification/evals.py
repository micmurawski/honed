"""Test cases for a skill, in the format of https://agentskills.io/skill-creation/evaluating-skills.

    {"skill_name": "csv-analyzer",
     "evals": [{"id": 1, "prompt": "...", "expected_output": "...", "files": ["evals/files/sales.csv"],
                "assertions": ["The output includes a bar chart image file", {"script": "test -f chart.png"}]}]}

An assertion is a sentence a grader judges, or one code checks: a ``script`` (a shell command run in the agent's
project folder after the run, which passes when it exits with 0), ``contains`` (text the deliverables or the answer
hold) or ``pattern`` (a regular expression they match) — for what code checks better than a model.

Evals can also test a whole configuration rather than one skill: give ``benchmark`` (a name) instead of ``skill_name``,
and verify a candidate against a baseline configuration. Such a benchmark usually comes from ``honed.benchmark``.
Fields it uses that the guide does not have:

- ``deliverables``: the files, relative to the project, a run must leave. An assertion that names deliverables fails,
  without asking the grader, when one is missing, and the grader judges only those files.
- ``files_root``: the folder of the source the case's ``files`` are relative to (one per task in a benchmark).
- ``folders``: folders, relative to the project, created empty before the run.
- ``variables``: environment variables for the agent's process; ``{project}`` in a value is the project's path.
- ``metadata``: anything that describes the case (its area, its size), which splits are drawn by.
- ``unsupported``: why the case cannot run. It loads, and is refused when it is selected to run.
"""

from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, PrivateAttr, field_validator, model_validator


class Assertion(BaseModel):
    """One thing a run's output must show. ``text`` says what; a ``script`` checks it in code instead of a grader."""

    model_config = {"extra": "forbid"}
    text: str
    script: str | None = None
    contains: str | None = None  # Checked in code: the deliverables (or the answer) contain this, case ignored.
    pattern: str | None = None  # Checked in code: a regular expression the deliverables (or the answer) match.
    id: str | None = None
    deliverables: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _plain(cls, value: Any) -> Any:
        if isinstance(value, str):
            return {"text": value}
        if isinstance(value, dict) and "script" in value and "text" not in value:
            return {**value, "text": f"`{value['script']}` succeeds"}
        if isinstance(value, dict) and "text" not in value and ("contains" in value or "pattern" in value):
            wanted = repr(value["contains"]) if "contains" in value else f"/{value['pattern']}/"
            return {**value, "text": f"the output contains {wanted}"}
        return value


class Eval(BaseModel):
    """One test case: a prompt as a user would write it, what a good answer does, its input files, and assertions."""

    model_config = {"extra": "forbid"}
    id: int | str
    prompt: str
    expected_output: str = ""
    files: list[str] = Field(default_factory=list)
    assertions: list[Assertion] = Field(default_factory=list)
    deliverables: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)
    files_root: str = ""  # ``files`` are relative to this folder of the evals' root, and keep that path in the project.
    folders: list[str] = Field(default_factory=list)  # Created empty in the project before the run.
    variables: dict[str, str] = Field(default_factory=dict)  # For the agent's process; see ``environment``.
    unsupported: str | None = None  # Why the case cannot run; it still loads.

    @field_validator("folders")
    @classmethod
    def _inside(cls, value: list[str]) -> list[str]:
        for folder in value:
            if Path(folder).is_absolute() or ".." in Path(folder).parts:
                raise ValueError(f"folder outside the project: {folder}")
        return value

    @field_validator("assertions")
    @classmethod
    def _distinct(cls, value: list[Assertion]) -> list[Assertion]:
        texts = [assertion.text for assertion in value]
        if len(set(texts)) != len(texts):
            raise ValueError("assertions must differ: a grader answers each by its text")
        return value

    @property
    def name(self) -> str:
        return f"eval-{self.id}"

    def environment(self, project: Path) -> dict[str, str]:
        """``variables`` for a run in ``project``, whose absolute path replaces ``{project}`` in their values."""
        return {name: value.replace("{project}", str(project.resolve())) for name, value in self.variables.items()}


def sha256(content: str | bytes) -> str:
    return "sha256:" + hashlib.sha256(content.encode() if isinstance(content, str) else content).hexdigest()


@dataclass(frozen=True)
class Provenance:
    """Where evals come from, as a run's setup record says it."""

    task_text: str | None  # The hash of the text around the tasks' instructions; None without such text.
    source: str  # The benchmark's source and commit, or a hash of the cases and their files.
    split: str | None  # The fingerprint of the whole split, also when only some of its cases are selected.


class Evals(BaseModel):
    """A skill's test cases, or a benchmark's. ``root`` is the folder ``files`` are relative to: the skill's folder,
    as in the guide's layout ``<skill>/evals/evals.json``, or the benchmark's source."""

    model_config = {"extra": "forbid"}
    skill_name: str | None = None
    benchmark: str | None = None
    evals: list[Eval]
    _root: Path | None = PrivateAttr(default=None)
    _provenance: Provenance | None = PrivateAttr(default=None)

    @model_validator(mode="after")
    def _one_subject(self) -> Evals:
        if (self.skill_name is None) == (self.benchmark is None):
            raise ValueError("give either skill_name (a skill's evals) or benchmark (a configuration's)")
        return self

    @property
    def subject(self) -> str:
        """What the evals test: the skill's name, or the benchmark's."""
        return self.skill_name or self.benchmark or ""

    @classmethod
    def of(cls, evals: list[Eval], *, root: str | Path, skill_name: str | None = None,
           benchmark: str | None = None) -> Evals:
        """Evals built in code, with ``files`` relative to ``root``."""
        made = cls(skill_name=skill_name, benchmark=benchmark, evals=evals)
        made._root = Path(root)
        return made

    def select(self, ids: list[str], *, benchmark: str | None = None) -> Evals:
        """Only the evals with these ids, in this order (a split); ``benchmark`` renames them."""
        by_id = {str(case.id): case for case in self.evals}
        missing = [case_id for case_id in ids if case_id not in by_id]
        if missing:
            raise ValueError(f"no such eval: {', '.join(missing[:5])}" + (" …" if len(missing) > 5 else ""))
        chosen = type(self)(skill_name=self.skill_name, benchmark=benchmark or self.benchmark,
                            evals=[by_id[case_id] for case_id in ids])
        chosen._root, chosen._provenance = self._root, self._provenance
        return chosen

    @property
    def provenance(self) -> Provenance:
        """Where the evals come from: as set by ``with_provenance`` (a selection keeps it), else known by a hash of
        these cases and their files, read now."""
        if self._provenance is not None:
            return self._provenance
        # Without defaults, so that a field added to the format later does not change the hash of older cases.
        cases = [[case.model_dump(mode="json", exclude_defaults=True),
                  [sha256(self.source(file, case).read_bytes()) for file in case.files]] for case in self.evals]
        return Provenance(task_text=None, source=sha256(json.dumps(cases, sort_keys=True)), split=None)

    def with_provenance(self, provenance: Provenance) -> Evals:
        """The same evals, said to come from ``provenance``."""
        copy = self.model_copy()
        copy._provenance = provenance
        return copy

    @field_validator("evals")
    @classmethod
    def _unique(cls, value: list[Eval]) -> list[Eval]:
        ids = [str(case.id) for case in value]
        if len(set(ids)) != len(ids):
            raise ValueError("eval ids must be unique")
        return value

    @classmethod
    def load(cls, path: str | Path, *, root: str | Path | None = None) -> Evals:
        """Read ``evals.json``; ``root`` defaults to the folder above the one it is in. Every file must exist."""
        path = Path(path)
        evals = cls.model_validate(json.loads(path.read_text(encoding="utf-8")))
        evals._root = Path(root) if root is not None else path.resolve().parent.parent
        for case in evals.evals:
            for file in case.files:
                if not evals.source(file, case).is_file():
                    raise ValueError(f"{case.name}: file not found: {evals.source(file, case)}")
        return evals

    def source(self, file: str, case: Eval | None = None) -> Path:
        if self._root is None:
            raise ValueError("files are relative to the skill's folder: load the evals with Evals.load(path)")
        source = (self._root / (case.files_root if case is not None else "") / file).resolve()
        if not source.is_relative_to(self._root.resolve()):
            raise ValueError(f"file outside the skill's folder: {file}")
        return source

    def copy_files(self, case: Eval, project: Path) -> None:
        """Put ``case``'s files into ``project``, at the same relative paths."""
        for file in case.files:
            target = project / file
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.source(file, case), target)
