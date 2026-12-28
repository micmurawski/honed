"""Grading one run: scripts check what code can, and a grader agent judges the rest with the ``submit_grading`` tool.

The tool refuses a grading that leaves out an assertion, answers one twice, names one that is not asked, or gives no
evidence; the grader fixes it and submits again, in the same turn — the validation loop reflections use.
"""

from __future__ import annotations

import os
import re
import subprocess
import zipfile
from abc import abstractmethod
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from honed.models import Model
from honed.reflection.mcp import ToolSpec, serve
from honed.reflection.runtimes import ReflectionError, Runtime, ToolEndpoint, Usage
from honed.roles import Role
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

Judge only these files, at these paths in the project. A document such as a .docx or .xlsx is also given as text,
at the path shown beside it: read that. Work that is anywhere else, or only in the final answer, does not count.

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
                            "pass_rate": round(self.pass_rate, 4)},
                **({"grader_usage": self.usage.to_dict()} if self.usage else {})}

    @classmethod
    def failed(cls, case: Eval, reason: str) -> Grading:
        """Every assertion failed, because the run reached its time limit."""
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


def run_in_sandbox(command: list[str], project: Path, sandbox: Sandbox, *, timeout: float = 120,
                   writable: bool = False) -> subprocess.CompletedProcess[str] | None:
    """Run ``command`` in ``project`` (read-only unless ``writable``), in ``sandbox``; None when it timed out. Raises
    ``ReflectionError`` when the sandbox could not start it: that is not the command failing."""
    try:
        if sandbox.isolated:
            sandbox.check()
        with home_for(sandbox) as home:
            name = run_name()
            wrapped = sandbox.wrap(command, Room(project, writable=writable, home=home), env={}, name=name)
            try:
                done = subprocess.run(wrapped, cwd=project, capture_output=True, text=True, timeout=timeout,
                                      check=False, env={**os.environ, **sandbox.client_env()})
            except subprocess.TimeoutExpired:
                sandbox.stop(name)
                return None
            if sandbox.isolated and done.returncode == 125 and done.stderr.startswith("docker:"):  # Docker's own error.
                raise SandboxError(done.stderr.strip()[-500:])
            return done
    except SandboxError as exc:
        raise ReflectionError("sandbox", str(exc)) from exc


def run_script(script: str, project: Path, sandbox: Sandbox, *, timeout: float = 120) -> AssertionResult:
    """Run a script assertion in ``project`` (read-only), in ``sandbox``; it passes when it exits with 0."""
    done = run_in_sandbox(["sh", "-c", script], project, sandbox, timeout=timeout)
    if done is None:
        return AssertionResult(f"`{script}` succeeds", False, f"timed out after {timeout:g}s")
    output = (done.stdout + done.stderr).strip()[-500:]
    evidence = f"exit code {done.returncode}" + (f": {output}" if output else "")
    return AssertionResult(f"`{script}` succeeds", done.returncode == 0, evidence)


def missing_deliverables(assertion: Assertion, project: Path) -> list[str]:
    """The deliverables ``assertion`` names that the run did not leave (as files) in ``project``."""
    return [name for name in assertion.deliverables if not (project / name).is_file()]


# How a document becomes text a model can read, run in the sandbox (the tools are in its image, not on this machine).
TEXT = {"md", "txt", "csv", "tsv", "json", "jsonl", "yaml", "yml", "xml", "eml", "html", "htm", "py", "sql", "log"}
CONVERTERS: dict[str, list[str]] = {
    "docx": ["pandoc", "-t", "plain", "--wrap=none", "{file}"],
    "odt": ["pandoc", "-t", "plain", "--wrap=none", "{file}"],
    "rtf": ["pandoc", "-t", "plain", "--wrap=none", "{file}"],
    "pdf": ["pdftotext", "-layout", "{file}", "-"],
    "xlsx": ["python3", "-c", ("import openpyxl,sys\nfor ws in openpyxl.load_workbook(sys.argv[1], data_only=True)"
             ":\n print('## '+ws.title)\n for row in ws.iter_rows(values_only=True):\n  print('\\t'.join("
             "'' if v is None else str(v) for v in row))"), "{file}"],
    "pptx": ["python3", "-c", ("import pptx,sys\nfor i,s in enumerate(pptx.Presentation(sys.argv[1]).slides,1):\n"
             " print(f'## Slide {i}')\n for sh in s.shapes:\n  if sh.has_text_frame: print(sh.text_frame.text)"),
             "{file}"],
}


