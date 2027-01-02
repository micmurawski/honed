"""Whether sessions kept to written instructions: rules checked against what the agent did, without a model.

    {"id": "test-after-edit", "line": "Run the tests after your last edit.",
     "when": "action:edit file.matches:/\\.py$/", "need": "action:test status:success", "order": "after"}

A rule's conditions are written in the query language (``honed.sessions.query``) and matched against one **act** at a
time: one command of a shell script, one file of an edit, one message. ``ruff check && git commit`` is two acts in
order, so a rule can say what comes first.

* ``when`` alone: this must never happen.
* ``when`` with ``need`` and ``order``: every such act needs another one ``before`` or ``after`` it.
* ``when`` with ``forbid`` and ``order``: none of those may come ``before`` or ``after`` it.
* ``clear``: an act that makes an earlier one count no more: a lint is stale after the next edit.
* ``same: "file"``: the two acts must be on the same file.
* ``since``: the day the instruction was written. Sessions started before are not judged by it.

An answer is ``followed``, ``broken``, ``not applicable`` (``when`` never happened) or ``unknown``: what was recorded
does not tell. ``pytest | tail`` hides how the tests ended, a Python script that writes files does not say which, and
a subagent may have run the tests. Only ``broken`` is evidence against the agent, and following an instruction is not
evidence that the instruction helps.
"""

from __future__ import annotations

import json
import posixpath
import re
import shlex
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from fnmatch import fnmatchcase
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from .analysis.aeg.events import _arguments, _paths, canonical
from .analysis.aeg.exits import FAIL, OK, hidden, split
from .analysis.aeg.labels import _BIN, _RUNNER, _classified, is_meta
from .analysis.representations.steps import SHELL, _call, _decoded
from .models import Event
from .query import And, Node, Not, Or, Query, Term, parse
from .scanner.shell import _commands
from .session import Session
from .threads import Thread

Truth = bool | None  # None: what was recorded does not tell.
Verdict = Literal["followed", "broken", "unknown", "not applicable"]
SUCCESS, FAILURE, UNKNOWN = "success", "failure", "unknown"


class RuleError(ValueError):
    """A rule that cannot be read or checked."""


# --- Acts ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Act:
    """One thing that happened in a session: a command, a tool call on a file, or a message."""

    event_id: str
    kind: Literal["tool_call", "message"]
    actions: frozenset[str] = frozenset()  # Words every harness shares: edit, read, test, git, …, and honed's own.
    role: str = "assistant"
    tool: str = ""
    text: str = ""  # A message's text, or a call's arguments.
    commands: tuple[str, ...] = ()  # The command as written, and without what only starts it (uv run, git -C …).
    files: tuple[str, ...] | None = ()  # None: it touched files, but the record does not say which.
    result: str = ""
    status: str = UNKNOWN
    ran: Truth = True  # None: it may not have run (after a command that may have failed, or inside a loop).
    time: str | None = None

    @property
    def summary(self) -> str:
        said = self.commands[0] if self.commands else ", ".join(self.files) if self.files else self.text
        name = "" if self.commands or self.kind == "message" else f"{self.tool} "
        return re.sub(r"\s+", " ", name + said).strip()[:160]


# The call was refused or malformed: nothing was done.
_NEVER_RAN = re.compile(
    r"""\s*(?:\{"status": "failure", "text": ")?(?:<tool_use_error>|(?:Error: )?(?:The user doesn't want|"""
    r"InputValidationError|Permission (?:to use|for this)|\[Request interrupted|Claude requested permissions|"
    r"This (?:Bash )?command (?:requires approval|contains multiple operations\. The following|uses shell operators)|"
    r"\w+ command requires approval|\w+ in '[^'\n]*' needs approval|This non-interactive run cannot ask)|"
    r"PreToolUse:\S* (?:hook|\[))")
# What harnesses record as the user's words though nobody typed it.
_NOT_TYPED = re.compile(r"\s*(?:\[SYSTEM NOTIFICATION|<(?:task-notification|bash-|user-prompt-submit-hook)|"
                        r"This session is being continued from a previous conversation|\[Request interrupted)")
