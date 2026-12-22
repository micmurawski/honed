"""Where a benchmark's data comes from: a folder in the repository, or a git repository pinned to one commit.

A pinned source is fetched once into a cache (``~/.cache/honed/benchmarks``, or ``HONED_BENCHMARK_CACHE``), shallow
and sparse: only that commit, only the ``paths`` asked for. A checkout that lacks a path asked for later is fetched
again. The repository keeps the pin, not the data.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from pydantic import BaseModel, Field, model_validator

FETCHED = ".honed-fetched"  # Written last: a folder without it is an interrupted fetch. Notes the paths held.


class SourceError(RuntimeError):
    """A source could not be fetched, or is not what its pin says."""


class Source(BaseModel):
    """``path``: a folder relative to the benchmark's (the data is committed with it). Or ``git`` and ``commit``: a
    repository and the full commit to read, with ``paths`` (default: all of it) checked out of it."""

    model_config = {"extra": "forbid"}
    path: str | None = None
    git: str | None = None
    commit: str | None = None
    paths: list[str] = Field(default_factory=list)
    license: str | None = None  # As the source states it: shown with the benchmark, never checked.

    @model_validator(mode="after")
    def _one_kind(self) -> Source:
        if (self.path is None) == (self.git is None):
            raise ValueError("a source is a path, or a git repository with a commit")
        if self.git is not None and not (self.commit and re.fullmatch(r"[0-9a-f]{40}", self.commit)):
            raise ValueError("a git source is pinned to a full commit hash (40 hex digits)")
        return self

    def describe(self) -> dict[str, str]:
        return {"path": self.path} if self.path is not None else {"git": str(self.git), "commit": str(self.commit)}


def cache_root() -> Path:
    return Path(os.environ.get("HONED_BENCHMARK_CACHE") or "~/.cache/honed/benchmarks").expanduser()


def _git(*args: str | Path, cwd: Path | None = None) -> str:
    done = subprocess.run(["git", *map(str, args)], cwd=cwd, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise SourceError(f"git {' '.join(map(str, args[:2]))} failed: {done.stderr.strip()[-400:]}")
    return done.stdout.strip()


def _holds(checkout: Path, paths: list[str]) -> bool:
    """Whether a cached checkout has all of ``paths`` (none: the whole repository), by the note its fetch left."""
    try:
        held = json.loads((checkout / FETCHED).read_text(encoding="utf-8"))["paths"]
    except (FileNotFoundError, ValueError):  # Interrupted, or fetched by a honed that did not note the paths.
        return False
    if not held or held == paths:
        return True
    if not paths or any(path.startswith("!") for path in held):  # "!" leaves files out of the other paths.
        return False
    return all(any(path == has or path.startswith(has.rstrip("/") + "/") for has in held) for path in paths)


def fetch(source: Source, folder: Path, *, cache: Path | None = None) -> Path:
    """The folder holding ``source``: ``folder / path`` for a committed one; for a pinned one, its checkout in the
    cache, fetched first if it is not there or lacks some of the source's ``paths``."""
    if source.path is not None:
        found = (folder / source.path).resolve()
        if not found.is_dir():
            raise SourceError(f"no such folder: {found}")
        return found
    assert source.git is not None and source.commit is not None
    slug = re.sub(r"[^A-Za-z0-9]+", "-", source.git.removesuffix(".git").split("://")[-1]).strip("-")[-60:]
    target = (cache or cache_root()) / f"{slug}-{source.commit[:12]}"
    if _holds(target, source.paths):
        return target
    partial = target.with_name(target.name + ".partial")
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir(parents=True)
    _git("init", "-q", partial)
    _git("remote", "add", "origin", source.git, cwd=partial)
    if source.paths:
        _git("sparse-checkout", "set", "--no-cone", *source.paths, cwd=partial)
    try:  # Only the commit, without its history; blobs only for the paths checked out.
        _git("fetch", "-q", "--depth=1", "--filter=blob:none", "origin", source.commit, cwd=partial)
    except SourceError:  # A server that will not serve a commit by its hash: fetch its branches, then find it.
        _git("fetch", "-q", "--filter=blob:none", "origin", cwd=partial)
    _git("-c", "advice.detachedHead=false", "checkout", "-q", source.commit, cwd=partial)
    if _git("rev-parse", "HEAD", cwd=partial) != source.commit:
        raise SourceError(f"{source.git} at {source.commit} checked out something else")
    note = {**source.describe(), "paths": source.paths}
    (partial / FETCHED).write_text(json.dumps(note) + "\n", encoding="utf-8")
    shutil.rmtree(target, ignore_errors=True)
    partial.rename(target)
    return target
