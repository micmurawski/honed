"""A task run: one case, one configuration, the agent once, and what it left. It knows nothing about grading.

    run = run_task(evals, case, agent, runtime, into, setup=setup)

The folder ``into`` gets:

    project/     the project after the run (the agent's answer in .verifier/answer.md)
    timing.json  {"total_tokens", "duration_ms"}
    store/       with keep_sessions: the harness's record of the session
    index/       with learning_index: the session index that holds the agent's reflections, if it made any
    run.json     the session's ID, where its transcript was kept, the error if any, and the setup record when given

``run.json`` is written last: a run without it is not finished. The Verifier writes it after grading instead
(``finish=False``), and adds ``grading.json``. A run without a grading is not a failed one: reading ``Run.grading``
raises ``Ungraded``.
"""

from __future__ import annotations

import json
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, cast

from honed.reflection.runtimes import ReflectionError, Runtime, Usage
from honed.resources.agent import AgentConfig
from honed.resources.harness import Harness
from honed.sessions.sessions import INDEX_VARIABLE
from honed.sessions.stores import store_folders

from .evals import Eval, Evals
from .grading import AssertionResult, Grading
from .setup import SetupRecord

WITH_SKILL, WITHOUT_SKILL, OLD_SKILL, BASELINE = "with_skill", "without_skill", "old_skill", "baseline"
ANSWER = Path(".verifier/answer.md")
# What a provider says when the account cannot go on for now: a usage or rate limit, no credit left, overloaded.
LIMIT_SIGNS = ("usage limit", "rate limit", "rate_limit", "hit your limit", "hour limit", "weekly limit",
               "credit balance", "insufficient_quota", "quota exceeded", "overloaded")
# The run's project folder. The agent works in it, so its name must not read like a place to put files: a task asking
# for `output/` was answered in a folder named `outputs`, the agent taking that for the folder asked for.
PROJECT = "project"
# Where each harness keeps its record, in the run's home. OpenCode keeps a database: its runs' sessions are not kept.
HARNESS_DIRS = {"claude": ".claude", "codex": ".codex", "pi": ".pi/agent"}
TIME_LIMIT = "timeout:"  # How the error of a run that reached its time limit starts: that is a result, a failure.
LEARNING_INDEX = Path(".honed/learning.sqlite")  # In the run's home, with learning_index.


class Ungraded(ValueError):
    """A run has no grading, and what was asked of it needs one."""


class LimitReached(Exception):
    """A usage, rate or credit limit stopped a run: it is not finished, and no other run should start for now."""


@dataclass
class Run:
    """One run of one eval in one configuration."""

    eval_id: int | str
    configuration: str
    index: int
    folder: Path
    _grading: Grading | None = None  # None: not graded. Read it as ``grading``.
    usage: Usage = field(default_factory=Usage)
    seconds: float = 0.0
    error: str | None = None
    session_id: str | None = None
    store: Path | None = None  # A copy of the harness's session store, with keep_sessions.
    attempts: int = 1
    setup: SetupRecord | None = None  # What the run was made with, when it was recorded.

    @property
    def graded(self) -> bool:
        return self._grading is not None

    @property
    def no_result(self) -> bool:
        """Whether an error kept the run from showing what its configuration does: the harness, the sandbox, the
        provider or the grader failed. A run that reached its time limit has a result: it failed."""
        return self.error is not None and not self.error.startswith(TIME_LIMIT)

    @property
    def tokens(self) -> int | None:
        """The tokens the agent used, or None when they are not known: a run stopped by its time limit or by an error
        reports none, though it used some."""
        return self.usage.total or None

    @property
    def grading(self) -> Grading:
        if self._grading is None:
            raise Ungraded(f"run {self.index} of {self.eval_id} ({self.configuration}) in {self.folder} "
                           "has no grading")
        return self._grading

    @grading.setter
    def grading(self, grading: Grading) -> None:
        self._grading = grading

    @property
    def project(self) -> Path:
        older = self.folder / "outputs"  # Runs verified before the folder was renamed.
        return older if older.is_dir() and not (self.folder / PROJECT).exists() else self.folder / PROJECT

    def to_dict(self) -> dict[str, Any]:
        """``run.json``."""
        return {"eval": self.eval_id, "configuration": self.configuration, "run": self.index,
                "session_id": self.session_id, "store": str(self.store) if self.store else None,
                "attempts": self.attempts, "error": self.error,
                **({"setup": self.setup.to_dict()} if self.setup is not None else {})}

    def timing(self) -> dict[str, Any]:
        return {"total_tokens": self.usage.total, "duration_ms": round(self.seconds * 1000),
                **({"cost_usd": self.usage.cost} if self.usage.cost is not None else {})}


def limit_reached(error: BaseException) -> bool:
    """Whether ``error`` says the account hit a usage, rate or credit limit (not that the configuration failed)."""
    if isinstance(error, ReflectionError) and error.code == "limit":
        return True
    if getattr(error, "status_code", None) in (429, 529):  # The Anthropic SDK's rate-limit and overloaded errors.
        return True
    text = str(error).lower()
    return any(sign in text for sign in LIMIT_SIGNS)


def check_isolated(runtime: Runtime, unsafe_host: bool) -> None:
    """Refuse to run an agent under test on this machine, unless ``unsafe_host``."""
    if not runtime.sandbox.isolated and not unsafe_host:
        raise ReflectionError("sandbox", "the agent under test runs commands: give its runtime a sandbox, or pass "
                                         "unsafe_host=True to run it on this machine")