_EDITS = {"edit", "write"}
_READERS = re.compile(r"(?:cat|head|tail|sed -n|nl|less|more|bat|awk)\b")
_PRINTERS = re.compile(r"(?:cat|echo|printf)\b")
_REDIRECT = re.compile(r"(?<![\d&>])>>?\s*([^\s&|;<>]+)")
_SCRIPTED = re.compile(r"(?:python[\d.]*|uv run|node|deno|bun|ruby|perl)\b")
_WRITES = re.compile(r"write_text|write_bytes|writelines|\.write\(|writeFile|File\.write|shutil\.(?:copy|move)|"
                     r"open\([^)\n]*,\s*['\"][wax]")
_GIT_OPTIONS = re.compile(
    r"^git(?:\s+(?:-[cC]\s+(?:'[^']*'|\"[^\"]*\"|\S+)|--(?:git-dir|work-tree)[= ]\S+|--no-pager|-P))+")
_MODULE = re.compile(r"^python[\d.]* -m (?=\w)")
_SUBSTITUTION = re.compile(r"^s([/|#,@]).*\1.*\1\w*$", re.DOTALL)
_OPENS = re.compile(r"(?:for|while|until|if|case)\b")
_CLOSES = re.compile(r"(?:done|fi|esac)\b")
_ASSIGNED = re.compile(r"(?:export\s+)?([A-Za-z_]\w*)=(\"[^\"`]*\"|'[^']*'|[^\s\"'`]*)$")
_VARIABLE = re.compile(r"\$(?:\{(\w+)\}|(\w+))")
# ``"$VENV"/python``: a program in a folder nobody can name is still that program.
_UNNAMED_FOLDER = re.compile(r"^\"?\$\{?\w+\}?\"?/(?:[\w.-]+/)*(?=\w)")
_UNNAMED_PYTHON = re.compile(r"^\"?\$\{?\w+\}?\"?(?= -m \w)")  # ``$PY -m pytest``
# What only limits or detaches another command: macOS has no ``timeout``, so agents write one in Perl.
_WRAPPER = re.compile(r"^(?:perl -e\s*(['\"])[^'\"]*\bexec\b[^'\"]*\1|nohup|caffeinate(?: -\w+)*|nice(?: -n ?-?\d+)?|"
                      r"g?timeout(?: -\S+)* \d+\w?)\s+(?=\S)")
_ERREXIT = re.compile(r"set\s+(?:-[a-z]*e|.*errexit)")


def _plain(command: str) -> str:
    """``uv run pytest`` and ``.venv/bin/python -m pytest`` as ``pytest``; ``git -C app push`` as ``git push``."""
    command = _MODULE.sub("", _BIN.sub("", _RUNNER.sub("", command)))
    return _GIT_OPTIONS.sub("git", command)


def _resolved(path: str, cwd: str | None) -> str:
    if path.startswith(("/", "$", "~")) or cwd is None:
        return posixpath.normpath(path)
    return posixpath.normpath(posixpath.join(cwd, path))


def _filled(text: str, known: Mapping[str, str]) -> str:
    """A command with the variables the same script set to plain text; quoting is not told apart."""
    return _VARIABLE.sub(lambda found: known.get(found[1] or found[2], found[0]), text)


def _redirected(command: str) -> list[str]:
    """The files a command's output is written to, not what its quoted text or here-document mentions."""
    shown = command.split("\n")[0] if "<<" in command else command
    shown = re.sub(r"'[^']*[\s>][^']*'|\"[^\"]*[\s>][^\"]*\"", "''", shown)
    return [file.strip("'\"") for file in _REDIRECT.findall(shown) if not file.startswith("/dev/")]


def _words(command: str) -> tuple[str, ...] | None:
    """The words of a command that look like files; None when its quoting cannot be read."""
    try:
        words = shlex.split(command.split("<<")[0])[1:]
    except ValueError:
        return None
    return tuple(word for word in words if not word.startswith("-") and not _SUBSTITUTION.match(word)
                 and ("/" in word or re.search(r"\w\.\w{1,8}$", word)))


