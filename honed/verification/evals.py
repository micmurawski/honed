"""Test cases for a skill, in the format of https://agentskills.io/skill-creation/evaluating-skills.

    {"skill_name": "csv-analyzer",
     "evals": [{"id": 1, "prompt": "...", "expected_output": "...", "files": ["evals/files/sales.csv"],
                "assertions": ["The output includes a bar chart image file", {"script": "test -f chart.png"}]}]}

An assertion is a sentence a grader judges, or a ``script``: a shell command run in the agent's project folder after
the run, which passes when it exits with 0 — for what code checks better than a model (a file exists, JSON parses).
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, PrivateAttr, field_validator, model_validator


class Assertion(BaseModel):
    """One thing a run's output must show. ``text`` says what; a ``script`` checks it in code instead of a grader."""

    model_config = {"extra": "forbid"}
    text: str
    script: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _plain(cls, value: Any) -> Any:
        if isinstance(value, str):
            return {"text": value}
        if isinstance(value, dict) and "script" in value and "text" not in value:
            return {**value, "text": f"`{value['script']}` succeeds"}
        return value


class Eval(BaseModel):
    """One test case: a prompt as a user would write it, what a good answer does, its input files, and assertions."""

    model_config = {"extra": "forbid"}
    id: int | str
    prompt: str
    expected_output: str = ""
    files: list[str] = Field(default_factory=list)
    assertions: list[Assertion] = Field(default_factory=list)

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


class Evals(BaseModel):
    """A skill's test cases. ``root`` is the folder ``files`` are relative to: the skill's folder, as in the guide's
    layout ``<skill>/evals/evals.json``."""

    model_config = {"extra": "forbid"}
    skill_name: str
    evals: list[Eval]
    _root: Path | None = PrivateAttr(default=None)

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
                if not evals.source(file).is_file():
                    raise ValueError(f"{case.name}: file not found: {evals.source(file)}")
        return evals

    def source(self, file: str) -> Path:
        if self._root is None:
            raise ValueError("files are relative to the skill's folder: load the evals with Evals.load(path)")
        source = (self._root / file).resolve()
        if not source.is_relative_to(self._root.resolve()):
            raise ValueError(f"file outside the skill's folder: {file}")
        return source

    def copy_files(self, case: Eval, project: Path) -> None:
        """Put ``case``'s files into ``project``, at the same relative paths."""
        for file in case.files:
            target = project / file
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.source(file), target)
