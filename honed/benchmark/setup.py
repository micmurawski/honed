"""What two scores must share to be compared: the ``setup`` of ``benchmark.json``, and the name its runs are kept under.

    {"setup": {"harness": "claude", "model": "claude-sonnet-5-6", "judge": "claude-sonnet-5-6",
               "grading": "agentic", "image": "honed-legal", "timeout": 3600}}

A round's dev runs and the held-out run both read it, so neither is made or graded otherwise than the other. What
differs by machine is not in it: the credentials file (``HONED_BENCHMARK_ENV``) and another name for the image
(``HONED_BENCHMARK_IMAGE``).
"""

from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

from pydantic import BaseModel, Field

from honed.resources.agent import AgentConfig
from honed.sandbox import UNKNOWN, Docker, Sandbox, SandboxError
from honed.verification.evals import Evals

if TYPE_CHECKING:
    from honed.verification import Verifier

GRADING_TIMEOUT = 1800  # Seconds a grading turn may take.
CREDENTIALS = "~/.config/honed/claude.env"
# How to say what cannot be told, by the setup record's field.
_NAME_IT = {"model": 'name the "model" under test', "judge": 'name the "judge", the model that grades'}


class RunSetup(BaseModel):
    """How a benchmark's cases are run and graded."""

    model_config = {"extra": "forbid"}
    harness: Literal["claude", "codex", "pi", "opencode"] = "claude"
    model: str | None = None  # The model under test. Needed to run: a harness's default changes under its runs.
    judge: str | None = None  # The model that grades. Needed too.
    # agentic: an agent of the harness reads the deliverables in the sandbox. procedural: they are converted to text
    # there, then one direct, cached call per criterion, much cheaper on a rubric of ~60 criteria.
    grading: Literal["agentic", "procedural"] = "agentic"
    image: str | None = None  # The Docker image the agent and the grader run in.
    timeout: float = Field(default=3600, gt=0)  # Seconds a case's run may take.

    def sandbox(self, *, image: str | None = None, env_file: str | None = None) -> Docker:
        """The image in Docker, with the machine's credentials file."""
        image = image or os.environ.get("HONED_BENCHMARK_IMAGE") or self.image
        if image is None:
            raise ValueError('no image to run in: name it in benchmark.json, {"setup": {"image": …}}')
        return Docker(image, env_file=env_file or os.environ.get("HONED_BENCHMARK_ENV") or CREDENTIALS)

    def verifier(self, sandbox: Sandbox | None = None) -> Verifier:
        """A verifier that runs and grades as this says."""
        from honed.reflection.runtimes import RUNTIMES
        from honed.verification import AgenticGrader, BaseGrader, ProceduralGrader, Verifier

        sandbox = sandbox or self.sandbox()
        grader: BaseGrader
        if self.grading == "procedural" and self.judge is not None:
            from honed.models import AnthropicModel

            grader = ProceduralGrader(AnthropicModel(self.judge, effort="low"), sandbox=sandbox)
        else:
            grader = AgenticGrader(RUNTIMES[self.harness](model=self.judge, timeout=GRADING_TIMEOUT, sandbox=sandbox))
        return Verifier(runtime=RUNTIMES[self.harness](model=self.model, timeout=self.timeout, sandbox=sandbox),
                        grader=grader)


@dataclass(frozen=True)
class Prepared:
    """Runs about to be made: the folder name that only runs of the same setup share, and what they are made with."""

    name: str
    setup: dict[str, Any]


def prepare(agent: AgentConfig, evals: Evals, verifier: Verifier, *, runs: int) -> Prepared:
    """What running ``agent`` on ``evals`` with ``verifier``, ``runs`` times a case, is made and graded with. Refused
    (``ValueError``) when a part cannot be told: such runs would be taken for others' that they do not compare with."""
    from honed.verification import SetupRecord, setup_record

    try:
        verifier.runtime.sandbox.check()  # Its image, and its credentials file: said now, not once per run.
    except SandboxError as error:
        raise ValueError(str(error)) from error
    record, grader = setup_record(agent, evals, verifier.runtime, runs=runs), verifier.grader.describe()
    unknown = [name for name in SetupRecord.KEYED if getattr(record, name) == UNKNOWN]
    if grader.get("kind") == "agentic" and grader.get("model") is None:
        unknown.append("judge")
    if unknown:
        ways = "; ".join(_NAME_IT.get(name, f"honed cannot tell the {name.replace('_', ' ')}") for name in unknown)
        raise ValueError(f'these runs could not be compared with others: {ways}. See "setup" in benchmark.json')
    content = (agent.revision or UNKNOWN).rsplit("@", 1)[-1]
    key = hashlib.sha256(json.dumps([record.key, grader], sort_keys=True).encode()).hexdigest()[:12]
    return Prepared(f"{content}-{key}", {**record.to_dict(), "grader": grader})


def cache_folder(project: Path, subject: str) -> Path:
    """Where the project keeps the runs of ``subject``, one folder per ``Prepared.name``."""
    return project / ".honed" / "cache" / "benchmarks" / subject
