"""Whether a command's recorded result speaks for the command that matters in it.

A harness records how the whole script ended. ``pytest | tail`` ends as ``tail`` did, so a failing run is recorded as
a success. Such a result is ``unknown``, unless the output carries the test runner's own summary ("2 failed, 10 passed
in 1.2s"), which settles it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ...adapters import codex_exit_code

OK, FAIL, UNKNOWN = "ok", "fail", "unknown"

_HEREDOC = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_]\w*)\1")
_ERREXIT = re.compile(r"^set\s+(?:-[a-z]*e|.*-o\s+errexit)")
_PIPEFAIL = re.compile(r"^set\s+.*pipefail")
_EXITS_BAD = re.compile(r"^(?:exit|return)\s+[1-9]|^false\b")
_EXITS_SAVED = re.compile(r"^(?:exit|return)\s+[\"']?\$")  # exit $?, exit $code: the script passes a status on.
_PIPESTATUS = re.compile(r"pipestatus", re.IGNORECASE)
_BACKGROUND = re.compile(r"^\s*(?:command running in background|command was (?:manually )?(?:moved to|backgrounded))",
                         re.IGNORECASE)  # fmt: skip
# AEG also accepts abbreviated historical results as signals. The index requires the full native envelope.
_CODEX_SHORT_EXIT = re.compile(
    r"(?:(?:Chunk ID: |Wall time: )[^\n]*\n){0,2}(?:Process exited with code |Exit code: )(-?[0-9]{1,10})(?:\r?\n|\Z)"
)
_CODEX_RUNNING = re.compile(r"\A(?:(?!Output:).*\n){0,8}?Process running with session ID")

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_SUMMARIES = (
    # pytest: "==== 2 failed, 10 passed in 1.20s ====", and the same without the rule with -q.
    re.compile(r"^=*\s*((?:\d+ [a-z]+(?:, )?)+) in \d[\d.]*s\b", re.MULTILINE),
    re.compile(r"^\s*Tests:?\s+(.*\d+ (?:passed|failed).*)$", re.MULTILINE),  # Jest and Vitest.
    re.compile(r"^test result: (ok|FAILED)\b", re.MULTILINE),  # Cargo.
    re.compile(r"^Ran [1-9]\d* tests? in .*\n\s*(OK|FAILED)\b", re.MULTILINE),  # unittest.
)
_BAD = re.compile(r"\b[1-9]\d* (?:failed|errors?)\b|\bFAILED\b")
_GOOD = re.compile(r"\b[1-9]\d* passed\b|\bok\b|\bOK\b")


@dataclass(frozen=True)
class Part:
    """One command of a script, and the operator between it and the next one ('' for the last)."""

    text: str
    operator: str = ""


def split(script: str) -> list[Part]:
    """The commands of a shell script in order. Operators inside quotes, ``$(…)``, comments and here-documents do not
    separate commands. This reads syntax only: nothing is expanded or run."""
    parts: list[Part] = []
    start = index = depth = 0
    quote = ""
    pending: list[str] = []  # Here-documents whose body starts on the next line.
    text = script

    def close(operator: str, end: int) -> None:
        part = text[start:end].strip()
        if part:
            parts.append(Part(part, operator))
        elif parts and operator not in {"\n", ""} and parts[-1].operator == "\n":
            parts[-1] = Part(parts[-1].text, operator)

    while index < len(text):
        char = text[index]
        if char == "\\" and quote != "'":
            index += 2
            continue
        if quote:
            if char == quote:
                quote = ""
            index += 1
            continue
        if char in "'\"`":
            quote = char
        elif text.startswith("$(", index):
            depth += 1
            index += 2
            continue
        elif depth:
            depth += (char == "(") - (char == ")")
        elif char == "#" and (index == 0 or text[index - 1].isspace()):
            end = text.find("\n", index)
            end = len(text) if end < 0 else end
            text = text[:index] + text[end:]
            continue
        elif text.startswith("<<<", index):
            index += 3
            continue
        elif (found := _HEREDOC.match(text, index)) is not None:
            pending.append(found.group(2))
            index = found.end()
            continue
        elif char == "\n" and pending:
            end = index
            for word in pending:
                body = re.compile(rf"^\t*{re.escape(word)}[ \t]*$", re.MULTILINE).search(text, end)
                end = body.end() if body else len(text)
            pending = []
            close("\n", index)
            index = start = end
            continue
        elif char in "&|;\n":
            # ``2>&1``, ``&>file`` and ``>|`` redirect; they do not separate commands.
            if (char == "&" and (text[index - 1 : index] in {">", "<"} or text[index + 1 : index + 2] == ">")) or (
                char == "|" and text[index - 1 : index] == ">"
            ):
                index += 1
                continue
            operator = next((two for two in ("&&", "||", "|&", ";;") if text.startswith(two, index)), char)
            close("|" if operator == "|&" else operator, index)
            index += len(operator)
            start = index
            continue
        index += 1
    close("", len(text))
    return parts


def hidden(parts: list[Part], index: int) -> bool:
    """Whether the script can end well though its command at ``index`` failed."""
    before = [part.text for part in parts[:index]]
    errexit = any(_ERREXIT.match(text) for text in before)
    pipefail = any(_PIPEFAIL.match(text) for text in before)
    last = parts[-1].text
    if re.match(r"(?:if|while|until|!)\s", parts[index].text):
        return True
    piped = False
    for at in range(index, len(parts)):
        operator, following = parts[at].operator, parts[at + 1].text if at + 1 < len(parts) else None
        if operator == "&":
            return True
        if following is None:
            break
        if operator == "|":
            # After ``pytest &&`` a pipe belongs to the next command, unless a group closed before it.
            if (at == index or parts[at].text.count(")") > parts[at].text.count("(")) and not pipefail:
                piped = True
        elif piped:
            break
        elif operator == "||":
            return not _EXITS_BAD.match(following)
        elif operator in {";", "\n", ";;"} and not errexit:
            return not (_EXITS_SAVED.match(last) or _PIPESTATUS.search(last))
    return piped and not (_EXITS_SAVED.match(last) and _PIPESTATUS.search("\n".join(p.text for p in parts[index:])))


def summary(output: str) -> str | None:
    """What a test runner's own summary in ``output`` says: ``fail`` when any does, ``ok``, or None without one."""
    lines = [match.group(1) for pattern in _SUMMARIES for match in pattern.finditer(_ANSI.sub("", output))]
    if any(_BAD.search(line) for line in lines):
        return FAIL
    return OK if any(_GOOD.search(line) for line in lines) else None


def stated(output: str, harness: str, status: str | None) -> str | None:
    """What a shell command's result says of the whole script when the harness's own field does not: Codex writes the
    exit code into the output. ``unknown`` while the command still runs, None when nothing is said."""
    if _BACKGROUND.match(output):
        return UNKNOWN
    if harness == "codex" and status is None:
        if (code := codex_exit_code(output)) is not None:
            return OK if code == 0 else FAIL
        if short := _CODEX_SHORT_EXIT.match(output):
            return OK if int(short[1]) == 0 else FAIL
        return UNKNOWN if _CODEX_RUNNING.match(output) else None
    return None