def _script_acts(event: Event, command: str, cwd: str | None, wrapped: bool, row: Any) -> Iterator[Act]:
    """The commands of one script in order, each with what its record shows of how it ended."""
    parts = split(command)
    variables: dict[str, str] = {}
    known: list[tuple[str, str] | None] = []
    for part in parts:
        assigned = _ASSIGNED.match(part.text)
        if assigned is None:
            filled = _UNNAMED_FOLDER.sub("", _WRAPPER.sub("", _filled(part.text, variables)))
            known.append(_classified(_UNNAMED_PYTHON.sub("python", filled)))
            continue
        known.append(None)
        value = _filled(assigned[2].strip("\"'"), variables)
        variables.pop(assigned[1], None)
        if "$" not in value:
            variables[assigned[1]] = value
    tests = [i for i, found in enumerate(known) if found and found[0] == "test"]
    real = [i for i, found in enumerate(known) if found]
    recorded = UNKNOWN if row is None or wrapped else row.result_status
    errexit = any(_ERREXIT.match(part.text) for part in parts)
    only_last_counts = not errexit and all(part.operator in {";", "\n"} for part in parts[:-1])
    ran: Truth = True
    block = 0
    previous = SUCCESS
    for i, (part, found) in enumerate(zip(parts, known, strict=True)):
        status = UNKNOWN
        if recorded == OK and not hidden(parts, i):
            status = SUCCESS
        elif recorded == FAIL and (real == [i] or only_last_counts and i == len(parts) - 1):
            status = FAILURE
        if status == UNKNOWN and tests == [i] and row is not None and row.test_summary:
            status = SUCCESS if row.test_summary == OK else FAILURE
        operator = parts[i - 1].operator if i else ""
        if operator == "&&":
            ran = False if ran is False or previous == FAILURE else None if previous == UNKNOWN else ran
        elif operator == "||":
            ran = False if ran is not False and previous == SUCCESS else None
        elif operator != "|":
            ran = None if recorded == FAIL and errexit else True
        if _CLOSES.match(part.text):
            block = max(0, block - 1)
        inside = block > 0
        if _OPENS.match(part.text):
            block += 1
        previous = SUCCESS if found is None else status
        if found is None:  # Only sets up: cd, export.
            if moved := re.match(r"cd\s+(.+)$", _filled(part.text, variables)):
                target = moved[1].strip("'\" ")
                cwd = _resolved(target, cwd) if re.fullmatch(r"[\w./@+ -]+", target) else None
            continue
        if ran is False:
            continue
        family, text = found
        sure = None if inside else ran
        plain = _plain(text)
        actions = {family, SHELL, "shell.exec"}
        if _READERS.match(plain):
            actions.add("read")
        words = _words(text)
        files = None if words is None else tuple(dict.fromkeys(_resolved(word, cwd) for word in words))
        common: dict[str, Any] = {
            "event_id": event.id, "kind": "tool_call", "tool": event.tool_name or "", "commands": (text, plain),
            "text": text, "result": "" if row is None else row.text, "status": status, "time": event.timestamp}
        written = _redirected(text) if _PRINTERS.match(plain) else []
        if written:
            for target in dict.fromkeys(written):
                yield Act(actions=frozenset(actions - {"read", "search"} | {"edit"}), ran=sure,
                          files=(_resolved(target, cwd),), **common)
            continue
        if status == FAILURE and family == "edit":
            continue  # Nothing was changed.
        if family == "edit" and recorded == FAIL and status != SUCCESS:
            sure = None  # Something in the script failed, perhaps this.
        if family == "edit" and files:
            for file in files:
                yield Act(actions=frozenset(actions), files=(file,), ran=sure, **common)
            continue
        yield Act(actions=frozenset(actions), files=None if family == "edit" else files, ran=sure, **common)
        if family != "test" and _SCRIPTED.match(plain) and _WRITES.search(command):
            yield Act(actions=frozenset({"edit", SHELL}), files=None, ran=None, **common)


def _once(event: Event, seen: set[tuple[str, str]]) -> bool:
    """Whether a call is met for the first time. A record can hold a call twice: history replayed on resuming, or a
    copy of a request, whose arguments can be spelled differently. Short IDs (``call_0``) are reused for other calls, so
    they prove nothing."""
    if not event.call_id or len(event.call_id) < 16:
        return True
    key = (event.call_id, event.tool_name or "")
    new = key not in seen
    seen.add(key)
    return new


