"""Keeping a loop honest about a held-out split.

- ``leaks``: text of a split's cases (ids, prompts, criteria) that a configuration contains. A configuration that
  quotes a test case has seen it; one that quotes a dev case is likely fitted to it (the study allowed "no
  task-specific hints").
- ``held_out_runs``: every verification on a held-out split recorded in the workspace, on any branch. A test split is
  for reporting: run it once per release, and count how often it was run.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from honed.resources.agent import AgentConfig
from honed.verification.evals import Evals

WORD = re.compile(r"[a-z0-9]+(?:['’.-][a-z0-9]+)*")


@dataclass(frozen=True)
class Leak:
    case: str
    file: str
    text: str


def _words(text: str) -> list[str]:
    return WORD.findall(text.lower())


def _shingles(words: list[str], size: int) -> set[tuple[str, ...]]:
    return {tuple(words[index:index + size]) for index in range(len(words) - size + 1)}


def agent_texts(agent: AgentConfig) -> dict[str, str]:
    """Every text of ``agent`` that is installed for a harness, by where it is kept: context, each skill's instructions
    and files, hooks, MCP servers, rules, workflows and commands, and extensions."""
    texts = {f"context/{name}": document.content for name, document in agent.context.items()}
    for name, skill in agent.skills.items():
        texts[f"skills/{name}/SKILL.md"] = f"{skill.description}\n{skill.instructions}"
        texts.update({f"skills/{name}/{path}": content for path, content in skill.files.items()})
    texts.update({f"hooks/{name}": _strings(hook.model_dump()) for name, hook in agent.hooks.items()})
    texts.update({f"mcp/{name}": _strings(server.model_dump()) for name, server in agent.mcps.items()})
    texts.update({resource.key: resource.content for resource in agent.resources.values()})
    texts.update({f"extensions/{extension.key}": extension.content for extension in agent.extensions.values()})
    return texts


def _strings(value: Any) -> str:
    """Every string in ``value``, a line each. Not JSON: its escapes (``\\n``) would run into the words."""
    if isinstance(value, dict):
        return "\n".join(f"{key}\n{_strings(item)}" for key, item in value.items())
    if isinstance(value, list | tuple):
        return "\n".join(_strings(item) for item in value)
    return value if isinstance(value, str) else ""


def _case_shingles(case: Any, words: int) -> set[tuple[str, ...]]:
    shingles: set[tuple[str, ...]] = set()
    for text in (case.prompt, case.expected_output, *(assertion.text for assertion in case.assertions)):
        shingles |= _shingles(_words(text), words)
    return shingles


def leaks(agent: AgentConfig, evals: Evals, *, words: int = 8, background: Evals | None = None) -> list[Leak]:
    """Runs of ``words`` words, or case ids, from ``evals`` that ``agent``'s files contain; one per case and file.
    With ``background`` (the whole benchmark), a run of words found in more than one of its cases is boilerplate
    ("PASS if the memo identifies…"), not a case's own, and does not count."""
    files = {name: (" ".join(_words(text)), _shingles(_words(text), words))
             for name, text in agent_texts(agent).items()}
    shared: set[tuple[str, ...]] = set()
    if background is not None:
        seen: set[tuple[str, ...]] = set()
        for other in background.evals:
            mine = _case_shingles(other, words)
            shared |= mine & seen
            seen |= mine
    found: list[Leak] = []
    for case in evals.evals:
        shingles = _case_shingles(case, words) - shared
        case_id = str(case.id)
        id_words = " ".join(_words(case_id))
        for name, (flat, theirs) in files.items():
            if len(case_id) >= 12 and id_words and id_words in flat:
                found.append(Leak(case_id, name, case_id))
                continue
            common = shingles & theirs
            if common:
                found.append(Leak(case_id, name, " ".join(min(common))))
    return found


def held_out_runs(agent: AgentConfig, subject: str) -> list[dict[str, Any]]:
    """The verifications of ``subject`` recorded in ``agent``'s workspace, on any branch, oldest first."""
    from honed.verification.record import all_verifications

    return [record for record in all_verifications(agent) if record.get("skill") == subject]
