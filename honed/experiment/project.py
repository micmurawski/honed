"""An experiment's project: a git repository with the starting configuration, versioned in its evolution workspace and
installed for Claude Code. The evolve skill is not installed: the experiment runs the rounds itself."""

from __future__ import annotations

import shutil
from pathlib import Path

from honed.benchmark import Suite
from honed.benchmark.formats import LAB_CORE
from honed.evolve.setup import CACHE, WORKSPACE, _ignore_in_git, adopt
from honed.resources import AgentConfig, Skill
from honed.resources.agent import SKILL_FILE
from honed.resources.git import _git
from honed.resources.markdown import split_frontmatter

from .settings import HARNESS, TEST_SPLIT, ExperimentError

STARTING = ("lab-parity", "bare")
LAB_SKILLS = Path(LAB_CORE, "harness", "skills")  # In LAB's checkout.
PARITY_SKILLS = ("docx", "pptx", "xlsx")


def _lab_skill(folder: Path) -> Skill:
    """One of LAB's skills. A file that is not text is refused: a skill's files are kept as text."""
    if not (folder / SKILL_FILE).is_file():
        raise ExperimentError(f"seed_config: lab-parity needs LAB's {folder.name} skill, and there is none in {folder}")
    files = {}
    for path in sorted(path for path in folder.rglob("*") if path.is_file()):
        try:
            files[path.relative_to(folder).as_posix()] = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            raise ExperimentError(f"seed_config: lab-parity cannot hold {path}, which is not text") from None
    frontmatter, body, _ = split_frontmatter(files.pop(SKILL_FILE))
    metadata = dict(frontmatter or {})
    metadata.pop("name", None)
    return Skill(name=folder.name, description=metadata.pop("description", ""), instructions=body, metadata=metadata,
                 files=files)


def starting_configuration(name: str, suite: Suite, example: Path) -> AgentConfig:
    """The starting configuration ``name``, at version 1.0.0: ``bare`` is the configuration of the project in
    ``example``; ``lab-parity`` adds LAB's ``docx``, ``pptx`` and ``xlsx`` skills, read from ``suite``'s checkout
    (fetched first if needed)."""
    if name not in STARTING:
        raise ExperimentError(f"seed_config: {name!r} given; it must be {' or '.join(STARTING)}")
    bare = adopt(Path(example) / "project", HARNESS)
    if name == "bare":
        return bare
    root = suite.fetch()
    skills = {skill: _lab_skill(root / LAB_SKILLS / skill) for skill in PARITY_SKILLS}
    return bare.model_copy(update={"skills": {**bare.skills, **skills}})


def first_version(name: str, suite: Suite, example: Path) -> AgentConfig:
    """The starting configuration ``name``, refused when it quotes a test task: every later version would be thrown
    away for text the curator did not write."""
    agent = starting_configuration(name, suite, example)
    if found := suite.leaks(agent, TEST_SPLIT):
        quotes = "; ".join(f"{leak.file} quotes {leak.case}: {leak.text!r}" for leak in found)
        raise ExperimentError(f"the starting configuration {name} quotes the {TEST_SPLIT} split: {quotes}")
    return agent


def is_made(project: Path) -> bool:
    """Whether ``make_project`` finished: it moves the project to its place last."""
    return (project / WORKSPACE).is_dir()


def make_project(project: Path, first: AgentConfig) -> None:
    """Make ``project`` with ``first`` in its workspace and installed. It is made beside its place and moved there
    when it is whole, so after a stop it is made again from the beginning."""
    partial = project.with_name(project.name + ".partial")
    shutil.rmtree(partial, ignore_errors=True)
    partial.mkdir()
    _git(partial, "init", "-q")
    first.init_workspace(partial / WORKSPACE, reason=f"Adopt the starting configuration of {project.parent.name}")
    for local in (WORKSPACE, CACHE):
        _ignore_in_git(partial, f"/{local.as_posix()}/")
    first.install(HARNESS, partial)
    if project.exists():  # Without a workspace: half of a project.
        shutil.rmtree(project)
    partial.rename(project)