def acts(events: Iterable[Any], seen: set[tuple[str, str]] | None = None) -> list[Act]:
    """What happened in one ordered stream of events. Calls that never ran and failed edits are left out, and so are
    calls in ``seen``, which the calls met here are added to."""
    events = [event if isinstance(event, Event) else Event.model_validate(event.model_dump()) for event in events]
    seen = set() if seen is None else seen
    results = {event.call_id: event for event in reversed(events) if event.kind == "tool_result" and event.call_id}
    found: list[Act] = []
    for event in events:
        if event.kind == "message" and event.role in {"user", "assistant"} and event.text.strip():
            if event.role == "user" and (is_meta(event.text) or _NOT_TYPED.match(event.text)):
                continue
            found.append(Act(event.id, "message", role=event.role, text=event.text, time=event.timestamp))
        elif event.kind == "tool_call" and _once(event, seen):
            result = results.get(event.call_id) if event.call_id else None
            row = canonical(result) if result is not None else None
            if result is not None and _NEVER_RAN.match(result.text or ""):
                continue
            event = _decoded(event)
            commands = _commands(event)
            if commands:
                for command, _, cwd, wrapped in commands:
                    found += _script_acts(event, command, cwd or event.cwd, wrapped, row)
                continue
            step, arguments = _call(event, lambda value: value), _arguments(event)
            status = UNKNOWN if row is None else {OK: SUCCESS, FAIL: FAILURE}.get(row.result_status or "", UNKNOWN)
            actions = {step.name, *([event.action_kind] if event.action_kind else [])}
            files: tuple[str, ...] | None = tuple(
                dict.fromkeys(_resolved(path, event.cwd) for path in _paths(event, arguments)))
            if actions & _EDITS:
                if status == FAILURE:
                    continue  # Nothing was changed.
                actions.add("edit")
                files = files or None
            text = arguments if isinstance(arguments, str) else json.dumps(arguments, ensure_ascii=False)
            for group in [(file,) for file in files] if files and "edit" in actions else [files]:
                found.append(Act(event.id, "tool_call", frozenset(actions), tool=event.tool_name or "", text=text,
                                 files=group, result="" if row is None else row.text, status=status,
                                 time=event.timestamp))
    return found


# --- Conditions ------------------------------------------------------------------------------


def _and(values: Iterable[Truth]) -> Truth:
    answer: Truth = True
    for value in values:
        if value is False:
            return False
        answer = None if value is None else answer
    return answer


def _not(value: Truth) -> Truth:
    return None if value is None else not value


def _or(values: Iterable[Truth]) -> Truth:
    return _not(_and(_not(value) for value in values))


@lru_cache(maxsize=256)
def _pattern(value: str, flags: int) -> re.Pattern[str]:
    return re.compile(value, flags)


def _fits(term: Term, value: str, sensitive: bool) -> bool:
    if term.regex:
        return _pattern(term.value, 0 if sensitive else re.IGNORECASE).search(value) is not None
    wanted = term.value if sensitive else term.value.casefold()
    value = value if sensitive else value.casefold()
    return {"is": value == wanted, "startswith": value.lstrip().startswith(wanted)}.get(term.operator, wanted in value)


def _action(act: Act, term: Term, sensitive: bool) -> Truth:
    """``action:edit``, ``action:test``, or as the index has it: ``action:file.patch``, ``action:file``."""
    if term.operator != "is":
        return any(_fits(term, action, sensitive) for action in act.actions)
    wanted = term.value.casefold()
    return any(action.casefold() == wanted or action.casefold().startswith(wanted + ".") for action in act.actions)


def _file(act: Act, term: Term, sensitive: bool) -> Truth:
    """A path like ``$TMPDIR/a.py`` shows its end, not its folder: what does not match it may still match the file."""
    if act.files is None:
        return None
    if any(_fits(term, file, sensitive) for file in act.files):
        return True
    return None if any("$" in file for file in act.files) else False


