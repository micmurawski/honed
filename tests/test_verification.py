"""Verification without model calls: a scripted agent works in each run's project, and a scripted grader calls the
real ``submit_grading`` tool."""

import json
import subprocess
import urllib.request
import zipfile
from contextlib import contextmanager
from pathlib import Path

import pytest

from honed.reflection import Conversation, ReflectionError, Runtime, TaskRun, Usage, runtimes
from honed.reflection.runtimes import ClaudeRuntime, CodexRuntime
from honed.sandbox import Docker, Host
from honed.verification import (
    GRADING_TOOL,
    OLD_SKILL,
    WITH_SKILL,
    WITHOUT_SKILL,
    AssertionResult,
    BaseGrader,
    Benchmark,
    Eval,
    Evals,
    Grading,
    GradingSubmission,
    Incomplete,
    Verifier,
    grading,
    limit_reached,
    run_script,
)

CHART = "The output includes a chart"
TITLE = "The chart has a title"


def write_evals(folder: Path, cases: list[dict]) -> Path:
    (folder / "evals" / "files").mkdir(parents=True)
    (folder / "evals" / "files" / "sales.csv").write_text("month,total\njan,3\n")
    path = folder / "evals" / "evals.json"
    path.write_text(json.dumps({"skill_name": "retry", "evals": cases}))
    return path


CASES = [{"id": 1, "prompt": "Chart the sales in evals/files/sales.csv", "files": ["evals/files/sales.csv"],
          "assertions": [CHART, TITLE, {"script": "test -f evals/files/sales.csv"}]}]


class Agent(Runtime):
    """Makes a chart only when the skill is installed; its title comes and goes from run to run."""

    harness = "claude"

    def __init__(self, fail_on: int | None = None, error: Exception | None = None):
        super().__init__()
        self.calls = 0
        self.fail_on = fail_on
        self.error = error or ReflectionError("timeout", "did not finish")

    def conversation(self, *args, **kwargs):
        raise NotImplementedError

    def task(self, project, prompt, *, home=None, unsafe_host=False):
        self.calls += 1
        if self.calls == self.fail_on:
            raise self.error
        if (project / ".claude" / "skills" / "retry" / "SKILL.md").is_file():
            (project / "chart.txt").write_text("title: Sales\n" if self.calls % 2 else "no title\n")
        return TaskRun("Done.", Usage(input=100 * self.calls, output=10), 2.0 + self.calls, f"s{self.calls}")


def call_tool(url, results):
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": GRADING_TOOL, "arguments": {"results": results}}}
    request = urllib.request.Request(url, json.dumps(body).encode(), {
        "Content-Type": "application/json", "Accept": "application/json, text/event-stream"})
    with urllib.request.urlopen(request) as response:
        return json.loads(response.read())["result"]


class Grader(Runtime):
    """Reads the project and grades it; its first submission leaves an assertion out, to be told and fix it."""

    harness = "claude"

    def __init__(self):
        super().__init__()
        self.replies: list[dict] = []
        self.prompts: list[str] = []

    @contextmanager
    def conversation(self, workspace, tool, *, fork=None, edit=False, home=None):
        grader = self

        class Talk(Conversation):
            def send(self, message):
                grader.prompts.append(message)
                assert "Done." == (workspace / ".verifier" / "answer.md").read_text()
                chart = workspace / "chart.txt"
                results = [{"text": CHART, "passed": chart.is_file(), "evidence": "chart.txt" if chart.is_file()
                            else "no chart.txt"},
                           {"text": TITLE, "passed": chart.is_file() and "title:" in chart.read_text(),
                            "evidence": "the first line of chart.txt"}]
                grader.replies.append(call_tool(tool.url, results[:1]))
                grader.replies.append(call_tool(tool.url, results))
                self.usage += Usage(input=5)
                return "graded"

        yield Talk()


def test_evals_load_in_the_guides_format(tmp_path):
    evals = Evals.load(write_evals(tmp_path, CASES))
    case = evals.evals[0]
    assert [a.text for a in case.assertions] == [CHART, TITLE, "`test -f evals/files/sales.csv` succeeds"]
    assert case.assertions[2].script == "test -f evals/files/sales.csv"
    project = tmp_path / "project"
    evals.copy_files(case, project)
    assert (project / "evals" / "files" / "sales.csv").read_text().startswith("month")
    with pytest.raises(ValueError, match="file not found"):
        Evals.load(write_evals(tmp_path / "missing", [{**CASES[0], "files": ["nope.csv"]}]))
    with pytest.raises(ValueError, match="outside"):
        Evals.load(write_evals(tmp_path / "escape", [{**CASES[0], "files": ["../../etc/passwd"]}]))
    with pytest.raises(ValueError, match="unique"):
        Evals.model_validate({"skill_name": "s", "evals": [{"id": 1, "prompt": "a"}, {"id": 1, "prompt": "b"}]})


