"""Benchmark formats: how a source's tasks become ``Evals`` the Verifier runs.

- ``evals``: an ``evals.json`` in the format of https://agentskills.io/skill-creation/evaluating-skills (with
  ``benchmark`` for ``skill_name``), at the source's root.
- ``lab``: Harvey's Legal Agent Benchmark (https://github.com/harveyai/harvey-labs): ``tasks/<area>/<task>/task.json``
  with ``instructions``, ``deliverables`` and rubric ``criteria``, and the matter's files in ``documents/``. Each task
  is an eval whose id is its folder under ``tasks/``; each criterion an assertion on the deliverables it names. The
  agent gets the task as LAB's harness gives it: LAB's own system prompt (``lab_core/harness/system_prompt.md``) before
  the instructions, ``documents/`` and an empty ``output/``, and their paths in environment variables.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from honed.verification.evals import Assertion, Eval, Evals

DOCUMENTS, OUTPUT = "documents", "output"
LAB_CORE = "lab_core"
SYSTEM_PROMPT = Path(LAB_CORE, "harness", "system_prompt.md")
# What LAB's harness sets for its agent, and its system prompt names.
LAB_VARIABLES = {"WORKSPACE_DIR": "{project}", "DOCUMENTS_DIR": f"{{project}}/{DOCUMENTS}",
                 "OUTPUT_DIR": f"{{project}}/{OUTPUT}"}


def system_prompt(root: Path) -> str:
    """The text LAB's harness gives its agent before every task, from the checkout ``root``."""
    return (root / SYSTEM_PROMPT).read_text(encoding="utf-8")


def lab_task(root: Path, task_json: Path) -> Eval:
    """One LAB task as an eval."""
    folder = task_json.parent
    data = json.loads(task_json.read_text(encoding="utf-8"))
    task_id = folder.relative_to(root / "tasks").as_posix()
    before = system_prompt(root)
    documents = sorted(path for path in (folder / DOCUMENTS).rglob("*") if path.is_file())
    deliverables = [f"{OUTPUT}/{name}" for name in data.get("deliverables", {})]
    assertions: list[Assertion] = []
    seen: set[str] = set()
    for criterion in data.get("criteria", []):
        text = f"{criterion['id']} {criterion.get('title', '')}: {criterion['match_criteria']}".strip()
        while text in seen:  # Two criteria worded alike are still two to grade.
            text += " (again)"
        seen.add(text)
        assertions.append(Assertion(id=criterion["id"], text=text,
                                    deliverables=[f"{OUTPUT}/{name}" for name in criterion.get("deliverables", [])]))
    sizes = [path.stat().st_size for path in documents]
    return Eval(
        id=task_id,
        prompt=before + ("\n" if before.endswith("\n") else "\n\n") + data["instructions"],
        files_root=folder.relative_to(root).as_posix(),
        files=[path.relative_to(folder).as_posix() for path in documents],
        folders=[DOCUMENTS, OUTPUT],
        variables=dict(LAB_VARIABLES),
        unsupported="it has a docs_dir, whose documents honed does not copy" if data.get("docs_dir") else None,
        deliverables=deliverables,
        assertions=assertions,
        metadata={
            "area": task_id.split("/")[0],
            "work_type": data.get("work_type"),
            "title": data.get("title", ""),
            "criteria": len(assertions),
            "documents": len(documents),
            "deliverables": len(deliverables),
            "bytes": sum(sizes),
            "source_kinds": sorted({path.suffix.lower().lstrip(".") for path in documents}),
            "deliverable_kinds": sorted({Path(name).suffix.lower().lstrip(".") for name in deliverables}),
        },
    )


def lab(root: Path, name: str) -> Evals:
    if not (root / LAB_CORE).is_dir():
        raise ValueError(f'no {LAB_CORE} in {root}, which holds LAB\'s own task text: '
                         f'add "{LAB_CORE}" to source.paths in benchmark.json')
    tasks = sorted((root / "tasks").rglob("task.json"))
    if not tasks:
        raise ValueError(f"no LAB tasks under {root / 'tasks'}")
    return Evals.of([lab_task(root, path) for path in tasks], root=root, benchmark=name)


def evals(root: Path, name: str) -> Evals:
    loaded = Evals.load(root / "evals.json", root=root)
    return loaded.select([str(case.id) for case in loaded.evals], benchmark=name)


FORMATS: dict[str, Callable[[Path, str], Evals]] = {"lab": lab, "evals": evals}


def load(format_name: str, root: Path, name: str) -> Evals:
    if format_name not in FORMATS:
        raise ValueError(f"unknown benchmark format {format_name!r}; known: {', '.join(sorted(FORMATS))}")
    return FORMATS[format_name](root, name)


def task_text(format_name: str, root: Path) -> str | None:
    """The text a format puts around every task's instructions; None for a format without any."""
    return system_prompt(root) if format_name == "lab" else None


def describe(case: Eval) -> dict[str, Any]:
    """A case's metadata, with its id: what splits are drawn by."""
    return {"id": str(case.id), **case.metadata}