def _status(act: Act, term: Term, sensitive: bool) -> Truth:
    if act.kind != "tool_call":
        return False
    wanted = term.value.casefold()
    if wanted not in {SUCCESS, FAILURE, UNKNOWN}:
        raise RuleError(f"status:{term.value}: use success, failure or unknown")
    return act.status == wanted if UNKNOWN in {wanted} or act.status != UNKNOWN else None


def _said(*roles: str) -> Callable[[Act, Term, bool], Truth]:
    return lambda act, term, sensitive: (
        act.kind == "message" and act.role in roles and _fits(term, act.text, sensitive))


FIELDS: dict[str, Callable[[Act, Term, bool], Truth]] = {
    "action": _action,
    "file": _file,
    "status": _status,
    "shell": lambda act, term, sensitive: any(_fits(term, command, sensitive) for command in act.commands),
    "tool": lambda act, term, sensitive: act.kind == "tool_call" and _fits(term, act.tool, sensitive),
    "call": lambda act, term, sensitive: act.kind == "tool_call" and _fits(term, act.text, sensitive),
    "result": lambda act, term, sensitive: act.kind == "tool_call" and _fits(term, act.result, sensitive),
    "kind": lambda act, term, sensitive: _fits(term, act.kind, sensitive),
    "user": _said("user"),
    "assistant": _said("assistant"),
    "message": _said("user", "assistant"),
}
"""The query fields a rule can use, and how an act answers each."""


def _holds(node: Node, act: Act, sensitive: bool) -> Truth:
    if isinstance(node, And):
        return _and(_holds(item, act, sensitive) for item in node.items)
    if isinstance(node, Or):
        return _or(_holds(item, act, sensitive) for item in node.items)
    if isinstance(node, Not):
        return _not(_holds(node.item, act, sensitive))
    return FIELDS[node.field](act, node, sensitive)


def _terms(node: Node) -> Iterator[Term]:
    if isinstance(node, Term):
        yield node
    elif isinstance(node, Not):
        yield from _terms(node.item)
    else:
        for item in node.items:
            yield from _terms(item)


def _condition(rule: str, name: str, text: str) -> Query:
    try:
        query = parse(text)
        if query.node is None:
            raise RuleError("is empty")
        if query.select != "event" or query.count is not None or query.pattern_type == "lexical":
            raise RuleError("select:, count: and patterntype:lexical have no meaning in a rule")
        for term in _terms(query.node):
            if term.field not in FIELDS:
                what = f"{term.value!r} has no field" if term.field == "content" else f"{term.field}: cannot be used"
                raise RuleError(f"{what}; a rule's fields are {', '.join(FIELDS)}")
            if term.field == "status":
                _status(Act("", "tool_call"), term, False)
    except ValueError as error:
        raise RuleError(f"rule {rule!r}, {name}: {error}") from None
    return query


def _match(query: Query, act: Act) -> Truth:
    assert query.node is not None
    value = _holds(query.node, act, query.case_sensitive)
    return value if value is False else _and((value, act.ran))


# --- Rules -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Rule:
    """One instruction as conditions on acts. See the module's description."""

    id: str
    when: str
    line: str = ""  # The instruction, word for word.
    need: str | None = None
    forbid: str | None = None
    order: Literal["before", "after"] | None = None
    clear: str | None = None
    same: Literal["file"] | None = None
    since: str | None = None
    queries: Mapping[str, Query] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        for name in ("id", "when"):
            if not isinstance(getattr(self, name), str) or not getattr(self, name).strip():
                raise RuleError(f"a rule needs {name!r}, a text")
        where = f"rule {self.id!r}"
        if self.need is not None and self.forbid is not None:
            raise RuleError(f"{where}: give need or forbid, not both; write two rules")
        ordered = self.need is not None or self.forbid is not None
        if ordered and self.order not in {"before", "after"}:
            raise RuleError(f"{where}: with need or forbid, order must be before or after")
        if not ordered and (self.order or self.clear or self.same):
            raise RuleError(f"{where}: order, clear and same belong to need or forbid")
        if self.same not in {None, "file"}:
            raise RuleError(f"{where}: same can only be file")
        if self.since is not None:
            try:
                date.fromisoformat(self.since)
            except (TypeError, ValueError):
                raise RuleError(f"{where}: since must be a day, like 2026-12-31") from None
        given = {name: getattr(self, name) for name in ("when", "need", "forbid", "clear")}
        if wrong := [name for name, text in given.items() if text is not None and not isinstance(text, str)]:
            raise RuleError(f"{where}: {wrong[0]} must be a query, as text")
        object.__setattr__(self, "queries", {name: _condition(self.id, name, text) for name, text in given.items()
                                             if text is not None})  # fmt: skip

    @classmethod
    def from_dict(cls, data: Any) -> Rule:
        if not isinstance(data, dict):
            raise RuleError("a rule is a JSON object")
        names = [name for name in cls.__dataclass_fields__ if name != "queries"]
        if unknown := sorted(set(data) - set(names)):
            raise RuleError(f"rule {data.get('id')!r}: unknown {', '.join(unknown)}; a rule has {', '.join(names)}")
        if missing := [name for name in ("id", "when") if name not in data]:
            raise RuleError(f"rule {data.get('id')!r} needs {missing[0]!r}")
        return cls(**data)