def test_a_grading_answers_every_assertion_once_with_evidence():
    submission = GradingSubmission(Evals.model_validate(
        {"skill_name": "s", "evals": [{"id": 1, "prompt": "p", "assertions": [CHART, TITLE]}]}).evals[0].assertions)
    with pytest.raises(ValueError) as error:
        submission.submit([{"text": CHART, "passed": True, "evidence": " "},
                           {"text": CHART, "passed": "yes", "evidence": "x"},
                           {"text": "Something else", "passed": False, "evidence": "x"}])
    message = str(error.value)
    assert "evidence" in message and "twice" in message and "must be true or false" in message
    assert "not an assertion asked" in message and f"missing: {TITLE!r}" in message
    assert submission.results is None
    assert "1 of 2" in submission.submit([{"text": TITLE, "passed": False, "evidence": "none"},
                                          {"text": CHART, "passed": True, "evidence": "chart.txt"}])
    assert [result.text for result in submission.results] == [CHART, TITLE]  # In the order asked.


def test_the_verifier_compares_the_candidate_with_and_without_the_skill(agent, tmp_path):
    evals = Evals.load(write_evals(tmp_path / "skill", CASES))
    grader = Grader()
    verifier = Verifier(runtime=Agent(), grader=grader, unsafe_host=True)
    benchmark = verifier.verify(agent, evals, runs=2, into=tmp_path / "iteration-1")
    assert [(run.configuration, run.index) for run in benchmark.runs] == [
        (WITH_SKILL, 1), (WITH_SKILL, 2), (WITHOUT_SKILL, 1), (WITHOUT_SKILL, 2)]
    assert grader.replies[0]["isError"] and "missing" in grader.replies[0]["content"][0]["text"]
    assert "Chart the sales" in grader.prompts[0] and "`test -f" not in grader.prompts[0]  # Scripts are not asked.
    run = tmp_path / "iteration-1" / "eval-1" / "with_skill" / "run-1"
    assert (run / "project" / ".claude" / "skills" / "retry" / "SKILL.md").is_file()
    assert not (tmp_path / "iteration-1" / "eval-1" / "without_skill" / "run-1" / "project" / ".claude" / "skills"
                / "retry").exists()
    assert json.loads((run / "timing.json").read_text()) == {"total_tokens": 110, "duration_ms": 3000}
    grading = json.loads((run / "grading.json").read_text())
    assert grading["summary"] == {"passed": 3, "failed": 0, "total": 3, "pass_rate": 1.0}
    assert grading["assertion_results"][2]["evidence"] == "exit code 0"
    saved = json.loads((tmp_path / "iteration-1" / "benchmark.json").read_text())
    summary = saved["run_summary"]
    assert summary["with_skill"]["pass_rate"] == {"mean": 0.8333, "stddev": 0.2357}
    assert summary["without_skill"]["pass_rate"] == {"mean": 0.3333, "stddev": 0.0}
    assert summary["delta"] == {"pass_rate": 0.5, "pooled_pass_rate": 0.5, "all_pass_rate": 0.5,
                                "time_seconds": -2.0, "tokens": -200.0}
    flagged = saved["assertions"]
    assert [entry["text"] for entry in flagged["always_pass"]] == ["`test -f evals/files/sales.csv` succeeds"]
    assert flagged["flaky"] == [{"eval": "1", "text": TITLE, "with_skill": "1/2", "without_skill": "0/2"}]
    assert flagged["always_fail"] == [] and saved["errors"] == []


def test_a_run_that_reaches_its_time_limit_fails_every_assertion(agent, tmp_path):
    evals = Evals.load(write_evals(tmp_path / "skill", CASES))
    benchmark = Verifier(runtime=Agent(fail_on=1), grader=Grader(), unsafe_host=True).verify(
        agent, evals, baseline=agent, into=tmp_path / "out")
    failed = benchmark.runs[0]
    assert failed.error == "timeout: did not finish" and failed.grading.pass_rate == 0
    assert benchmark.configurations == (WITH_SKILL, OLD_SKILL)
    assert benchmark.to_dict()["errors"] == [{"eval": 1, "configuration": WITH_SKILL, "run": 1,
                                              "error": "timeout: did not finish"}]
    assert benchmark.no_result == {WITH_SKILL: 0, OLD_SKILL: 0}
    with pytest.raises(ValueError, match="new folder"):
        Verifier(runtime=Agent(), grader=Grader(), unsafe_host=True).verify(agent, evals, into=tmp_path / "out")


