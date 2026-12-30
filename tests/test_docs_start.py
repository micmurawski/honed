"""The way into the docs works as written: the home page's commands in a new project, and the Python tutorial's code
with only its models scripted."""

import re
import subprocess
from datetime import UTC, datetime
from pathlib import Path

import pytest
from click.testing import CliRunner

from honed.cli import main

from .test_curation import ScriptedCurator
from .test_reflection import Scripted

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def worked_in(tmp_path, monkeypatch):
    """A folder with a ``CLAUDE.md`` where Claude Code ran three sessions today, before honed was set up. No git."""
    from .test_benchmark import claude_project_folder

    project, home = tmp_path / "your-project", tmp_path / "claude-home"
    project.mkdir()
    (project / "CLAUDE.md").write_text("# Testing\n\nRun the tests twice.\n")
    config = tmp_path / "gitconfig"
    config.write_text("[user]\n\tname = t\n\temail = t@t\n")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(config))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home))
    store = home / "projects" / claude_project_folder(project)
    store.mkdir(parents=True)
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    for name in ("s1", "s2", "s3"):
        (store / f"{name}.jsonl").write_text(
            f'{{"type": "user", "sessionId": "{name}", "cwd": "{project.resolve()}", "timestamp": "{now}", '
            '"message": {"role": "user", "content": "Fix the bug"}}\n')
    monkeypatch.chdir(project)
    return project


def test_the_home_page_takes_a_new_project_to_its_first_round(worked_in):
    page = (ROOT / "docs/index.md").read_text()
    commands = re.search(r"```sh\n(.*?)```", page, re.DOTALL)[1].splitlines()
    assert commands == ["python -m pip install honed", "cd your-project", "honed setup"]
    done = CliRunner().invoke(main, ["setup"])  # Not a terminal, so it does not ask about the workspace.
    assert done.exit_code == 0, done.output
    skill = (worked_in / ".claude/skills/evolve/SKILL.md").read_text()
    for typed in ("/evolve", "/evolve estimate", "/evolve diff", "/evolve apply", "/evolve discard"):
        assert f"`{typed}`" in page and f"`{typed}`" in skill
    estimate = CliRunner().invoke(main, ["evolve", "--estimate"])
    assert estimate.exit_code == 0 and "3 session" in estimate.output  # Those from before setup count.
    assert "honed evolve rollback" in page
    assert CliRunner().invoke(main, ["evolve", "rollback", "--help"]).exit_code == 0


def test_the_python_tutorial_runs_in_a_project_of_ones_own(worked_in, monkeypatch, capsys):
    import honed.curation
    import honed.reflection
    from honed.curation import Curator
    from honed.reflection import Reflector

    lesson = {"error_identification": "Ran them twice", "key_insight": "Once is enough", "ratings": []}

    class ScriptedReflector:
        def __init__(self, harness):
            assert harness == "claude"

        def handoff(self, prompt, session, agent, schema):
            assert session.metadata.native_id in {"s1", "s2", "s3"}
            return Reflector(runtime=Scripted([lesson])).reflect(prompt, agent, schema)

    def script(root, tool):
        document = root / "context" / "CLAUDE.md"
        document.write_text(document.read_text().replace("twice", "once"))
        assert not tool("commit_change", message="Once is enough")["error"]
        tool("finish", summary="Done.")

    monkeypatch.setattr(honed.reflection, "Reflector", ScriptedReflector)
    monkeypatch.setattr(honed.curation, "Curator", lambda harness: Curator(runtime=ScriptedCurator(script)))
    subprocess.run(["git", "init", "-q"], check=True)
    blocks = re.findall(r"```python\n(.*?)```", (ROOT / "docs/start/first-ace.md").read_text(), re.DOTALL)
    assert len(blocks) == 5
    exec("\n".join(blocks), {"__name__": "tutorial"})  # noqa: S102 -- our own page
    assert "+Run the tests once." in capsys.readouterr().out
    assert "twice" in (worked_in / "CLAUDE.md").read_text()  # What is installed is left as it was.


def test_the_quickstart_has_what_its_readme_promises():
    """In a clone too: git once ignored the skill, so only its author had it."""
    example = ROOT / "examples/quickstart"
    skill = example / "project/.claude/skills/add-command/SKILL.md"
    assert "`add-command` skill" in " ".join((example / "README.md").read_text().split()) and skill.is_file()
    if (ROOT / ".git").exists():
        ignored = subprocess.run(["git", "-C", str(ROOT), "check-ignore", "-q", "--no-index", str(skill)], check=False)
        assert ignored.returncode == 1
    assert "tests/run_all.py" in (example / "project/CLAUDE.md").read_text()  # The mistake to find.
    assert not (example / "project/tests/run_all.py").exists()