def load_rules(path: str | Path) -> list[Rule]:
    """The rules of a ``.jsonl`` file: one JSON object per line."""
    rules: list[Rule] = []
    for number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rules.append(Rule.from_dict(json.loads(line)))
        except ValueError as error:
            raise RuleError(f"{path}, line {number}: {error}") from None
    if len({rule.id for rule in rules}) != len(rules):
        raise RuleError(f"{path}: two rules have the same id")
    if not rules:
        raise RuleError(f"{path} has no rules")
    return rules


# --- Checking --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Moment:
    """One time a rule applied: the act, and what came of it."""

    event_id: str
    act: str
    verdict: Literal["followed", "broken", "unknown"]
    why: str = ""  # For unknown: what the record does not tell.


@dataclass(frozen=True)
class Check:
    """One rule in one session."""

    rule: str
    session_id: str
    native_id: str
    moments: tuple[Moment, ...]

    @property
    def verdict(self) -> Verdict:
        """``broken`` when it was broken once, else ``unknown`` when that cannot be told once."""
        found = {moment.verdict for moment in self.moments}
        return "broken" if "broken" in found else "unknown" if "unknown" in found else (
            "followed" if found else "not applicable")

    def count(self, verdict: str) -> int:
        return sum(moment.verdict == verdict for moment in self.moments)

    def to_dict(self) -> dict[str, Any]:
        return {"session": self.session_id, "native_id": self.native_id, "verdict": self.verdict,
                "times": {name: self.count(name) for name in ("followed", "broken", "unknown")},
                "moments": [vars(moment) for moment in self.moments if moment.verdict != "followed"]}


@dataclass(frozen=True)
class RuleResult:
    """One rule over every session it was asked of."""

    rule: Rule
    checks: tuple[Check, ...]

    def sessions(self, verdict: Verdict) -> list[Check]:
        return [check for check in self.checks if check.verdict == verdict]

    def to_dict(self) -> dict[str, Any]:
        names: tuple[Verdict, ...] = ("followed", "broken", "unknown", "not applicable")
        return {"rule": self.rule.id, "line": self.rule.line,
                "sessions": {name: len(self.sessions(name)) for name in names},
                "times": {name: sum(check.count(name) for check in self.checks) for name in names[:3]},
                "checks": [check.to_dict() for check in self.checks if check.verdict != "not applicable"]}


def _same_file(one: Act, other: Act) -> Truth:
    if one.files is None or other.files is None:
        return None
    unsure = False
    for a in one.files:
        for b in other.files:
            if a == b or ("*" in b and fnmatchcase(a, b)) or a.startswith(b.rstrip("/") + "/"):
                return True
            relative = not a.startswith("/") or not b.startswith("/")
            unnamed = any(sign in path for sign in "$~" for path in (a, b))
            unsure |= unnamed or relative and posixpath.basename(a) == posixpath.basename(b)
    return None if unsure else False


