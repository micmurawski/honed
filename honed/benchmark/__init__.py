"""Benchmarks kept in a repository, to evolve a configuration against and report on.

A benchmark is a folder with ``benchmark.json`` (its source, pinned, and how to read it) and ``split.json`` (which
cases are the dev split a loop learns from, and which are held out). Its cases become ``Evals`` for the Verifier; see
``docs/guides/benchmarks.md``.
"""

from .budget import RoundEstimate, estimate_round, history, judged_criteria
from .formats import FORMATS, lab_task
from .guard import Leak, held_out_runs, leaks
from .score import Decision, Weights, decide, score
from .setup import Prepared, RunSetup, cache_folder, prepare
from .source import Source, SourceError, cache_root, fetch
from .split import Split, build, proportions, quartiles
from .stats import Paired, paired, sign_test
from .suite import MANIFEST, HeldOutError, Manifest, Suite

__all__ = [
    "FORMATS",
    "MANIFEST",
    "Decision",
    "HeldOutError",
    "Leak",
    "Manifest",
    "Paired",
    "Prepared",
    "RoundEstimate",
    "RunSetup",
    "Source",
    "SourceError",
    "Split",
    "Suite",
    "Weights",
    "build",
    "cache_folder",
    "cache_root",
    "decide",
    "estimate_round",
    "fetch",
    "held_out_runs",
    "history",
    "judged_criteria",
    "lab_task",
    "leaks",
    "paired",
    "prepare",
    "proportions",
    "quartiles",
    "score",
    "sign_test",
]