def check_supported(case: Eval) -> None:
    """Refuse a case that cannot run (``Eval.unsupported``), by name."""
    if case.unsupported is not None:
        raise ValueError(f"{case.id} cannot run: {case.unsupported}")


def run_task(evals: Evals, case: Eval, agent: AgentConfig, runtime: Runtime, into: Path, *,
             configuration: str = WITH_SKILL, index: int = 1, setup: SetupRecord | None = None,
             keep_sessions: bool = False, unsafe_host: bool = False, prepare: Callable[[Path], None] | None = None,
             variables: Mapping[str, str] | None = None, finish: bool = True, learning_index: bool = False) -> Run:
    """Run ``case`` (one of ``evals``) once with ``agent`` installed in a fresh project, and keep what it left in
    ``into``. The run has no grading.

    ``prepare`` is called with the project once the configuration is installed. ``variables`` are added to the
    case's, and may use ``{project}`` as they do. ``configuration`` and ``index`` are the run's labels, and ``setup``
    is kept in its ``run.json``. ``keep_sessions`` keeps a copy of the session's store (only in a sandbox: on this
    machine it is in the user's own store already). With ``finish=False`` the caller writes ``run.json``
    (``finish_run``). ``learning_index`` gives the agent's reflections a session index of the run's own
    (``HONED_INDEX``), in a home the run gets even outside a sandbox, and keeps it as ``index/learning.sqlite``.

    A run that failed (a time limit, a harness error) is finished, with its ``error``. A usage, rate or credit limit
    raises ``LimitReached`` and leaves the run unfinished. A case that cannot run (``Eval.unsupported``) raises
    ``ValueError`` before anything is written."""
    check_isolated(runtime, unsafe_host)
    check_supported(case)
    project = into / PROJECT
    project.mkdir(parents=True)
    evals.copy_files(case, project)
    for name in case.folders:
        (project / name).mkdir(parents=True, exist_ok=True)
    agent.install(cast(Harness, runtime.harness), project)
    if prepare is not None:
        prepare(project)
    run = Run(case.id, configuration, index, into, setup=setup)
    home = into / "home" if learning_index or (keep_sessions and runtime.sandbox.isolated) else None
    if home is not None:
        home.mkdir()
    own = {INDEX_VARIABLE: str(home.resolve() / LEARNING_INDEX)} if home is not None and learning_index else {}
    case = case.model_copy(update={"variables": {**case.variables, **(variables or {}), **own}})
    # Only when there are variables: a runtime written before ``env`` does not take it.
    extra: dict[str, Any] = {"env": case.environment(project)} if case.variables else {}
    try:
        task = runtime.task(project.resolve(), case.prompt, home=home.resolve() if home else None,
                            unsafe_host=unsafe_host, **extra)
    except ReflectionError as exc:
        if limit_reached(exc):  # Not the configuration's doing: left without run.json, to be made again.
            if home is not None:
                shutil.rmtree(home, ignore_errors=True)
            raise LimitReached(str(exc)) from exc
        run.error = f"{exc.code}: {exc}"
    else:
        run.usage, run.seconds, run.session_id = task.usage, task.seconds, task.session_id
        answer = project / ANSWER
        answer.parent.mkdir(parents=True, exist_ok=True)
        answer.write_text(task.answer, encoding="utf-8")
    if home is not None:  # Keep the harness's record of the session, not the home (it may hold credentials).
        if keep_sessions:
            run.store = _keep_store(runtime.harness, project.resolve(), home, into / "store")
        if learning_index:
            _keep_index(home, into / "index")
        shutil.rmtree(home, ignore_errors=True)
    (into / "timing.json").write_text(json.dumps(run.timing(), indent=2) + "\n", encoding="utf-8")
    if finish:
        finish_run(run)
    return run


def finish_run(run: Run) -> None:
    """Write ``run.json``, which marks the run finished."""
    (run.folder / "run.json").write_text(json.dumps(run.to_dict(), indent=2) + "\n", encoding="utf-8")


def load_run(path: Path) -> Run:
    """The finished run whose ``run.json`` is ``path``, with its grading if it has one."""
    meta = json.loads(path.read_text(encoding="utf-8"))
    timing = json.loads((path.parent / "timing.json").read_text(encoding="utf-8"))
    judged = None
    if (path.parent / "grading.json").is_file():
        grading = json.loads((path.parent / "grading.json").read_text(encoding="utf-8"))
        judged = Grading([AssertionResult(r["text"], r["passed"], r["evidence"]) for r in grading["assertion_results"]],
                         Usage.from_dict(grading.get("grader_usage")))
    usage = Usage(input=timing.get("total_tokens", 0), cost=timing.get("cost_usd"))
    store = Path(meta["store"]) if meta.get("store") else None
    setup = SetupRecord.from_dict(meta["setup"]) if meta.get("setup") else None
    return Run(meta["eval"], meta["configuration"], meta["run"], path.parent, judged, usage,
               timing.get("duration_ms", 0) / 1000, meta.get("error"), meta.get("session_id"), store,
               meta.get("attempts", 1), setup)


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


def _keep_index(home: Path, into: Path) -> None:
    """Move the run's session index from ``home`` into ``into``, with the files SQLite keeps beside it: they hold the
    last writes of an agent that was stopped."""
    index = home / LEARNING_INDEX
    for found in sorted(index.parent.glob(f"{index.name}*")):
        into.mkdir(exist_ok=True)
        found.replace(into / found.name)
