"""Free-form questions. A model only picks which typed query to run; the numbers always come from the query."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterable
from typing import Any

from ..representation import Analysis, Answer, QuerySpec, UnsupportedQuery

Complete = Callable[[str], str]  # prompt in, model text out


def _bindings(representations: Iterable[Analysis]) -> dict[str, tuple[Analysis, QuerySpec]]:
    bound: dict[str, tuple[Analysis, QuerySpec]] = {}
    for rep in representations:
        for q in rep.queries():
            name = f"{rep.method}__{q.name}"
            if name in bound:
                raise ValueError(f"duplicate analysis tool {name!r}. Pass one view per method or ask each separately.")
            bound[name] = (rep, q)
    return bound


def _definition(name: str, spec: QuerySpec) -> dict[str, Any]:
    return {
        "name": name,
        "description": spec.question + (" Best method for this question." if spec.best else ""),
        "input_schema": {
            "type": "object",
            "properties": {k: {key: value for key, value in v.items() if key != "required"}
                           for k, v in spec.params.items()},
            "required": [k for k, v in spec.params.items() if v["required"]],
            "additionalProperties": False,
        },
    }


def tools(representations: Iterable[Analysis]) -> list[dict[str, Any]]:
    """Every available query as a tool definition, with an unambiguous owner."""
    return [_definition(name, spec) for name, (_, spec) in _bindings(representations).items()]


PROMPT = """Pick the one tool that answers the question. You do not see the sessions, only the tools.
If no tool really answers it, do not pick the closest one: say what is missing.
Reply with JSON only: {{"tool": "<name>", "input": {{...}}}} or {{"cannot": "<what is missing>"}}

Tools:
{tools}

Question: {question}"""


def ask(representations: Analysis | Iterable[Analysis], question: str, complete: Complete) -> Answer:
    """Answer a question in plain words. ``complete`` sees the question and the tool list, never session text."""
    bound = _bindings([representations] if isinstance(representations, Analysis) else representations)
    listing = [_definition(name, spec) for name, (_, spec) in bound.items()]
    reply = complete(PROMPT.format(tools=json.dumps(listing, indent=1), question=question))
    found = re.search(r"\{.*\}", reply, re.DOTALL)
    if not found:
        raise ValueError(f"the model did not reply with JSON: {reply[:200]!r}")
    choice = json.loads(found.group())
    if "cannot" in choice:
        raise UnsupportedQuery(choice["cannot"])
    if choice.get("tool") not in bound:
        raise ValueError(f"the model picked an unknown tool: {choice.get('tool')!r}")
    rep, spec = bound[choice["tool"]]
    return rep.query(spec.name, **choice.get("input", {}))
