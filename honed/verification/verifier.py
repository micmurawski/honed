"""The Verifier: runs a skill's evals with the candidate and with a baseline, grades each run, and compares them.

    verifier = Verifier("claude", sandbox=Docker("honed-agent", env_file="~/.config/honed/claude.env"))
    benchmark = verifier.verify(candidate, Evals.load(".honed/evals/csv-analyzer/evals.json"), runs=3,
                                into=".honed/verify/iteration-1")

Each run is a task run (``run_task``), then graded: it gets a fresh project folder with the eval's files and one
configuration installed, and the agent works in it as its user would (``Runtime.task``) — in the sandbox, since it
runs commands. The folder ``into`` follows the guide:

    eval-<id>/<configuration>/run-<n>/project/   the project after the run (the agent's answer in .verifier/answer.md)
                                     timing.json  {"total_tokens", "duration_ms"}
                                     grading.json {"assertion_results", "summary"}
                                     run.json     the session's ID, where its transcript was kept, the error if any
                                     store/       with keep_sessions: the harness's record of the session
    benchmark.json                                means, standard deviations, the delta, and assertions to look at

A run is finished once its ``run.json`` is written, so a verification can be stopped and resumed (``resume=True``):
the finished runs are kept and the rest are made, a run stopped halfway from scratch. A run the agent finished but
the grader could not (a limit) is only graded again. When a usage, rate or credit limit is hit, no new run starts:
the runs under way finish and ``verify`` raises ``Incomplete``, recording nothing, so running it again later carries
on where it stopped. ``max_runs`` spends a little at a time: at most that many new runs per call.

A configuration's evals (``Evals.benchmark``) compare the candidate with a ``baseline`` configuration instead, as
``with_skill`` and ``baseline``; their summary adds what a benchmark of many assertions per case needs: the
**pooled** pass rate (every assertion of every case in one trial, counted together) and the **all-pass** rate (cases
whose every assertion passed).
"""

from __future__ import annotations

import json
import shutil
import statistics
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from honed.reflection.runtimes import RUNTIMES, ReflectionError, Runtime
from honed.resources.agent import AgentConfig
from honed.sandbox import Sandbox

from .evals import Eval, Evals
from .grading import AgenticGrader, BaseGrader, Grading
from .task import (
    ANSWER,
    BASELINE,
    OLD_SKILL,
    WITH_SKILL,
    WITHOUT_SKILL,
    LimitReached,
    Run,
    check_isolated,
    check_supported,
    finish_run,
    limit_reached,
    load_run,
    run_task,
)

TRANSIENT = ("runtime_failed",)  # A harness that exits without output: a provider or container hiccup, worth a retry.
GRADING_FAILED = "grading "  # A run.json error starts so when only the grader failed. Graded on resume.
GRADING_LIMIT = GRADING_FAILED + "limit"  # The grader hit a usage, rate or credit limit.
TASK_HARNESSES = ("claude", "codex", "pi", "opencode")  # Harnesses that can run a task (``Runtime.task``).


class Incomplete(ValueError):
    """A verification stopped before every run was made: a limit was hit, or ``max_runs`` were made. The finished
    runs are kept in ``folder``; ``verify(..., resume=True)`` into it makes the rest."""

    def __init__(self, folder: Path, done: int, total: int, reason: str):
        self.folder, self.done, self.total, self.reason = folder, done, total, reason
        super().__init__(f"{done} of {total} run(s) done in {folder}: {reason}; run it again to resume")


def _spread(values: list[float]) -> dict[str, float]:
    return {"mean": round(statistics.fmean(values), 4) if values else 0.0,
            "stddev": round(statistics.stdev(values), 4) if len(values) > 1 else 0.0}