# A Word file's margin comments, which pandoc's text leaves out: "- [author] on "passage": comment", in the file's
# order. A passage is the text the comment is attached to, without tracked deletions. As LAB's grader shows them.
COMMENTS = r"""
import sys, zipfile
from xml.etree import ElementTree
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
with zipfile.ZipFile(sys.argv[1]) as package:
    comments = ElementTree.fromstring(package.read("word/comments.xml"))
    body = ElementTree.fromstring(package.read("word/document.xml"))
removed = {t for tag in ("del", "moveFrom") for part in body.iter(W + tag) for t in part.iter(W + "t")}
passages, started, used = {}, set(), set()
for node in body.iter():
    number = node.get(W + "id")
    if node.tag == W + "commentRangeStart":
        started.add(number)
        passages[number] = ""
    elif node.tag == W + "commentRangeEnd":
        started.discard(number)
    elif node.tag == W + "commentReference":
        used.add(number)
    elif node.tag in (W + "p", W + "tab", W + "br") or node.tag == W + "t" and node not in removed:
        for number in started:
            passages[number] += node.text or "" if node.tag == W + "t" else " "
for comment in comments.iter(W + "comment"):
    number = comment.get(W + "id")
    text = " ".join(" ".join("".join(t.text or "" for t in p.iter(W + "t")) for p in comment.iter(W + "p")).split())
    if number not in used or not text:  # Word shows no comment that the body does not refer to.
        continue
    author, passage = comment.get(W + "author"), " ".join(passages.get(number, "").split())
    passage = passage[:200].rstrip() + "..." if len(passage) > 200 else passage
    print("- " + (f"[{author}] " if author else "") + (f'on "{passage}": ' if passage else "") + text)
"""


def _word_comments(path: str, project: Path, sandbox: Sandbox, *, timeout: float) -> str:
    """The section with the margin comments of the Word file ``path``, or nothing when it has none."""
    try:
        with zipfile.ZipFile(project / path) as package:
            if "word/comments.xml" not in package.namelist():
                return ""
    except (OSError, zipfile.BadZipFile):
        return ""
    done = run_in_sandbox(["python3", "-I", "-X", "utf8", "-c", COMMENTS, path], project, sandbox, timeout=timeout)
    if done is None or done.returncode != 0:
        why = "timed out" if done is None else done.stderr.strip()[-300:]
        return f"\n\n(could not read the margin comments of {path}: {why})\n"
    return f"\n\n## Margin comments\n\n{done.stdout}" if done.stdout.strip() else ""


def document_text(path: str, project: Path, sandbox: Sandbox, *, timeout: float = 120) -> str:
    """The text of the file ``path`` (relative to ``project``): read as it is, or converted in the sandbox."""
    file = project / path
    kind = file.suffix.lower().lstrip(".")
    if kind in TEXT or not kind:
        return file.read_text(encoding="utf-8", errors="replace")
    if kind not in CONVERTERS:
        return f"(a .{kind} file of {file.stat().st_size} bytes; no converter for it)"
    done = run_in_sandbox([part.replace("{file}", path) for part in CONVERTERS[kind]], project, sandbox,
                          timeout=timeout)
    if done is None or done.returncode != 0:
        why = "timed out" if done is None else done.stderr.strip()[-300:]
        return f"(could not convert {path} to text: {why})"
    return done.stdout + (_word_comments(path, project, sandbox, timeout=timeout) if kind == "docx" else "")


def check_text(assertion: Assertion, project: Path, answer: str, sandbox: Sandbox,
               deliverables: Sequence[str] = ()) -> AssertionResult:
    """``contains`` and ``pattern`` assertions, checked in code against the deliverables the assertion names, else
    the case's ``deliverables`` that exist, else the final answer."""
    names = list(assertion.deliverables) or [name for name in deliverables if (project / name).is_file()]
    sources = {name: document_text(name, project, sandbox) for name in names} or {"the answer": answer}
    for name, text in sources.items():
        if assertion.contains is not None and assertion.contains.lower() in text.lower():
            return AssertionResult(assertion.text, True, f"{name} contains {assertion.contains!r}")
        if assertion.pattern is not None and (found := re.search(assertion.pattern, text, re.MULTILINE)):
            return AssertionResult(assertion.text, True, f"{name} matches: {found.group(0)[:200]!r}")
    wanted = repr(assertion.contains) if assertion.contains is not None else f"/{assertion.pattern}/"
    return AssertionResult(assertion.text, False, f"{wanted} not found in {', '.join(sources)}")


