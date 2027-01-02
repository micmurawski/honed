"""/evolve end to end, without model calls: install the evolve skill into a project for a harness, run a round with
scripted runtimes, amend the proposal, apply it, and pick up a hand edit on the next round."""

import json
import os
import re
import shutil
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from honed import evolve
from honed.curation import Curator
from honed.evolve.round import recipe_scales, record_uses
from honed.evolve.strategy import load_recipe
from honed.reflection import Reflector
from honed.resources import AgentConfig, CategoricalScale, ResourceTarget, install
from honed.resources.journal import Journal
from honed.resources.ratings import Decay
from honed.sessions import Sessions, find_uses
from honed.sessions.events import records

from .sessions.test_reflections_index import reflection as indexed_reflection
from .test_curation import ScriptedCurator, edit
from .test_reflection import GOOD, SCHEMA, Scripted, answer


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def project(agent, tmp_path, monkeypatch):
    """A git project with a hand-made Claude configuration (the ``agent`` fixture installed), and a Claude session
    store holding its sessions."""
    return make_project(agent, tmp_path, monkeypatch)


def make_project(agent, tmp_path, monkeypatch):
    root = tmp_path / "app"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    install(agent, "claude", root)
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "Project")
    home = tmp_path / "claude-home"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(home))
    store = home / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(root.resolve()))
    store.mkdir(parents=True)
    now = "2099-01-01T10:00:00Z"
    for native, text in (("s1", "Fix the retry bug"), ("s2", "Add a test"), ("s3", "Refactor retries")):
        (store / f"{native}.jsonl").write_text(json.dumps(
            {"type": "user", "sessionId": native, "cwd": str(root.resolve()), "timestamp": now,
             "message": {"role": "user", "content": text}}) + "\n")
    evolved = {"type": "assistant", "sessionId": "s4", "cwd": str(root.resolve()), "timestamp": now,
               "message": {"role": "assistant", "content": [
                   {"type": "tool_use", "id": "t", "name": "Bash", "input": {"command": "honed evolve --json"}}]}}
    (store / "s4.jsonl").write_text(json.dumps(evolved) + "\n")  # An /evolve run: never evidence.
    return root


def scripted_recipe(edits, seen):
    """A recipe like the default one, with scripted reflector and curator."""

    def propose(evolution):
        sessions = evolution.sessions(since=timedelta(days=36500))
        seen["sessions"] = sorted(s.metadata.native_id for s in sessions)
        if not edits:
            return evolution.nothing("nothing to change")
        candidate = evolution.candidate()
        reflection = Reflector(runtime=Scripted(answer(GOOD))).reflect("Review.", candidate, SCHEMA)
        candidate.add_reflection(reflection)

        def script(root, tool):
            for old, new, reason in edits:
                edit(root, old, new)
                assert not tool("commit_change", message=reason)["error"]
            tool("finish", summary="Done.")

        Curator(runtime=ScriptedCurator(script)).curate("Fix it.", [reflection], candidate)
        return candidate.reload()

    return propose


WORKSPACE = ".honed/workspace"


def test_install_adopts_the_harness_configuration_beside_the_evolve_skill(project):
    setup = evolve.install_evolve_skill(project, "claude")
    workspace = project / WORKSPACE
    assert git(workspace, "rev-parse", "--abbrev-ref", "HEAD") == "main"  # A repository of its own…
    assert not (project / ".gitmodules").exists()  # …kept out of the project until it has a remote.
    assert not git(project, "for-each-ref", "refs/heads/honed")  # No workspace branches in the project.
    assert setup.agent.name == "app" and set(setup.agent.skills) == {"retry"}
    assert setup.agent.ignore == ["skill:evolve", "skill:reflect"] and not setup.agent.frozen  # Never evolved.
    skill = project / ".claude/skills/evolve"
    assert 'RUNTIME = "claude"' in (skill / "evolve.py").read_text() and (skill / "prompts/curate.md").is_file()
    assert 'HARNESS = "claude"' in (skill / "evolve.py").read_text()  # Only Claude's sessions are read.
    assert "`honed evolve diff`" in (skill / "SKILL.md").read_text()
    record = json.loads((project / ".honed/installed.json").read_text())["agents"]
    assert ".claude/skills/evolve/SKILL.md" in record["honed-evolve"]["harnesses"]["claude"]["files"]
    ignored = set((project / ".gitignore").read_text().splitlines())
    assert "/.honed/cache/" in ignored and "/.honed/workspace/" in ignored
    assert git(project, "rev-parse", "--abbrev-ref", "HEAD") == "main"  # The project's checkout is untouched.
    status = evolve.status(project)
    assert status["installed"] == "1.0.0" and status["runtime"] == "claude" and status["harness"] == "claude"


def test_install_needs_git_and_no_evolve_skill_of_the_projects_own(agent, tmp_path):
    with pytest.raises(ValueError, match="git"):
        evolve.install_evolve_skill(tmp_path, "claude")
    git(tmp_path, "init", "-q")
    mine = agent.model_copy(update={"skills": {"evolve": agent.skills["retry"].model_copy(update={"name": "evolve"})}})
    install(mine, "claude", tmp_path)
    with pytest.raises(ValueError, match="named 'evolve'"):
        evolve.install_evolve_skill(tmp_path, "claude")


