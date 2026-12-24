"""What every role has in common: the Reflector, the Curator, the Merger and the Grader each come in two kinds.

- **agentic**: a harness (Claude Code, Codex, …) runs an agent with tools over several turns, in a sandbox if given. It
  reads what it needs and hands its work in through honed's tools. Thorough, and expensive.
- **procedural**: honed's own code does the work, step by step, and calls a model directly (``honed.models``) only
  where judgement is needed, each call one request with a cached prefix, or not at all. Cheaper, repeatable, and as
  good as its procedure.

Both kinds hand in the same results (a ``Reflection``, a ``Curation``, a ``Merge``, a ``Grading``), validated the same
way, so a recipe can swap one for the other.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Literal

Kind = Literal["agentic", "procedural"]


class Role(ABC):
    """A reflector, curator, merger or grader of either kind."""

    kind: Kind

    @abstractmethod
    def describe(self) -> dict[str, Any]:
        """What did the work, as recorded with it: its ``kind``, and its harness and model, or procedure and model."""