class BaseGrader(Role):
    """Grades one run. Every kind first fails an assertion whose deliverable is missing, runs ``script`` assertions
    and checks ``contains`` and ``pattern`` ones in code; ``judge`` decides the rest, each kind its own way."""

    sandbox: Sandbox

    def grade(self, case: Eval, project: Path, answer_file: Path, *, script_timeout: float = 120) -> Grading:
        results: dict[str, AssertionResult] = {}
        answer = answer_file.read_text(encoding="utf-8") if answer_file.is_file() else ""
        for assertion in case.assertions:
            if missing := missing_deliverables(assertion, project):
                results[assertion.text] = AssertionResult(assertion.text, False,
                                                          "deliverable not found: " + ", ".join(missing))
            elif assertion.script is not None:
                result = run_script(assertion.script, project, self.sandbox, timeout=script_timeout)
                results[assertion.text] = AssertionResult(assertion.text, result.passed, result.evidence)
            elif assertion.contains is not None or assertion.pattern is not None:
                results[assertion.text] = check_text(assertion, project, answer, self.sandbox, case.deliverables)
        judged = [assertion for assertion in case.assertions if assertion.text not in results]
        usage = Usage()
        if judged:
            found, usage = self.judge(case, judged, project, answer_file)
            results.update({result.text: result for result in found})
        return Grading([results[assertion.text] for assertion in case.assertions], usage)

    @abstractmethod
    def judge(self, case: Eval, assertions: list[Assertion], project: Path,
              answer_file: Path) -> tuple[list[AssertionResult], Usage]:
        """A result for each of ``assertions``, with what judging them cost."""


def _task(case: Eval, project: Path, answer_file: Path, judged: list[Assertion],
          texts: dict[str, str] | None = None) -> str:
    texts = texts or {}
    files = "\n".join(f"- `{name}`" + (f" (as text: `{texts[name]}`)" if name in texts else "")
                      for name in case.deliverables)
    return (INSTRUCTIONS.format(answer=answer_file.relative_to(project), tool=GRADING_TOOL)
            + f"\n\n## The task the agent was given\n\n{case.prompt}"
            + (f"\n\n## What a good result looks like\n\n{case.expected_output}" if case.expected_output else "")
            + (DELIVERABLES.format(files=files) if case.deliverables else "")
            + "\n\n## Assertions\n\n" + "\n".join(f"- {assertion.text}" for assertion in judged))


AS_TEXT = Path(".verifier/text")


def _as_text(case: Eval, project: Path, sandbox: Sandbox) -> dict[str, str]:
    """Each deliverable that is a document (not plain text) converted to text beside the run, for a grader whose tools
    read text only: ``{deliverable: the text's path in the project}``."""
    found: dict[str, str] = {}
    for name in case.deliverables:
        kind = Path(name).suffix.lower().lstrip(".")
        if not (project / name).is_file() or kind in TEXT or not kind:
            continue
        target = AS_TEXT / f"{name}.txt"
        (project / target).parent.mkdir(parents=True, exist_ok=True)
        (project / target).write_text(document_text(name, project, sandbox), encoding="utf-8")
        found[name] = target.as_posix()
    return found


class AgenticGrader(BaseGrader):
    """An agent in a harness reads the run's project (read-only, in the runtime's sandbox) and hands in every
    assertion with ``submit_grading``: it reads what it needs; documents are converted to text for it first."""

    kind = "agentic"

    def __init__(self, runtime: Runtime):
        self.runtime = runtime

    @property
    def sandbox(self) -> Sandbox:  # type: ignore[override]
        return self.runtime.sandbox

    def describe(self) -> dict[str, Any]:
        return {"kind": self.kind, "harness": self.runtime.harness, "model": self.runtime.model}

    def judge(self, case: Eval, assertions: list[Assertion], project: Path,
              answer_file: Path) -> tuple[list[AssertionResult], Usage]:
        submission = GradingSubmission(assertions)
        texts = _as_text(case, project, self.sandbox)
        with submission.serve() as tool, self.runtime.conversation(project, tool) as talk:
            talk.send(_task(case, project, answer_file, assertions, texts))
            if submission.results is None:
                talk.send(f"You have not handed in the grading. Call `{GRADING_TOOL}` with every assertion.")
            usage = talk.usage
        if submission.results is None:
            raise ReflectionError("incomplete", f"the grader did not submit a grading for {case.name}")
        return submission.results, usage


JUDGE = """You grade one run of an AI agent on a task, against assertions about its result. You do not do the task.

For each assertion, decide whether the run meets it, and give the evidence: quote what in the deliverables (or the
final answer) shows it.
- PASS only with concrete evidence that the assertion holds. A deliverable with the right name but wrong content, or
  an answer that claims the work without showing it, is a FAIL.
- FAIL with evidence too: what is missing or wrong.
Answer with JSON only: {"results": [{"text": <the assertion, exactly as given>, "passed": <true|false>,
"evidence": <a quote or what is missing>}]}, one result per assertion asked."""


