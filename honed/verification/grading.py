"""Grading one run: scripts check what code can, and a grader agent judges the rest with the ``submit_grading`` tool.

The tool refuses a grading that leaves out an assertion, answers one twice, names one that is not asked, or gives no
evidence; the grader fixes it and submits again, in the same turn — the validation loop reflections use.
"""

from __future__ import annotations

import subprocess
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from honed.reflection.mcp import ToolSpec, serve
from honed.reflection.runtimes import ReflectionError, Runtime, ToolEndpoint, Usage
from honed.sandbox import Room, Sandbox, SandboxError, home_for, run_name

from .evals import Assertion, Eval

GRADING_TOOL = "submit_grading"

INSTRUCTIONS = """You grade one run of an AI agent on a task. You do not do the task yourself.

The folder you are in is the agent's project after the run: the files it was given and everything it made. Its final
answer is in `{answer}`. Read what you need with your tools.

For each assertion, decide whether the run meets it, and give the evidence: quote or cite what in the output shows it.
- PASS only with concrete evidence that the assertion holds. A file with the right name but wrong content, or an answer
  that claims the work without showing it, is a FAIL.
- FAIL with evidence too: what is missing or wrong.

Hand in every assertion, each once, with `{tool}`. If it is refused, fix what it lists and submit again."""

DELIVERABLES = """

## The deliverables

Judge only these files, at these paths in the project (read documents such as .docx or .xlsx with the tools at hand,
e.g. `pandoc` or Python). Work that is anywhere else, or only in the final answer, does not count.

{files}"""


@dataclass(frozen=True)
class AssertionResult:
    text: str
    passed: bool
    evidence: str

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "passed": self.passed, "evidence": self.evidence}


@dataclass
class Grading:
    """A run's results, one per assertion, in the order the eval lists them; ``usage`` is what grading cost."""

    results: list[AssertionResult]
    usage: Usage = field(default_factory=Usage)

    @property
    def passed(self) -> int:
        return sum(result.passed for result in self.results)

    @property
    def pass_rate(self) -> float:
        return self.passed / len(self.results) if self.results else 0.0

    def to_dict(self) -> dict[str, Any]:
        """``grading.json``, as the guide lays it out."""
        total = len(self.results)
        return {"assertion_results": [result.to_dict() for result in self.results],
                "summary": {"passed": self.passed, "failed": total - self.passed, "total": total,
                            "pass_rate": round(self.pass_rate, 4)}}

    @classmethod
    def failed(cls, case: Eval, reason: str) -> Grading:
        """Every assertion failed, because the run did not finish."""
        return cls([AssertionResult(assertion.text, False, reason) for assertion in case.assertions])


class GradingSubmission:
    """Checks a grading against the assertions asked; ``results`` holds the accepted one."""

    def __init__(self, assertions: Sequence[Assertion]):
        self.asked = [assertion.text for assertion in assertions]
        self.results: list[AssertionResult] | None = None
        self.attempts = 0

    def submit(self, results: list[dict[str, Any]]) -> str:
        self.attempts += 1
        problems: list[str] = []
        seen: dict[str, AssertionResult] = {}
        for index, raw in enumerate(results):
            if not isinstance(raw, dict):
                problems.append(f"results[{index}]: not an object")
                continue
            text, passed, evidence = raw.get("text"), raw.get("passed"), raw.get("evidence")
            if text not in self.asked:
                problems.append(f"results[{index}]: not an assertion asked: {text!r}")
            elif text in seen:
                problems.append(f"results[{index}]: {text!r} is answered twice")
            if not isinstance(passed, bool):
                problems.append(f"results[{index}].passed: must be true or false")
            if not isinstance(evidence, str) or not evidence.strip():
                problems.append(f"results[{index}].evidence: cite what in the output shows it")
            if isinstance(text, str) and isinstance(passed, bool) and isinstance(evidence, str):
                seen.setdefault(text, AssertionResult(text, passed, evidence.strip()))
        problems += [f"missing: {text!r}" for text in self.asked if text not in seen]
        if problems:
            raise ValueError("The grading was not accepted:\n- " + "\n- ".join(problems))
        self.results = [seen[text] for text in self.asked]
        return f"Accepted: {sum(r.passed for r in self.results)} of {len(self.results)} assertions pass."

    @contextmanager
    def serve(self) -> Iterator[ToolEndpoint]:
        item = {"type": "object", "additionalProperties": False, "required": ["text", "passed", "evidence"],
                "properties": {"text": {"type": "string", "enum": self.asked}, "passed": {"type": "boolean"},
                               "evidence": {"type": "string"}}}
        parameters = {"type": "object", "required": ["results"],
                      "properties": {"results": {"type": "array", "items": item}}}

        def submit_grading(results: list[dict[str, Any]]) -> str:
            return self.submit(results)

        spec = ToolSpec(submit_grading, "Submit the grading: every assertion once, each with its evidence. Fails "
                                        "with the reasons when anything is wrong; then fix it and submit again.",
                        name=GRADING_TOOL, parameters=parameters)
        with serve([spec]) as endpoint:
            yield endpoint


