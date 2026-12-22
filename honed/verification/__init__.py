"""Verification: run a skill's evals with and without it (or with its old version), grade the runs, and compare.

See ``docs/development/sandbox-and-verifier.md`` and https://agentskills.io/skill-creation/evaluating-skills.
"""

from .evals import Assertion, Eval, Evals
from .grading import (
    GRADING_TOOL,
    AgenticGrader,
    AssertionResult,
    BaseGrader,
    Grading,
    GradingSubmission,
    ProceduralGrader,
    document_text,
    grade,
    missing_deliverables,
    run_script,
)
from .record import VERIFICATIONS_FILE, load_verifications, record_verification, verification_record
from .replay import REPLAYED, replay
from .setup import NO_SETUP, RUN_PROTOCOL, UNKNOWN, SetupRecord, compare_setups
from .task import (
    BASELINE,
    OLD_SKILL,
    WITH_SKILL,
    WITHOUT_SKILL,
    LimitReached,
    Run,
    Ungraded,
    limit_reached,
    run_task,
)
from .verifier import Benchmark, Incomplete, Verifier

__all__ = [
    "BASELINE",
    "GRADING_TOOL",
    "NO_SETUP",
    "OLD_SKILL",
    "REPLAYED",
    "RUN_PROTOCOL",
    "UNKNOWN",
    "VERIFICATIONS_FILE",
    "WITHOUT_SKILL",
    "WITH_SKILL",
    "AgenticGrader",
    "Assertion",
    "AssertionResult",
    "BaseGrader",
    "Benchmark",
    "Eval",
    "Evals",
    "Grading",
    "GradingSubmission",
    "Incomplete",
    "LimitReached",
    "ProceduralGrader",
    "Run",
    "SetupRecord",
    "Ungraded",
    "Verifier",
    "compare_setups",
    "document_text",
    "grade",
    "limit_reached",
    "load_verifications",
    "missing_deliverables",
    "record_verification",
    "replay",
    "run_script",
    "run_task",
    "verification_record",
]
