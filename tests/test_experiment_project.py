"""An experiment's project: its starting configuration, versioned and installed at the first start. A small synthetic
example with a LAB-format source committed beside it: no fetch, no model call and no LAB text."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from honed.benchmark import Suite
from honed.evolve import run as run_round
from honed.experiment.project import starting_configuration
from honed.experiment.settings import ExperimentError, open_experiment
from honed.resources import AgentConfig

from .test_experiment_settings import Agent, write_lab

RULES = "Synthetic preface.\n\n# Work\n\nRead every document before you draft.\n"
QUOTE = "the ferry lease ends when the harbour freezes"  # Eight words.


@pytest.fixture
def example(tmp_path):
    """An example's folder: its ``CLAUDE.md`` and its benchmark, with one task to learn on and one to test."""
    project = tmp_path / "example" / "project"
    bench = project / "benchmarks" / "lab"
    write_lab(bench / "data", {"tax/learn": "Write the memo.", "tax/hidden": f"Explain why {QUOTE}."})
    (bench / "benchmark.json").write_text(json.dumps({"name": "lab", "source": {"path": "data"}, "format": "lab"}))
    (bench / "split.json").write_text(json.dumps({"splits": {"dev": ["tax/learn"], "test": ["tax/hidden"]},
                                                  "held_out": ["test"]}))
    (project / "CLAUDE.md").write_text(RULES)
    return tmp_path / "example"


@pytest.fixture
def opened(tmp_path, example):
    """Open the experiment in ``trial``, as learning does."""
    return lambda **given: open_experiment(tmp_path / "trial", example=example, runtime=Agent(),
                                           given={"model": "m", **given}, create=True)


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


def test_lab_parity_has_labs_three_skills_installed_and_released(opened):
    with opened() as experiment:
        first, release, project = experiment.first(), experiment.release(), experiment.project
    assert first.version == release.version == "1.0.0" and first.revision == release.revision
    assert sorted(release.skills) == ["docx", "pptx", "xlsx"]
    docx = release.skills["docx"]
    assert (docx.description, docx.metadata) == ("Make docx files", {"license": "none"})
    assert docx.files == {"scripts/pack.py": "print('docx')\n"}
    assert release.context["CLAUDE.md"].content == RULES
    skills = project / ".claude" / "skills"
    assert sorted(path.name for path in skills.iterdir()) == ["docx", "pptx", "xlsx"]  # And no evolve skill.
    assert "Run the script." in (skills / "docx" / "SKILL.md").read_text()
    assert "print('docx')" in (skills / "docx" / "scripts" / "pack.py").read_text()
    assert Path(git(project, "rev-parse", "--show-toplevel")) == project
    assert AgentConfig.from_workspace(project / ".honed" / "workspace").revision == release.revision
    assert ".honed/workspace" not in git(project, "status", "--porcelain", "-uall")  # Its own repository.


@pytest.mark.parametrize("name", ["lab-parity", "bare"])
def test_a_round_on_a_new_project_finds_no_hand_edits(opened, name):
    with opened(seed_config=name) as experiment:
        proposal = run_round(experiment.project, recipe=lambda evolution: None)
        assert (proposal.base, proposal.version, proposal.drift) == ("1.0.0", None, ())


def test_bare_has_the_examples_claude_md_alone(opened):
    with opened(seed_config="bare") as experiment:
        release = experiment.release()
        assert (release.version, release.skills) == ("1.0.0", {})
        assert release.context["CLAUDE.md"].content == RULES
        assert "Read every document before you draft." in (experiment.project / "CLAUDE.md").read_text()
        assert not (experiment.project / ".claude").exists()


def test_the_first_version_stays_known_after_a_release(opened):
    with opened(seed_config="bare") as experiment:
        workspace = AgentConfig.from_workspace(experiment.project / ".honed" / "workspace")
        workspace.release("1.0.1")
        assert (experiment.first().version, experiment.release().version) == ("1.0.0", "1.0.1")


def test_an_open_proposal_is_not_the_installed_release(opened):
    with opened(seed_config="bare") as experiment:
        root = experiment.project / ".honed" / "workspace"
        git(root, "checkout", "-q", "-b", "proposal/1.0.1")
        (root / "context" / "CLAUDE.md").write_text("# Proposed\n")
        git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "propose")
        assert experiment.release().context["CLAUDE.md"].content == RULES