def test_no_run_starts_once_progress_raises(agent, tmp_path):
    """Also while an earlier run is still under way: that is how a spent budget stops the others."""
    import threading

    evals = Evals.load(write_evals(tmp_path / "skill", CASES))
    stopped, started = threading.Event(), []

    class Slow(Agent):
        def task(self, *args, **kwargs):
            started.append(1)
            if len(started) == 1:
                assert stopped.wait(20)
            return super().task(*args, **kwargs)

    def progress(run):
        stopped.set()
        raise RuntimeError("enough")

    with pytest.raises(RuntimeError, match="enough"):
        Verifier(runtime=Slow(), grader=Grader(), unsafe_host=True).verify(
            agent, evals, baseline=agent, into=tmp_path / "out", runs=4, parallel=2, progress=progress)
    assert len(started) == 2


def test_unknown_tokens_are_not_zero(tmp_path):
    from honed.verification import Run

    def run(index, usage, error=None):
        return Run(1, WITH_SKILL, index, tmp_path, Grading([AssertionResult("works", error is None, "e")]), usage,
                   error=error)

    done = [run(1, Usage(input=1_000_000)), run(2, Usage(input=1_000_000))]
    late = run(3, Usage(), "timeout: did not finish")
    known = Benchmark("b", done).summary(WITH_SKILL)
    assert known["tokens"] == {"mean": 1_000_000.0, "stddev": 0.0}
    partly = Benchmark("b", [*done, late]).summary(WITH_SKILL)
    assert partly["tokens"] == {"mean": 1_000_000.0, "stddev": 0.0, "unknown": 1}
    assert partly["pass_rate"]["mean"] == 0.6667  # The run itself still counts, as a failure.


CRASHES = [ReflectionError("runtime_failed", "claude failed: 502"), ReflectionError("sandbox", "no docker"),
           ReflectionError("incomplete", "Claude turn failed: API Error"), ReflectionError("something_new", "?")]


@pytest.mark.parametrize("error", CRASHES, ids=lambda error: error.code)
def test_a_crashed_run_has_no_result_and_is_made_again_on_resume(agent, tmp_path, error):
    evals = Evals.load(write_evals(tmp_path / "skill", FIVE[:2]))
    into = tmp_path / "out"

    def verify(worker):
        return Verifier(runtime=worker, grader=CountingGrader(), unsafe_host=True).verify(
            agent, evals, into=into, configurations=(True, False), record=False, resume=True)

    benchmark = verify(Agent(fail_on=1, error=error))
    assert not benchmark.runs[0].graded and not (into / "eval-1" / WITH_SKILL / "run-1" / "grading.json").exists()
    for found in (benchmark, Benchmark.load(into)):
        assert found.no_result == {WITH_SKILL: 1, WITHOUT_SKILL: 0}
        assert found.summary(WITH_SKILL)["pass_rate"]["mean"] == found.summary(WITH_SKILL)["all_pass_rate"]["mean"] == 1
        assert found.summary(WITH_SKILL)["tokens"]["mean"] > 0 and found.per_eval(WITH_SKILL) == {"2": 1.0}
        assert [entry["run"] for entry in found.to_dict()["errors"]] == [1]
    worker = Agent()
    again = verify(worker)
    assert worker.calls == 1 and again.no_result[WITH_SKILL] == 0 and len(again.per_eval(WITH_SKILL)) == 2


def test_a_run_whose_grading_failed_has_no_result_and_is_only_graded_again(agent, tmp_path):
    class Broken(CountingGrader):
        def judge(self, *args):
            raise ReflectionError("incomplete", "the grader did not submit a grading")

    evals = Evals.load(write_evals(tmp_path / "skill", CASES))
    into = tmp_path / "out"

    def verify(worker, grader):
        return Verifier(runtime=worker, grader=grader, unsafe_host=True).verify(
            agent, evals, into=into, configurations=(True, False), record=False, resume=True)

    broken = verify(Agent(), Broken())
    assert broken.no_result[WITH_SKILL] == 1 and broken.runs[0].error.startswith("grading incomplete")
    worker = Agent()
    fixed = verify(worker, CountingGrader())
    assert worker.calls == 0 and fixed.no_result[WITH_SKILL] == 0 and fixed.runs[0].grading.pass_rate == 1.0


def test_an_older_verification_that_scored_a_crash_as_failed_is_read_as_no_result(agent, tmp_path):
    evals = Evals.load(write_evals(tmp_path / "skill", CASES))
    into = tmp_path / "out"
    Verifier(runtime=Agent(fail_on=1, error=CRASHES[0]), grader=CountingGrader(), unsafe_host=True).verify(
        agent, evals, into=into, configurations=(True, False), record=False)
    (into / "eval-1" / WITH_SKILL / "run-1" / "grading.json").write_text(
        json.dumps(Grading.failed(evals.evals[0], "the run did not finish (runtime_failed)").to_dict()))
    old = Benchmark.load(into)
    assert old.no_result[WITH_SKILL] == 1 and old.per_eval(WITH_SKILL) == {} and old.assertions()["always_fail"] == []