class ProceduralGrader(BaseGrader):
    """honed's code reads the run: the deliverables (documents converted to text in ``sandbox``, where pandoc and the
    like are) or, without deliverables, the final answer. Then ``model`` judges ``batch`` assertions per call (1: one
    call per assertion, as the harness-optimization study did). The run's text is the cached prefix every call shares,
    so a rubric of 60 criteria costs one full read and 59 cached ones. An answer the submission check refuses is asked
    again once, with the problems.

    Without a ``model``, only code-checked assertions can be graded: any other one fails with "needs a judge"."""

    kind = "procedural"

    def __init__(self, model: Model | None = None, *, sandbox: Sandbox | None = None, batch: int = 1,
                 attempts: int = 2, max_chars: int = 400_000):
        from honed.sandbox import Host

        if batch < 1 or attempts < 1:
            raise ValueError("batch and attempts must be at least 1")
        self.model, self.sandbox = model, sandbox or Host()
        self.batch, self.attempts, self.max_chars = batch, attempts, max_chars

    def describe(self) -> dict[str, Any]:
        return {"kind": self.kind, "model": self.model.name if self.model else None, "batch": self.batch}

    def run_text(self, case: Eval, project: Path, answer_file: Path) -> str:
        """What the judge reads: the task, what a good result looks like, the deliverables' text and the answer."""
        parts = [f"## The task the agent was given\n\n{case.prompt}"]
        if case.expected_output:
            parts.append(f"## What a good result looks like\n\n{case.expected_output}")
        for name in case.deliverables:
            body = document_text(name, project, self.sandbox) if (project / name).is_file() else "(not found)"
            parts.append(f"## Deliverable `{name}`\n\n{body}")
        answer = answer_file.read_text(encoding="utf-8") if answer_file.is_file() else ""
        parts.append(f"## The agent's final answer\n\n{answer or '(none)'}")
        text = "\n\n".join(parts)
        if len(text) > self.max_chars:
            raise ReflectionError("too_large", f"{case.name}: the run's text is {len(text):,} characters, more than "
                                               f"max_chars ({self.max_chars:,}); grade it agentically")
        return text

    def judge(self, case: Eval, assertions: list[Assertion], project: Path,
              answer_file: Path) -> tuple[list[AssertionResult], Usage]:
        if self.model is None:
            return [AssertionResult(a.text, False, "needs a judge: no model to grade it") for a in assertions], Usage()
        context = self.run_text(case, project, answer_file)
        found: list[AssertionResult] = []
        usage = Usage()
        for start in range(0, len(assertions), self.batch):
            group = assertions[start:start + self.batch]
            submission = GradingSubmission(group)
            schema = {"type": "object", "additionalProperties": False, "required": ["results"], "properties": {
                "results": {"type": "array", "items": {
                    "type": "object", "additionalProperties": False, "required": ["text", "passed", "evidence"],
                    "properties": {"text": {"type": "string", "enum": submission.asked},
                                   "passed": {"type": "boolean"}, "evidence": {"type": "string"}}}}}}
            prompt = "## Assertions\n\n" + "\n".join(f"- {assertion.text}" for assertion in group)
            for _ in range(self.attempts):
                try:
                    raw, done = self.model.answer_json(prompt, system=JUDGE, context=context, schema=schema)
                except ValueError as exc:  # Not JSON at all.
                    prompt += f"\n\nYour last answer was not JSON ({exc}). Answer with the JSON only."
                    continue
                usage += done.usage
                try:
                    submission.submit(raw.get("results", []) if isinstance(raw, dict) else raw)
                    break
                except ValueError as exc:
                    prompt += f"\n\nYour last answer was refused:\n{exc}\nAnswer again, complete."
            if submission.results is None:
                raise ReflectionError("incomplete", f"{self.model.name} gave no valid grading for {case.name}")
            found += submission.results
        return found, usage


def grade(case: Eval, project: Path, answer_file: Path, grader: Runtime | BaseGrader, *,
          script_timeout: float = 120) -> Grading:
    """Grade the run whose project folder is ``project`` with ``grader``: a ``BaseGrader``, or a runtime that grades as
    an ``AgenticGrader``."""
    chosen = grader if isinstance(grader, BaseGrader) else AgenticGrader(grader)
    return chosen.grade(case, project, answer_file, script_timeout=script_timeout)
