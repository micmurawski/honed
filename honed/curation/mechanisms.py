"""Mechanisms: checks the configuration runs as code (hooks, scripts), not instructions the agent may skip.

The harness-optimization study found its largest gains here. Its best change was a Stop hook that refused to let the
agent finish until every deliverable was where the grader reads it. An instruction saying the same was followed only
some of the time. Curators lean towards editing instructions, so this module gives them, and procedures, ready
mechanisms:

- ``MECHANISMS``: the curate prompt's section on when a mechanism beats an instruction, and the hook format.
- ``deliverables_gate``: a Stop hook that blocks finishing while ``output/`` (or another folder) is empty or lacks
  files a pattern names.
- ``install_mechanism``: a procedure (``ProceduralCurator``) that adds a hook in one commit, when reflections show the
  failure it prevents.
"""

from __future__ import annotations

import json
import shlex
from collections.abc import Callable, Sequence

from honed.resources.agent import Hook
from honed.resources.harness import Harness
from honed.resources.workspace import JSONC, read_workspace, workspace_files

from .curator import CurationContext

MECHANISMS = """### Mechanisms

A check the configuration runs as code is followed every time; an instruction only when the agent remembers it.
When the reflections show a mechanical failure — a deliverable missing, misnamed or in the wrong folder, a file not
read, a format not followed, the agent finishing before it checked its work — prefer a **hook** (or a script a skill
runs) that checks it, and keep the instruction short. Hooks are entries of `hooks.jsonc`, one per hook:

```jsonc
"deliverables-gate": {
  "event": "stop",              // pre_tool_use, post_tool_use, stop, session_start, …
  "script": "#!/bin/sh\\n…",     // run as the hook; or "command": "…"
  "description": "Refuse to finish until the deliverables are in output/.",
  "harnesses": ["claude"]       // the harnesses whose hook protocol the script follows
}
```

A Stop hook that exits with 2 keeps Claude Code working, with what it printed to stderr as the reason; it must exit
with 0 when its input says `"stop_hook_active": true`, or it blocks forever. Keep a hook general: it checks what every
case needs, never one case's facts."""

GATE = r"""#!/bin/sh
# {description}
input=$(cat)
case "$input" in *'"stop_hook_active": true'*|*'"stop_hook_active":true'*) exit 0 ;; esac
folder={folder}
if [ ! -d "$folder" ] || [ -z "$(ls -A "$folder" 2>/dev/null)" ]; then
  echo "Nothing is in $folder/ yet. Write every deliverable the task asks for into $folder/, under the file name it \
gives, before you finish." >&2
  exit 2
fi
for pattern in {patterns}; do
  found=0
  for file in "$folder"/$pattern; do [ -e "$file" ] && found=1 && break; done
  if [ "$found" = 0 ]; then
    echo "No file in $folder/ matches $pattern. Write that deliverable into $folder/ before you finish." >&2
    exit 2
  fi
done
exit 0
"""


def deliverables_gate(folder: str = "output", patterns: Sequence[str] = (), *, name: str = "deliverables-gate",
                      harnesses: Sequence[Harness] = ("claude",)) -> Hook:
    """A Stop hook that refuses to let the agent finish while ``folder`` is empty, or lacks a file matching each of
    ``patterns`` (shell globs, e.g. ``*.docx``). It follows Claude Code's hook protocol: exit 2 blocks, with stderr as
    the reason, and ``stop_hook_active`` lets the second stop through."""
    description = f"Refuse to finish until the deliverables are in {folder}/."
    script = GATE.format(description=description, folder=shlex.quote(folder),
                         patterns=" ".join(shlex.quote(pattern) for pattern in patterns))
    return Hook(name=name, event="stop", script=script, description=description, harnesses=list(harnesses))


def add_hook(context: CurationContext, hook: Hook, reason: str) -> str:
    """Add ``hook`` to the clone's configuration and commit it with ``reason``; the commit reply."""
    agent = read_workspace(context.clone)
    if hook.name in {existing.name for existing in agent.hooks.values()}:
        raise ValueError(f"the configuration has a hook named {hook.name} already")
    changed = agent.model_copy(update={"hooks": {**agent.hooks, hook.name: hook}})
    files = workspace_files(changed, journal=False)
    path = JSONC.get("hooks.json", "hooks.json")
    (context.clone / path).write_text(files[path], encoding="utf-8")
    return context.tools.commit_change(reason)


def install_mechanism(hook: Hook, *, when: Callable[[CurationContext], str | None] | None = None,
                      ) -> Callable[[CurationContext], str]:
    """A procedure that adds ``hook`` when ``when(context)`` gives a reason (default: always, with the hook's
    description), and keeps the configuration otherwise."""

    def procedure(context: CurationContext) -> str:
        reason = when(context) if when is not None else hook.description or f"Add the {hook.name} hook."
        if not reason:
            return f"The reflections do not show the failure {hook.name} prevents; kept the configuration."
        if hook.name in {existing.name for existing in read_workspace(context.clone).hooks.values()}:
            return f"{hook.name} is installed already; kept the configuration."
        add_hook(context, hook, reason)
        return f"Added the {hook.name} hook: {reason}"

    procedure.__name__ = f"install({hook.name})"
    return procedure


def failures_named(*needles: str, at_least: int = 2) -> Callable[[CurationContext], str | None]:
    """A ``when`` for ``install_mechanism``: a reason when at least ``at_least`` ratings say, in the fields next to
    them (an insight, a failure mode), one of ``needles`` (case ignored), e.g. ``failures_named("deliverable")``."""

    def when(context: CurationContext) -> str | None:
        found = list(dict.fromkeys(
            entry.reflection.item_id(entry.item) for entry in context.items
            if any(needle.lower() in json.dumps(entry.item.metadata, default=str).lower() for needle in needles)))
        if len(found) < at_least:
            return None
        return f"{len(found)} rating(s) show the failure it prevents ({', '.join(found[:6])})."

    return when