def test_a_script_docker_could_not_start_did_not_fail(tmp_path, monkeypatch):
    def docker(stderr):
        monkeypatch.setattr(Docker, "check", lambda self: None)
        monkeypatch.setattr(grading.subprocess, "run", lambda command, **_: subprocess.CompletedProcess(
            command, 125, "", stderr))
        return run_script("test -f x", tmp_path, Docker("honed-agent"))

    with pytest.raises(ReflectionError, match="daemon"):
        docker("docker: Error response from daemon: no space left on device")
    assert not docker("the script's own 125").passed


def test_the_agent_under_test_runs_only_in_a_sandbox_unless_allowed(agent, tmp_path):
    evals = Evals.load(write_evals(tmp_path / "skill", CASES))
    with pytest.raises(ReflectionError, match="sandbox") as error:
        Verifier(runtime=Agent(), grader=Grader()).verify(agent, evals, into=tmp_path / "out")
    assert error.value.code == "sandbox" and not (tmp_path / "out").exists()
    with pytest.raises(ReflectionError, match="unsafe_host"):
        ClaudeRuntime().task(tmp_path, "Do it")
    with pytest.raises(ValueError, match="no skill"):
        Verifier(runtime=Agent(), unsafe_host=True).verify(agent, Evals.model_validate(
            {"skill_name": "other", "evals": []}), into=tmp_path / "x")
    assert isinstance(Verifier("codex").grader.runtime, CodexRuntime) and isinstance(Verifier().runtime.sandbox, Host)


def test_a_case_gets_its_folders_and_variables_before_the_agent_starts(agent, tmp_path):
    seen = []

    class Filer(Agent):
        def task(self, project, prompt, *, home=None, unsafe_host=False, env=None):
            seen.append((project, list((project / "output").iterdir()), env))
            return super().task(project, prompt, home=home, unsafe_host=unsafe_host)

    case = {**CASES[0], "folders": ["output"], "variables": {"OUTPUT_DIR": "{project}/output", "STYLE": "{plain}"}}
    evals = Evals.load(write_evals(tmp_path / "skill", [case]))
    benchmark = Verifier(runtime=Filer(), grader=Grader(), unsafe_host=True).verify(agent, evals, into=tmp_path / "out")
    assert len(seen) == 2 and not any(run.error for run in benchmark.runs)
    for project, found, env in seen:
        assert project.is_absolute() and found == []
        assert env == {"OUTPUT_DIR": f"{project}/output", "STYLE": "{plain}"}


@pytest.mark.parametrize("folder", ["../output", "/tmp/output"])
def test_a_cases_folders_stay_inside_its_project(folder):
    with pytest.raises(ValueError, match="outside the project"):
        Eval(id=1, prompt="p", folders=[folder])


def test_script_assertions_pass_on_a_zero_exit(tmp_path):
    (tmp_path / "out.json").write_text("{}")
    assert run_script("test -f out.json", tmp_path, Host()).passed
    failed = run_script("echo missing >&2; exit 3", tmp_path, Host())
    assert not failed.passed and failed.evidence == "exit code 3: missing"


@pytest.fixture
def commands(monkeypatch):
    monkeypatch.setattr(Docker, "check", lambda self: None)
    seen = []

    def fake_run(command, *, cwd, timeout, stdin=None, env_overrides=None):
        seen.append((command, stdin, env_overrides))
        if "pi" in command:
            return "\n".join(json.dumps(event) for event in (
                {"type": "session", "id": "p9"},
                {"type": "message_end", "message": {"role": "assistant", "stopReason": "stop", "content": [
                    {"type": "text", "text": "made it"}], "usage": {"input": 40, "output": 2,
                                                                    "cost": {"total": 0.02}}}}))
        if "opencode" in command:
            return "\n".join(json.dumps(event) for event in (
                {"type": "text", "sessionID": "o9", "part": {"text": "made it"}},
                {"type": "step_finish", "sessionID": "o9", "part": {"tokens": {"input": 40, "output": 2},
                                                                     "cost": 0.03}}))
        if "codex" in command:
            return "\n".join(json.dumps(event) for event in (
                {"type": "thread.started", "thread_id": "t9"},
                {"type": "item.completed", "item": {"type": "agent_message", "text": "made it"}},
                {"type": "turn.completed", "usage": {"input_tokens": 40, "cached_input_tokens": 0,
                                                     "output_tokens": 2}}))
        return json.dumps({"subtype": "success", "result": "made it", "session_id": "c9",
                           "usage": {"input_tokens": 40, "output_tokens": 2}, "total_cost_usd": 0.01})

    monkeypatch.setattr(runtimes, "_run", fake_run)
    return seen


