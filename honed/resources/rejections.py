"""Changes that were tried and refused, kept with the workspace so that a later curator does not make them again.

Each refusal is one JSON line in ``rejections.jsonl`` at the workspace's root: what was changed and why, against which
version, the verdict, and the scores when a benchmark decided. A candidate that is refused never reaches ``main``, so
without this file its reason stays on a branch no curator reads, and a proposal that is discarded leaves nothing. Git
merges the file by union. It is not part of the configuration: writing it does not change the revision.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .git import _git, commit
from .workspace import append_record

REJECTIONS_FILE = "rejections.jsonl"
SHOWN = 20  # How many a curator is shown, the newest.
LONGEST = 300  # Characters of a reason a curator is shown.


def rejection(revision: str | None, base: str | None, reason: str, changes: Iterable[Mapping[str, Any]], *,
              round_id: str | None = None, score: tuple[float, float] | None = None,
              at: datetime | None = None) -> dict[str, Any]:
    """One line of ``rejections.jsonl``: the configuration ``revision``, made from version ``base`` by ``changes``
    (each a ``target``, ``kind`` and ``reason``), was refused for ``reason``. ``score`` is the candidate's and the
    release's, when a score decided."""
    at = at or datetime.now(UTC)
    return {"id": "rej_" + hashlib.sha256(f"{round_id or at.isoformat()}\0{revision}".encode()).hexdigest()[:16],
            "at": at.isoformat(), "revision": revision, "base": base, "reason": reason,
            "changes": [{key: change.get(key) for key in ("target", "kind", "reason")} for change in changes],
            **({"round": round_id} if round_id else {}),
            **({"score": {"candidate": score[0], "release": score[1]}} if score is not None else {})}


def load_rejections(text: str) -> list[dict[str, Any]]:
    """The refusals in a ``rejections.jsonl`` text, oldest first, each once; other lines are skipped."""
    found: dict[str, dict[str, Any]] = {}
    for line in text.split("\n"):
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict) and all(isinstance(record.get(key), str) for key in ("id", "at", "reason")):
            found.setdefault(record["id"], record)
    return sorted(found.values(), key=lambda record: record["at"])


def read_rejections(root: Path) -> list[dict[str, Any]]:
    """The refusals recorded in the workspace checked out at ``root``."""
    file = root / REJECTIONS_FILE
    return load_rejections(file.read_text(encoding="utf-8")) if file.is_file() else []


def record_rejections(root: Path, records: Sequence[Mapping[str, Any]]) -> str | None:
    """Append ``records`` that the workspace at ``root`` does not hold yet, and commit them. Returns the commit, or None
    when there was nothing to add."""
    known = {record["id"] for record in read_rejections(root)}
    new = [record for record in records if record["id"] not in known]
    if not new:
        return None
    paths = {path for record in new for path in append_record(root, REJECTIONS_FILE, record)}
    _git(root, "add", "--", *sorted(paths))
    return commit(root, f"Record {len(new)} refused change(s)")


def rejections_outline(records: Sequence[Mapping[str, Any]], *, current: str | None = None, limit: int = SHOWN) -> str:
    """``records`` as a curator is shown them: the newest ``limit``, newest first, each configuration once (its last
    refusal). One with the content of ``current``, the revision being curated, is in use now and left out."""
    def content(revision: Any) -> str:
        return str(revision).rsplit("@", 1)[-1]

    latest: dict[str, Mapping[str, Any]] = {}
    for record in sorted(records, key=lambda record: record["at"], reverse=True):
        latest.setdefault(content(record.get("revision") or record["id"]), record)
    if current is not None:
        latest.pop(content(current), None)
    blocks = []
    for record in list(latest.values())[:limit]:
        score = record.get("score")
        scored = (f" (score {score['candidate']:.4f}, the release's {score['release']:.4f}: "
                  f"{score['candidate'] - score['release']:+.4f})") if score else ""
        against = f", against {record['base']}" if record.get("base") else ""
        lines = [f"- **REJECTED** {record['at'][:10]}{against}{scored}: {_short(record['reason'])}"]
        for change in record.get("changes", []):
            lines.append(f"  - {change.get('kind')} {change.get('target')}: "
                         + _short(change.get("reason") or "no reason given"))
        blocks.append("\n".join(lines))
    return "\n".join(blocks)


def _short(text: str) -> str:
    line = " ".join(text.split())
    return line if len(line) <= LONGEST else line[:LONGEST - 1] + "…"
