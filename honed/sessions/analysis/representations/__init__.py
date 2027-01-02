"""Session representations: what a batch of recorded sessions has in common, and what goes with passing and failing.

``create_representation(sessions, method)`` builds one, ``.query(name, ...)`` asks it one of its typed questions and
``.plot()`` draws it. Each method answers other questions best:

| Method | Best for |
| --- | --- |
| ``aeg`` | execution paths, transitions, loops and recorded failure signals on each branch |
| ``weighted`` | recurring activity sequences and the number of cases that contain them |
| ``workgraph`` | individual events, their recorded status and behavioral signals |
| ``decision-trace`` | tool actions with their results and supporting event IDs |
| ``global_cot`` | which steps and stretches of steps are popular |
| ``divergent_paths`` | whether a session will fail, when it turned, and which others went like it |
| ``deviance`` | which exact actions separate failed sessions from passed ones |

A question another method answers raises ``UnsupportedQuery`` naming it. The three step-based methods use
caller-supplied grades. The graph methods can analyze a single session using recorded evidence alone.
"""

from ..representation import METHOD_NAMES as METHODS
from ..representation import (
    Analysis,
    Answer,
    GraphRepresentation,
    NotEnoughData,
    QuerySpec,
    Representation,
    UnsupportedQuery,
    create_representation,
)
from .agent import ask, tools
from .core import StepRepresentation
from .figures import Figure
from .steps import Step, StepCase, step_cases

__all__ = [
    "METHODS",
    "Analysis",
    "Answer",
    "Figure",
    "GraphRepresentation",
    "NotEnoughData",
    "QuerySpec",
    "Representation",
    "Step",
    "StepCase",
    "StepRepresentation",
    "UnsupportedQuery",
    "ask",
    "create_representation",
    "step_cases",
    "tools",
]