def test_a_task_runs_the_project_as_its_user_would_with_the_container_as_its_only_sandbox(commands, tmp_path):
    claude = ClaudeRuntime(model="m", sandbox=Docker("img")).task(tmp_path, "Chart it")
    assert (claude.answer, claude.session_id, claude.usage.total, claude.usage.cost) == ("made it", "c9", 42, 0.01)
    command, stdin, _ = commands[0]
    agent = command[command.index("img") + 1:]
    assert agent[:2] == ["claude", "-p"] and stdin == "Chart it"
    assert agent[agent.index("--setting-sources") + 1] == "project" and "bypassPermissions" in agent
    assert "--strict-mcp-config" not in agent and "--disable-slash-commands" not in agent  # The project's own setup.
    assert f"--mount=type=bind,src={tmp_path.resolve()},dst={tmp_path.resolve()}" in command  # Writable.
    codex = CodexRuntime(sandbox=Docker("img")).task(tmp_path, "Chart it")
    assert (codex.answer, codex.session_id, codex.usage.total) == ("made it", "t9", 42)
    assert 'sandbox_mode="danger-full-access"' in commands[1][0]
    assert not any(part.startswith("features.") for part in commands[1][0])  # Hooks and skills stay on.



def test_pi_and_opencode_run_a_task_with_the_projects_own_setup(commands, tmp_path):
    from honed.reflection.runtimes import OpenCodeRuntime, PiRuntime

    pi = PiRuntime(model="openai/gpt-oss-120b", sandbox=Docker("img")).task(tmp_path, "Chart it")
    assert (pi.answer, pi.session_id, pi.usage.total, pi.usage.cost) == ("made it", "p9", 42, 0.02)
    command, stdin, _ = commands[0]
    agent = command[command.index("img") + 1:]
    assert agent[:4] == ["pi", "-p", "--mode", "json"] and agent[agent.index("--model") + 1] == "openai/gpt-oss-120b"
    assert not any(flag.startswith("--no-") for flag in agent) and "--tools" not in agent  # Its skills and tools.
    prompt = agent[-1]
    assert prompt.startswith("@") and prompt.endswith("task.md") and not stdin
    assert f"--mount=type=bind,src={tmp_path.resolve()},dst={tmp_path.resolve()}" in command  # Writable.
    opencode = OpenCodeRuntime(model="m", effort="high", sandbox=Docker("img")).task(tmp_path, "Chart it")
    assert (opencode.answer, opencode.session_id, opencode.usage.total, opencode.usage.cost) == (
        "made it", "o9", 42, 0.03)
    command = commands[1][0]
    agent = command[command.index("img") + 1:]
    assert agent[:2] == ["opencode", "run"] and agent[-1] == "Chart it" and "m#high" in agent
    assert '--env=OPENCODE_PERMISSION={"*": "allow"}' in command  # The container is the only sandbox.
    with pytest.raises(ReflectionError, match="sandbox"):
        PiRuntime().task(tmp_path, "Chart it")
    assert Verifier("pi").runtime.harness == "pi" and Verifier("opencode").runtime.harness == "opencode"


@pytest.mark.parametrize("harness", ["claude", "codex", "pi", "opencode"])
def test_a_tasks_variables_reach_the_agents_process_in_docker_and_on_the_host(commands, tmp_path, harness):
    variables = {"OUTPUT_DIR": "/p/output"}
    runtimes.RUNTIMES[harness](sandbox=Docker("img")).task(tmp_path, "Chart it", env=variables)
    runtimes.RUNTIMES[harness]().task(tmp_path, "Chart it", unsafe_host=True, env=variables)
    (docker, _, _), (host, _, environment) = commands
    assert "--env=OUTPUT_DIR=/p/output" in docker[:docker.index("img")]
    assert host[0] == harness and environment["OUTPUT_DIR"] == "/p/output"
    if harness == "opencode":  # Its own variables stay.
        assert '--env=OPENCODE_PERMISSION={"*": "allow"}' in docker and "OPENCODE_PERMISSION" in environment


