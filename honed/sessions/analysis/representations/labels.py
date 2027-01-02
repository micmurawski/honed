"""Labels for a batch: which sessions passed, and which did the same task."""

from __future__ import annotations

import json
from pathlib import Path


def read_labels(path: str | Path, kind: type) -> dict[str, bool] | dict[str, str]:
    """A JSON object from session ID to label: ``true``/``false`` outcomes (``bool``), or task names (``str``)."""
    labels = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(labels, dict) or not all(type(value) is kind for value in labels.values()):
        wanted = "true or false" if kind is bool else "a task name"
        raise ValueError(f"{path}: expected one JSON object, from session ID to {wanted}")
    return labels


def graded_runs(folder: str | Path) -> tuple[dict[str, bool], dict[str, str]]:
    """Outcomes and tasks of the graded benchmark runs below ``folder``, by the harness's session ID.

    A run passed when every assertion holds. One the harness, the sandbox or the grader broke shows nothing about the
    agent and is left out; one that reached its time limit failed. The task is the eval, so runs of one eval are
    compared with each other."""
    from honed.verification.task import load_run

    outcomes: dict[str, bool] = {}
    tasks: dict[str, str] = {}
    for file in sorted(Path(folder).rglob("run.json")):
        run = load_run(file)
        if run.session_id is None or run.no_result or not (run.graded or run.error):
            continue
        results = run.grading.results if run.graded else []
        outcomes[run.session_id] = run.error is None and bool(results) and all(r.passed for r in results)
        tasks[run.session_id] = str(run.eval_id)
    return outcomes, tasks
