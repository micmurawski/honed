"""The setup record: what a run was made with, its key, and whether two records can be compared.

Two values stand for a missing one. ``None`` says that a field does not apply, or is left to a default that another
field pins; it equals only ``None``. ``UNKNOWN`` says that the field applies, but honed cannot tell its value: it
equals itself in a key, and nothing in a comparison.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Collection, Mapping
from dataclasses import asdict, dataclass, fields
from typing import Any, ClassVar

from honed.reflection.runtimes import Runtime
from honed.resources.agent import AgentConfig
from honed.sandbox import UNKNOWN

from .evals import Evals

# How honed prepares and runs a task. Raise it by hand when honed changes that (what a run's project holds, how the
# configuration is installed, how the agent is started), so that runs made before are not taken for the same setup.
RUN_PROTOCOL: int = 1
NO_SETUP = "no setup recorded"  # What a comparison returns when a run has no record.


@dataclass(frozen=True)
class SetupRecord:
    """What a run was made with. ``KEYED`` names the fields that make another setup; the others are only recorded."""

    KEYED: ClassVar[tuple[str, ...]] = (
        "configuration", "harness", "harness_version", "model", "task_text", "source", "split", "runs", "image",
        "protocol", "effort", "timeout",
    )

    configuration: str  # The hash of its content, without the version label.
    harness: str
    harness_version: str  # As the harness in the sandbox reports it.
    model: str
    task_text: str | None  # The hash of the text around the task's instructions.
    source: str  # The benchmark's source and commit, or a hash of the cases and their files.
    split: str | None  # The fingerprint of the whole split.
    runs: int  # Per task.
    image: str | None  # The local image's ID.
    protocol: int  # RUN_PROTOCOL when the run was made.
    effort: str | None
    timeout: float | None  # Seconds.
    honed: str  # honed's version.
    experiment: str | None  # The experiment's name.

    @property
    def key(self) -> str:
        """A hash of the keyed fields: runs with the same key can be reused for each other."""
        keyed = {name: getattr(self, name) for name in self.KEYED}
        if self.timeout is not None:
            keyed["timeout"] = float(self.timeout)  # 3600 and 3600.0 are one time limit.
        return hashlib.sha256(json.dumps(keyed, sort_keys=True).encode()).hexdigest()[:16]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> SetupRecord:
        return cls(**{item.name: data[item.name] for item in fields(cls)})


def setup_record(agent: AgentConfig, evals: Evals, runtime: Runtime, *, runs: int,
                 experiment: str | None = None) -> SetupRecord:
    """What a run of ``agent`` on ``evals`` with ``runtime`` is made with, ``runs`` times per task. It asks the
    runtime for its harness's version and the sandbox for its image, each time."""
    from honed.evolve.setup import honed_version  # Not above: honed.evolve imports this package.

    origin = evals.provenance
    return SetupRecord(
        configuration=agent.files().revision, harness=runtime.harness, harness_version=runtime.version(),
        model=runtime.model or UNKNOWN, task_text=origin.task_text, source=origin.source, split=origin.split,
        runs=runs, image=runtime.sandbox.image_id(), protocol=RUN_PROTOCOL, effort=runtime.effort or None,
        timeout=runtime.timeout, honed=honed_version(), experiment=experiment,
    )


def compare_setups(
    first: SetupRecord | Mapping[str, Any] | None,
    second: SetupRecord | Mapping[str, Any] | None,
    *,
    allow: Collection[str] = ("configuration",),
) -> list[str]:
    """The keyed fields that differ, without those in ``allow``; none means that the two runs can be compared."""
    if first is None or second is None:
        return [NO_SETUP]
    one, other = (item if isinstance(item, SetupRecord) else SetupRecord.from_dict(item) for item in (first, second))
    differ = []
    for name in SetupRecord.KEYED:
        if name in allow:
            continue
        values = (getattr(one, name), getattr(other, name))
        if UNKNOWN in values:
            differ.append(f"{name} (unknown)")
        elif values[0] != values[1]:
            differ.append(name)
    return differ
