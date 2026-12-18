"""Curation: changing an AgentConfig's configuration in response to reflections. See ``docs/concepts.md``.

Curators and mergers come in two kinds (``honed.roles``): agentic (``Curator``, ``Merger``: an agent in a harness) and
procedural (``ProceduralCurator``, ``ProceduralMerger``: honed's code, calling a model directly or not at all).
"""

from .curator import (
    INSTRUCTIONS,
    AgenticCurator,
    BaseCurator,
    Commit,
    Curation,
    CurationContext,
    CurationError,
    CurationTools,
    Curator,
)
from .mechanisms import MECHANISMS, add_hook, deliverables_gate, failures_named, install_mechanism
from .merger import AgenticMerger, BaseMerger, Merge, MergeContext, Merger, Proposal, Version
from .procedural import ModelChoice, ModelEdits, ProceduralCurator, ProceduralMerger, prune_harmful, ratings_by_target

__all__ = [
    "INSTRUCTIONS",
    "MECHANISMS",
    "AgenticCurator",
    "AgenticMerger",
    "BaseCurator",
    "BaseMerger",
    "Commit",
    "Curation",
    "CurationContext",
    "CurationError",
    "CurationTools",
    "Curator",
    "Merge",
    "MergeContext",
    "Merger",
    "ModelChoice",
    "ModelEdits",
    "ProceduralCurator",
    "ProceduralMerger",
    "Proposal",
    "Version",
    "add_hook",
    "deliverables_gate",
    "failures_named",
    "install_mechanism",
    "prune_harmful",
    "ratings_by_target",
]
