"""Procedural curators and mergers: honed's code makes the changes, calling a model directly only where it must.

    curator = ProceduralCurator(prune_harmful(min_harmful=2))       # no model at all
    curator = ProceduralCurator.with_model(AnthropicModel("claude-sonnet-5-5"))
    merger = ProceduralMerger(policy="most_helpful")

They hand in the same ``Curation`` and ``Merge`` as the agentic ones, through the same commit checks.
"""

from __future__ import annotations

import subprocess
import tempfile
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from honed.models import Model
from honed.resources.agent import AgentConfig
from honed.resources.files import AgentFiles
from honed.resources.git import GitError, _git
from honed.resources.targets import STRUCTURED_KINDS, ResourceTarget

from .curator import BaseCurator, CurationContext, reviews
from .merger import BaseMerger, MergeContext, _fenced

Procedure = Callable[[CurationContext], str]


class ProceduralCurator(BaseCurator):
    """A curator whose work is ``procedure(context)``: it edits files in ``context.clone``, commits each change with
    ``context.tools.commit_change(reason)`` and returns the summary (why it kept what it kept)."""

    kind = "procedural"

    def __init__(self, procedure: Procedure, *, name: str | None = None):
        self.procedure = procedure
        self.name = name or getattr(procedure, "__name__", "procedure")

    @classmethod
    def with_model(cls, model: Model, *, attempts: int = 2) -> ProceduralCurator:
        """A curator that asks ``model``, in one call, for the edits the reflections justify, and applies each."""
        return cls(ModelEdits(model, attempts=attempts), name=f"edits by {model.name}")

    @property
    def author(self) -> str:
        return f"curator ({self.name})"

    def describe(self) -> dict[str, Any]:
        model = getattr(self.procedure, "model", None)
        return {"kind": self.kind, "procedure": self.name, "model": model.name if model else None}

    def stamp(self) -> dict[str, Any]:
        model = getattr(self.procedure, "model", None)
        return {"curator": self.name, **({"model": model.name} if model else {})}

    def work(self, context: CurationContext) -> tuple[str | None, dict[str, Any]]:
        summary = self.procedure(context)
        if pending := context.tools._pending():
            raise ValueError(f"the procedure left edits it did not commit: {pending}")
        record = {}
        if usage := getattr(self.procedure, "usage", None):
            record["usage"] = usage.to_dict()
        return summary, record


def ratings_by_target(context: CurationContext) -> dict[ResourceTarget, Counter[str]]:
    """How often each live target was rated each value by this curation's reflections."""
    counts: dict[ResourceTarget, Counter[str]] = {}
    for entry in context.items:
        for target, _, removed in entry.targets:
            if not removed:
                counts.setdefault(target, Counter())[str(entry.item.rating)] += 1
    return counts


def prune_harmful(min_harmful: int = 2, *, harmful: str = "harmful", helpful: str = "helpful") -> Procedure:
    """Delete each section rated ``harmful`` at least ``min_harmful`` times and never ``helpful``, one commit each.
    Frozen sections, whole resources and hooks or MCP entries are left alone: deleting those is a decision for a
    curator that reads them."""

    def procedure(context: CurationContext) -> str:
        deleted, spared = [], []
        for target, counts in sorted(ratings_by_target(context).items(), key=lambda pair: str(pair[0])):
            if counts[harmful] < min_harmful or counts[helpful]:
                continue
            if target.section is None or target.kind in STRUCTURED_KINDS or context.agent.is_frozen(target):
                spared.append(str(target))
                continue
            files = context.files
            try:
                span = files.span(target)
            except KeyError:  # Deleted with a parent section already.
                continue
            lines = files.files[span.path].splitlines(keepends=True)
            del lines[span.start - 1:span.end]
            (context.clone / span.path).write_text("".join(lines), encoding="utf-8")
            context.tools.commit_change(f"Delete {target}: rated {harmful} {counts[harmful]} times and never "
                                        f"{helpful}.")
            deleted.append(str(target))
        summary = f"Deleted {len(deleted)} section(s) rated {harmful} at least {min_harmful} times and never {helpful}"
        summary += (": " + ", ".join(deleted)) if deleted else "; none was."
        if spared:
            summary += " Left for a reading curator (whole resources, hooks, MCPs or frozen): " + ", ".join(spared)
        return summary

    procedure.__name__ = f"prune_harmful({min_harmful})"
    return procedure


