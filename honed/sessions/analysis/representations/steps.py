"""Recorded sessions of any harness as the steps a representation compares.

Harnesses record the same act differently: Claude calls ``Bash`` with ``command``, Codex ``exec_command`` with ``cmd``;
Claude loads a skill with a tool, Codex reads its ``SKILL.md``. A step has one vocabulary for all of them, built on
the index's normalized events, so nothing here reads a harness's own format.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field, replace
from typing import Any

from ...models import Event
from ...redact import Redaction
from ...scanner.shell import _commands
from ...scanner.skills import skills_loaded
from ...session import Session
from ...threads import Thread, selected_threads
from ..aeg.events import _PATH_KEYS, _arguments, _branches, _command, _paths, canonical
from ..aeg.labels import settled
from ..representation import _session_key

SHELL, SKILL = "shell", "skill"
_NAMES = {
    "shell.exec": SHELL,
    "file.read": "read",
    "file.write": "write",
    "file.patch": "edit",
    "search.text": "search",
    "search.web": "web search",
    "agent.spawn": "spawn agent",
    "agent.message": "message agent",
    "agent.wait": "wait for agent",
    "agent.cancel": "cancel agent",
}
# Tools the index leaves as ``custom``, by their own name in lower case.
_ALIASES = {
    **dict.fromkeys(("edit_file", "multiedit", "multi_edit", "multi_replace_file_content", "patch"), "edit"),
    **dict.fromkeys(("ls", "list", "list_dir", "list_directory"), "list"),
    **dict.fromkeys(("find", "grep_search", "find_by_name", "codebase_search"), "search"),
    **dict.fromkeys(("websearch", "web_search"), "web search"),
    **dict.fromkeys(("webfetch", "web_fetch", "read_url_content"), "web fetch"),
    "sendmessage": "message agent",
}
_SKILL_TOOLS = {"skill", "use_skill", "load_skill"}
# Arguments that say how a call was made, or hold a file's text, not what it did.
_QUIET = {
    *_PATH_KEYS,
    "description",
    "timeout",
    "timeout_ms",
    "yield_time_ms",
    "max_output_tokens",
    "workdir",
    "cwd",
    "Cwd",
    "run_in_background",
    "Path",
    "WaitMsBeforeAsync",
    "toolSummary",
    "toolAction",
    "offset",
    "limit",
    "StartLine",
    "EndLine",
    "replace_all",
    "old_string",
    "oldString",
    "oldText",
    "patch",
    "patchText",
}
_OUTPUT_LIMIT = 2000
_REQUEST_COPY = "api-request-blob"  # How Claude's record marks the copy of a request.


@dataclass
class Step:
    """One thing the agent did or said."""

    kind: str  # "tool", "message" or "thinking"
    name: str = ""  # What was done, in words every harness shares: shell, read, edit, …; else the tool's own name.
    input: dict[str, Any] = field(default_factory=dict)  # Without paths and commands, which have their own fields.
    text: str = ""  # What was said, for messages and thinking.
    output: str = ""  # What the tool answered.
    error: bool = False  # It failed, as far as the record shows: a command can hide that (see ``unclear``).
    unclear: bool = False  # Nothing tells how it ended: ``pytest | tail`` without the test runner's summary.
    commands: tuple[str, ...] = ()  # The shell scripts it submitted.
    paths: tuple[str, ...] = ()
    skills: tuple[str, ...] = ()  # The skills it loaded.
    event_id: str | None = None


@dataclass
class StepCase:
    """One history as steps, with the labels the caller gave it. ``id`` is the harness's own session ID when there is
    one case per session."""

    id: str
    steps: list[Step]
    outcome: bool | None = None  # True passed, False failed, None not known.
    task: str | None = None  # Cases with the same task are fair to compare.
    harness: str | None = None
    session_id: str | None = None
    prompt: str = ""


Outcomes = Mapping[str, bool] | Callable[[StepCase], bool | None] | None
Tasks = Mapping[str, str] | Callable[[StepCase], str | None] | None


def _clean(value: Any, cwd: str | None, redaction: Redaction) -> Any:
    """Paths relative to the project, so the same act in two checkouts reads the same; then redacted."""
    if isinstance(value, dict):
        return {key: _clean(item, cwd, redaction) for key, item in value.items()}
    if isinstance(value, list):
        return [_clean(item, cwd, redaction) for item in value]
    if not isinstance(value, str):
        return value
    if cwd and len(cwd) > 1:
        value = re.sub(re.escape(cwd) + r"(/|(?![\w.-]))", lambda found: "" if found[1] else ".", value)
    return redaction.text(value)


def _decoded(event: Event) -> Event:
    """Antigravity records every argument as JSON text (``'"ls -la"'``, ``'300'``), and some paths as ``Path``; the
    other harnesses record values."""
    if event.harness != "antigravity" or not isinstance(event.arguments, dict):
        return event
    given = {}
    for key, value in event.arguments.items():
        try:
            given[key] = json.loads(value, strict=False) if isinstance(value, str) else value
        except ValueError:
            given[key] = value
    if isinstance(given.get("Path"), str):
        given.setdefault("path", given["Path"])
    return event.model_copy(update={"arguments": given})


def _call(event: Event, clean: Callable[[Any], Any]) -> Step:
    event = _decoded(event)
    arguments = _arguments(event)
    commands = tuple(command for command, *_ in _commands(event))
    skills = tuple(skills_loaded(event))
    native = (event.tool_name or "tool").removeprefix("functions.")
    name = SHELL if commands else _NAMES.get(event.action_kind or "") or _ALIASES.get(native.lower(), native)
    if native.lower() in _SKILL_TOOLS:
        name = SKILL
    if name == SHELL or name == SKILL:
        given: dict[str, Any] = {}
    elif isinstance(arguments, dict):
        given = {key: value for key, value in arguments.items() if key not in _QUIET}
        if name == "edit" and "*** " in str(given.get("input", "")):  # A patch: its files are in ``paths``.
            given.pop("input")
    else:
        given = {} if arguments is None or name == "edit" else {"input": str(arguments)}
    return Step("tool", name, clean(given), commands=tuple(map(clean, commands)), skills=skills,
                paths=tuple(map(clean, _paths(event, arguments))), event_id=event.id)  # fmt: skip


def _without_copies(events: Iterable[Event]) -> list[Event]:
    """The events without what the record holds twice: Claude can keep a copy of a request beside its messages, and a
    resumed or converted session replays its history.

    A call ID names one call, unless it is short (``call_0``): harnesses reuse those. A message has no such ID, so an
    agent that says the same twice is believed, unless the second is a request's copy or the record replays calls.
    """
    events = list(events)
    seen: set[tuple[str, ...]] = set()
    copied: set[str] = set()
    for event in events:
        if event.kind in {"tool_call", "tool_result"} and len(event.call_id or "") >= 16:
            key = (event.kind, event.call_id or "")
            if key in seen:
                copied.add(event.id)
            seen.add(key)
    replays = any(event.id in copied and event.native_type != _REQUEST_COPY for event in events)
    for event in events:
        if event.kind in {"message", "thinking"}:
            said = (event.kind, event.role or "", event.text.strip())
            if said in seen and (replays or event.native_type == _REQUEST_COPY):
                copied.add(event.id)
            seen.add(said)
    return [event for event in events if event.id not in copied]


def steps_from_events(events: Iterable[Event], *, cwd: str | None = None,
                      redaction: Redaction | None = None) -> list[Step]:  # fmt: skip
    """The steps of one ordered stream of events: each tool call with its answer, each message and thought,
    once each."""
    redaction = Redaction() if redaction is None else redaction
    steps: list[Step] = []
    calls: dict[str, Step] = {}
    scripts: dict[str, str | None] = {}
    for event in _without_copies(events):
        clean = lambda value, at=cwd or event.cwd: _clean(value, at, redaction)
        if event.kind == "tool_call":
            step = _call(event, clean)
            steps.append(step)
            if event.call_id:
                calls[event.call_id] = step
                scripts[event.call_id] = _command(_decoded(event))
        elif event.kind in {"tool_progress", "tool_result"}:
            answered, row = calls.get(event.call_id or ""), canonical(event)
            if answered is not None and row is not None:
                answered.output = clean((event.text or "")[:_OUTPUT_LIMIT])
                ended = settled(scripts.get(event.call_id or ""), row)
                answered.error, answered.unclear = ended == "fail", ended == "unknown"
        elif (event.kind == "message" and event.role == "assistant" or event.kind == "thinking") and event.text.strip():
            row = canonical(event)
            if row is not None and row.kind != "api_error":
                kind = "message" if event.kind == "message" else "thinking"
                steps.append(Step(kind, text=clean(event.text.strip()), event_id=event.id))
    return steps


def _case(thread: Thread, id: str, redaction: Redaction | None) -> StepCase:
    metadata = thread.metadata
    events = [event if isinstance(event, Event) else Event.model_validate(event.model_dump())
              for event in thread.events]  # fmt: skip
    # The branch the work ended on; the abandoned ones of a tree-shaped record are not what led to the outcome.
    stream = next((branch for _, branch, abandoned in _branches(events) if not abandoned), events)
    prompt = next((e.text for e in stream if e.kind == "message" and e.role == "user" and e.text.strip()), "")
    clean = Redaction() if redaction is None else redaction
    return StepCase(id, steps_from_events(stream, cwd=metadata.cwd, redaction=redaction), harness=metadata.harness,
                    session_id=thread.session_id, prompt=_clean(prompt.strip(), metadata.cwd, clean))  # fmt: skip


def step_cases(histories: Iterable[Any], *, outcomes: Outcomes = None, tasks: Tasks = None,
               redaction: Redaction | None = None) -> list[StepCase]:  # fmt: skip
    """Cases from sessions or threads of any harness (``StepCase`` objects pass through). Empty ones are left out.

    ``outcomes`` and ``tasks`` are your labels: a function of the case, or a mapping by the harness's session ID, the
    indexed session ID or a thread ID. A transcript does not record whether the work succeeded, so it is never
    guessed. A label that names no case is an error: it is a mistyped ID, or a session the query left out.
    """
    cases: list[StepCase] = []
    names: list[set[str]] = []
    positions: dict[tuple[str, str, str], int] = {}
    snapshots: dict[tuple[str, str], tuple[str, str]] = {}
    prepared: dict[str, StepCase] = {}
    for history in histories:
        if isinstance(history, StepCase):
            if history.id in prepared:
                if prepared[history.id] != history:
                    raise ValueError(f"conflicting prepared cases for {history.id!r}")
                continue
            prepared[history.id] = history
            cases.append(replace(history))
            names.append({history.id})
            continue
        threads = selected_threads(history)
        _session_key(history.session, snapshots)
        for thread in threads:
            native = thread.metadata.native_id
            whole = isinstance(history, Session) and len(threads) == 1
            # Resolve all aliases before assigning grades. Selecting the root explicitly and via its
            # session gives one observation, with the same canonical name in either input order.
            case_id = native if whole else f"{native}/{thread.id}"
            index = positions.setdefault(thread.key, len(cases))
            if index == len(cases):
                cases.append(_case(thread, case_id, redaction))
                names.append(set())
            elif whole:
                cases[index].id = native
            names[index].update((case_id, thread.id))
            if isinstance(history, Session):
                names[index].update((native, thread.session_id))
    counts = Counter(case.id for case in cases)
    for number, case in enumerate(cases):  # The same native ID in two sources, e.g. a session and its copy.
        if counts[case.id] > 1:
            case.id = f"{case.id}@{case.harness}-{number}"
            names[number].add(case.id)
    for labels, attribute in ((outcomes, "outcome"), (tasks, "task")):
        if labels is None:
            continue
        if callable(labels):
            for case in cases:
                setattr(case, attribute, labels(case))
            continue
        unknown = sorted(set(labels) - set().union(*names))
        if unknown:
            raise LookupError(f"{len(unknown)} {attribute} label(s) name no selected session: {', '.join(unknown[:3])}")
        for case, known in zip(cases, names, strict=True):
            values = {labels[name] for name in known if name in labels}
            if len(values) > 1:
                raise ValueError(f"conflicting {attribute} labels for {case.id!r}")
            if values:
                setattr(case, attribute, values.pop())
    return [case for case in cases if case.steps]


def step_text(step: Step, limit: int = 600) -> str:
    """One step as text: ``tool: what it was given``, or what was said."""
    if step.kind != "tool":
        text = step.text
    else:
        given = [value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
                 for value in step.input.values()]  # fmt: skip
        text = f"{step.name}: " + " ".join([*step.commands, *step.paths, *given, *(
            step.skills if step.name == SKILL else ())])  # fmt: skip
        text = re.sub(r"[^\s'\"]*/bin/(?=\w)", "", text)  # /long/path/.venv/bin/pytest reads as pytest.
    return re.sub(r"\s+", " ", text).strip()[:limit] or "-"


def _of(*kinds: str) -> Callable[[Step], str | None]:
    return lambda step: step_text(step) if step.kind in kinds else None


TEXTS: dict[str, Callable[[Step], str | None]] = {
    "actions": _of("tool"),
    "all": _of("tool", "message"),
    "messages": _of("message"),
    "thinking": _of("thinking"),
    "skills": lambda step: step.skills[0] if step.skills else None,
}
"""Which text of a step to compare, by name."""

__all__ = ["TEXTS", "Outcomes", "Step", "StepCase", "Tasks", "step_cases", "step_text", "steps_from_events"]