@dataclass
class Benchmark:
    """Every run of a verification, and what they add up to."""

    skill: str
    runs: list[Run]
    configurations: tuple[str, str] = (WITH_SKILL, WITHOUT_SKILL)

    def of(self, configuration: str) -> list[Run]:
        return [run for run in self.runs if run.configuration == configuration]

    def scored(self, configuration: str) -> list[Run]:
        """The runs of ``configuration`` that have a result: what its rates and means are over."""
        return [run for run in self.of(configuration) if not run.no_result]

    @property
    def no_result(self) -> dict[str, int]:
        """How many runs of each configuration have no result (``Run.no_result``). Above 0, the configurations may be
        scored on different cases, so their means do not compare safely."""
        return {name: sum(run.no_result for run in self.of(name)) for name in self.configurations}

    def summary(self, configuration: str) -> dict[str, dict[str, float]]:
        """Means and standard deviations over the runs with a result: ``pass_rate`` per run; ``pooled_pass_rate`` and
        ``all_pass_rate`` per trial (the n-th run of every case), so their spread is the spread between trials.
        ``tokens`` is over the runs that reported them; when some did not, its ``unknown`` says how many."""
        runs = self.scored(configuration)
        trials: dict[int, list[Run]] = {}
        for run in runs:
            trials.setdefault(run.index, []).append(run)
        pooled, all_pass = [], []
        for trial in trials.values():
            total = sum(len(run.grading.results) for run in trial)
            pooled.append(sum(run.grading.passed for run in trial) / total if total else 0.0)
            all_pass.append(sum(bool(run.grading.results) and run.grading.passed == len(run.grading.results)
                                for run in trial) / len(trial))
        known = [float(run.tokens) for run in runs if run.tokens is not None]
        tokens = _spread(known) | ({"unknown": len(runs) - len(known)} if len(known) < len(runs) else {})
        return {"pass_rate": _spread([run.grading.pass_rate for run in runs]),
                "pooled_pass_rate": _spread(pooled), "all_pass_rate": _spread(all_pass),
                "time_seconds": _spread([run.seconds for run in runs]),
                "tokens": tokens}

    def per_eval(self, configuration: str) -> dict[str, float]:
        """Each eval's mean pass rate over its runs in ``configuration`` that have a result: where a change helped,
        where it hurt."""
        found: dict[str, list[float]] = {}
        for run in self.scored(configuration):
            found.setdefault(str(run.eval_id), []).append(run.grading.pass_rate)
        return {eval_id: round(statistics.fmean(rates), 4) for eval_id, rates in found.items()}

    @property
    def delta(self) -> dict[str, float]:
        """The candidate's means minus the baseline's: a positive ``pass_rate`` is an improvement."""
        candidate, baseline = (self.summary(name) for name in self.configurations)
        return {key: round(candidate[key]["mean"] - baseline[key]["mean"], 4) for key in candidate}

    def assertions(self) -> dict[str, list[dict[str, Any]]]:
        """Assertions worth a second look, as the guide suggests: ones that pass in every run of both configurations
        (they do not tell the skill apart), that fail in every run (broken, or too hard), and that pass in some runs
        of one configuration and fail in others (flaky)."""
        outcomes: dict[tuple[str, str], dict[str, list[bool]]] = {}
        for run in self.runs:
            if run.no_result:
                continue
            results = run.grading.results  # Read first: an ungraded run is refused, even one that failed.
            if run.error is not None:
                continue  # A run that did not finish says nothing about its assertions.
            for result in results:
                outcomes.setdefault((str(run.eval_id), result.text), {}).setdefault(
                    run.configuration, []).append(result.passed)
        found: dict[str, list[dict[str, Any]]] = {"always_pass": [], "always_fail": [], "flaky": []}
        for (eval_id, text), by_configuration in sorted(outcomes.items()):
            entry = {"eval": eval_id, "text": text,
                     **{name: f"{sum(passes)}/{len(passes)}" for name, passes in by_configuration.items()}}
            every = [passed for passes in by_configuration.values() for passed in passes]
            if len(by_configuration) == 2 and all(every):
                found["always_pass"].append(entry)
            elif len(by_configuration) == 2 and not any(every):
                found["always_fail"].append(entry)
            if any(0 < sum(passes) < len(passes) for passes in by_configuration.values()):
                found["flaky"].append(entry)
        return found

    @classmethod
    def load(cls, folder: str | Path) -> Benchmark:
        """A verification written into ``folder`` before (``benchmark.json`` and each run's files), to reuse its
        runs: their grading, usage, and kept sessions."""
        folder = Path(folder)
        saved = json.loads((folder / "benchmark.json").read_text(encoding="utf-8"))
        configurations = tuple(name for name in saved["run_summary"] if name != "delta")
        # eval-<id>/<configuration>/run-<n>; ids may hold "/".
        runs = [load_run(path) for path in sorted(folder.rglob("run-*/run.json"))]
        return cls(saved["skill_name"], runs, (configurations[0], configurations[1]))

    def to_dict(self) -> dict[str, Any]:
        """``benchmark.json``: the guide's ``run_summary``, plus the assertions to look at and failed runs."""
        return {"skill_name": self.skill,
                "run_summary": {**{name: self.summary(name) for name in self.configurations}, "delta": self.delta},
                "per_eval": {name: self.per_eval(name) for name in self.configurations},
                "assertions": self.assertions(), "no_result": self.no_result,
                "errors": [{"eval": run.eval_id, "configuration": run.configuration, "run": run.index,
                            "error": run.error} for run in self.runs if run.error is not None]}