def test_a_verification_is_committed_with_the_workspace_and_leaves_its_revision(agent, tmp_path):
    from honed.resources import AgentConfig
    from honed.resources.git import _git
    from honed.verification import VERIFICATIONS_FILE, load_verifications

    workspace = agent.init_workspace(tmp_path / "ws")
    before = workspace.revision
    evals = Evals.load(write_evals(tmp_path / "skill", CASES))
    Verifier(runtime=Agent(), grader=Grader(), unsafe_host=True).verify(workspace, evals, into=tmp_path / "out")
    root = workspace.workspace
    [record] = load_verifications((root / VERIFICATIONS_FILE).read_text())
    assert record["revision"] == before == AgentConfig.from_workspace(root).revision  # Not part of the agent.
    assert record["skill"] == "retry" and record["baseline"]["configuration"] == WITHOUT_SKILL
    assert record["sandbox"] == "host" and record["isolated"] is False  # Recorded, so the report can flag it.
    assert record["run_summary"]["with_skill"]["pass_rate"]["mean"] == 1.0 and record["runs"] == 1
    assert "verifications.jsonl merge=union" in (root / ".gitattributes").read_text()
    assert not _git(root, "status", "--porcelain").strip()  # Committed.
    assert _git(root, "log", "-1", "--format=%s").decode().startswith("Verify retry: pass rate 100%")
    assert Docker("img").describe() == "docker:img"
    assert Docker("img", network="host").describe() == "docker:img network=host"


class Worker(Runtime):
    """A benchmark's agent: writes the memo only when the configuration says so, keeps its transcript in its home,
    and fails once without output on the first run it is given."""

    harness = "claude"

    def __init__(self):
        super().__init__(sandbox=Docker("honed-agent"))
        self.calls = 0

    def conversation(self, *args, **kwargs):
        raise NotImplementedError

    def task(self, project, prompt, *, home=None, unsafe_host=False):
        self.calls += 1
        if self.calls == 1:
            raise ReflectionError("runtime_failed", "claude failed: 502")
        if "memo" in (project / "CLAUDE.md").read_text():
            (project / "output").mkdir(exist_ok=True)
            (project / "output" / "memo.md").write_text("The gap is flagged.\n")
        if home is None:
            return TaskRun("Done.", Usage(input=10), 1.0, f"s{self.calls}")
        store = home / ".claude" / "projects" / str(project).replace("/", "-").replace(".", "-").replace("_", "-")
        store.mkdir(parents=True)
        (store / f"s{self.calls}.jsonl").write_text("{}\n")
        (home / ".claude" / ".credentials.json").write_text("secret")
        return TaskRun("Done.", Usage(input=10), 1.0, f"s{self.calls}")


class MemoGrader(Grader):
    @contextmanager
    def conversation(self, workspace, tool, *, fork=None, edit=False, home=None):
        grader = self

        class Talk(Conversation):
            def send(self, message):
                grader.prompts.append(message)
                grader.replies.append(call_tool(tool.url, [
                    {"text": "C-1: flags the gap", "passed": True, "evidence": "memo.md says so"}]))
                return "graded"

        yield Talk()


