"""Taking a reflection across a hand edit: what it said of the sections the edit left as they were still holds.

A reflection's citations are lines of the revision it judged. ``carry`` points them at the same lines of a later
revision, and leaves out what it said of the sections that changed. It keeps the reflection's ID, and records in
``evidence["carried"]`` which revision it was made on and which citations are gone.
"""

from __future__ import annotations

import copy
from typing import Any

from honed.resources.agent import AgentConfig
from honed.resources.files import AgentFiles
from honed.resources.journal import locate
from honed.resources.reflection import ReflectionSchema

from .reflector import Reflection, item_record


def carry(reflection: Reflection, judged: AgentFiles, agent: AgentConfig,
          schema: ReflectionSchema | Any) -> Reflection | None:
    """``reflection``, made on the files ``judged``, as one of ``agent``'s revision. ``None`` when nothing it rated is
    left as it was, or when its answer does not fit ``schema`` without what is gone."""
    schema = ReflectionSchema.of(schema)
    files = agent.files()
    output = copy.deepcopy(reflection.output)
    _, items, refs = schema.validate(output)
    gone: list[tuple[str, str]] = []
    for where, ref in refs:
        moved = judged.follow(ref, files)
        if moved is None:
            gone.append((where, str(ref)))
            continue
        holder, _ = locate(output, where)
        if holder is None:
            output = str(moved)
        else:
            key = where.rsplit("/", 1)[1].replace("~1", "/").replace("~0", "~")
            holder[int(key) if isinstance(holder, list) else key] = str(moved)
    elements = {_element(output, where) for where, _ in gone}
    if None in elements:  # Not in a list: the answer cannot do without it.
        return None
    # The last first, so that the positions of those before it stay right; one inside another goes with it.
    paths = [path for path in elements if path is not None]
    outer = [path for path in paths if not any(path.startswith(f"{other}/") for other in paths)]
    for path in sorted(outer, key=_position, reverse=True):
        holder, _ = locate(output, path)
        del holder[int(path.rsplit("/", 1)[1])]
    try:
        output, left = schema.check(output, files)
    except ValueError:
        return None
    if items and not left:
        return None
    before = reflection.evidence.get("carried") or {}  # Carried across an earlier edit too.
    record = {**reflection.to_dict(), "output": output, "items": [item_record(item) for item in left],
              "revision": agent.revision,
              "evidence": {**reflection.evidence, "carried": {
                  "from": before.get("from", reflection.revision),
                  "dropped": [*before.get("dropped", []), *(ref for _, ref in gone)]}}}
    return Reflection.from_dict(record, schema)


def carried_note(evidence: dict[str, Any]) -> str | None:
    """What a reader of a carried reflection should know; ``None`` for any other."""
    carried = evidence.get("carried")
    if not carried:
        return None
    dropped = carried.get("dropped") or []
    left_out = f"; what it said of {len(dropped)} citation(s) in changed sections is left out" if dropped else ""
    return (f"Made on {carried['from']}, before the configuration was edited by hand. Its citations are of the current "
            f"lines, but its text may describe what the edit changed{left_out}.")


def _element(output: Any, where: str) -> str | None:
    """The innermost list element at or around ``where`` in ``output``, or ``None``."""
    path = where
    while path:
        if isinstance(locate(output, path)[0], list):
            return path
        path = path.rsplit("/", 1)[0]
    return None


def _position(path: str) -> list[tuple[bool, int, str]]:
    return [(part.isdigit(), int(part) if part.isdigit() else 0, part) for part in path.split("/")]
