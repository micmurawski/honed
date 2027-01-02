"""Free-form questions. A model only picks which typed query to run; the numbers always come from the query."""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from typing import Any

from .core import Answer, Representation, UnsupportedQuery

Complete = Callable[[str], str]  # prompt in, model text out


def tools(representations: list[Representation]) -> list[dict[str, Any]]:
    """Every query as a tool definition, for an agent that wants to ask several questions in a row."""
    out = []
    for rep in representations:
        for q in rep.queries():
            out.append(
                {
                    "name": f"{rep.method}__{q.name}",
                    "description": q.question + (" Best method for this question." if q.best else ""),
                    "input_schema": {
                        "type": "object",
                        "properties": {k: {"type": v["type"]} for k, v in q.params.items()},
                        "required": [k for k, v in q.params.items() if v["required"]],
                    },
                }
            )
    return out


PROMPT = """Pick the one tool that answers the question. You do not see the sessions, only the tools.
If no tool really answers it, do not pick the closest one: say what is missing.
Reply with JSON only: {{"tool": "<name>", "input": {{...}}}} or {{"cannot": "<what is missing>"}}

Tools:
{tools}

Question: {question}"""


def ask(representations: Representation | list[Representation], question: str, complete: Complete) -> Answer:
    """Answer a question in plain words. ``complete`` sees the question and the tool list, never session text."""
    reps = [representations] if isinstance(representations, Representation) else list(representations)
    listing = tools(reps)
    reply = complete(PROMPT.format(tools=json.dumps(listing, indent=1), question=question))
    found = re.search(r"\{.*\}", reply, re.DOTALL)
    if not found:
        raise ValueError(f"the model did not reply with JSON: {reply[:200]!r}")
    choice = json.loads(found.group())
    if "cannot" in choice:
        raise UnsupportedQuery(choice["cannot"])
    if choice.get("tool") not in {t["name"] for t in listing}:
        raise ValueError(f"the model picked an unknown tool: {choice.get('tool')!r}")
    method, name = choice["tool"].split("__", 1)
    rep = next(r for r in reps if r.method == method)
    return rep.query(name, **choice.get("input", {}))
