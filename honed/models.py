"""Models called directly, without an agent: one request, one answer. Procedural roles (``honed.roles``) use them.

    model = AnthropicModel("claude-sonnet-5-5")
    done = model.complete("Does the memo flag the supply gap?", system=JUDGE, context=deliverables,
                          schema=VERDICT)
    done.text, done.usage

``context`` is the part many calls share (a run's deliverables, a configuration's files): it goes first and is
cached, so the calls after the first read it at a tenth of the price. ``AnthropicModel`` needs the ``anthropic``
package (``pip install 'honed[api]'``) and credentials (``ant auth login``, or ``ANTHROPIC_API_KEY``).
"""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from honed.reflection.runtimes import ReflectionError, Usage

# Models that take the server-side refusal fallback: a declined request is run again on another model, in the call.
FALLBACKS = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}


@dataclass(frozen=True)
class Completion:
    text: str
    usage: Usage
    model: str


class Model(ABC):
    """A model honed calls directly."""

    name: str

    @abstractmethod
    def complete(self, prompt: str, *, system: str = "", context: str = "", schema: dict[str, Any] | None = None,
                 max_tokens: int = 16000) -> Completion:
        """The model's answer to ``prompt``, after the shared ``context``; with ``schema`` (a JSON schema), a JSON
        text that follows it."""

    def answer_json(self, prompt: str, **options: Any) -> tuple[Any, Completion]:
        """``complete``, read as JSON (from the first ``{`` or ``[`` when the answer has other text around it)."""
        done = self.complete(prompt, **options)
        return parse_json(done.text), done


def parse_json(text: str) -> Any:
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    fenced = re.search(r"```(?:json)?\s*\n(.*?)\n```", text, re.DOTALL)
    if fenced:
        return json.loads(fenced.group(1))
    starts = [index for index in (text.find("{"), text.find("[")) if index >= 0]
    if not starts:
        raise ValueError("the answer holds no JSON")
    start = min(starts)
    end = max(text.rfind("}"), text.rfind("]"))
    return json.loads(text[start:end + 1])


class AnthropicModel(Model):
    """A Claude model through the Messages API. ``effort`` (low … max) trades depth for tokens: ``low`` suits a judge
    answering one criterion. Name the model: a cheaper one (``claude-haiku-5-5``, ``claude-sonnet-5-5``) is the point
    of a procedural role, and what it costs is your choice."""

    def __init__(self, model: str, *, effort: str | None = None, client: Any = None, fallbacks: bool | None = None,
                 timeout: float | None = None):
        if client is None:
            try:
                import anthropic
            except ImportError as exc:
                raise ReflectionError("missing_runtime", "AnthropicModel needs the anthropic package: "
                                                         "pip install 'honed[api]'") from exc
            client = anthropic.Anthropic(timeout=timeout) if timeout else anthropic.Anthropic()
        self.client, self.name, self.effort = client, model, effort
        self.fallbacks = model in FALLBACKS if fallbacks is None else fallbacks

    def complete(self, prompt: str, *, system: str = "", context: str = "", schema: dict[str, Any] | None = None,
                 max_tokens: int = 16000) -> Completion:
        content: list[dict[str, Any]] = []
        if context:  # Shared by many calls: cached, so the next ones read it cheaply.
            content.append({"type": "text", "text": context, "cache_control": {"type": "ephemeral"}})
        content.append({"type": "text", "text": prompt})
        output: dict[str, Any] = {}
        if self.effort:
            output["effort"] = self.effort
        if schema is not None:
            output["format"] = {"type": "json_schema", "schema": schema}
        request: dict[str, Any] = {"model": self.name, "max_tokens": max_tokens,
                                   "messages": [{"role": "user", "content": content}]}
        if system:
            request["system"] = system
        if output:
            request["output_config"] = output
        if self.fallbacks:  # A declined request is run again on a fallback model, in the same call.
            response = self.client.beta.messages.create(**request, betas=["server-side-fallback-2026-07-01"],
                                                        fallbacks="default")
        else:
            response = self.client.messages.create(**request)
        if response.stop_reason == "refusal":
            raise ReflectionError("refusal", f"{self.name} declined the request")
        if response.stop_reason == "max_tokens":
            raise ReflectionError("truncated", f"{self.name} stopped at max_tokens ({max_tokens})")
        text = "".join(block.text for block in response.content if block.type == "text")
        used = response.usage
        usage = Usage(input=used.input_tokens or 0, output=used.output_tokens or 0,
                      cache_read=getattr(used, "cache_read_input_tokens", 0) or 0,
                      cache_write=getattr(used, "cache_creation_input_tokens", 0) or 0)
        return Completion(text, usage, getattr(response, "model", self.name))


class ScriptedModel(Model):
    """A model that is a function: ``answer(prompt, system=, context=, schema=)`` returns the text. For tests, and
    for answers that come from somewhere other than an API."""

    def __init__(self, answer: Callable[..., str], name: str = "scripted"):
        self.answer, self.name = answer, name
        self.calls: list[dict[str, Any]] = []

    def complete(self, prompt: str, *, system: str = "", context: str = "", schema: dict[str, Any] | None = None,
                 max_tokens: int = 16000) -> Completion:
        self.calls.append({"prompt": prompt, "system": system, "context": context, "schema": schema})
        text = self.answer(prompt, system=system, context=context, schema=schema)
        return Completion(text, Usage(input=len(prompt) // 4, output=len(text) // 4,
                                      cache_read=len(context) // 4 if len(self.calls) > 1 else 0), self.name)
