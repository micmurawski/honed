"""The Verifier: runs a skill's evals with the candidate and with a baseline, grades each run, and compares them.

    verifier = Verifier("claude", sandbox=Docker("honed-agent", env_file="~/.config/honed/claude.env"))
    benchmark = verifier.verify(candidate, Evals.load(".honed/evals/csv-analyzer/evals.json"), runs=3,
                                into=".honed/verify/iteration-1")

Each run gets a fresh project folder with the eval's files and one configuration installed, and the agent works in it
as its user would (``Runtime.task``) — in the sandbox, since it runs commands. The folder ``into`` follows the guide:

    eval-<id>/<configuration>/run-<n>/outputs/   the project after the run (the agent's answer in .verifier/answer.md)
                                     timing.json  {"total_tokens", "duration_ms"}
                                     grading.json {"assertion_results", "summary"}
    benchmark.json                                means, standard deviations, the delta, and assertions to look at
"""

from __future__ import annotations

import json
import statistics
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from honed.reflection.runtimes import RUNTIMES, ReflectionError, Runtime, Usage
from honed.resources.agent import AgentConfig
from honed.resources.harness import Harness
from honed.sandbox import Sandbox

from .evals import Eval, Evals
from .grading import Grading, grade

WITH_SKILL, WITHOUT_SKILL, OLD_SKILL = "with_skill", "without_skill", "old_skill"
ANSWER = Path(".verifier/answer.md")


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

    def timing(self) -> dict[str, Any]:
        return {"total_tokens": self.usage.total, "duration_ms": round(self.seconds * 1000),
                **({"cost_usd": self.usage.cost} if self.usage.cost is not None else {})}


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
        runs = self.of(configuration)
        return {"pass_rate": _spread([run.grading.pass_rate for run in runs]),
                "time_seconds": _spread([run.seconds for run in runs]),
                "tokens": _spread([float(run.usage.total) for run in runs])}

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

    def to_dict(self) -> dict[str, Any]:
        """``benchmark.json``: the guide's ``run_summary``, plus the assertions to look at and failed runs."""
        return {"skill_name": self.skill,
                "run_summary": {**{name: self.summary(name) for name in self.configurations}, "delta": self.delta},
                "assertions": self.assertions(),
                "errors": [{"eval": run.eval_id, "configuration": run.configuration, "run": run.index,
                            "error": run.error} for run in self.runs if run.error is not None]}


class Verifier:
    """Runs a skill's evals, grades them, and compares the candidate with a baseline.

    ``harness`` runs the agent under test, and ``grader`` (default: the same harness and model) grades the runs.
    ``sandbox`` is where both run: the agent under test runs commands, so on this machine (no sandbox) it is refused
    unless ``unsafe_host``.
    """

    def __init__(self, harness: str = "claude", *, model: str | None = None, effort: str | None = None,
                 timeout: float = 1800, sandbox: Sandbox | None = None, runtime: Runtime | None = None,
                 grader: Runtime | None = None, unsafe_host: bool = False):
        if runtime is None:
            if harness not in ("claude", "codex"):
                raise ValueError(f"no verifier runtime for {harness!r}; available: claude, codex")
            runtime = RUNTIMES[harness](model=model, effort=effort, timeout=timeout, sandbox=sandbox)
        elif sandbox is not None:
            raise ValueError("give the sandbox to the runtime, not to the verifier")
        self.runtime = runtime
        self.grader = grader or RUNTIMES[runtime.harness](model=runtime.model, effort=runtime.effort,
                                                           timeout=runtime.timeout, sandbox=runtime.sandbox)
        self.unsafe_host = unsafe_host

    @property
    def harness(self) -> str:
        return self.runtime.harness

    def verify(self, candidate: AgentConfig, evals: Evals, *, into: str | Path, baseline: AgentConfig | None = None,
               runs: int = 1, progress: Callable[[Run], None] | None = None, record: bool = True) -> Benchmark:
        """Run every eval ``runs`` times with ``candidate`` and with the baseline: ``baseline`` (the old skill) if
        given, else ``candidate`` without the skill. Writes each run's files and ``benchmark.json`` into ``into``.

        With ``record`` (default) and a candidate read from a workspace, the summary is also committed to the
        workspace's ``verifications.jsonl`` (``honed.verification.record``), where the report finds it."""
        if evals.skill_name not in candidate.skills:
            raise ValueError(f"the candidate has no skill {evals.skill_name!r}")
        if runs < 1:
            raise ValueError("runs must be at least 1")
        if not self.runtime.sandbox.isolated and not self.unsafe_host:
            raise ReflectionError("sandbox", "the agent under test runs commands: give the verifier a sandbox, or "
                                             "pass unsafe_host=True to run it on this machine")
        if baseline is None:
            name, other = WITHOUT_SKILL, candidate.model_copy(
                update={"skills": {key: value for key, value in candidate.skills.items() if key != evals.skill_name}})
        else:
            name, other = OLD_SKILL, baseline
        folder = Path(into)
        done: list[Run] = []
        for case in evals.evals:
            for configuration, agent in ((WITH_SKILL, candidate), (name, other)):
                for index in range(1, runs + 1):
                    run = self._run(evals, case, configuration, agent, index, folder)
                    done.append(run)
                    if progress is not None:
                        progress(run)
        benchmark = Benchmark(evals.skill_name, done, (WITH_SKILL, name))
        (folder / "benchmark.json").write_text(json.dumps(benchmark.to_dict(), indent=2) + "\n", encoding="utf-8")
        if record and candidate.workspace is not None:
            from .record import record_verification, verification_record

            sandbox = self.runtime.sandbox
            record_verification(candidate, verification_record(
                benchmark, candidate, baseline, harness=self.harness, model=self.runtime.model,
                sandbox=sandbox.describe(), isolated=sandbox.isolated, runs=runs))
        return benchmark

    def _run(self, evals: Evals, case: Eval, configuration: str, agent: AgentConfig, index: int,
             folder: Path) -> Run:
        run_folder = folder / case.name / configuration / f"run-{index}"
        project = run_folder / "outputs"
        if run_folder.exists():
            raise ValueError(f"{run_folder} exists: verify into a new folder for each iteration")
        project.mkdir(parents=True)
        evals.copy_files(case, project)
        agent.install(cast(Harness, self.harness), project)
        run = Run(case.id, configuration, index, run_folder, Grading.failed(case, "the run did not finish"))
        try:
            task = self.runtime.task(project.resolve(), case.prompt, unsafe_host=self.unsafe_host)
        except ReflectionError as exc:
            run.error = f"{exc.code}: {exc}"
            run.grading = Grading.failed(case, f"the run did not finish ({exc.code})")
        else:
            run.usage, run.seconds = task.usage, task.seconds
            answer = project / ANSWER
            answer.parent.mkdir(parents=True, exist_ok=True)
            answer.write_text(task.answer, encoding="utf-8")
            try:
                run.grading = grade(case, project.resolve(), (project / ANSWER).resolve(), self.grader)
            except ReflectionError as exc:
                run.error = f"grading {exc.code}: {exc}"
        (run_folder / "timing.json").write_text(json.dumps(run.timing(), indent=2) + "\n", encoding="utf-8")
        (run_folder / "grading.json").write_text(json.dumps(run.grading.to_dict(), indent=2) + "\n",
                                                 encoding="utf-8")
        return run
