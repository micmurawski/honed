"""Verifications kept with the workspace, so every branch carries what was verified on it.

Each verification is one JSON line in ``verifications.jsonl`` at the workspace's root: which revision it verified,
against what, where it ran, and the benchmark's summary. Git merges the file by union, as it does the journal, so a
merge or release keeps the verifications of the candidates it drew on. The report's Lineage view reads it from every
branch. Per-run outputs stay in the verification's folder; only the summary is committed.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from honed.resources.agent import AgentConfig
from honed.resources.git import _git, commit
from honed.resources.workspace import GITATTRIBUTES

from .verifier import Benchmark

VERIFICATIONS_FILE = "verifications.jsonl"
UNION_MERGE = f"{VERIFICATIONS_FILE} merge=union"


def verification_record(benchmark: Benchmark, candidate: AgentConfig, baseline: AgentConfig | None, *,
                        harness: str, model: str | None, sandbox: str, isolated: bool, runs: int,
                        at: datetime | None = None, grader: dict[str, Any] | None = None,
                        suite: dict[str, Any] | None = None) -> dict[str, Any]:
    """One line of ``verifications.jsonl`` for ``benchmark``, which verified ``candidate`` against ``baseline``
    (None: the candidate without the skill). ``suite``: the benchmark kept in the repository it ran
    (``Suite.labels``), if any."""
    at = at or datetime.now(UTC)
    summary = benchmark.to_dict()
    tokens = sum(run.usage.total for run in benchmark.runs)
    costs = [run.usage.cost for run in benchmark.runs if run.usage.cost is not None]
    identity = f"{candidate.revision}\0{benchmark.skill}\0{at.isoformat()}"
    return {
        "id": "ver_" + hashlib.sha256(identity.encode()).hexdigest()[:16],
        "at": at.isoformat(),
        "skill": benchmark.skill,
        "revision": candidate.revision,
        "version": candidate.version,
        "baseline": {"configuration": benchmark.configurations[1],
                     "revision": baseline.revision if baseline is not None else None,
                     "version": baseline.version if baseline is not None else None},
        "harness": harness, "model": model, "sandbox": sandbox, "isolated": isolated,
        "runs": runs, "evals": len({str(run.eval_id) for run in benchmark.runs}),
        **({"grader": grader} if grader else {}),
        **({"benchmark": suite} if suite else {}),
        "run_summary": summary["run_summary"], "assertions": summary["assertions"], "errors": summary["errors"],
        **({"no_result": benchmark.no_result} if any(benchmark.no_result.values()) else {}),
        "usage": {"tokens": tokens, **({"cost": round(sum(costs), 6)} if costs else {})},
    }


def record_verification(agent: AgentConfig, record: dict[str, Any], *, commit_it: bool = True) -> str | None:
    """Append ``record`` to the workspace's ``verifications.jsonl`` and commit it (the configuration, and so its
    revision, do not change). Returns the commit, or None without one."""
    root = agent.workspace
    if root is None:
        raise ValueError("recording a verification needs an agent read from a workspace")
    path = Path(root) / VERIFICATIONS_FILE
    with path.open("a", encoding="utf-8", newline="") as stream:
        stream.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    attributes = Path(root) / GITATTRIBUTES
    text = attributes.read_text(encoding="utf-8") if attributes.is_file() else ""
    if UNION_MERGE not in (line.strip() for line in text.splitlines()):
        attributes.write_text(text + ("" if not text or text.endswith("\n") else "\n") + UNION_MERGE + "\n",
                              encoding="utf-8")
    if not commit_it:
        return None
    _git(root, "add", "--", VERIFICATIONS_FILE, GITATTRIBUTES)
    pass_rate = record["run_summary"][WITH]["pass_rate"]["mean"]
    missing = sum(record.get("no_result", {}).values())
    return commit(root, f"Verify {record['skill']}: pass rate {pass_rate:.0%} over {record['runs']} run(s)"
                  + (f", {missing} without a result" if missing else ""))


WITH = "with_skill"


def all_verifications(agent: AgentConfig) -> list[dict[str, Any]]:
    """Every verification recorded in ``agent``'s workspace, on any branch or in the working copy, oldest first."""
    from honed.resources.evolution import _branches, _verifications

    if agent.workspace is None:
        return []
    root = Path(agent.workspace)
    return _verifications(root, _branches(root))


def same_content(revision: str | None, other: str | None) -> bool:
    """Whether two revisions (``version@rev_<hash>``) are the same configuration, whatever their versions say."""
    return bool(revision and other) and str(revision).rsplit("@", 1)[-1] == str(other).rsplit("@", 1)[-1]


def without_held_out(text: str) -> str:
    """A ``verifications.jsonl`` text without its held-out runs, for an agent that changes the configuration: a test
    score it can read is a score it can fit. Every other line is kept as it is."""
    return "\n".join(line for line in text.split("\n") if not _held_out(line))


def _held_out(line: str) -> bool:
    try:
        record = json.loads(line)
    except ValueError:
        return False
    benchmark = record.get("benchmark") if isinstance(record, dict) else None
    return isinstance(benchmark, dict) and bool(benchmark.get("held_out"))


def load_verifications(text: str) -> list[dict[str, Any]]:
    """The verifications in a ``verifications.jsonl`` text; lines that are not a verification are skipped."""
    found = []
    for line in text.splitlines():
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and isinstance(record.get("id"), str) and isinstance(record.get("revision"), str):
            found.append(record)
    return found
