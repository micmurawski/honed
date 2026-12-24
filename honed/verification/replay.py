"""Causal replay: what a deterministic fix would have scored on runs already made, without running the agent again.

The harness-optimization study found its largest gains in mechanisms (a hook that puts deliverables where the judge
reads them). Such a fix acts on what a run left behind, so its effect can be measured on kept runs. Replay works on
copies of each run's project:

1. ``fix`` acts on the copy: a shell command run in the sandbox (writable), or a Python function of the project.
2. The copy is graded again.
3. The result is a ``Benchmark`` of the original runs against the fixed ones, written like any other.

It costs grading alone, and it measures only what the fix does to the outputs. A fix that would change how the agent
works (an instruction, a hook that makes it retry) needs real runs.

    replayed = replay(Benchmark.load("out/dev"), evals, "mkdir -p output && mv -n *.docx output/ 2>/dev/null; true",
                      grader, into="out/replay-1", sandbox=sandbox)
    replayed.delta
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable
from pathlib import Path

from honed.sandbox import Sandbox

from .evals import Evals
from .grading import AssertionResult, BaseGrader, Grading, run_in_sandbox
from .task import ANSWER, PROJECT, WITH_SKILL, Run
from .verifier import Benchmark

REPLAYED = "replayed"
Fix = str | Callable[[Path], None]


def replay(source: Benchmark, evals: Evals, fix: Fix, grader: BaseGrader, *, into: str | Path,
           configuration: str = WITH_SKILL, sandbox: Sandbox | None = None, timeout: float = 120,
           script_timeout: float = 120) -> Benchmark:
    """``source``'s ``configuration`` runs (as ``Benchmark.load`` reads them) against the same runs after ``fix``,
    graded by ``grader``, written into ``into``: the fixed runs, and ``benchmark.json`` comparing both. A string
    ``fix`` runs with ``sh -c`` in ``sandbox`` (default: the grader's), in the project, writable. A run that failed
    or has no result is kept as it is: there is nothing to fix."""
    into = Path(into)
    cases = {str(case.id): case for case in evals.evals}
    box = sandbox or grader.sandbox
    original: list[Run] = []
    fixed: list[Run] = []
    for run in source.of(configuration):
        case = cases.get(str(run.eval_id))
        if case is None:
            raise ValueError(f"{run.eval_id} is not among the evals given")
        folder = into / f"eval-{run.eval_id}" / REPLAYED / f"run-{run.index}"
        grading = run._grading if run.no_result else run.grading  # Refuses an ungraded run before any grading.
        copy = Run(run.eval_id, configuration, run.index, run.folder, grading, run.usage, run.seconds, run.error,
                   run.session_id, run.store, run.attempts, run.setup)
        original.append(copy)
        again = Run(run.eval_id, REPLAYED, run.index, folder, grading, run.usage, run.seconds, run.error,
                    run.session_id, None, run.attempts)
        if run.error is None and run.project.is_dir():
            if folder.exists():
                shutil.rmtree(folder)
            shutil.copytree(run.project, folder / PROJECT, symlinks=True)
            note = _apply(fix, (folder / PROJECT).resolve(), box, timeout)
            again.grading = grader.grade(case, (folder / PROJECT).resolve(),
                                         (folder / PROJECT / ANSWER).resolve(), script_timeout=script_timeout)
            if note:
                again.grading = Grading([AssertionResult(r.text, r.passed, f"{r.evidence} ({note})")
                                         for r in again.grading.results], again.grading.usage)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "run.json").write_text(json.dumps(again.to_dict(), indent=2) + "\n", encoding="utf-8")
        (folder / "timing.json").write_text(json.dumps(again.timing(), indent=2) + "\n", encoding="utf-8")
        if again.graded:
            (folder / "grading.json").write_text(json.dumps(again.grading.to_dict(), indent=2) + "\n", encoding="utf-8")
        fixed.append(again)
    result = Benchmark(source.skill, [*fixed, *original], (REPLAYED, configuration))
    into.mkdir(parents=True, exist_ok=True)
    (into / "benchmark.json").write_text(json.dumps(result.to_dict(), indent=2) + "\n", encoding="utf-8")
    (into / "replay.json").write_text(json.dumps({"fix": fix if isinstance(fix, str) else getattr(
        fix, "__name__", "function"), "configuration": configuration, "grader": grader.describe()}, indent=2) + "\n",
        encoding="utf-8")
    return result


def _apply(fix: Fix, project: Path, sandbox: Sandbox, timeout: float) -> str | None:
    """Run the fix on ``project``; a note when it failed (the run is graded as the fix left it)."""
    if callable(fix):
        fix(project)
        return None
    done = run_in_sandbox(["sh", "-c", fix], project, sandbox, timeout=timeout, writable=True)
    if done is None:
        return f"the fix timed out after {timeout:g}s"
    if done.returncode != 0:
        return f"the fix exited with {done.returncode}: {(done.stdout + done.stderr).strip()[-200:]}"
    return None