class Verifier:
    """Runs a skill's evals, grades them, and compares the candidate with a baseline.

    ``harness`` runs the agent under test, and ``grader`` grades the runs: a grader (``ProceduralGrader`` judges with
    direct model calls, cheaply), or a runtime for an ``AgenticGrader``; default: an agentic grader on the same harness
    and model.
    ``sandbox`` is where both run: the agent under test runs commands, so on this machine (no sandbox) it is refused
    unless ``unsafe_host``.
    """

    def __init__(self, harness: str = "claude", *, model: str | None = None, effort: str | None = None,
                 timeout: float = 1800, sandbox: Sandbox | None = None, runtime: Runtime | None = None,
                 grader: Runtime | BaseGrader | None = None, unsafe_host: bool = False):
        if runtime is None:
            if harness not in TASK_HARNESSES:
                raise ValueError(f"no verifier runtime for {harness!r}; available: {', '.join(TASK_HARNESSES)}")
            runtime = RUNTIMES[harness](model=model, effort=effort, timeout=timeout, sandbox=sandbox)
        elif sandbox is not None:
            raise ValueError("give the sandbox to the runtime, not to the verifier")
        self.runtime = runtime
        if grader is None:
            grader = RUNTIMES[runtime.harness](model=runtime.model, effort=runtime.effort, timeout=runtime.timeout,
                                               sandbox=runtime.sandbox)
        self.grader: BaseGrader = grader if isinstance(grader, BaseGrader) else AgenticGrader(grader)
        self.unsafe_host = unsafe_host

    @property
    def harness(self) -> str:
        return self.runtime.harness

    def verify(self, candidate: AgentConfig, evals: Evals, *, into: str | Path, baseline: AgentConfig | None = None,
               runs: int = 1, progress: Callable[[Run], None] | None = None, record: bool = True,
               configurations: tuple[bool, bool] = (True, True), parallel: int = 1, retries: int = 0,
               keep_sessions: bool = False, suite: dict[str, Any] | None = None, resume: bool = False,
               max_runs: int | None = None) -> Benchmark:
        """Run every eval ``runs`` times with ``candidate`` and with the baseline: ``baseline`` (the old skill) if
        given, else ``candidate`` without the skill. ``progress`` is called with each new run; when it raises, no other
        run starts, and the finished ones are kept for ``resume``. A benchmark's evals (``Evals.benchmark``) need
        ``baseline``: the configuration to compare with. Writes each run's files and ``benchmark.json`` into ``into``.

        ``configurations`` says which of the two to run: ``(True, False)`` runs only the candidate, when the
        baseline's runs are known already (its summary is then empty). ``parallel`` runs that many at once.
        A run whose harness failed without output is run again, up to ``retries`` times. ``keep_sessions`` keeps a
        copy of each run's session store (``Run.store``), so the sessions can be indexed and reflected on (only in a
        sandbox: on this machine they are in the user's own store already).

        ``resume`` carries on a verification stopped before (into the same folder, with the same candidate): its
        finished runs are kept, not made again. ``max_runs`` caps the new runs this call makes. When runs are left
        (``max_runs`` made, or a usage limit hit) it raises ``Incomplete`` and records nothing.

        With ``record`` (default) and a candidate read from a workspace, the summary is also committed to the
        workspace's ``verifications.jsonl`` (``honed.verification.record``), where the report finds it; ``suite``
        (``Suite.labels(split)``) records which benchmark split it was, so the report scores it as the loop does."""
        if evals.skill_name is not None and evals.skill_name not in candidate.skills:
            raise ValueError(f"the candidate has no skill {evals.skill_name!r}")
        if evals.skill_name is None and baseline is None and configurations[1]:
            raise ValueError(f"{evals.subject} tests a whole configuration: give the baseline to compare with")
        if runs < 1 or parallel < 1 or retries < 0 or (max_runs is not None and max_runs < 0):
            raise ValueError("runs and parallel must be at least 1, retries and max_runs at least 0")
        check_isolated(self.runtime, self.unsafe_host)
        for case in evals.evals:  # All of them before the first run, so none is spent on a benchmark that cannot end.
            check_supported(case)
        if baseline is None and evals.skill_name is None:  # Only the candidate runs (checked above).
            name, other = BASELINE, candidate
        elif baseline is None:
            name, other = WITHOUT_SKILL, candidate.model_copy(
                update={"skills": {key: value for key, value in candidate.skills.items() if key != evals.skill_name}})
        else:
            name, other = (OLD_SKILL if evals.skill_name else BASELINE), baseline
        folder = Path(into)
        chosen = [pair for pair, wanted in zip(((WITH_SKILL, candidate), (name, other)), configurations, strict=True)
                  if wanted]
        work = [(case, configuration, agent, index) for case in evals.evals for configuration, agent in chosen
                for index in range(1, runs + 1)]
        lock = threading.Lock()
        started = 0  # New runs (not kept ones), against max_runs.
        stopped: list[str] = []  # Why no new run starts: a limit hit, or max_runs made.

        def one(item: tuple[Eval, str, AgentConfig, int]) -> Run | None:
            nonlocal started
            case, configuration, _, index = item
            kept = self._kept(folder / case.name / configuration / f"run-{index}", resume)
            regrade = kept is not None and (not kept.graded or kept.no_result)  # ``_kept`` keeps no other failure.
            if kept is not None and not regrade:
                return kept  # Finished in an earlier call.
            with lock:
                if not stopped and max_runs is not None and started >= max_runs:
                    stopped.append(f"max_runs ({max_runs}) made")
                if stopped:
                    return None
                started += 1
            try:
                if kept is not None:  # The agent's work is there; only its grading is missing.
                    run = self._regrade(case, kept)
                else:
                    run = self._attempts(evals, *item, folder, retries=retries, keep_sessions=keep_sessions)
            except LimitReached as hit:
                with lock:
                    stopped.append(f"a limit was hit ({str(hit)[:200]})")
                return None
            if progress is not None:
                with lock:
                    try:
                        progress(run)
                    except BaseException:  # It asks to stop (a budget is spent): start no other run while it unwinds.
                        stopped.append("progress stopped it")
                        raise
            return run

        if parallel == 1:
            found = [one(item) for item in work]
        else:
            with ThreadPoolExecutor(parallel) as pool:
                found = list(pool.map(one, work))
        done = [run for run in found if run is not None]
        if len(done) < len(work):
            raise Incomplete(folder, len(done), len(work), stopped[0] if stopped else "stopped")
        benchmark = Benchmark(evals.subject, done, (WITH_SKILL, name))
        (folder / "benchmark.json").write_text(json.dumps(benchmark.to_dict(), indent=2) + "\n", encoding="utf-8")
        if record and candidate.workspace is not None:
            from .record import record_verification, verification_record

            sandbox = self.runtime.sandbox
            record_verification(candidate, verification_record(
                benchmark, candidate, baseline, harness=self.harness, model=self.runtime.model,
                sandbox=sandbox.describe(), isolated=sandbox.isolated, runs=runs, grader=self.grader.describe(),
                suite=suite))
        return benchmark

    @staticmethod
    def _kept(run_folder: Path, resume: bool) -> Run | None:
        """The run an earlier call finished in ``run_folder``, to keep (or only grade again). A run it left halfway,
        or one without a result, is removed, to be made again; when only its grading failed, it is kept."""
        if not run_folder.exists():
            return None
        if not resume:
            raise ValueError(f"{run_folder} exists: verify into a new folder for each iteration, or resume")
        meta = run_folder / "run.json"
        if meta.is_file():
            run = load_run(meta)
            if not run.no_result or str(run.error).startswith(GRADING_FAILED):
                return run
        shutil.rmtree(run_folder)
        return None

    def _attempts(self, evals: Evals, case: Eval, configuration: str, agent: AgentConfig, index: int, folder: Path,
                  *, retries: int, keep_sessions: bool) -> Run:
        run_folder = folder / case.name / configuration / f"run-{index}"
        for attempt in range(1, retries + 2):
            run = run_task(evals, case, agent, self.runtime, run_folder, configuration=configuration, index=index,
                           keep_sessions=keep_sessions, unsafe_host=self.unsafe_host, finish=False)
            run.attempts = attempt
            if run.error is None or not run.error.startswith(TRANSIENT) or attempt > retries:
                break
            shutil.rmtree(run_folder)  # A hiccup, not the configuration: run it again from scratch.
        return self._grade(case, run)

    def _regrade(self, case: Eval, run: Run) -> Run:
        """Grade a finished run that has no grading, because its grading failed or it was made without one."""
        if (run.error or "").startswith(GRADING_FAILED):
            run.error = None
        return self._grade(case, run)

    def _grade(self, case: Eval, run: Run) -> Run:
        """Grade a task run and finish it. One that reached its time limit fails every assertion; one without a result
        (``Run.no_result``) gets no grading. A limit the grader hits stops the verification."""
        limit: str | None = None
        if run.error is not None and not run.no_result:
            run.grading = Grading.failed(case, f"the run did not finish ({run.error.split(':')[0]})")
        elif run.error is None:
            try:
                run.grading = self.grader.grade(case, run.project.resolve(), (run.project / ANSWER).resolve())
            except Exception as exc:  # An API client's own errors (a rate limit) are not ReflectionErrors.
                if limit_reached(exc):
                    run.error = limit = f"{GRADING_LIMIT}: {exc}"
                elif isinstance(exc, ReflectionError):
                    run.error = f"{GRADING_FAILED}{exc.code}: {exc}"
                else:
                    raise
        graded = run.folder / "grading.json"
        if run.no_result:
            graded.unlink(missing_ok=True)  # A grading from an earlier try, or an older honed's "all failed".
        else:
            graded.write_text(json.dumps(run.grading.to_dict(), indent=2) + "\n", encoding="utf-8")
        finish_run(run)
        if limit is not None:
            raise LimitReached(limit)
        return run