def test_a_round_proposes_amends_and_applies(project):
    evolve.install_evolve_skill(project, "claude")
    workspace = project / WORKSPACE
    recipe = project / ".claude/skills/evolve/evolve.py"
    recipe_text = recipe.read_text()
    seen = {}
    proposal = evolve.run(project, recipe=scripted_recipe([("max 3", "max 2", "Two tries are enough")], seen))
    assert seen["sessions"] == ["s1", "s2", "s3"]  # The /evolve run is left out.
    assert proposal.version == "1.0.1" and proposal.base == "1.0.0" and "max 2" in proposal.diff
    (change,) = proposal.changes
    assert change.target == "skill:retry#Retry > Limits" and change.reason == "Two tries are enough"
    assert git(workspace, "rev-parse", "--abbrev-ref", "HEAD") == "proposal/1.0.1"
    assert "max 3" in (project / ".claude/skills/retry/SKILL.md").read_text()  # Not installed yet.
    assert evolve.status(project)["proposal"] == "1.0.1"
    with pytest.raises(ValueError, match="open"):
        evolve.run(project, recipe=scripted_recipe([], {}))

    edit(workspace, "max 2", "max 2, then report")  # The user asks the agent for an amendment.
    assert evolve.amend(project, "Say what happens after the last try")
    amended = evolve.diff(project)
    assert ("skill:retry#Retry > Limits", "user") in {(c.target, c.author) for c in amended.changes}
    assert "max 2, then report" in amended.diff

    applied = evolve.apply(project)
    assert applied.version == "1.0.1" and applied.harnesses == ("claude",)
    assert "max 2, then report" in (project / ".claude/skills/retry/SKILL.md").read_text()
    assert recipe.read_text() == recipe_text  # The evolve skill is not the configuration's: left alone.
    assert git(workspace, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    branches = git(workspace, "for-each-ref", "--format=%(refname:short)", "refs/heads").split()
    assert "release/1.0.1" in branches and not any("proposal" in b for b in branches)
    assert git(project, "status", "--porcelain", WORKSPACE) == ""  # Local, so not the project's (no submodule).
    assert AgentConfig.from_workspace(workspace).version == "1.0.1"

    installed = project / ".claude/skills/retry/SKILL.md"  # A hand edit before the next round…
    installed.write_text(installed.read_text().replace("ex1", "ex1, by hand"))
    nothing = evolve.run(project, recipe=scripted_recipe([], seen))
    assert nothing.version is None and nothing.reason == "nothing to change"
    assert nothing.drift == ("modified skill:retry#Retry > Examples",)  # …is committed, not overwritten.
    assert "ex1, by hand" in AgentConfig.from_workspace(workspace).skills["retry"].instructions


def test_discard_drops_the_proposal_and_its_edits(project):
    evolve.install_evolve_skill(project, "claude")
    workspace = project / WORKSPACE
    evolve.run(project, recipe=scripted_recipe([("max 3", "max 2", "Two tries")], {}))
    edit(workspace, "max 2", "max 9")
    assert evolve.discard(project) == "1.0.1"
    assert git(workspace, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert "max 3" in (workspace / "skills/retry/SKILL.md").read_text()


def rejections(project):
    from honed.resources.rejections import read_rejections

    return read_rejections(project / WORKSPACE)


def curating(prompts):
    """A recipe whose curator keeps the configuration and notes the prompt it was given."""
    from honed.curation import Curator

    from .test_curation import ScriptedCurator

    def propose(evolution):
        runtime = ScriptedCurator(lambda root, tool: tool("finish", summary="Nothing."))
        Curator(runtime=runtime).curate("Fix it.", [], evolution.candidate())
        prompts.extend(runtime.sent)

    return propose


def test_a_discarded_proposal_and_its_reason_are_told_to_the_next_curator(project):
    evolve.install_evolve_skill(project, "claude")
    revision = AgentConfig.from_workspace(project / WORKSPACE).revision
    evolve.run(project, recipe=scripted_recipe([("max 3", "max 2", "Two tries are enough")], {}))
    evolve.discard(project, "We need the third try on CI")
    (kept,) = rejections(project)
    assert kept["reason"] == "discarded by the user: We need the third try on CI" and kept["base"] == "1.0.0"
    assert kept["changes"] == [{"target": "skill:retry#Retry > Limits", "kind": "modified",
                                "reason": "Two tries are enough"}]
    assert git(project / WORKSPACE, "status", "--porcelain") == ""
    assert AgentConfig.from_workspace(project / WORKSPACE).revision == revision  # Not part of the configuration.
    prompts = []
    evolve.run(project, recipe=curating(prompts))
    (prompt,) = prompts
    assert "## Changes rejected before" in prompt and "**REJECTED**" in prompt
    assert "We need the third try on CI" in prompt and "Two tries are enough" in prompt

    evolve.run(project, recipe=scripted_recipe([("ex1", "ex2", "Another example")], {}))
    evolve.discard(project)
    assert rejections(project)[1]["reason"] == "discarded by the user, who gave no reason"


def test_what_a_round_refused_survives_its_proposal_whatever_becomes_of_it(project):
    evolve.install_evolve_skill(project, "claude")

    def propose(evolution):
        from .pipelines import pipeline

        worse, better = evolution.candidate("worse"), evolution.candidate("better")
        pipeline(worse, ("max 3", "max 9", "More tries"))
        evolution.reject(worse, "not better on lab-dev", score=(0.7, 0.8))
        pipeline(better, ("ex1", "ex2", evolution.round))
        return better.reload()

    assert evolve.run(project, recipe=propose).version == "1.0.1"
    assert rejections(project)[0]["score"] == {"candidate": 0.7, "release": 0.8}  # On the proposal…
    evolve.discard(project, "No")
    assert [r["reason"] for r in rejections(project)] == ["not better on lab-dev", "discarded by the user: No"]
    assert evolve.run(project, recipe=propose).version == "1.0.1"
    evolve.apply(project)  # …and main still moves forward to it.
    assert len(rejections(project)) == 3


def test_ignoring_leaves_the_installed_skill_alone(project):
    evolve.install_evolve_skill(project, "claude")
    agent = evolve.ignore(project, ["skill:retry"])
    assert "retry" not in agent.skills and (project / ".claude/skills/retry/SKILL.md").is_file()
    assert evolve.status(project)["ignored"] == ["skill:evolve", "skill:reflect", "skill:retry"]
    back = evolve.ignore(project, ["skill:retry"], remove=True)
    assert "retry" in back.skills  # Adopted again from the installation.


def test_the_default_recipe_is_the_installed_one_and_waits_for_enough_sessions(project, tmp_path):
    evolve.install_evolve_skill(project, "claude")
    for transcript in (tmp_path / "claude-home/projects").rglob("*.jsonl"):
        transcript.unlink()
    proposal = evolve.run(project)  # .claude/skills/evolve/evolve.py, its prompts read from next to it.
    assert proposal.version is None and proposal.reason == "0 session(s) in the last 7 days; 3 needed"
    assert not (project / ".claude/skills/evolve/__pycache__").exists()
    page = Path(proposal.progress).read_text()  # The round's flow, as it ran: it stopped at "too few".
    assert 'class="chip success">success' in page and "too_few" in page and "0 claude session(s)" in page


@pytest.mark.parametrize("verifying", [None, "on this machine", "sandboxed"])
def test_the_default_recipe_shows_its_progress_and_proposes(project, monkeypatch, tmp_path, verifying):
    import dataclasses
    import json

    import honed.curation
    import honed.reflection
    import honed.verification

    lesson = {"reasoning": "r", "error_identification": "e", "root_cause_analysis": "c", "correct_approach": "a",
              "key_insight": "k", "ratings": [{"ref": "skills/retry/SKILL.md#L17", "usefulness": "harmful"}]}

    failed: list[str] = []

    class ScriptedReflector:  # The recipe's Reflector(RUNTIME), without a model; the first reflection fails.
        def __init__(self, harness, **options):
            self.harness, self.options = harness, options

        def handoff(self, prompt, session, agent, schema, *, provenance=None, focus=None, judged_from=None):
            if not failed:
                failed.append(session.id)
                raise honed.reflection.ReflectionError("no_submission", "ended without a submission")
            reflection = Reflector(runtime=Scripted([lesson])).reflect(prompt, agent, schema)
            return dataclasses.replace(reflection, evidence={"session": session.id, "provenance": provenance})

    def curator(harness, **options):
        def script(root, tool):
            edit(root, "max 3", "max 2")
            assert not tool("commit_change", message="Two tries are enough")["error"]
            tool("finish", summary="Lowered the limit.")
        return Curator(runtime=ScriptedCurator(script))

    verified = []

    class ScriptedVerifier:  # The recipe's Verifier(RUNTIME, sandbox=SANDBOX): compares without running anything.
        def __init__(self, harness, **options):
            self.options = options

        def verify(self, proposal, evals, *, baseline, runs, into):
            verified.append((evals.skill_name, "max 2" in proposal.skills["retry"].instructions, baseline.version,
                             runs, into))
            return honed.verification.Benchmark(evals.skill_name, [])

    monkeypatch.setattr(honed.reflection, "Reflector", ScriptedReflector)
    monkeypatch.setattr(honed.curation, "Curator", curator)
    monkeypatch.setattr(honed.verification, "Verifier", ScriptedVerifier)
    evolve.install_evolve_skill(project, "claude")
    if verifying:
        for skill in ("retry", "elsewhere"):  # Only skills the proposal has are verified.
            (tmp_path / "evals" / skill / "evals").mkdir(parents=True)
            (tmp_path / "evals" / skill / "evals" / "evals.json").write_text(
                json.dumps({"skill_name": skill, "evals": [{"id": 1, "prompt": "Retry the upload"}]}))
        recipe = project / ".claude/skills/evolve/evolve.py"
        text = recipe.read_text().replace(
            "EVALS: Path | None = None", f"EVALS: Path | None = Path({str(tmp_path / 'evals')!r})")
        if verifying == "sandboxed":
            docker = '__import__("honed.sandbox").sandbox.Docker("honed-agent")'
            text = text.replace("\nSANDBOX = None\n", f"\nSANDBOX = {docker}\n")
        recipe.write_text(text)
    proposal = evolve.run(project)
    assert proposal.version == "1.0.1" and proposal.sessions == 3 and "max 2" in proposal.diff
    page = Path(proposal.progress).read_text()
    assert page.count('class="chip success">success') == 6  # find_sessions … curate, then verify.
    if verifying == "sandboxed":
        assert [entry[:4] for entry in verified] == [("retry", True, "1.0.0", 1)]
        assert verified[0][4].name == "retry" and "verifying retry: 1 eval(s)" in page
    else:
        assert verified == []
    if verifying == "on this machine":  # The agent under test would run commands here: the round says why not.
        assert "not verified: verification runs the agent with every tool, so it needs SANDBOX" in page
    assert "3 claude session(s)" in page and "1 rating(s) (1 harmful)" in page and "Two tries are enough" in page
    assert f"{failed[0]}: no reflection (ended without a submission); going on without it" in page
    assert (project / ".honed/cache/progress.html").read_text() == page


@pytest.mark.parametrize("evals, error", [("missing", "is not a folder"), ("empty", "no <skill>/evals/evals.json")])
def test_a_wrong_evals_path_stops_the_round_before_it_starts(project, monkeypatch, tmp_path, evals, error):
    import honed.reflection

    reflected = []
    monkeypatch.setattr(honed.reflection, "Reflector", lambda *a, **k: reflected.append(a))
    (tmp_path / "empty").mkdir()
    evolve.install_evolve_skill(project, "claude")
    recipe = project / ".claude/skills/evolve/evolve.py"
    recipe.write_text(recipe.read_text().replace(
        "EVALS: Path | None = None", f"EVALS: Path | None = Path({str(tmp_path / evals)!r})"))
    with pytest.raises(ValueError, match=f"EVALS: .*{error}"):
        evolve.run(project)
    assert reflected == []  # Stopped at find_sessions: nothing paid for.


def test_a_project_evolves_one_harness(project):
    evolve.install_evolve_skill(project, "claude")
    with pytest.raises(ValueError, match="already evolves its claude configuration"):
        evolve.install_evolve_skill(project, "codex")
    assert evolve.install_evolve_skill(project, "claude", runtime="codex").runtime == "codex"  # Reinstalled.
    assert 'RUNTIME = "codex"' in (project / ".claude/skills/evolve/evolve.py").read_text()


def test_the_command_line(project, tmp_path):
    from click.testing import CliRunner

    from honed.cli import main

    runner = CliRunner()
    result = runner.invoke(main, ["skills", "install", "self-evolve", "--project", str(project), "--harness", "claude"])
    assert result.exit_code == 0, result.output
    assert "app 1.0.0 is set up for evolution in claude" in result.output
    for transcript in (tmp_path / "claude-home/projects").rglob("*.jsonl"):
        transcript.unlink()
    result = runner.invoke(main, ["evolve", "--project", str(project), "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.stdout)["version"] is None
    result = runner.invoke(main, ["evolve", "--project", str(project), "status", "--json"])
    assert json.loads(result.output)["runtime"] == "claude"
    result = runner.invoke(main, ["evolve", "--project", str(project), "apply"])
    assert result.exit_code == 1 and "no proposal is open" in result.output
    result = runner.invoke(main, ["skills", "uninstall", "self-evolve", "--project", str(project)])
    assert result.exit_code == 0 and not (project / ".claude/skills/evolve").exists()
    assert (project / ".claude/skills/retry/SKILL.md").is_file()


def test_a_teammate_gets_the_workspace_with_the_project(project, tmp_path, monkeypatch):
    for key, value in (("COUNT", "1"), ("KEY_0", "protocol.file.allow"), ("VALUE_0", "always")):
        monkeypatch.setenv(f"GIT_CONFIG_{key}", value)  # Local paths as remotes, for the test.
    shared = tmp_path / "workspace.git"
    git(tmp_path, "init", "-q", "--bare", str(shared))
    evolve.install_evolve_skill(project, "claude", remote=str(shared))
    assert git(shared, "rev-parse", "main")  # Pushed at install.
    assert f"url = {shared}" in (project / ".gitmodules").read_text()
    git(project, "add", "-A")
    git(project, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "Set up evolution")
    origin = tmp_path / "project.git"
    git(tmp_path, "init", "-q", "--bare", str(origin))
    git(project, "push", "-q", str(origin), "main")
    clone = tmp_path / "clone"
    git(tmp_path, "clone", "-q", "-b", "main", str(origin), str(clone))  # origin's HEAD may name master.
    agent = evolve.init_from_remote(clone)
    assert agent.version == "1.0.0" and set(agent.skills) == {"retry"}
    assert git(clone / WORKSPACE, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert evolve.status(clone)["remote"] == str(shared)


def test_a_remote_makes_the_workspace_a_submodule_and_apply_pushes_to_it(project, tmp_path, monkeypatch):
    for key, value in (("COUNT", "1"), ("KEY_0", "protocol.file.allow"), ("VALUE_0", "always")):
        monkeypatch.setenv(f"GIT_CONFIG_{key}", value)  # Local paths as remotes, for the test.
    evolve.install_evolve_skill(project, "claude")
    evolve.run(project, recipe=scripted_recipe([("max 3", "max 2", "Two tries")], {}))
    with pytest.raises(ValueError, match="no remote"):
        evolve.apply(project, push=True)
    shared = tmp_path / "workspace.git"
    git(tmp_path, "init", "-q", "--bare", str(shared))
    evolve.setup.set_remote(project, str(shared))  # A local workspace gets its remote later.
    assert git(shared, "rev-parse", "main") == git(project / WORKSPACE, "rev-parse", "main")  # Pushed now…
    assert f"url = {shared}" in (project / ".gitmodules").read_text()  # …and a submodule of the project.
    assert git(project, "ls-files", "--stage", WORKSPACE).startswith("160000")
    assert "/.honed/workspace/" not in (project / ".gitignore").read_text()
    applied = evolve.apply(project)  # Pushed by default, with a remote.
    assert applied.pushed == str(shared)
    assert git(shared, "rev-parse", "main") == git(project / WORKSPACE, "rev-parse", "main")
    assert git(shared, "rev-parse", "--verify", "release/1.0.1")


def test_a_round_can_be_estimated_first_and_stops_over_its_budget(project, monkeypatch):
    import honed.reflection

    def no_model(*args, **kwargs):
        raise AssertionError("an estimate makes no model call")

    monkeypatch.setattr(honed.reflection, "Reflector", no_model)
    evolve.install_evolve_skill(project, "claude")
    estimated = evolve.run(project, estimate_only=True)
    assert estimated.version is None and estimated.estimate is not None and estimated.estimate.sessions == 3
    assert estimated.estimate.cost is None and "no cost history yet" in estimated.reason
    assert estimated.estimate.tokens > 0 and ">stop<" in Path(estimated.progress).read_text()
    assert not list((project / ".honed/cache/rounds").glob("*/candidates"))  # Nothing was set up for reflecting.

    recipe = project / ".claude/skills/evolve/evolve.py"
    recipe.write_text(recipe.read_text().replace("BUDGET: float | None = None", "BUDGET: float | None = 0.01"))
    monkeypatch.setattr("honed.evolve.round.estimate", lambda *a, **k: evolve.Estimate(3, 900, 0.5, "from history"))
    over = evolve.run(project)
    assert over.version is None and over.reason == "estimated at $0.50, over the budget of $0.01"


def test_a_later_round_reuses_the_reflections_of_one_that_was_discarded(project, monkeypatch):
    import dataclasses

    import honed.curation
    import honed.reflection
    from honed.reflection.reflector import events_digest, fingerprint

    lesson = {"reasoning": "r", "error_identification": "e", "root_cause_analysis": "c", "correct_approach": "a",
              "key_insight": "k", "ratings": [{"ref": "skills/retry/SKILL.md#L17", "usefulness": "harmful"}]}
    reflected: list[str] = []

    class ScriptedReflector:  # Records the evidence a real handoff records, so the reflection can be matched later.
        def __init__(self, harness, **options):
            pass

        def handoff(self, prompt, session, agent, schema, *, provenance=None, focus=None, judged_from=None):
            reflected.append(session.id)
            reflection = Reflector(runtime=Scripted([lesson])).reflect(prompt, agent, schema)
            ids = [event["id"] for event in records(session.selected_events)]
            return dataclasses.replace(reflection, mode="handoff", evidence={
                "session": session.id, "digest": events_digest(session), "asked": fingerprint(prompt, schema),
                "from_event": ids[0], "to_event": ids[-1]})

    def curator(harness, **options):
        def script(root, tool):
            edit(root, "max 3", "max 2")
            assert not tool("commit_change", message="Two tries are enough")["error"]
            tool("finish", summary="Lowered the limit.")
        return Curator(runtime=ScriptedCurator(script))

    class Frozen(datetime):  # Every round starts in the same second: each still gets a round of its own.
        @classmethod
        def now(cls, tz=None):
            return datetime(2099, 1, 2, 3, 4, 5, tzinfo=tz)

    monkeypatch.setattr(honed.reflection, "Reflector", ScriptedReflector)
    monkeypatch.setattr(honed.curation, "Curator", curator)
    monkeypatch.setattr("honed.evolve.round.datetime", Frozen)
    evolve.install_evolve_skill(project, "claude")
    first = evolve.run(project)
    assert first.version == "1.0.1" and len(reflected) == 3
    evolve.discard(project)

    estimated = evolve.run(project, estimate_only=True)
    assert (estimated.estimate.sessions, estimated.estimate.reused) == (0, 3)
    assert "0 session(s) (and 3 reflected on before, reused)" in str(estimated.estimate)

    again = evolve.run(project)
    assert again.version == "1.0.1" and "max 2" in again.diff
    assert len(reflected) == 3  # No reflector ran: the discarded round's reflections were reused.
    assert "3 covered, 0 partly covered, 0 not reflected on" in Path(again.progress).read_text()
    stamp = Path(first.progress).parent.name  # Rounds: the first, the estimate, this one.
    assert Path(again.progress).parent.name == f"{stamp}-3"

    recipe = project / ".claude/skills/evolve/prompts/reflect.md"  # A new question: reflect again.
    recipe.write_text(recipe.read_text().replace("version: 2", "version: 3") + "\nAlso note anything slow.\n")
    evolve.discard(project)
    evolve.run(project)
    assert len(reflected) == 6


def test_the_recipe_can_reflect_on_root_threads_only(project, monkeypatch):
    import dataclasses

    import honed.curation
    import honed.reflection
    from honed.reflection.reflector import events_digest, fingerprint
    from honed.sessions import Thread

    store = next((Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects").iterdir())
    subagent = {"type": "user", "sessionId": "s1", "cwd": str(project.resolve()), "timestamp": "2099-01-01T10:00:01Z",
                "message": {"role": "user", "content": "Find the retry code"}}
    (store / "s1" / "subagents").mkdir(parents=True)
    (store / "s1" / "subagents" / "agent-a.jsonl").write_text(json.dumps(subagent) + "\n")
    lesson = {"reasoning": "r", "error_identification": "e", "root_cause_analysis": "c", "correct_approach": "a",
              "key_insight": "k", "ratings": [{"ref": "skills/retry/SKILL.md#L17", "usefulness": "harmful"}]}
    handed: list = []

    class ScriptedReflector:  # Records the evidence a real handoff records, so the reflection can be matched later.
        def __init__(self, harness, **options):
            pass

        def handoff(self, prompt, history, agent, schema, *, provenance=None, focus=None, judged_from=None):
            handed.append(history)
            owner = history.session if isinstance(history, Thread) else history
            reflection = Reflector(runtime=Scripted([lesson])).reflect(prompt, agent, schema)
            ids = [event["id"] for event in records(history.selected_events)]
            return dataclasses.replace(reflection, mode="handoff", evidence={
                "session": owner.id, "digest": events_digest(history), "asked": fingerprint(prompt, schema),
                "from_event": ids[0], "to_event": ids[-1],
                **({"thread": history.id} if isinstance(history, Thread) else {})})

    def curator(harness, **options):
        def script(root, tool):
            edit(root, "max 3", "max 2")
            assert not tool("commit_change", message="Two tries are enough")["error"]
            tool("finish", summary="Lowered the limit.")
        return Curator(runtime=ScriptedCurator(script))

    monkeypatch.setattr(honed.reflection, "Reflector", ScriptedReflector)
    monkeypatch.setattr(honed.curation, "Curator", curator)
    evolve.install_evolve_skill(project, "claude")
    recipe = project / ".claude/skills/evolve/evolve.py"
    recipe.write_text(recipe.read_text().replace('REFLECT_ON = "session"', 'REFLECT_ON = "root"'))
    first = evolve.run(project)
    assert first.version == "1.0.1" and len(handed) == 3
    (thread,) = [h for h in handed if isinstance(h, Thread)]  # Only s1 has a subagent; the others go whole.
    assert thread.session.metadata.native_id == "s1" and thread.parent_id is None
    assert len(thread.events) == len(thread.session.events) - 1
    assert "(root thread" in Path(first.progress).read_text()
    evolve.discard(project)

    estimated = evolve.run(project, estimate_only=True)  # The root thread's reflection is found again.
    assert (estimated.estimate.sessions, estimated.estimate.reused) == (0, 3)


def test_the_recipe_hands_reflectors_the_failure_findings_and_can_select_by_them(project, monkeypatch):
    import dataclasses

    import honed.curation
    import honed.reflection

    store = next((Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects").iterdir())
    cwd, now = str(project.resolve()), "2099-01-01T10:00:00Z"
    records = [{"type": "user", "sessionId": "s5", "cwd": cwd, "timestamp": now,
                "message": {"role": "user", "content": "Fix the retry bug in the client"}}]
    for number, (command, failed) in enumerate([("sed -i s/3/2/ src/retry.py", False), ("pytest -q", True)]):
        records.append({"type": "assistant", "sessionId": "s5", "cwd": cwd, "timestamp": now, "message": {
            "role": "assistant", "content": [{"type": "tool_use", "id": f"t{number}", "name": "Bash",
                                              "input": {"command": command}}]}})
        records.append({"type": "user", "sessionId": "s5", "cwd": cwd, "timestamp": now, "message": {
            "role": "user", "content": [{"type": "tool_result", "tool_use_id": f"t{number}", "content": "FAILED",
                                         "is_error": failed}]}})
    records.append({"type": "assistant", "sessionId": "s5", "cwd": cwd, "timestamp": now,
                    "message": {"role": "assistant", "content": "Fixed: all tests pass."}})
    (store / "s5.jsonl").write_text("".join(json.dumps(record) + "\n" for record in records))
    lesson = {"reasoning": "r", "error_identification": "e", "root_cause_analysis": "c", "correct_approach": "a",
              "key_insight": "k", "ratings": [{"ref": "skills/retry/SKILL.md#L17", "usefulness": "harmful",
                                               "failure_mode": "claim_contradicted"}]}
    focused: dict = {}

    class ScriptedReflector:
        def __init__(self, harness, **options):
            pass

        def handoff(self, prompt, session, agent, schema, *, provenance=None, focus=None, judged_from=None):
            focused[session.metadata.native_id] = focus
            reflection = Reflector(runtime=Scripted([lesson])).reflect(prompt, agent, schema)
            return dataclasses.replace(reflection, evidence={"session": session.id})

    def curator(harness, **options):
        def script(root, tool):
            edit(root, "max 3", "max 2")
            assert not tool("commit_change", message="Two tries are enough")["error"]
            tool("finish", summary="Lowered the limit.")
        return Curator(runtime=ScriptedCurator(script))

    monkeypatch.setattr(honed.reflection, "Reflector", ScriptedReflector)
    monkeypatch.setattr(honed.curation, "Curator", curator)
    evolve.install_evolve_skill(project, "claude")
    recipe = project / ".claude/skills/evolve/evolve.py"
    recipe.write_text(recipe.read_text().replace("MIN_SESSIONS = 3", "MIN_SESSIONS = 1"))
    proposal = evolve.run(project)
    assert proposal.version == "1.0.1" and set(focused) == {"s1", "s2", "s3", "s5"}
    assert "claim_contradicted" in focused["s5"] and "may be false positives" in focused["s5"]
    assert focused["s1"] is None  # Nothing found: no focus.
    assert "s5" in Path(proposal.progress).read_text() and "premature_done" in Path(proposal.progress).read_text()
    evolve.discard(project)

    focused.clear()
    recipe.write_text(recipe.read_text().replace('SELECT = "all"', 'SELECT = "findings"'))
    evolve.run(project)
    assert set(focused) == {"s5"}  # Only the session with findings is reflected on.
    evolve.discard(project)

    focused.clear()  # What the recipe's own function chooses, asked anew.
    recipe.write_text(recipe.read_text().replace('SELECT = "findings"', 'SELECT = "all"').replace(
        "    return sessions\n", "    return [s for s in sessions if s.metadata.native_id == 's2']\n"))
    prompt = recipe.parent / "prompts" / "reflect.md"
    prompt.write_text(re.sub(r"(?m)^version: .*$", "version: 99", prompt.read_text()) + "\nAsk anew.\n")
    evolve.run(project)
    assert set(focused) == {"s2"}
    evolve.discard(project)
    recipe.write_text(recipe.read_text().replace("    return reflections\n", "    return []\n"))
    assert evolve.run(project).reason == "no reflection was chosen to curate from"


def test_a_round_sources_existing_reflections_and_reflects_only_on_the_rest(project, monkeypatch):
    """s1 is covered by an in-session reflection, s2 partly (a long tail after it), s3 not at all: the round takes
    the two existing reflections, hands off s3 whole and s2's tail, and curates from all four."""
    import dataclasses

    import honed.curation
    import honed.reflection
    from honed.reflection import Prompt
    from honed.sessions import Sessions

    store = next((Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects").iterdir())
    lines = [json.dumps({"type": "user" if i % 2 else "assistant", "sessionId": "s2", "cwd": str(project.resolve()),
                         "timestamp": f"2099-01-01T10:{i:02d}:00Z", "uuid": f"s2-{i}",
                         "message": {"role": "user" if i % 2 else "assistant", "content": f"step {i}"}})
             for i in range(1, 31)]
    (store / "s2.jsonl").write_text("\n".join(lines) + "\n")
    lesson = {"reasoning": "r", "error_identification": "e", "root_cause_analysis": "c", "correct_approach": "a",
              "key_insight": "k", "ratings": [{"ref": "skills/retry/SKILL.md#L17", "usefulness": "harmful"}]}
    handed: list = []
    curated: list = []

    class ScriptedReflector:
        def __init__(self, harness, **options):
            pass

        def handoff(self, prompt, history, agent, schema, *, provenance=None, focus=None, judged_from=None):
            handed.append((history.metadata.native_id, judged_from, focus))
            reflection = Reflector(runtime=Scripted([lesson])).reflect(prompt, agent, schema)
            return dataclasses.replace(reflection, mode="handoff", evidence={
                **reflection.evidence, "session": history.id, "to_event": history.events[-1].id,
                "from_event": judged_from or history.events[0].id})

    def curator(harness, **options):
        def script(root, tool):
            edit(root, "max 3", "max 2")
            assert not tool("commit_change", message="Two tries are enough")["error"]
            tool("finish", summary="Lowered the limit.")

        class Recording(Curator):
            def curate(self, prompt, reflections, candidate, **kwargs):
                curated.append(sorted(r.mode for r in reflections))
                return super().curate(prompt, reflections, candidate, **kwargs)

        return Recording(runtime=ScriptedCurator(script))

    monkeypatch.setattr(honed.reflection, "Reflector", ScriptedReflector)
    monkeypatch.setattr(honed.curation, "Curator", curator)
    evolve.install_evolve_skill(project, "claude")
    release = AgentConfig.from_workspace(project / WORKSPACE)
    prompt = Prompt.load(project / ".claude/skills/evolve/prompts/reflect.md")
    with Sessions() as index:  # The session index, where /reflect keeps in-session reflections.
        index.add(store, harness="claude")
        s1, s2 = index.get("s1"), index.get("s2")
        for session, upto in ((s1, s1.events[-1].id), (s2, s2.events[4].id)):
            made = Reflector(runtime=Scripted([lesson])).reflect(prompt, release, evolve.SCHEMA)
            index.add_reflection(dataclasses.replace(made, mode="in-session", evidence={
                **made.evidence, "native_session": session.metadata.native_id, "from_event": session.events[0].id,
                "to_event": upto}))

    proposal = evolve.run(project)
    assert proposal.version == "1.0.1"
    assert sorted((native, judged is not None) for native, judged, _ in handed) == [("s2", True), ("s3", False)]
    (tail,) = [focus for native, _, focus in handed if native == "s2"]
    assert "last 25 event(s)" in tail
    assert curated == [["handoff", "handoff", "in-session", "in-session"]]
    page = Path(proposal.progress).read_text()
    assert "1 covered, 1 partly covered, 1 not reflected on" in page and "sourced 2 reflection(s)" in page
    with Sessions() as index:  # The round's own reflections are kept there too.
        assert index.index.connection.execute("SELECT count(*) FROM reflections").fetchone()[0] == 4
    evolve.discard(project)

    handed.clear()

    prompt_file = project / ".claude/skills/evolve/prompts/reflect.md"  # New text, same version: the same question.
    prompt_file.write_text(prompt_file.read_text() + "\nAlso note anything slow.\n")
    evolve.run(project)
    assert handed == []  # Every session is covered now, by the first round's reflections too.
    evolve.discard(project)
    prompt_file.write_text(prompt_file.read_text().replace("version: 2", "version: 3"))  # A new question.
    evolve.run(project)
    assert sorted(native for native, _, _ in handed) == ["s1", "s2", "s3"]


def test_a_round_takes_reflections_made_before_a_hand_edit(project, monkeypatch):
    """The edit moves a rated section down and rewrites another: ratings of the first count, at its new lines."""
    import dataclasses

    import honed.curation
    import honed.reflection
    from honed.reflection import Prompt

    def lesson(*refs):
        return {"reasoning": "r", "error_identification": "e", "root_cause_analysis": "c", "correct_approach": "a",
                "key_insight": "k", "ratings": [{"ref": ref, "usefulness": "harmful"} for ref in refs]}

    limits, examples = "skills/retry/SKILL.md#L17", "skills/retry/SKILL.md#L13"
    handed: list = []
    prompts: list = []

    class ScriptedReflector:
        def __init__(self, harness, **options):
            pass

        def handoff(self, prompt, history, agent, schema, **options):
            handed.append(history.metadata.native_id)
            made = Reflector(runtime=Scripted([lesson("skills/retry/SKILL.md#L19")])).reflect(prompt, agent, schema)
            return dataclasses.replace(made, mode="handoff", evidence={
                **made.evidence, "session": history.id, "to_event": history.events[-1].id})

    def curator(harness, **options):
        def script(root, tool):
            edit(root, "max 3", "max 2")
            assert not tool("commit_change", message="Two tries are enough")["error"]
            tool("finish", summary="Lowered the limit.")

        class Recording(Curator):
            def curate(self, prompt, reflections, candidate, **kwargs):
                prompts.extend(reflections)
                return super().curate(prompt, reflections, candidate, **kwargs)

        return Recording(runtime=ScriptedCurator(script))

    monkeypatch.setattr(honed.reflection, "Reflector", ScriptedReflector)
    monkeypatch.setattr(honed.curation, "Curator", curator)
    evolve.install_evolve_skill(project, "claude")
    release = AgentConfig.from_workspace(project / WORKSPACE)
    lines = release.files().files["skills/retry/SKILL.md"].splitlines()
    assert (lines[16], lines[12]) == ("max 3", "ex1")
    prompt = Prompt.load(project / ".claude/skills/evolve/prompts/reflect.md")
    store = next((Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects").iterdir())
    with Sessions() as index:
        index.add(store, harness="claude")
        for native, refs in (("s1", (limits,)), ("s2", (examples, limits)), ("s3", (examples,))):
            session = index.get(native)
            made = Reflector(runtime=Scripted([lesson(*refs)])).reflect(prompt, release, evolve.SCHEMA)
            index.add_reflection(dataclasses.replace(made, mode="in-session", evidence={
                **made.evidence, "native_session": native, "to_event": session.events[-1].id}))

    installed = project / ".claude/skills/retry/SKILL.md"
    installed.write_text(installed.read_text().replace("ex1", "ex1\n\nex2"))
    proposal = evolve.run(project)
    assert proposal.drift and proposal.version == "1.0.1"
    assert handed == ["s3"]  # All it rated was rewritten.
    carried = {len(r.evidence["carried"]["dropped"]): r for r in prompts if "carried" in r.evidence}
    assert set(carried) == {0, 1} and carried[1].evidence["carried"]["dropped"] == [examples]
    for reflection in carried.values():
        assert [str(item.ref) for item in reflection] == ["skills/retry/SKILL.md#L19"]
        assert reflection.evidence["carried"]["from"] == release.revision
    log = Path(proposal.progress).with_name("round.log").read_text()
    assert "2 covered, 0 partly covered, 1 not reflected on" in log and f"(left out: {examples})" in log
    report = Path(proposal.report).read_text()
    assert f"Made on {release.revision}, before the configuration was edited by hand" in report
    evolve.discard(project)

    handed.clear()  # A second edit, elsewhere: what was carried is carried again, and the round's own is too.
    prompts.clear()
    installed.write_text(installed.read_text().replace("Use retries.", "Use retries, sparingly."))
    evolve.run(project)
    assert handed == [] and len(prompts) == 3 and all(r.evidence["carried"] for r in prompts)


RECIPE = """
from honed.evolve import FAILURE_MODES, SCHEMA, USEFULNESS
from honed.resources import CategoricalScale
from honed.resources.ratings import Decay

IMPORTANCE = CategoricalScale("importance", {"low": "hardly matters", "high": "decides the outcome"})


def usefulness(**options):
    return CategoricalScale("usefulness", ["harmful", "helpful"], **options)


def propose(evolution):
    return None
"""
DECAY = 'usefulness(decay={"harmful": Decay(after=3)})'


def recipe_with(folder, text):
    path = folder / "evolve.py"
    path.write_text(f"{RECIPE}\n{text}\n")
    return path


def test_a_recipe_can_name_the_scales_it_rates_on(tmp_path):
    module = load_recipe(recipe_with(tmp_path, "SCALES = (IMPORTANCE,)"))
    assert recipe_scales(module) == [module.IMPORTANCE]  # Exactly those: not its other scales, nor the schema's.


def test_a_recipe_without_scales_rates_on_its_own_then_its_schemas(tmp_path):
    module = load_recipe(recipe_with(tmp_path, f"del USEFULNESS, FAILURE_MODES\nDECAYING = {DECAY}"))
    assert recipe_scales(module) == [module.IMPORTANCE, module.DECAYING, evolve.FAILURE_MODES]


def test_two_scales_of_a_recipe_with_one_name_are_refused_when_either_decays(tmp_path):
    for text in (f"DECAYING = {DECAY}", f"del USEFULNESS\nDECAYING = {DECAY}\nPLAIN = usefulness()"):
        path = recipe_with(tmp_path, text)
        with pytest.raises(ValueError, match="two different scales .*'usefulness'.* set SCALES"):
            recipe_scales(load_recipe(path))
        recipe_with(tmp_path, f"{text}\nSCALES = [DECAYING]")
        module = load_recipe(path)
        assert recipe_scales(module) == [module.DECAYING]
    module = load_recipe(recipe_with(tmp_path, f"del USEFULNESS\nDECAYING = {DECAY}\nALIAS = DECAYING"))
    assert module.DECAYING in recipe_scales(module)  # One scale under two names is no conflict.


def test_two_scales_of_a_recipe_with_one_name_are_accepted_when_neither_decays(tmp_path):
    module = load_recipe(recipe_with(tmp_path, "del USEFULNESS\nOLD = usefulness()\n"
                                               "from honed.evolve import USEFULNESS"))
    assert recipe_scales(module) == [evolve.FAILURE_MODES, module.IMPORTANCE, evolve.USEFULNESS]  # As the report did.


def reported_scales(proposal):
    page = Path(proposal.report).read_text()
    data = json.loads(re.search(r'id="honed-data">(.*?)</script>', page, re.DOTALL)[1])
    return {scale["name"]: (scale["labels"], scale["meanings"]) for scale in data["scales"]}


def test_a_rounds_report_has_the_scales_of_its_recipe_whatever_they_are_called(project, tmp_path):
    from honed.resources import CategoricalScale

    evolve.install_evolve_skill(project, "claude")
    path = recipe_with(tmp_path, "from tests.test_evolve import scripted_recipe\n"
                                 "propose = scripted_recipe([('max 3', 'max 2', 'Two tries')], {})")
    importance = (["low", "high"], {"low": "hardly matters", "high": "decides the outcome"})
    reported = reported_scales(evolve.run(project, recipe=path))
    assert reported["importance"] == importance and "failure_mode" in reported
    evolve.discard(project)

    given = CategoricalScale("speed", {"slow": "took long", "fast": "took no time"})
    speed = (["slow", "fast"], {"slow": "took long", "fast": "took no time"})
    reported = reported_scales(evolve.run(project, recipe=path, scales=[given]))
    assert reported["speed"] == speed and "importance" not in reported  # Those given win over the recipe's.
    evolve.discard(project)

    function = scripted_recipe([("max 3", "max 2", "Two tries")], {})
    assert set(reported_scales(evolve.run(project, recipe=function, scales=[given]))) == {"speed", "usefulness"}


def test_a_recipe_whose_scales_conflict_stops_the_round_before_anything_is_recorded(project, tmp_path):
    evolve.install_evolve_skill(project, "claude")
    head = git(project / WORKSPACE, "rev-parse", "HEAD")
    installed = project / ".claude/skills/retry/SKILL.md"
    installed.write_text(installed.read_text().replace("ex1", "ex1, by hand"))
    with pytest.raises(ValueError, match="set SCALES"):
        evolve.run(project, recipe=recipe_with(tmp_path, f"DECAYING = {DECAY}"))
    assert git(project / WORKSPACE, "rev-parse", "HEAD") == head  # Not even the hand edit.
    assert not (project / ".honed/cache/round.json").exists() and not (project / ".honed/cache/rounds").exists()


DECAYING = CategoricalScale("usefulness", ["harmful", "helpful"], decay={"harmful": Decay(after=3)})
READ_RETRY = ("Read", {"file_path": ".claude/skills/retry/SKILL.md"})


def recorded_uses(workspace):
    """The use lines of the journal in ``workspace``, in the order the sessions ended."""
    return Journal.load(workspace / "journal.jsonl").uses


def round_log(proposal):
    return (Path(proposal.progress).parent / "round.log").read_text()


def write_session(tmp_path, project, native, timestamp, *calls):
    """A Claude session of ``project``: a prompt, then ``calls`` (a tool's name and arguments) with their results."""
    common = {"sessionId": native, "cwd": str(project.resolve())}
    if timestamp:
        common["timestamp"] = timestamp
    lines = [{**common, "type": "user", "message": {"role": "user", "content": "Go on"}}]
    for number, (name, arguments) in enumerate(calls):
        call = {"type": "tool_use", "id": f"{native}-{number}", "name": name, "input": arguments}
        result = {"type": "tool_result", "tool_use_id": f"{native}-{number}", "content": "done"}
        lines.append({**common, "type": "assistant", "message": {"role": "assistant", "content": [call]}})
        lines.append({**common, "type": "user", "message": {"role": "user", "content": [result]}})
    (store,) = (tmp_path / "claude-home/projects").iterdir()
    (store / f"{native}.jsonl").write_text("".join(json.dumps(line) + "\n" for line in lines))


def test_a_round_with_a_decaying_scale_records_the_uses_of_earlier_sessions_on_main(project, tmp_path):
    evolve.install_evolve_skill(project, "claude")
    workspace = project / WORKSPACE
    write_session(tmp_path, project, "reader", "2099-01-01T11:00:00Z", READ_RETRY)
    write_session(tmp_path, project, "older", "2020-01-01T10:00:00Z", READ_RETRY)  # Than the workspace: no version.
    evolve.run(project, recipe=scripted_recipe([], {}))  # Before the recipe has a decaying scale.
    assert recorded_uses(workspace) == []

    installed = project / ".claude/skills/retry/SKILL.md"
    installed.write_text(installed.read_text().replace("ex1", "ex1, by hand"))
    seen = {}
    propose = scripted_recipe([("max 3", "max 2", "Two tries")], {})

    def recipe(evolution):
        seen["release"] = evolution.release.journal.uses
        candidate = propose(evolution)
        seen["candidate"] = recorded_uses(candidate.workspace)
        return candidate

    proposal = evolve.run(project, recipe=recipe, scales=[DECAYING])
    assert proposal.version == "1.0.1" and proposal.drift == ("modified skill:retry#Retry > Examples",)
    assert git(workspace, "diff", "--name-only", "main~1", "main") == "journal.jsonl"  # After the drift's commit.
    assert "recorded the uses of 4 session(s)" in round_log(proposal)
    evolve.discard(project)
    lines = recorded_uses(workspace)  # Still on main.
    assert len({line.session for line in lines}) == len(lines) == 4  # Not the /evolve run, nor the older one.
    assert seen["release"] == seen["candidate"] == lines
    reader = lines[-1]
    assert reader.ended_at.isoformat() == "2099-01-01T11:00:00+00:00"
    assert ResourceTarget(kind="skill", name="retry").id in reader.uses
    assert all(signals == ["read"] for signals in reader.uses.values())
    assert all(line.uses == {} for line in lines[:3])
    assert all(line.revision.startswith("1.0.0@rev_") for line in lines)

    write_session(tmp_path, project, "next", "2099-01-01T12:00:00Z")
    nothing = evolve.run(project, recipe=scripted_recipe([], {}), scales=[DECAYING])
    assert nothing.version is None and "recorded the uses of 1 session(s)" in round_log(nothing)
    assert git(workspace, "rev-parse", "--abbrev-ref", "HEAD") == "main" and len(recorded_uses(workspace)) == 5
    head = git(workspace, "rev-parse", "main")
    again = evolve.run(project, recipe=scripted_recipe([], {}), scales=[DECAYING])
    assert "recorded the uses of 0 session(s)" in round_log(again)
    assert git(workspace, "rev-parse", "main") == head  # Nothing new, so no commit.


def test_apply_writes_the_ratings_as_the_installed_recipes_scales_decay(project, tmp_path):
    evolve.install_evolve_skill(project, "claude")
    write_session(tmp_path, project, "reader", "2099-01-01T11:00:00Z", READ_RETRY)
    recipe_with(project / ".claude/skills/evolve",
                "from tests.test_evolve import scripted_recipe\n"
                "propose = scripted_recipe([('ex1', 'ex2', 'A better example')], {})\n"  # Not the rated section.
                "SCALES = [usefulness(decay={'harmful': Decay(half_life=1)})]")
    assert evolve.run(project).version == "1.0.1"
    assert evolve.apply(project).version == "1.0.1"
    assert "] (harmful: 0.5, helpful: 0)\n" in (project / WORKSPACE / "RATINGS.md").read_text()


@pytest.mark.parametrize("broken", [None, "raise RuntimeError('broken')", "propose = None", "not python",
                                    f"DECAYING = {DECAY}"])
def test_apply_without_a_recipe_that_loads_writes_every_rating(project, broken):
    evolve.install_evolve_skill(project, "claude")
    evolve.run(project, recipe=scripted_recipe([("ex1", "ex2", "A better example")], {}), scales=[DECAYING])
    folder = project / ".claude/skills/evolve"
    if broken is None:
        (folder / "evolve.py").unlink()
    else:
        recipe_with(folder, broken)
    assert evolve.apply(project).version == "1.0.1"
    assert "] (harmful: 1)\n" in (project / WORKSPACE / "RATINGS.md").read_text()


def test_the_packaged_recipe_and_an_estimate_record_no_uses(project):
    evolve.install_evolve_skill(project, "claude")
    workspace = project / WORKSPACE
    head = git(workspace, "rev-parse", "main")
    recipe = project / ".claude/skills/evolve/evolve.py"
    recipe.write_text(recipe.read_text().replace("MIN_SESSIONS = 3", "MIN_SESSIONS = 9"))  # It stops there.
    assert "9 needed" in evolve.run(project).reason
    assert git(workspace, "rev-parse", "main") == head and recorded_uses(workspace) == []
    estimated = evolve.run(project, scales=[DECAYING], estimate_only=True)
    assert "recorded" not in round_log(estimated)
    assert git(workspace, "rev-parse", "main") == head and recorded_uses(workspace) == []


def test_a_stopped_round_with_a_decaying_scale_is_resumed_and_records_nothing_more(project, tmp_path):
    evolve.install_evolve_skill(project, "claude")
    workspace = project / WORKSPACE
    seen = []

    def recipe(evolution):
        candidate = evolution.candidate()
        if not seen:
            candidate.add_reflection(Reflector(runtime=Scripted(answer(GOOD))).reflect("Review.", candidate, SCHEMA))
        seen.append((evolution.round, candidate.workspace, len(candidate.reload().journal.reflections)))
        if len(seen) == 1:
            raise RuntimeError("stopped")
        return evolution.nothing("nothing to change")

    with pytest.raises(RuntimeError, match="stopped"):
        evolve.run(project, recipe=recipe, scales=[DECAYING])
    head, lines = git(workspace, "rev-parse", "main"), recorded_uses(workspace)
    assert len(lines) == 3
    write_session(tmp_path, project, "since", "2099-01-01T12:00:00Z")
    evolve.run(project, recipe=recipe, scales=[DECAYING])
    assert seen[1] == seen[0] and seen[0][2] == 1  # The same candidate, with what was recorded in it.
    assert git(workspace, "rev-parse", "main") == head and recorded_uses(workspace) == lines
    evolve.run(project, recipe=recipe, scales=[DECAYING])  # The next round records the session since.
    assert seen[2][0] != seen[0][0] and len(recorded_uses(workspace)) == 4


def test_a_session_without_a_recorded_end_is_not_recorded(project, tmp_path):
    evolve.install_evolve_skill(project, "claude")
    workspace = project / WORKSPACE
    write_session(tmp_path, project, "undated", None, READ_RETRY)
    with Sessions(tmp_path / "index.sqlite") as sessions:
        sessions.add_harness_store("claude", project)
        undated = sessions.get("undated").id
        sessions.add_reflection(indexed_reflection("r1", session=undated, mode="handoff",  # So its version is known.
                                                   revision=AgentConfig.from_workspace(workspace).revision))
        assert undated in {item.session for item in find_uses(sessions, project, workspace)}
        assert record_uses(sessions, project, workspace, "claude") == 3
        assert undated not in {line.session for line in recorded_uses(workspace)}
        assert git(workspace, "status", "--porcelain") == ""


def test_a_harness_without_use_detection_records_nothing_and_the_log_says_so(agent, tmp_path, monkeypatch):
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    root = tmp_path / "app"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    install(agent, "codex", root)
    evolve.install_evolve_skill(root, "codex")
    head = git(root / WORKSPACE, "rev-parse", "main")
    result = evolve.run(root, recipe=lambda evolution: evolution.nothing("nothing to change"), scales=[DECAYING])
    assert "no uses recorded: they are not detected in codex sessions yet" in round_log(result)
    assert git(root / WORKSPACE, "rev-parse", "main") == head and recorded_uses(root / WORKSPACE) == []


GUIDE = Path(__file__).resolve().parents[1] / "docs/guides/evolve-skill.md"


def turn_decay_on_as_the_guide_says(project):
    """Add the guide's code to the project's installed recipe, below its imports; returns the recipe's path."""
    (code,) = [block for block in re.findall(r"```python\n(.*?)```", GUIDE.read_text(), re.DOTALL)
               if "USEFULNESS = CategoricalScale(" in block]
    recipe = project / ".claude/skills/evolve/evolve.py"
    text = recipe.read_text()
    assert text.count("\nPROMPTS = ") == 1  # The first line after the imports.
    recipe.write_text(text.replace("\nPROMPTS = ", f"\n{code}\nPROMPTS = "))
    return recipe


def test_the_guides_recipe_has_a_scale_that_decays(project):
    evolve.install_evolve_skill(project, "claude")
    scales = {scale.name: scale for scale in recipe_scales(load_recipe(turn_decay_on_as_the_guide_says(project)))}
    assert set(scales) == {"usefulness", "failure_mode"} and not scales["failure_mode"].decays
    usefulness = scales["usefulness"]
    assert [usefulness.decay_of("harmful").weight(uses) for uses in (0, 2, 3)] == [1, 1, 0]
    assert usefulness.decay_of("neutral") is None and usefulness.decay_of("helpful") is None
    assert usefulness.json_schema() == evolve.USEFULNESS.json_schema()  # Otherwise the packaged scale.


@pytest.mark.parametrize("later, dropped", [(3, True), (2, False)])
def test_with_the_guides_recipe_three_later_uses_drop_a_harmful_rating(project, monkeypatch, tmp_path, later, dropped):
    import dataclasses

    from click.testing import CliRunner

    import honed.curation
    import honed.reflection
    from honed.cli import main

    from .test_curation import files

    harmful = {"ref": "skills/retry/SKILL.md#L17", "usefulness": "harmful"}  # Retry > Limits
    helpful = {"ref": "skills/retry/SKILL.md#L13", "usefulness": "helpful"}  # Retry > Examples
    curators, clone = [], {}

    class ScriptedReflector:  # Finds the limit harmful in one session only.
        def __init__(self, harness, **options):
            pass

        def handoff(self, prompt, session, agent, schema, *, provenance=None, focus=None, judged_from=None):
            lesson = {"reasoning": "r", "error_identification": "e", "root_cause_analysis": "c",
                      "correct_approach": "a", "key_insight": "k",
                      "ratings": [harmful if session.metadata.native_id == "judged" else helpful]}
            reflection = Reflector(runtime=Scripted([lesson])).reflect(prompt, agent, schema)
            return dataclasses.replace(reflection, evidence={"session": session.id})

    def curator(harness, **options):
        def script(root, tool):
            clone.update(files(root))
            edit(root, "Use retries.", "Use few retries.")  # Neither of the rated sections.
            assert not tool("commit_change", message="Say how many")["error"]
            tool("finish", summary="Done.")

        curators.append(ScriptedCurator(script))
        return Curator(runtime=curators[-1])

    def command(*arguments):
        result = CliRunner().invoke(main, ["evolve", "--project", str(project), *arguments])
        assert result.exit_code == 0, result.output
        return json.loads(result.stdout)

    monkeypatch.setattr(honed.reflection, "Reflector", ScriptedReflector)
    monkeypatch.setattr(honed.curation, "Curator", curator)
    evolve.install_evolve_skill(project, "claude")
    turn_decay_on_as_the_guide_says(project)
    write_session(tmp_path, project, "judged", "2099-01-01T11:00:00Z", READ_RETRY)  # Its own use does not count.
    for number in range(later):
        write_session(tmp_path, project, f"later{number}", f"2099-01-01T1{number + 2}:00:00Z", READ_RETRY)

    assert command("--json")["version"] == "1.0.1"
    (message,) = curators[0].sent
    seen = "\n".join(clone.values())
    assert "**helpful**" in message and '"helpful"' in seen
    assert ("**harmful**" in message, "harmful: 1" in message, '"harmful"' in seen) == (not dropped,) * 3

    assert command("apply", "--json")["version"] == "1.0.1"
    workspace = project / WORKSPACE
    released = Journal.load(workspace / "journal.jsonl")
    (rating,) = [rating for rating in released.ratings() if rating.value == "harmful"]
    assert str(rating.target) == "skill:retry#Retry > Limits"
    assert len(released.uses) == 4 + later  # The fixture's three sessions, the judged one and the later ones.
    ratings = (workspace / "RATINGS.md").read_text()
    assert f"helpful: {3 + later})" in ratings and ("harmful: 1" in ratings) == (not dropped)


def test_a_release_that_was_not_installed_is_finished_by_apply_and_never_undone(project, monkeypatch):
    evolve.install_evolve_skill(project, "claude")
    recipe = scripted_recipe([("max 3", "max 2", "Two tries")], {})
    evolve.run(project, recipe=recipe)

    def stop(*args, **kwargs):
        raise KeyboardInterrupt

    with monkeypatch.context() as patched, pytest.raises(KeyboardInterrupt):
        patched.setattr(AgentConfig, "install", stop)
        evolve.apply(project)
    for command in (lambda: evolve.run(project, recipe=recipe), lambda: evolve.rollback(project, "1.0.1")):
        with pytest.raises(ValueError, match="1.0.1 was released but not installed: run `honed evolve apply`"):
            command()
    assert evolve.apply(project).version == "1.0.1"
    assert "max 2" in (project / ".claude/skills/retry/SKILL.md").read_text()
    with pytest.raises(ValueError, match="no proposal is open"):
        evolve.apply(project)


def test_a_proposal_whose_main_moved_leaves_no_release_that_blocks_the_next(project):
    evolve.install_evolve_skill(project, "claude")
    workspace, recipe = project / WORKSPACE, scripted_recipe([("max 3", "max 2", "Two tries")], {})
    evolve.run(project, recipe=recipe)
    moved = git(workspace, "-c", "user.name=t", "-c", "user.email=t@t", "commit-tree", "main^{tree}", "-p", "main",
                "-m", "moved")
    git(workspace, "branch", "-f", "main", moved)
    with pytest.raises(ValueError, match="main moved"):
        evolve.apply(project)
    evolve.discard(project)
    evolve.run(project, recipe=recipe)
    assert evolve.apply(project).version == "1.0.1"


@pytest.fixture
def proposed(project, tmp_path, monkeypatch):
    """A project with a remote and an open proposal: its recipe, and a function that puts all of it back as it was."""
    for key, value in (("COUNT", "1"), ("KEY_0", "protocol.file.allow"), ("VALUE_0", "always")):
        monkeypatch.setenv(f"GIT_CONFIG_{key}", value)
    shared, saved = tmp_path / "workspace.git", tmp_path / "saved"
    git(tmp_path, "init", "-q", "--bare", str(shared))
    evolve.install_evolve_skill(project, "claude", remote=str(shared))
    recipe = scripted_recipe([("max 3", "max 2", "Two tries")], {})
    evolve.run(project, recipe=recipe)
    for name, folder in (("project", project), ("shared", shared)):
        shutil.copytree(folder, saved / name, symlinks=True)

    def restore():
        for name, folder in (("project", project), ("shared", shared)):
            shutil.rmtree(folder)
            shutil.copytree(saved / name, folder, symlinks=True)

    return recipe, shared, restore


def stopping_at(monkeypatch, step):
    """Stop at the git command, or the install, number ``step`` of those that change something; None: count them."""
    import honed.evolve.round as round_module
    import honed.resources.git as git_module

    made, real_git, real_install = [], git_module._git, AgentConfig.install

    def count(what):
        if len(made) == step:
            raise KeyboardInterrupt
        made.append(what)

    def stopped_git(repo, *args, **kwargs):
        verb = next(arg for arg in args if not arg.startswith("-") and "=" not in arg)
        if verb in {"add", "commit", "branch", "checkout", "reset", "push"}:
            count(verb)
        return real_git(repo, *args, **kwargs)

    def stopped_install(*args, **kwargs):
        count("install")
        return real_install(*args, **kwargs)

    monkeypatch.setattr(git_module, "_git", stopped_git)
    monkeypatch.setattr(round_module, "_git", stopped_git)
    monkeypatch.setattr(AgentConfig, "install", stopped_install)
    return made


def released(project, shared, version="1.0.1"):
    """The project is on ``version``, whole: installed, pushed, and nothing of the release left over."""
    workspace = project / WORKSPACE
    status = evolve.status(project)
    assert (status["installed"], status["proposal"], status["unfinished"]) == (version, None, None)
    assert "max 2" in (project / ".claude/skills/retry/SKILL.md").read_text()
    assert git(workspace, "status", "--porcelain") == "" and git(workspace, "branch", "--show-current") == "main"
    assert git(workspace, "branch", "--list", "proposal/*") == ""
    assert git(shared, "rev-parse", "main") == git(workspace, "rev-parse", "main")
    assert git(shared, "rev-parse", f"release/{version}") == git(workspace, "rev-parse", f"release/{version}")
    assert not (project / ".honed/cache/apply.json").exists()


@pytest.mark.parametrize("way", ["apply", "discard"])
def test_apply_can_be_repeated_or_discarded_wherever_it_stopped(project, proposed, monkeypatch, way):
    recipe, shared, restore = proposed
    with monkeypatch.context() as patched:
        steps = stopping_at(patched, None)
        evolve.apply(project)
    released(project, shared)
    assert {"commit", "branch", "checkout", "install", "push"} <= set(steps)
    commits = git(shared, "rev-list", "--count", "main")
    for step, name in enumerate(steps):
        restore()
        with monkeypatch.context() as patched, pytest.raises(KeyboardInterrupt):
            stopping_at(patched, step)
            evolve.apply(project)
        if way == "discard":
            try:
                evolve.discard(project)
            except ValueError as error:  # Too late: main has it.
                assert re.search("released already|no proposal is open", str(error)), (step, name)
            else:
                assert git(project / WORKSPACE, "branch", "--list", "release/*", "proposal/*") == "", (step, name)
                evolve.run(project, recipe=recipe)
        assert evolve.apply(project).version == "1.0.1", (step, name)
        released(project, shared)
        if way == "apply":
            assert git(shared, "rev-list", "--count", "main") == commits, (step, name)  # Nothing made twice.


def test_a_failed_push_is_tried_again_and_one_held_back_is_not_made_unasked(project, proposed):
    _, shared, restore = proposed
    away = shared.with_name("away.git")
    shared.rename(away)
    with pytest.raises(ValueError, match="released and installed, but not pushed"):
        evolve.apply(project)
    away.rename(shared)
    assert evolve.apply(project).pushed == str(shared)
    released(project, shared)

    restore()
    assert evolve.apply(project, push=False).pushed is None
    with pytest.raises(ValueError, match="no proposal is open.*apply --push"):
        evolve.apply(project)
    assert evolve.apply(project, push=True).pushed == str(shared)
    released(project, shared)
    with pytest.raises(ValueError, match="no proposal is open; run `honed evolve` first$"):
        evolve.apply(project, push=True)


def test_a_half_made_release_that_was_amended_is_released_with_the_amendment(project, proposed, monkeypatch):
    _, shared, _ = proposed
    with monkeypatch.context() as patched, pytest.raises(KeyboardInterrupt):
        made = stopping_at(patched, 4)
        evolve.apply(project)
    assert "commit" in made
    workspace = project / WORKSPACE
    edit(workspace, "max 2", "max 2, then report")
    evolve.amend(project, "Say what follows")
    evolve.apply(project)
    released(project, shared)
    assert "then report" in (project / ".claude/skills/retry/SKILL.md").read_text()


def test_someones_edits_are_never_taken_for_a_half_made_release(project, proposed):
    workspace = project / WORKSPACE
    manifest = json.loads((workspace / "agent.json").read_text())
    (workspace / "agent.json").write_text(json.dumps({**manifest, "version": "1.0.1", "ignore": ["skill:mine"]}))
    with pytest.raises(ValueError, match="amend or undo"):
        evolve.apply(project)
    assert "skill:mine" in (workspace / "agent.json").read_text()


def test_rollback_to_the_first_version_and_one_that_stopped(project, proposed, monkeypatch):
    evolve.apply(project)
    with pytest.raises(ValueError, match="no release 9.9.9; there are 1.0.0, 1.0.1"):
        evolve.rollback(project, "9.9.9")
    with monkeypatch.context() as patched, pytest.raises(KeyboardInterrupt):
        patched.setattr(AgentConfig, "install", lambda *args, **kwargs: (_ for _ in ()).throw(KeyboardInterrupt))
        evolve.rollback(project, "1.0.0")
    assert evolve.status(project)["unfinished"] == "1.0.2"
    done = evolve.apply(project)
    assert done.version == "1.0.2" and done.pushed is None  # As the rollback, which pushes nothing.
    assert "max 3" in (project / ".claude/skills/retry/SKILL.md").read_text()
    assert evolve.rollback(project, "1.0.1").version == "1.0.3"
    assert "max 2" in (project / ".claude/skills/retry/SKILL.md").read_text()