def test_a_benchmark_compares_two_configurations_pooled_and_keeps_the_sessions(agent, tmp_path):
    from honed.verification import BASELINE

    (tmp_path / "tasks" / "a" / "documents").mkdir(parents=True)
    (tmp_path / "tasks" / "a" / "documents" / "sheet.txt").write_text("terms")
    case = {"prompt": "Review the documents/ and write output/memo.md", "files_root": "tasks/a",
            "files": ["documents/sheet.txt"], "deliverables": ["output/memo.md"],
            "assertions": [{"id": "C-1", "text": "C-1: flags the gap", "deliverables": ["output/memo.md"]},
                           {"id": "C-2", "text": "C-2: names the parties", "deliverables": ["output/memo.md"],
                            "script": "grep -q gap output/memo.md"}]}
    evals = Evals.of([Eval(id="a", **case), Eval(id="b", **{**case, "files": []})], root=tmp_path, benchmark="lab-dev")
    assert evals.select(["b"]).evals[0].id == "b" and evals.subject == "lab-dev"
    with pytest.raises(ValueError, match="no such eval"):
        evals.select(["zz"])
    with pytest.raises(ValueError, match="either skill_name"):
        Evals.model_validate({"evals": []})
    def configured(text):
        return type(agent).model_validate({**agent.model_dump(), "context": [
            {"filename": "CLAUDE.md", "content": text}]})

    candidate, baseline = configured("Always write the memo."), configured("Answer briefly.")
    with pytest.raises(ValueError, match="give the baseline"):
        Verifier(runtime=Worker()).verify(candidate, evals, into=tmp_path / "nope")
    worker, grader = Worker(), MemoGrader()
    benchmark = Verifier(runtime=worker, grader=grader).verify(
        candidate, evals, baseline=baseline, into=tmp_path / "dev", retries=1, parallel=2, keep_sessions=True,
        record=False)
    assert [(r.eval_id, r.configuration) for r in benchmark.runs] == [
        ("a", WITH_SKILL), ("a", BASELINE), ("b", WITH_SKILL), ("b", BASELINE)]  # In order, though run in parallel.
    assert worker.calls == 5 and sorted(r.attempts for r in benchmark.runs) == [1, 1, 1, 2]
    with_memo, without = benchmark.summary(WITH_SKILL), benchmark.summary(BASELINE)
    assert with_memo["pooled_pass_rate"]["mean"] == 1.0 and with_memo["all_pass_rate"]["mean"] == 1.0
    assert without["pooled_pass_rate"]["mean"] == 0.0
    missed = benchmark.of(BASELINE)[0].grading.results
    assert {r.evidence for r in missed} == {"deliverable not found: output/memo.md"}  # Not asked of the grader.
    assert len(grader.prompts) == 2 and "Judge only these files" in grader.prompts[0]
    assert "`output/memo.md`" in grader.prompts[0] and "C-2" not in grader.prompts[0]
    run = benchmark.runs[0]
    assert (run.project / "documents" / "sheet.txt").read_text() == "terms"
    kept = json.loads((run.folder / "run.json").read_text())
    assert kept["session_id"] and kept["store"] == str(run.store)
    assert list(run.store.glob("projects/*/s*.jsonl")) and not (run.folder / "home").exists()
    assert not list(run.folder.rglob(".credentials.json"))  # The store is kept, not the home.
    saved = json.loads((tmp_path / "dev" / "benchmark.json").read_text())
    assert saved["per_eval"][WITH_SKILL] == {"a": 1.0, "b": 1.0}
    only = Verifier(runtime=Worker(), grader=MemoGrader()).verify(
        candidate, evals, into=tmp_path / "again", configurations=(True, False), record=False)
    assert {r.configuration for r in only.runs} == {WITH_SKILL}


USAGE_LIMIT = ReflectionError("incomplete", "Claude turn failed: Claude AI usage limit reached|1766000000")


class RateLimited(Exception):
    status_code = 429  # As the Anthropic SDK's RateLimitError.


class CountingGrader(BaseGrader):
    """Passes every assertion; raises a rate limit on its ``limit_on``-th grading."""

    kind = "procedural"

    def __init__(self, limit_on: int | None = None):
        self.sandbox, self.calls, self.limit_on = Host(), 0, limit_on

    def describe(self):
        return {"kind": self.kind}

    def judge(self, case, assertions, project, answer_file):
        self.calls += 1
        if self.calls == self.limit_on:
            raise RateLimited("rate limited")
        return [AssertionResult(a.text, True, "seen") for a in assertions], Usage()


FIVE = [{**CASES[0], "id": n} for n in range(1, 6)]


def test_a_verification_stopped_by_a_usage_limit_resumes_where_it_stopped(agent, tmp_path):
    evals = Evals.load(write_evals(tmp_path / "skill", FIVE))
    into = tmp_path / "out"
    first = Agent(fail_on=3, error=USAGE_LIMIT)
    with pytest.raises(Incomplete, match="2 of 5 run.* limit") as stopped:
        Verifier(runtime=first, grader=CountingGrader(), unsafe_host=True).verify(
            agent, evals, into=into, configurations=(True, False), record=False)
    assert stopped.value.done == 2 and first.calls == 3  # No run started after the limit.
    assert not (into / "benchmark.json").exists() and len(list(into.rglob("run.json"))) == 2
    with pytest.raises(ValueError, match="or resume"):
        Verifier(runtime=Agent(), grader=CountingGrader(), unsafe_host=True).verify(
            agent, evals, into=into, configurations=(True, False), record=False)
    second, grader = Agent(), CountingGrader()
    done = Verifier(runtime=second, grader=grader, unsafe_host=True).verify(
        agent, evals, into=into, configurations=(True, False), record=False, resume=True)
    assert second.calls == 3 and grader.calls == 3  # Only the three runs left; the stopped one from scratch.
    assert [run.eval_id for run in done.runs] == [1, 2, 3, 4, 5] and all(run.error is None for run in done.runs)
    assert (into / "benchmark.json").is_file()