EDITS = """You improve an AI agent's configuration in response to evidence-based reviews of its runs. You answer
with the edits to make; honed applies and commits them, one per edit, with your reason as the message.

{instructions}

Each edit replaces `old` (text copied exactly from one file, unique in it, without the line-number prefixes) with
`new` in `path`; an empty `new` deletes it. Keep section markers (`<!-- res_… -->`) on their headings. Give each edit
its `reason`: what was wrong, citing the ratings it answers, and what the change does. No edits is a valid answer:
then `summary` says why the configuration stays as it is. Answer with JSON only."""

EDIT_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["edits", "summary"],
    "properties": {
        "edits": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["path", "old", "new", "reason"],
            "properties": {"path": {"type": "string"}, "old": {"type": "string"}, "new": {"type": "string"},
                           "reason": {"type": "string"}}}},
        "summary": {"type": "string"},
    },
}


@dataclass
class ModelEdits:
    """One model call proposes the edits; each is applied and committed in turn. An edit that does not apply (its
    text not found, or the commit check refused it) is returned to the model with the reason, up to ``attempts``."""

    model: Model
    attempts: int = 2

    def __post_init__(self) -> None:
        from honed.reflection.runtimes import Usage

        self.usage = Usage()
        self.__name__ = f"edits by {self.model.name}"

    def __call__(self, context: CurationContext) -> str:
        from honed.curation.curator import INSTRUCTIONS

        files = context.files
        listing = "\n\n".join(f"### `{path}`\n\n```\n{files.read(path)}\n```" for path in sorted(files.files)
                              if path not in ("journal.jsonl", "agent.json"))
        listed, ratings = reviews(context.reflections, context.items, context.outline)
        prompt = (f"## Task\n\n{context.prompt}\n\n## Reflections\n\n{listed}{ratings}\n\n## The configuration's "
                  f"files (line-numbered for citing; edit without the numbers)\n\n{listing}")
        if context.rejected:
            prompt += f"\n\n{context.rejected}"
        if context.frozen:
            prompt += "\n\nFrozen (do not edit): " + ", ".join(context.frozen)
        system = EDITS.format(instructions=INSTRUCTIONS)
        summary, problems = "", ""
        for _ in range(self.attempts):
            answer, done = self.model.answer_json(prompt + problems, system=system, schema=EDIT_SCHEMA)
            self.usage += done.usage
            summary = str(answer.get("summary", "")).strip() or "No summary given."
            failed = []
            for edit in answer.get("edits", []):
                if error := apply_edit(context, edit):
                    failed.append(f"- {edit.get('path')}: {error}")
            if not failed:
                return summary
            problems = ("\n\n## Edits that did not apply\n\nThe others were committed. Answer again with only the "
                        "edits still needed:\n" + "\n".join(failed))
        return summary + f" ({len(failed)} edit(s) could not be applied.)"


def apply_edit(context: CurationContext, edit: dict[str, Any]) -> str | None:
    """Apply and commit one ``{path, old, new, reason}`` edit; the reason it failed, or None."""
    path, old, new = str(edit.get("path", "")), str(edit.get("old", "")), str(edit.get("new", ""))
    file = (context.clone / path).resolve()
    if not file.is_relative_to(context.clone) or not file.is_file():
        return "no such file"
    text = file.read_text(encoding="utf-8")
    if not old or text.count(old) != 1:
        return "`old` must occur exactly once in the file" + (" (it does not occur)" if old not in text else "")
    file.write_text(text.replace(old, new, 1), encoding="utf-8")
    try:
        context.tools.commit_change(str(edit.get("reason", "")).strip() or "Edit proposed by the curator.")
    except ValueError as exc:
        _git(context.clone, "checkout", "-q", "HEAD", "--", ".")
        _git(context.clone, "clean", "-qfd")
        return str(exc)
    return None


