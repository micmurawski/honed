"""The Verifier: runs a skill's evals with the candidate and with a baseline, grades each run, and compares them.

    verifier = Verifier("claude", sandbox=Docker("honed-agent", env_file="~/.config/honed/claude.env"))
    benchmark = verifier.verify(candidate, Evals.load(".honed/evals/csv-analyzer/evals.json"), runs=3,
                                into=".honed/verify/iteration-1")

Each run gets a fresh project folder with the eval's files and one configuration installed, and the agent works in it
as its user would (``Runtime.task``) — in the sandbox, since it runs commands. The folder ``into`` follows the guide:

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
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from honed.reflection.runtimes import RUNTIMES, ReflectionError, Runtime, Usage
from honed.resources.agent import AgentConfig
from honed.resources.harness import Harness
from honed.sandbox import Sandbox
from honed.sessions.stores import store_folders

from .evals import Eval, Evals
from .grading import AgenticGrader, AssertionResult, BaseGrader, Grading

WITH_SKILL, WITHOUT_SKILL, OLD_SKILL, BASELINE = "with_skill", "without_skill", "old_skill", "baseline"
ANSWER = Path(".verifier/answer.md")
TRANSIENT = ("runtime_failed",)  # A harness that exits without output: a provider or container hiccup, worth a retry.
# What a provider says when the account cannot go on for now: a usage or rate limit, no credit left, overloaded.
LIMIT_SIGNS = ("usage limit", "rate limit", "rate_limit", "hit your limit", "credit balance",
               "insufficient_quota", "quota exceeded", "overloaded")
GRADING_LIMIT = "grading limit"  # A run.json error: the agent finished, the grader hit a limit. Graded on resume.
# The run's project folder. The agent works in it, so its name must not read like a place to put files: a task asking
# for `output/` was answered in a folder named `outputs`, the agent taking that for the folder asked for.
PROJECT = "project"
# Where each harness keeps its record, in the run's home. OpenCode keeps a database: its runs' sessions are not kept.
HARNESS_DIRS = {"claude": ".claude", "codex": ".codex", "pi": ".pi/agent"}
TASK_HARNESSES = ("claude", "codex", "pi", "opencode")  # Harnesses that can run a task (``Runtime.task``).


@dataclass
class Run:
    """One run of one eval in one configuration."""

    eval_id: int | str
    configuration: str
    index: int
    folder: Path
    grading: Grading
    usage: Usage = field(default_factory=Usage)
    seconds: float = 0.0
    error: str | None = None
    session_id: str | None = None
    store: Path | None = None  # A copy of the harness's session store, with keep_sessions.
    attempts: int = 1

    @property
    def project(self) -> Path:
        older = self.folder / "outputs"  # Runs verified before the folder was renamed.
        return older if older.is_dir() and not (self.folder / PROJECT).exists() else self.folder / PROJECT

    def to_dict(self) -> dict[str, Any]:
        """``run.json``."""
        return {"eval": self.eval_id, "configuration": self.configuration, "run": self.index,
                "session_id": self.session_id, "store": str(self.store) if self.store else None,
                "attempts": self.attempts, "error": self.error}

    def timing(self) -> dict[str, Any]:
        return {"total_tokens": self.usage.total, "duration_ms": round(self.seconds * 1000),
                **({"cost_usd": self.usage.cost} if self.usage.cost is not None else {})}


class Incomplete(ValueError):
    """A verification stopped before every run was made: a limit was hit, or ``max_runs`` were made. The finished
    runs are kept in ``folder``; ``verify(..., resume=True)`` into it makes the rest."""

    def __init__(self, folder: Path, done: int, total: int, reason: str):
        self.folder, self.done, self.total, self.reason = folder, done, total, reason
        super().__init__(f"{done} of {total} run(s) done in {folder}: {reason}; run it again to resume")


class _LimitHit(Exception):
    """A run stopped by a limit: the verification starts no new run."""


def limit_reached(error: BaseException) -> bool:
    """Whether ``error`` says the account hit a usage, rate or credit limit (not that the configuration failed)."""
    if isinstance(error, ReflectionError) and error.code == "limit":
        return True
    if getattr(error, "status_code", None) in (429, 529):  # The Anthropic SDK's rate-limit and overloaded errors.
        return True
    text = str(error).lower()
    return any(sign in text for sign in LIMIT_SIGNS)


def _load_run(path: Path) -> Run:
    """The finished run whose ``run.json`` is ``path``."""
    meta = json.loads(path.read_text(encoding="utf-8"))
    grading = json.loads((path.parent / "grading.json").read_text(encoding="utf-8"))
    timing = json.loads((path.parent / "timing.json").read_text(encoding="utf-8"))
    results = [AssertionResult(r["text"], r["passed"], r["evidence"]) for r in grading["assertion_results"]]
    usage = Usage(input=timing.get("total_tokens", 0), cost=timing.get("cost_usd"))
    store = Path(meta["store"]) if meta.get("store") else None
    judged = Grading(results, Usage.from_dict(grading.get("grader_usage")))
    return Run(meta["eval"], meta["configuration"], meta["run"], path.parent, judged, usage,
               timing.get("duration_ms", 0) / 1000, meta.get("error"), meta.get("session_id"), store,
               meta.get("attempts", 1))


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

    def summary(self, configuration: str) -> dict[str, dict[str, float]]:
        """Means and standard deviations over the runs: ``pass_rate`` per run; ``pooled_pass_rate`` and
        ``all_pass_rate`` per trial (the n-th run of every case), so their spread is the spread between trials."""
        runs = self.of(configuration)
        trials: dict[int, list[Run]] = {}
        for run in runs:
            trials.setdefault(run.index, []).append(run)
        pooled, all_pass = [], []
        for trial in trials.values():
            total = sum(len(run.grading.results) for run in trial)
            pooled.append(sum(run.grading.passed for run in trial) / total if total else 0.0)
            all_pass.append(sum(bool(run.grading.results) and run.grading.passed == len(run.grading.results)
                                for run in trial) / len(trial))
        return {"pass_rate": _spread([run.grading.pass_rate for run in runs]),
                "pooled_pass_rate": _spread(pooled), "all_pass_rate": _spread(all_pass),
                "time_seconds": _spread([run.seconds for run in runs]),
                "tokens": _spread([float(run.usage.total) for run in runs])}

    def per_eval(self, configuration: str) -> dict[str, float]:
        """Each eval's mean pass rate over its runs in ``configuration``: where a change helped, where it hurt."""
        found: dict[str, list[float]] = {}
        for run in self.of(configuration):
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
            if run.error is not None:
                continue  # A run that did not finish says nothing about its assertions.
            for result in run.grading.results:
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
        runs = [_load_run(path) for path in sorted(folder.rglob("run-*/run.json"))]
        return cls(saved["skill_name"], runs, (configurations[0], configurations[1]))

    def to_dict(self) -> dict[str, Any]:
        """``benchmark.json``: the guide's ``run_summary``, plus the assertions to look at and failed runs."""
        return {"skill_name": self.skill,
                "run_summary": {**{name: self.summary(name) for name in self.configurations}, "delta": self.delta},
                "per_eval": {name: self.per_eval(name) for name in self.configurations},
                "assertions": self.assertions(),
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
        given, else ``candidate`` without the skill. A benchmark's evals (``Evals.benchmark``) need ``baseline``: the
        configuration to compare with. Writes each run's files and ``benchmark.json`` into ``into``.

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
        if not self.runtime.sandbox.isolated and not self.unsafe_host:
            raise ReflectionError("sandbox", "the agent under test runs commands: give the verifier a sandbox, or "
                                             "pass unsafe_host=True to run it on this machine")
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
            regrade = kept is not None and (kept.error or "").startswith(GRADING_LIMIT)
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
            except _LimitHit as hit:
                with lock:
                    stopped.append(f"a limit was hit ({str(hit)[:200]})")
                return None
            if progress is not None:
                with lock:
                    progress(run)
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
        or one that failed on a hiccup, is removed, to be made again."""
        if not run_folder.exists():
            return None
        if not resume:
            raise ValueError(f"{run_folder} exists: verify into a new folder for each iteration, or resume")
        meta = run_folder / "run.json"
        if meta.is_file():
            run = _load_run(meta)
            if run.error is None or not run.error.startswith(TRANSIENT):
                return run
        shutil.rmtree(run_folder)
        return None

    def _attempts(self, evals: Evals, case: Eval, configuration: str, agent: AgentConfig, index: int, folder: Path,
                  *, retries: int, keep_sessions: bool) -> Run:
        run_folder = folder / case.name / configuration / f"run-{index}"
        for attempt in range(1, retries + 2):
            run = self._run(evals, case, configuration, agent, index, run_folder, keep_sessions=keep_sessions)
            run.attempts = attempt
            if run.error is None or not run.error.startswith(TRANSIENT) or attempt > retries:
                break
            shutil.rmtree(run_folder)  # A hiccup, not the configuration: run it again from scratch.
        return self._finish(run)

    @staticmethod
    def _finish(run: Run) -> Run:
        """Write ``run.json``, which marks the run finished; a grading stopped by a limit stops the verification."""
        (run.folder / "run.json").write_text(json.dumps(run.to_dict(), indent=2) + "\n", encoding="utf-8")
        if run.error is not None and run.error.startswith(GRADING_LIMIT):
            raise _LimitHit(run.error)
        return run

    def _regrade(self, case: Eval, run: Run) -> Run:
        """Grade again a run the agent finished and a limit kept from being graded."""
        run.error = None
        self._grade(run, case, run.project)
        (run.folder / "grading.json").write_text(json.dumps(run.grading.to_dict(), indent=2) + "\n",
                                                 encoding="utf-8")
        return self._finish(run)

    def _grade(self, run: Run, case: Eval, project: Path) -> None:
        try:
            run.grading = self.grader.grade(case, project.resolve(), (project / ANSWER).resolve())
        except Exception as exc:  # An API client's own errors (a rate limit) are not ReflectionErrors.
            if limit_reached(exc):
                run.error = f"{GRADING_LIMIT}: {exc}"
                run.grading = Grading.failed(case, "not graded yet: a limit was hit")
            elif isinstance(exc, ReflectionError):
                run.error = f"grading {exc.code}: {exc}"
            else:
                raise

    def _run(self, evals: Evals, case: Eval, configuration: str, agent: AgentConfig, index: int,
             run_folder: Path, *, keep_sessions: bool = False) -> Run:
        project = run_folder / PROJECT
        project.mkdir(parents=True)
        evals.copy_files(case, project)
        for name in case.folders:
            (project / name).mkdir(parents=True, exist_ok=True)
        agent.install(cast(Harness, self.harness), project)
        run = Run(case.id, configuration, index, run_folder, Grading.failed(case, "the run did not finish"))
        keep = keep_sessions and self.runtime.sandbox.isolated
        home = run_folder / "home" if keep else None
        if home is not None:
            home.mkdir()
        # Only when the case has variables: a runtime written before ``env`` does not take it.
        extra: dict[str, Any] = {"env": case.environment(project)} if case.variables else {}
        try:
            task = self.runtime.task(project.resolve(), case.prompt, home=home.resolve() if home else None,
                                     unsafe_host=self.unsafe_host, **extra)
        except ReflectionError as exc:
            if limit_reached(exc):  # Not the configuration's doing: left without run.json, made again on resume.
                if home is not None:
                    shutil.rmtree(home, ignore_errors=True)
                raise _LimitHit(str(exc)) from exc
            run.error = f"{exc.code}: {exc}"
            run.grading = Grading.failed(case, f"the run did not finish ({exc.code})")
        else:
            run.usage, run.seconds, run.session_id = task.usage, task.seconds, task.session_id
            answer = project / ANSWER
            answer.parent.mkdir(parents=True, exist_ok=True)
            answer.write_text(task.answer, encoding="utf-8")
            self._grade(run, case, project)
        if home is not None:  # Keep the harness's record of the session, not the home (it may hold credentials).
            run.store = _keep_store(self.harness, project.resolve(), home, run_folder / "store")
            shutil.rmtree(home, ignore_errors=True)
        (run_folder / "timing.json").write_text(json.dumps(run.timing(), indent=2) + "\n", encoding="utf-8")
        (run_folder / "grading.json").write_text(json.dumps(run.grading.to_dict(), indent=2) + "\n",
                                                 encoding="utf-8")
        return run


def _keep_store(harness: str, project: Path, home: Path, into: Path) -> Path | None:
    """Copy the sessions ``harness`` recorded for ``project`` under ``home`` into ``into``, in the store's layout, so
    ``Sessions.add_harness_store(harness, project, home=into)`` finds them. None when there were none."""
    if harness not in HARNESS_DIRS:
        return None
    root = home / HARNESS_DIRS[harness]
    folders = store_folders(harness, project, home=root) if root.is_dir() else []
    for found in folders:
        shutil.copytree(found, into / found.relative_to(root), dirs_exist_ok=True)
    return into if folders else None