def test_a_grading_stopped_by_a_limit_is_only_graded_again(agent, tmp_path):
    evals = Evals.load(write_evals(tmp_path / "skill", FIVE[:3]))
    into = tmp_path / "out"
    with pytest.raises(Incomplete, match="1 of 3"):  # Case 2 waits for its grading.
        Verifier(runtime=Agent(), grader=CountingGrader(limit_on=2), unsafe_host=True).verify(
            agent, evals, into=into, configurations=(True, False), record=False)
    kept = json.loads((into / "eval-2" / "with_skill" / "run-1" / "run.json").read_text())
    assert kept["error"].startswith("grading limit")
    worker, grader = Agent(), CountingGrader()
    done = Verifier(runtime=worker, grader=grader, unsafe_host=True).verify(
        agent, evals, into=into, configurations=(True, False), record=False, resume=True)
    assert worker.calls == 1 and grader.calls == 2  # Case 2 graded again, case 3 run; case 1 kept.
    assert all(run.error is None and run.grading.pass_rate == 1.0 for run in done.runs)


def test_max_runs_spends_a_little_at_a_time(agent, tmp_path):
    evals = Evals.load(write_evals(tmp_path / "skill", FIVE))
    into, calls = tmp_path / "out", []
    for _ in range(2):
        worker = Agent()
        with pytest.raises(Incomplete, match="max_runs"):
            Verifier(runtime=worker, grader=CountingGrader(), unsafe_host=True).verify(
                agent, evals, into=into, configurations=(True, False), record=False, resume=True, max_runs=2)
        calls.append(worker.calls)
    worker = Agent()
    done = Verifier(runtime=worker, grader=CountingGrader(), unsafe_host=True).verify(
        agent, evals, into=into, configurations=(True, False), record=False, resume=True, max_runs=2)
    assert calls + [worker.calls] == [2, 2, 1] and len(done.runs) == 5


def test_limits_are_told_from_failures():
    assert limit_reached(USAGE_LIMIT)
    assert limit_reached(RateLimited("x")) and limit_reached(RuntimeError("Your credit balance is too low"))
    assert not limit_reached(ReflectionError("timeout", "claude did not finish within 3600s"))


def test_the_agentic_grader_is_given_documents_as_text(tmp_path, monkeypatch):
    from honed.verification import grading

    (tmp_path / "output").mkdir()
    (tmp_path / "output" / "memo.docx").write_bytes(b"PK\x03\x04 binary")
    (tmp_path / "output" / "notes.md").write_text("plain")
    monkeypatch.setattr(grading, "document_text", lambda name, project, sandbox: f"text of {name}")
    case = Eval(id="a", prompt="Write the memo", assertions=["The memo flags the gap"],
                deliverables=["output/memo.docx", "output/notes.md", "output/gone.xlsx"])
    texts = grading._as_text(case, tmp_path, Host())
    assert texts == {"output/memo.docx": ".verifier/text/output/memo.docx.txt"}  # Text and missing files are not.
    assert (tmp_path / texts["output/memo.docx"]).read_text() == "text of output/memo.docx"
    prompt = grading._task(case, tmp_path, tmp_path / ".verifier" / "answer.md", case.assertions, texts)
    assert "- `output/memo.docx` (as text: `.verifier/text/output/memo.docx.txt`)" in prompt
    assert "- `output/notes.md`\n" in prompt


def word_file(path, body, comments=None):
    """A Word file with only the parts that hold text."""
    space = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    with zipfile.ZipFile(path, "w") as package:
        package.writestr("word/document.xml", f"<w:document {space}><w:body>{body}</w:body></w:document>")
        if comments is not None:
            package.writestr("word/comments.xml", f"<w:comments {space}>{comments}</w:comments>")


def test_a_word_files_comments_follow_its_text(tmp_path, monkeypatch):
    from honed.verification import grading

    monkeypatch.setitem(grading.CONVERTERS, "docx", ["echo", "the text"])
    body = ('<w:p><w:commentRangeStart w:id="1"/><w:r><w:t>each party pays </w:t></w:r>'
            '<w:del w:id="9"><w:r><w:t>nothing</w:t></w:r></w:del><w:r><w:t>its fees</w:t></w:r>'
            '<w:commentRangeEnd w:id="1"/><w:r><w:commentReference w:id="1"/></w:r></w:p>')
    comment = '<w:comment w:id="{}" w:author="{}"><w:p><w:r><w:t>{}</w:t></w:r></w:p></w:comment>'
    word_file(tmp_path / "memo.docx", body,
              comment.format(1, "Counsel", "Unfair § 13") + comment.format(2, "", "unused"))
    assert grading.document_text("memo.docx", tmp_path, Host()) == (
        'the text\n\n\n## Margin comments\n\n- [Counsel] on "each party pays its fees": Unfair § 13\n')

    word_file(tmp_path / "plain.docx", body)
    assert grading.document_text("plain.docx", tmp_path, Host()) == "the text\n"
    word_file(tmp_path / "broken.docx", body, "<w:comment>")
    broken = grading.document_text("broken.docx", tmp_path, Host())
    assert broken.startswith("the text\n") and "could not read the margin comments of broken.docx" in broken