def run_script(script: str, project: Path, sandbox: Sandbox, *, timeout: float = 120) -> AssertionResult:
    """Run a script assertion in ``project`` (read-only), in ``sandbox``; it passes when it exits with 0."""
    command = ["sh", "-c", script]
    try:
        if sandbox.isolated:
            sandbox.check()
        with home_for(sandbox) as home:
            name = run_name()
            wrapped = sandbox.wrap(command, Room(project, home=home), env={}, name=name)
            try:
                done = subprocess.run(wrapped, cwd=project, capture_output=True, text=True, timeout=timeout,
                                      check=False)
            except subprocess.TimeoutExpired:
                sandbox.stop(name)
                return AssertionResult(f"`{script}` succeeds", False, f"timed out after {timeout:g}s")
    except SandboxError as exc:
        raise ReflectionError("sandbox", str(exc)) from exc
    output = (done.stdout + done.stderr).strip()[-500:]
    evidence = f"exit code {done.returncode}" + (f": {output}" if output else "")
    return AssertionResult(f"`{script}` succeeds", done.returncode == 0, evidence)


def missing_deliverables(assertion: Assertion, project: Path) -> list[str]:
    """The deliverables ``assertion`` names that the run did not leave (as files) in ``project``."""
    return [name for name in assertion.deliverables if not (project / name).is_file()]


def grade(case: Eval, project: Path, answer_file: Path, grader: Runtime, *, script_timeout: float = 120) -> Grading:
    """Grade the run whose project folder is ``project``: an assertion whose deliverable is missing fails, scripts
    run next, and the grader judges the rest."""
    results: dict[str, AssertionResult] = {}
    for assertion in case.assertions:
        if missing := missing_deliverables(assertion, project):
            results[assertion.text] = AssertionResult(assertion.text, False,
                                                      "deliverable not found: " + ", ".join(missing))
        elif assertion.script is not None:
            result = run_script(assertion.script, project, grader.sandbox, timeout=script_timeout)
            results[assertion.text] = AssertionResult(assertion.text, result.passed, result.evidence)
    judged = [assertion for assertion in case.assertions if assertion.text not in results]
    usage = Usage()
    if judged:
        submission = GradingSubmission(judged)
        task = (INSTRUCTIONS.format(answer=answer_file.relative_to(project), tool=GRADING_TOOL)
                + f"\n\n## The task the agent was given\n\n{case.prompt}"
                + (f"\n\n## What a good result looks like\n\n{case.expected_output}" if case.expected_output else "")
                + (DELIVERABLES.format(files="\n".join(f"- `{name}`" for name in case.deliverables))
                   if case.deliverables else "")
                + "\n\n## Assertions\n\n" + "\n".join(f"- {assertion.text}" for assertion in judged))
        with submission.serve() as tool, grader.conversation(project, tool) as talk:
            talk.send(task)
            if submission.results is None:
                talk.send(f"You have not handed in the grading. Call `{GRADING_TOOL}` with every assertion.")
            usage = talk.usage
        if submission.results is None:
            raise ReflectionError("incomplete", f"the grader did not submit a grading for {case.name}")
        results.update({result.text: result for result in submission.results})
    return Grading([results[assertion.text] for assertion in case.assertions], usage)