class _Stream:
    """One thread's acts, with each condition's answers worked out once."""

    def __init__(self, found: list[Act]) -> None:
        self.acts = found
        self.answers: dict[tuple[str, bool], list[Truth]] = {}
        last = max((i for i, act in enumerate(found) if act.kind == "tool_call"), default=-1)
        self.finished = any(act.kind == "message" and act.role == "assistant" for act in found[last + 1 :])

    def of(self, query: Query) -> list[Truth]:
        key = (query.text, query.case_sensitive)
        if key not in self.answers:
            self.answers[key] = [_match(query, act) for act in self.acts]
        return self.answers[key]

    def reached(self, rule: Rule, at: int, query: Query) -> Truth:
        """Whether an act ``query`` describes comes before (or after) the act ``at``, with no ``clear`` between."""
        wanted = self.of(query)
        clear = self.of(rule.queries["clear"]) if "clear" in rule.queries else None
        steps = range(at - 1, -1, -1) if rule.order == "before" else range(at + 1, len(self.acts))
        open_: Truth = True
        answer: Truth = False
        for i in steps:
            if wanted[i] is not False:
                same = _same_file(self.acts[at], self.acts[i]) if rule.same else True
                answer = _or((answer, _and((wanted[i], same, open_))))
                if answer:
                    return True
            if clear is not None and clear[i] is not False:
                open_ = _and((open_, _not(clear[i])))
                if open_ is False:
                    break
        return answer


def _elsewhere(rule: Rule, act: Act, others: Sequence[_Stream]) -> bool:
    """Whether another thread of the session did, on the right side in time, what the rule needs."""
    for other in others:
        for candidate, truth in zip(other.acts, other.of(rule.queries["need"]), strict=True):
            if truth is not False and (act.time is None or candidate.time is None or (
                    candidate.time <= act.time if rule.order == "before" else candidate.time >= act.time)):
                return True
    return False


def _moments(rule: Rule, stream: _Stream, others: Sequence[_Stream]) -> Iterator[Moment]:
    for at, applies in enumerate(stream.of(rule.queries["when"])):
        if applies is False:
            continue
        act, why = stream.acts[at], ""
        kept: Truth = False
        if "need" in rule.queries:
            kept = stream.reached(rule, at, rule.queries["need"])
            if kept is None:
                why = "something that may be what it needs was recorded, but not how it ended or on what"
            elif not kept and _elsewhere(rule, act, others):
                kept, why = None, "another thread of the session may have done it"
            elif not kept and rule.order == "after" and not stream.finished:
                kept, why = None, "the record stops before the agent's answer"
        elif "forbid" in rule.queries:
            kept = _not(stream.reached(rule, at, rule.queries["forbid"]))
            why = "" if kept is not None else "something that may be what it forbids was recorded"
        if applies is None:
            if kept:
                continue  # Nothing to hold against it, whether it happened or not.
            kept, why = None, "the record does not tell whether this happened, or on which file"
        yield Moment(act.event_id, act.summary, "unknown" if kept is None else "followed" if kept else "broken", why)


def check_rules(histories: Iterable[Session | Thread], rules: Sequence[Rule]) -> list[RuleResult]:
    """Check every rule in every session. A session's subagents are held to the rules too; the order of acts is
    judged within one thread."""
    checks: dict[str, list[Check]] = {rule.id: [] for rule in rules}
    for history in histories:
        threads = history.threads if isinstance(history, Session) else (history,)
        seen: set[tuple[str, str]] = set()
        # The longest thread first: a copy of some of its calls in another thread is the one to leave out.
        streams = [_Stream(acts(thread.events, seen))
                   for thread in sorted(threads, key=lambda thread: -len(thread.events))]
        metadata = history.metadata
        session_id = history.id if isinstance(history, Session) else history.session_id
        started = str(metadata.started_at or min((act.time for stream in streams for act in stream.acts if act.time),
                                                 default=""))[:10]
        for rule in rules:
            moments: list[Moment] = []
            if rule.since is None or not started or started >= rule.since:
                for stream in streams:
                    moments += _moments(rule, stream, [other for other in streams if other is not stream])
            checks[rule.id].append(Check(rule.id, session_id, metadata.native_id, tuple(moments)))
    return [RuleResult(rule, tuple(checks[rule.id])) for rule in rules]


__all__ = ["Act", "Check", "Moment", "Rule", "RuleError", "RuleResult", "acts", "check_rules", "load_rules"]
