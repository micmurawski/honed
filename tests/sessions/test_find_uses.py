"""The uses of a project's indexed sessions, each with the configuration version it used."""

import pytest

from honed.resources import AgentConfig, ResourceTarget, Skill
from honed.resources.git import _git, commit_configuration, workspace_releases
from honed.sessions import Sessions, UseFinder
from honed.sessions.uses import SessionUses, find_uses

from .test_reflections_index import reflection
from .test_sessions import write_jsonl

SKILL = ResourceTarget(kind="skill", name="graphify")


def ids(*sections):
    """The lineage IDs of the skill and of ``sections``, named as when they were first recorded."""
    return {SKILL.id, *(SKILL.model_copy(update={"section": section}).id for section in sections)}


@pytest.fixture
def project(tmp_path):
    folder = (tmp_path / "app").resolve()
    folder.mkdir()
    return folder


@pytest.fixture
def workspace(project, monkeypatch):
    """1.0.0 since January; 1.0.1, released in February, adds Examples; 1.0.2, in March, removes it and renames
    Usage."""
    def on(day):
        monkeypatch.setenv("GIT_COMMITTER_DATE", f"{day}T12:00:00+00:00")

    def edited(agent, instructions):
        return agent.model_copy(update={"skills": {
            "graphify": Skill(name="graphify", description="Query a graph", instructions=instructions)}})

    root = project / ".honed/workspace"
    on("2026-01-01")
    config = AgentConfig(name="app", version="1.0.0", skills=[])
    config = edited(config, "# Usage\n\nAsk.\n").init_workspace(root)
    for day, instructions in [("2026-02-01", "# Usage\n\nAsk.\n\n# Examples\n\nOne.\n"),
                              ("2026-03-01", "# Asking\n\nAsk.\n")]:
        on(day)
        commit_configuration(edited(config.reload(), instructions), "Edit the skill")
        config = config.reload().release()
    monkeypatch.delenv("GIT_COMMITTER_DATE")
    assert config.version == "1.0.2"
    return root


@pytest.fixture
def sessions(tmp_path):
    with Sessions(tmp_path / "index.sqlite") as index:
        yield index


def call(name, **arguments):
    return name, arguments


READ = call("Read", file_path=".claude/skills/graphify/SKILL.md")


def record(tmp_path, cwd, day, *calls, native="s1", file=None):
    """Write a Claude Code transcript: a prompt at ten o'clock, then each call with its result."""
    lines = []

    def line(role, content):
        stamp = {"timestamp": f"{day}T10:{len(lines):02d}:00Z"} if day else {}
        lines.append({"type": role, "sessionId": native, "cwd": str(cwd), **stamp,
                      "message": {"role": role, "content": content}})

    line("user", "How does it work?")
    for number, (name, arguments) in enumerate(calls):
        identifier = f"{file or native}-{number}"
        line("assistant", [{"type": "tool_use", "id": identifier, "name": name, "input": arguments}])
        line("user", [{"type": "tool_result", "tool_use_id": identifier, "content": "done"}])
    write_jsonl(tmp_path / "store" / (file or f"{native}.jsonl"), lines)


def found(sessions, tmp_path, project, workspace, **options):
    sessions.add(tmp_path / "store", harness="claude")
    return find_uses(sessions, project, workspace, **options)


def test_a_session_between_two_releases_gets_the_version_that_was_current(sessions, tmp_path, project, workspace):
    record(tmp_path, project, "2026-02-10", READ)
    (result,) = found(sessions, tmp_path, project, workspace)
    assert AgentConfig.from_workspace(workspace).version == "1.0.2"  # What is installed now.
    assert result.revision.startswith("1.0.1@rev_")
    assert result.uses == dict.fromkeys(ids("Usage", "Examples"), ["read"])
    assert result == SessionUses(
        session=sessions.get("s1").id, harness="claude", started_at="2026-02-10T10:00:00.000000+00:00",
        ended_at="2026-02-10T10:02:00.000000+00:00", revision=result.revision, uses=result.uses)


def test_each_session_gets_its_own_version_oldest_first(sessions, tmp_path, project, workspace):
    record(tmp_path, project, "2026-03-10", READ, native="after")
    record(tmp_path, project / "src", "2026-02-10", call("Read", file_path="../.claude/skills/graphify/SKILL.md"),
           native="between")
    record(tmp_path, project, "2026-01-10", READ, native="before")
    results = found(sessions, tmp_path, project, workspace)
    assert [item.started_at[:10] for item in results] == ["2026-01-10", "2026-02-10", "2026-03-10"]
    assert [item.revision.partition("@")[0] for item in results] == ["1.0.0", "1.0.1", "1.0.2"]
    # "Asking" is Usage renamed: it keeps the ID.
    assert [set(item.uses) for item in results] == [ids("Usage"), ids("Usage", "Examples"), ids("Usage")]


def test_a_clone_gives_the_same_uses_as_the_workspace_it_was_cloned_from(sessions, tmp_path, project, workspace):
    for month in ("01", "02", "03"):
        record(tmp_path, project, f"2026-{month}-10", READ, native=f"s{month}")
    expected = found(sessions, tmp_path, project, workspace)
    assert [item.revision.partition("@")[0] for item in expected] == ["1.0.0", "1.0.1", "1.0.2"]
    clone = tmp_path.resolve() / "clone"
    _git(tmp_path, "clone", "-q", str(workspace), str(clone))
    assert not _git(clone, "branch", "--list", "release/*").strip()  # Its releases are only origin's.
    assert find_uses(sessions, project, clone) == expected
    _git(clone, "branch", "release/1.0.2", "origin/release/1.0.2")  # As after applying one release itself.
    assert find_uses(sessions, project, clone) == expected
    assert workspace_releases(clone) == workspace_releases(workspace)


