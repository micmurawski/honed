"""AgentConfig configuration, its journal, and ratings. See ``docs/concepts.md``."""

from typing import Any

from .agent import MCP, AgentConfig, AgentResource, ContextDocument, Extension, Hook, Skill, bump_version
from .changes import detect_changes
from .files import AgentFiles, FileReference, Span, diff_files
from .git import Commit, GitError, agent_at, record_commits, workspace_commits
from .harness import (
    HARNESSES,
    HarnessLayout,
    Installation,
    InstallConflict,
    install,
    installed_agents,
    uninstall,
)
from .journal import Added, Change, Entry, Journal, Kept, Lineage, Modified, Moved, Rated, Removed
from .ratings import (
    CategoricalScale,
    CountSummary,
    Decay,
    LabelScale,
    NumericScale,
    NumericSummary,
    RatingPolicy,
    RatingScale,
    Summary,
    count_all,
    including_subsections,
    since_last_modification,
)
from .reflection import Ref, ReflectionItem, ReflectionResult, ReflectionSchema, Rejection
from .targets import ResourceTarget
from .views import agent_outline
from .workspace import init_workspace, read_workspace, workspace_files, write_workspace

__all__ = [
    "HARNESSES",
    "MCP",
    "Added",
    "AgentConfig",
    "AgentFiles",
    "AgentResource",
    "CategoricalScale",
    "Change",
    "Commit",
    "ContextDocument",
    "CountSummary",
    "Decay",
    "Entry",
    "Extension",
    "FileReference",
    "GitError",
    "HarnessLayout",
    "Hook",
    "InstallConflict",
    "Installation",
    "Journal",
    "Kept",
    "LabelScale",
    "Lineage",
    "Modified",
    "Moved",
    "NumericScale",
    "NumericSummary",
    "Rated",
    "RatingPolicy",
    "RatingScale",
    "Ref",
    "ReflectionItem",
    "ReflectionResult",
    "ReflectionSchema",
    "Rejection",
    "Removed",
    "ResourceTarget",
    "Skill",
    "Span",
    "Summary",
    "agent_at",
    "agent_outline",
    "bump_version",
    "count_all",
    "detect_changes",
    "diff_files",
    "including_subsections",
    "init_workspace",
    "install",
    "installed_agents",
    "read_workspace",
    "record_commits",
    "since_last_modification",
    "uninstall",
    "workspace_commits",
    "workspace_files",
    "write_workspace",
]


def __getattr__(name: str) -> Any:
    """``MetaAgent``: the old name of ``AgentConfig``, deprecated."""
    if name == "MetaAgent":
        import warnings

        warnings.warn("MetaAgent is renamed AgentConfig; MetaAgent will be removed", DeprecationWarning, stacklevel=2)
        return AgentConfig
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
