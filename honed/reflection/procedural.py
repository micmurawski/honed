"""The procedural reflector: one direct model call per reflection, no harness and no tools.

    reflector = ProceduralReflector(AnthropicModel("claude-sonnet-5-5"))
    reflection = reflector.handoff(PROMPT, session, agent, schema)

honed renders what an agentic reflector would read for itself (the configuration, line-numbered, and the session as
Markdown, redacted) and asks the model for the reflection as JSON. The same ``Submission`` check accepts it: every
rating must cite lines that exist, and frozen lines may not be rated. A refused answer goes back with its problems,
up to ``attempts``. The configuration is the cached part of the request, so reflecting on many sessions of one
configuration reads it at the cached price after the first.
"""

from __future__ import annotations

import json
import uuid
from collections import Counter
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from honed.resources.agent import AgentConfig
from honed.resources.reflection import ReflectionSchema
from honed.sessions.redact import Redaction
from honed.sessions.session import EventSequence

from .prompts import Prompt, prompt_identity, prompt_text, schema_hash
from .reflector import (
    INSTRUCTIONS,
    BaseReflector,
    Reflection,
    _redacted,
    estimate_tokens,
    fingerprint,
    frozen_task,
    history_evidence,
    history_notes,
)
from .runtimes import ReflectionError, Usage
from .submission import Submission

if TYPE_CHECKING:  # honed.models reads honed.reflection.runtimes, so it is imported where used.
    from honed.models import Model

ANSWER = """Cite lines of the configuration above as `path#Lx` or `path#Lx-Ly` (1-based, inclusive, the numbers
shown); a citation counts for every section its lines touch, so cite exactly the lines you judge. Answer with the
reflection as JSON only, complete, following this JSON schema (a reflection without ratings is valid):

```json
{schema}
```"""


class ProceduralReflector(BaseReflector):
    """Reflects with one direct call to ``model`` (see the module). ``max_chars`` bounds the session text: a longer
    one is refused rather than cut, since a reflection on part of a session reads as one on all of it."""

    kind = "procedural"

    def __init__(self, model: Model, *, attempts: int = 3, redaction: Redaction | None = None,
                 max_chars: int = 600_000):
        if attempts < 1:
            raise ValueError("attempts must be at least 1")
        self.model, self.attempts, self.max_chars = model, attempts, max_chars
        self.redaction = Redaction() if redaction is None else redaction

    def describe(self) -> dict[str, Any]:
        return {"kind": self.kind, "model": self.model.name}

    def reflect(self, prompt: str | Prompt, agent: AgentConfig, schema: ReflectionSchema | Any, *,
                evidence: str | None = None, **extra: Any) -> Reflection:
        schema = ReflectionSchema.of(schema)
        counts: Counter[str] = Counter()
        if evidence is not None:
            evidence = self.redaction.text(evidence, counts)
        text = prompt_text(prompt)
        task = text if evidence is None else f"{text}\n\n## Evidence\n\n{evidence}"
        attached = {"attached": evidence is not None, "asked": fingerprint(prompt, schema), **_redacted(counts)}
        return self._run(task, agent, schema, attached, extra, prompt, mode="attached")

    def handoff(self, prompt: str | Prompt, history: EventSequence, agent: AgentConfig, schema: ReflectionSchema | Any,
                *, provenance: str | None = None, focus: str | None = None, judged_from: str | None = None,
                **extra: Any) -> Reflection:
        """Reflect on ``history``, read as Markdown (redacted) in the request: the model does not continue the
        session, so this reflection's ``mode`` is ``rendered``."""
        schema = ReflectionSchema.of(schema)
        counts: Counter[str] = Counter()
        rendered = self.redaction.text(history.to_markdown(), counts)
        if len(rendered) > self.max_chars:
            raise ReflectionError("too_large", f"the session is {len(rendered):,} characters, more than max_chars "
                                               f"({self.max_chars:,}); reflect on a thread or use an agentic reflector")
        evidence = {**history_evidence(history, prompt, schema, judged_from, provenance, focus),
                    "tokens": estimate_tokens(rendered), **_redacted(counts)}
        task = (prompt_text(prompt) + history_notes(history, provenance, focus)
                + f"\n\n## The session\n\n{rendered}")
        return self._run(task, agent, schema, evidence, extra, prompt, mode="rendered")

    def _run(self, task: str, agent: AgentConfig, schema: ReflectionSchema, evidence: dict[str, Any],
             extra: dict[str, Any], prompt: str | Prompt, *, mode: str) -> Reflection:
        from honed.models import parse_json

        files = agent.files()
        submission = Submission(files, schema, agent.is_frozen)
        listing = "\n\n".join(f"### `{path}`\n\n```\n{files.read(path)}\n```" for path in sorted(files.files))
        context = f"## The configuration\n\n{listing}"
        answer = ANSWER.format(schema=json.dumps(schema.json_schema(), indent=1))
        request = f"## Task\n\n{task}{frozen_task(agent)}\n\n## Answer\n\n{answer}"
        usage, problems = Usage(), ""
        for _ in range(self.attempts):
            done = self.model.complete(request + problems, system=INSTRUCTIONS, context=context)
            usage += done.usage
            try:
                raw = parse_json(done.text)
                if isinstance(raw, dict) and submission.argument in raw and len(raw) == 1:
                    raw = raw[submission.argument]
                submission.submit(raw)
                break
            except ValueError as exc:
                problems = f"\n\n## Your last answer was refused\n\n{exc}"
        if submission.items is None:
            raise ReflectionError("no_submission", f"{self.model.name} gave no accepted reflection "
                                                   f"({submission.attempts} refused)")
        return Reflection(
            id="reflection_" + uuid.uuid4().hex,
            output=submission.output,
            items=tuple(submission.items),
            revision=agent.revision,
            at=datetime.now(UTC),
            reflector={**self.describe(), **({"usage": usage.to_dict()} if usage else {})},
            evidence=evidence,
            attempts=submission.attempts,
            extra=extra,
            mode=mode,
            prompt=prompt_identity(prompt),
            schema=schema_hash(schema),
        )