# How a procedural merger settles a file that several candidates changed in ways git cannot merge line by line:
# ``choose(path, base_text, {candidate: text}, context)`` returns the file's merged text, or None to keep the base.
Choose = Callable[[str, "str | None", "dict[str, str | None]", MergeContext], "str | None"]


class ProceduralMerger(BaseMerger):
    """A merger that merges file by file, as git would: a file one candidate changed is taken from it; a file several
    changed is merged three-way (``git merge-file``) when their edits do not overlap. A file whose edits do overlap is
    settled by ``policy``: ``"base"`` keeps the base, ``"first"`` takes the first candidate that changed it (list them
    in order of preference), or a ``choose`` function decides (``with_model`` asks a model, once per such file).
    Each file is one commit; the reason names the candidates and their own reasons."""

    kind = "procedural"

    def __init__(self, policy: str | Choose = "first", *, name: str | None = None):
        if isinstance(policy, str) and policy not in ("base", "first"):
            raise ValueError("policy is 'base', 'first' or a choose function")
        self.policy = policy
        self.name = name or (policy if isinstance(policy, str) else getattr(policy, "__name__", "choose"))

    @classmethod
    def with_model(cls, model: Model) -> ProceduralMerger:
        return cls(ModelChoice(model), name=f"merged by {model.name}")

    @property
    def author(self) -> str:
        return f"merger ({self.name})"

    def describe(self) -> dict[str, Any]:
        model = getattr(self.policy, "model", None)
        return {"kind": self.kind, "procedure": self.name, "model": model.name if model else None}

    def stamp(self) -> dict[str, Any]:
        model = getattr(self.policy, "model", None)
        return {"merger": self.name, **({"model": model.name} if model else {})}

    def work(self, context: MergeContext) -> tuple[str | None, dict[str, Any]]:
        from honed.resources.workspace import JOURNAL_FILE, MANIFEST
        from honed.verification.record import VERIFICATIONS_FILE

        clone, base = context.clone, context.base
        # Records, not configuration; verifications stay on the candidates' branches, and may hold test scores.
        records = (JOURNAL_FILE, MANIFEST, ".gitattributes", VERIFICATIONS_FILE)
        changed: dict[str, list[str]] = {}  # Path → the candidates that changed it, in order.
        for name, _, head in context.candidates:
            for path in _git(clone, "diff", "--name-only", "--no-renames", base, head).decode().splitlines():
                if path not in records:
                    changed.setdefault(path, []).append(name)
        heads = {name: head for name, _, head in context.candidates}
        notes: list[str] = []
        for path, names in sorted(changed.items()):
            base_text = _show(clone, base, path)
            texts = {name: _show(clone, heads[name], path) for name in names}
            distinct = list(dict.fromkeys(texts.values()))
            how = ""
            if len(distinct) == 1:
                merged, how = distinct[0], ("taken from " if len(names) == 1 else "the same in ") + ", ".join(names)
            else:
                merged = _merge_texts(clone, base_text, list(texts.values()))
                if merged is not None:
                    how = "merged line by line from " + ", ".join(names)
                elif self.policy == "base":
                    notes.append(f"{path}: conflicting edits by {', '.join(names)}; kept the base")
                    continue
                elif self.policy == "first":
                    merged, how = texts[names[0]], f"conflicting edits; took {names[0]}'s (listed first)"
                else:
                    assert callable(self.policy)
                    merged = self.policy(path, base_text, texts, context)
                    if merged == base_text:
                        notes.append(f"{path}: conflicting edits by {', '.join(names)}; chose the base")
                        continue
                    how = f"conflicting edits by {', '.join(names)}; settled by {self.name}"
            file = clone / path
            if merged is None:
                file.unlink(missing_ok=True)
            else:
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(merged, encoding="utf-8")
            reasons = _reasons(context, names, path)
            try:
                context.tools.commit_change(f"{path}: {how}." + (f"\n\n{reasons}" if reasons else ""))
                notes.append(f"{path}: {how}")
            except ValueError as exc:  # Frozen, or does not read back: keep the base.
                _git(clone, "checkout", "-q", "HEAD", "--", ".")
                _git(clone, "clean", "-qfd")
                notes.append(f"{path}: kept the base ({exc})")
        summary = "\n".join(f"- {note}" for note in notes) or "No candidate changed anything."
        record: dict[str, Any] = {}
        if usage := getattr(self.policy, "usage", None):
            record["usage"] = usage.to_dict()
        return summary, record