@pytest.mark.parametrize("name, file, shown", [
    ("bare", "project/CLAUDE.md", "context/CLAUDE.md"),
    ("lab-parity", "project/benchmarks/lab/data/lab_core/harness/skills/pptx/scripts/pack.py",
     "skills/pptx/scripts/pack.py")])
def test_a_starting_configuration_that_quotes_a_test_task_writes_nothing(tmp_path, example, opened, name, file, shown):
    with (example / file).open("a") as stream:
        stream.write(f"# Note: {QUOTE}.\n")
    with pytest.raises(ExperimentError) as refused, opened(seed_config=name):
        pass
    assert shown in str(refused.value) and QUOTE in str(refused.value) and "tax/hidden" in str(refused.value)
    assert not (tmp_path / "trial").exists()


def test_a_half_made_project_is_completed_by_opening_the_experiment_again(tmp_path, opened):
    with opened() as experiment:
        made, project = experiment.release(), experiment.project
        whole = {path.relative_to(project).as_posix(): path.read_text() for path in project.rglob("*")
                 if path.is_file() and ".git" not in path.parts and path.name != "journal.jsonl"}
    shutil.rmtree(project / ".honed")
    shutil.rmtree(project / ".claude" / "skills" / "docx")
    with opened() as experiment:
        assert experiment.release() == made
        assert {path.relative_to(project).as_posix(): path.read_text() for path in project.rglob("*")
                if path.is_file() and ".git" not in path.parts and path.name != "journal.jsonl"} == whole


@pytest.mark.parametrize("step", ["init_workspace", "install"])
def test_a_stop_while_the_project_is_made_is_finished_by_the_same_command(tmp_path, opened, monkeypatch, step):
    whole = getattr(AgentConfig, step)

    def stopped(self, *args, **kwargs):
        whole(self, *args, **kwargs)
        raise KeyboardInterrupt

    with monkeypatch.context() as patched:
        patched.setattr(AgentConfig, step, stopped)
        with pytest.raises(KeyboardInterrupt), opened():
            pass
    assert (tmp_path / "trial" / "experiment.json").is_file()
    with opened() as experiment:
        assert experiment.release().version == "1.0.0"
        assert (experiment.project / ".claude" / "skills" / "docx" / "SKILL.md").is_file()
        assert (experiment.project / ".honed" / "installed.json").is_file()
    assert sorted(path.name for path in (tmp_path / "trial").iterdir()) == [".lock", "experiment.json", "project"]


def test_a_made_project_is_left_as_it_is(opened, example):
    with opened() as experiment:
        experiment.release()
        (experiment.project / "kept.md").write_text("kept\n")
    shutil.rmtree(example / "project" / "benchmarks" / "lab" / "data" / "lab_core" / "harness" / "skills")
    with opened() as experiment:  # Its source is not read again.
        assert (experiment.project / "kept.md").is_file()


def test_a_project_of_someone_elses_is_refused_and_kept(tmp_path, opened):
    (tmp_path / "trial" / "project").mkdir(parents=True)
    (tmp_path / "trial" / "project" / "mine.md").write_text("mine\n")
    with pytest.raises(ExperimentError, match="project"), opened():
        pass
    assert [path.name for path in (tmp_path / "trial").rglob("*")] == ["project", "mine.md"]


def test_a_starting_configuration_honed_cannot_make_is_refused(tmp_path, example, opened):
    with pytest.raises(ExperimentError, match=r"\bseed_config\b.*'full'.*lab-parity or bare"), opened(
            seed_config="full"):
        pass
    skills = example / "project" / "benchmarks" / "lab" / "data" / "lab_core" / "harness" / "skills"
    suite = Suite.load(example / "project" / "benchmarks" / "lab")
    (skills / "docx" / "scripts" / "logo.png").write_bytes(b"\x89PNG\xff")
    with pytest.raises(ExperimentError, match=r"logo\.png"):  # Skill files are text: never dropped in silence.
        starting_configuration("lab-parity", suite, example)
    shutil.rmtree(skills / "docx")
    with pytest.raises(ExperimentError, match="docx"), opened():
        pass
    assert not (tmp_path / "trial").exists()
