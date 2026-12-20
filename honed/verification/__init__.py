"""Verification: run a skill's evals with and without it (or with its old version), grade the runs, and compare.

See ``docs/development/sandbox-and-verifier.md`` and https://agentskills.io/skill-creation/evaluating-skills.
"""

from .evals import Assertion, Eval, Evals
from .grading import GRADING_TOOL, AssertionResult, Grading, GradingSubmission, grade, run_script
from .verifier import OLD_SKILL, WITH_SKILL, WITHOUT_SKILL, Benchmark, Run, Verifier

__all__ = [
    "GRADING_TOOL",
    "OLD_SKILL",
    "WITHOUT_SKILL",
    "WITH_SKILL",
    "Assertion",
    "AssertionResult",
    "Benchmark",
    "Eval",
    "Evals",
    "Grading",
    "GradingSubmission",
    "Run",
    "Verifier",
    "grade",
    "run_script",
]