def _show(clone: Path, commit: str, path: str) -> str | None:
    try:
        return _git(clone, "show", f"{commit}:{path}").decode()
    except GitError:  # Not in that commit.
        return None


def _merge_texts(clone: Path, base: str | None, versions: list[str | None]) -> str | None:
    """The versions merged three-way against ``base``, or None when their edits overlap (or a version deletes)."""
    if base is None or any(text is None for text in versions):
        return None
    with tempfile.TemporaryDirectory(dir=clone.parent) as directory:
        folder = Path(directory)
        merged = versions[0]
        assert merged is not None
        for other in versions[1:]:
            (folder / "ours").write_text(merged, encoding="utf-8")
            (folder / "base").write_text(base, encoding="utf-8")
            (folder / "theirs").write_text(other or "", encoding="utf-8")
            done = subprocess.run(["git", "merge-file", "-p", "ours", "base", "theirs"], cwd=folder,
                                  capture_output=True, text=True, check=False)
            if done.returncode != 0:
                return None
            merged = done.stdout
    return merged


def _reasons(context: MergeContext, names: list[str], path: str) -> str:
    lines = []
    for proposal in context.proposals:
        for version in proposal.versions:
            target = version.target or proposal.target
            if version.candidate not in names or target is None:
                continue
            if not _in_file(context, target, path):
                continue
            for change in version.changes:
                reason = (change.reason or "").strip().splitlines()
                lines.append(f"- {version.candidate} `{(change.commit or '')[:10]}` {target}: "
                             f"{reason[0] if reason else change.kind}")
    return "\n".join(dict.fromkeys(lines))


def _in_file(context: MergeContext, target: ResourceTarget, path: str) -> bool:
    for _, root, _ in context.candidates:
        try:
            if AgentFiles.from_agent(AgentConfig.from_workspace(root, journal=False)).span(target).path == path:
                return True
        except (KeyError, ValueError):
            continue
    return False


MERGE = """You merge versions of one file of an AI agent's configuration. Each version was produced independently,
from the same base, by a curator acting on reviews of how the agent behaved; their edits overlap. Answer with the
merged file: keep every change the reasons support, combine them where they agree, and pick one where they conflict.
No contradictions, no duplicated guidance. Keep section markers (`<!-- res_… -->`, `# res_…`) as they are, never
duplicated. Answer with JSON only: {"text": <the whole merged file>, "reason": <what you took and why>}."""


@dataclass
class ModelChoice:
    """Settles a conflicting file with one model call: the base, each version, and the reasons behind them."""

    model: Model

    def __post_init__(self) -> None:
        from honed.reflection.runtimes import Usage

        self.usage = Usage()
        self.__name__ = f"merged by {self.model.name}"

    def __call__(self, path: str, base: str | None, texts: dict[str, str | None], context: MergeContext) -> str | None:
        parts = [f"## Task\n\n{context.prompt}", f"## `{path}` at the base\n\n{_fenced(base)}"]
        for name, text in texts.items():
            reasons = _reasons(context, [name], path)
            parts.append(f"## {name}'s version\n\n{_fenced(text)}"
                         + (f"\n\nIts reasons:\n{reasons}" if reasons else ""))
        answer, done = self.model.answer_json("\n\n".join(parts), system=MERGE, schema={
            "type": "object", "additionalProperties": False, "required": ["text", "reason"],
            "properties": {"text": {"type": "string"}, "reason": {"type": "string"}}})
        self.usage += done.usage
        text = str(answer.get("text", ""))
        return text if text.endswith("\n") or not text else text + "\n"
