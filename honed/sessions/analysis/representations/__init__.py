"""Session representations: what a batch of recorded sessions has in common, and what goes with passing and failing.

``create_representation(sessions, method)`` builds one, ``.query(name, ...)`` asks it one of its typed questions and
``.plot()`` draws it. Each method answers other questions best:

| Method | Best for |
| --- | --- |
| ``global_cot`` | which steps and stretches of steps are popular |
| ``divergent_paths`` | whether a session will fail, when it turned, and which others went like it |
| ``deviance`` | which exact actions separate failed sessions from passed ones |

A question another method answers raises ``UnsupportedQuery`` naming it; too few labelled outcomes raise
``NotEnoughData``. Outcomes are the caller's: a transcript does not say whether the work succeeded.
"""

from .agent import ask, tools
from .core import Answer, NotEnoughData, QuerySpec, Representation, UnsupportedQuery, create_representation
from .figures import Figure
from .steps import Step, StepCase, step_cases

METHODS = ("global_cot", "divergent_paths", "deviance")

__all__ = [
    "METHODS",
    "Answer",
    "Figure",
    "NotEnoughData",
    "QuerySpec",
    "Representation",
    "Step",
    "StepCase",
    "UnsupportedQuery",
    "ask",
    "create_representation",
    "step_cases",
    "tools",
]