def test_the_latest_reflection_says_the_version_when_the_workspace_holds_it(sessions, tmp_path, project, workspace):
    record(tmp_path, project, "2026-02-10", READ, native="current")
    record(tmp_path, project, "2026-03-10", READ, native="judged")
    record(tmp_path, project, "2026-03-11", READ, native="elsewhere")
    record(tmp_path, project, None, READ, native="undated")
    held, latest = [item.revision for item in found(sessions, tmp_path, project, workspace)][:2]
    assert held.startswith("1.0.1@") and latest.startswith("1.0.2@")

    def reflect(identifier, native, revision, at):
        sessions.add_reflection({**reflection(identifier, session=sessions.get(native).id, revision=revision,
                                              mode="handoff"), "at": at})

    def results():
        return {sessions.get(item.session).metadata.native_id: item
                for item in find_uses(sessions, project, workspace)}

    reflect("r1", "judged", latest, "2026-03-12T10:00:00+00:00")
    reflect("r2", "judged", held, "2026-03-12T10:30:00+01:00")  # Before r1, although its text sorts after.
    reflect("r3", "elsewhere", "1.0.1@rev_unknown", "2026-03-12T10:00:00+00:00")
    reflect("r4", "undated", held, "2026-03-12T10:00:00+00:00")
    assert {name: item.revision for name, item in results().items()} == {
        "current": held, "judged": latest, "elsewhere": latest, "undated": held}

    reflect("r5", "judged", held, "2026-03-13T10:00:00+00:00")
    judged = results()["judged"]
    assert judged.revision == held and set(judged.uses) == ids("Usage", "Examples")


def test_a_reflection_on_an_unreleased_candidate_gives_its_version(sessions, tmp_path, project, workspace):
    record(tmp_path, project, "2026-03-10", READ)
    release = AgentConfig.from_workspace(workspace)
    candidate = release.to_worktree(tmp_path.resolve() / "candidate", branch="candidate/run/one")
    skill = candidate.skills["graphify"].model_copy(update={"instructions": "# Asking\n\nAsk.\n\n# Limits\n\nNone.\n"})
    commit_configuration(candidate.model_copy(update={"skills": {"graphify": skill}}), "Add limits")
    revision = candidate.reload().revision
    sessions.add(tmp_path / "store", harness="claude")
    sessions.add_reflection(reflection("r1", session=sessions.get("s1").id, revision=revision, mode="handoff"))
    (result,) = find_uses(sessions, project, workspace)
    assert result.revision == revision != release.revision
    assert set(result.uses) == ids("Usage", "Limits")


def test_a_subagents_read_counts_as_its_sessions(sessions, tmp_path, project, workspace):
    record(tmp_path, project, "2026-02-10")
    record(tmp_path, project, "2026-02-10", READ, file="s1/subagents/agent-a.jsonl")
    (result,) = found(sessions, tmp_path, project, workspace)
    assert result.session == sessions.get("s1").id
    assert result.uses == dict.fromkeys(ids("Usage", "Examples"), ["read"])


def test_sessions_that_say_nothing_about_the_configuration_are_left_out(sessions, tmp_path, project, workspace):
    record(tmp_path, project, "2026-02-10", READ, call("Bash", command="honed evolve --json"), native="evolved")
    record(tmp_path, project, "2025-12-31", READ, native="older")
    record(tmp_path, project, None, READ, native="undated")
    record(tmp_path, project.parent / "app-copy", "2026-02-10", READ, native="other")
    assert found(sessions, tmp_path, project, workspace) == []
    # Nor does a reflection make a session count that is older than the workspace.
    revision = AgentConfig.from_workspace(workspace).revision
    sessions.add_reflection(reflection("r1", session=sessions.get("older").id, revision=revision, mode="handoff"))
    assert find_uses(sessions, project, workspace) == []


def test_the_turns_of_an_in_session_reflection_are_not_uses(sessions, tmp_path, project, workspace):
    marker = "honed-reflect:aaaa1111"
    record(tmp_path, project, "2026-02-10", call("Bash", command=f"honed reflect begin {marker}"), READ,
           call("Bash", command=f"honed reflect submit {marker} --file r.json"))
    (before,) = found(sessions, tmp_path, project, workspace)
    assert before.uses
    sessions.add_reflection(reflection("r1", marker=marker))
    (result,) = find_uses(sessions, project, workspace)
    assert result.uses == {}


def test_a_session_without_uses_is_returned(sessions, tmp_path, project, workspace):
    record(tmp_path, project, "2026-02-10", call("Bash", command="ls"))
    (result,) = found(sessions, tmp_path, project, workspace)
    assert result.uses == {} and result.revision.startswith("1.0.1@")


def test_a_custom_finder_and_other_harnesses(sessions, tmp_path, project, workspace):
    record(tmp_path, project, "2026-02-10", READ)
    (result,) = found(sessions, tmp_path, project, workspace, finder=UseFinder(detectors=[]))
    assert result.uses == {}
    assert find_uses(sessions, project, workspace, harnesses=["codex"]) == []
