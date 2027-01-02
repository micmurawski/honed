import json

import pytest
from click.testing import CliRunner

from honed.cli import main

from .test_find_uses import READ, project, record, workspace  # noqa: F401 -- the fixtures
from .test_sessions import claude_session, write_jsonl


@pytest.fixture
def claude_dir(tmp_path):
    root = tmp_path / "claude"
    write_jsonl(root / "project" / "11111111-aaaa.jsonl", claude_session("11111111-aaaa"))
    write_jsonl(
        root / "project" / "22222222-bbbb.jsonl", claude_session("22222222-bbbb", "Second", "2026-10-03T10:00:00Z")
    )
    return root


@pytest.fixture
def cli(tmp_path):
    runner = CliRunner()
    index = str(tmp_path / "index.sqlite")

    def run(*args, ok=True):
        result = runner.invoke(main, ["sessions", "--index", index, *args])
        if ok:
            assert result.exit_code == 0, result.output
        return result

    return run


def test_sync_query_and_render_by_any_reference(cli, claude_dir, tmp_path):
    batch = tmp_path / "batch"
    write_jsonl(batch / "sessions" / "run-1.jsonl", claude_session("33333333-cccc-dddd"))
    (batch / "runs" / "33333333ccccdddd").mkdir(parents=True)
    (batch / "runs" / "33333333ccccdddd" / "manifest.json").write_text(
        json.dumps({"harness": "claude", "thread_id": "33333333-cccc-dddd"})
    )

    synced = json.loads(cli("sync", str(claude_dir), str(batch)).output)
    assert [source["harness"] for source in synced["sources"]] == ["claude", "claude"]
    assert synced["events_added"] > 0
    listed = cli("query", "after:2026-10-02 select:session").output
    assert len(listed.splitlines()) == 1 and "claude" in listed
    rendered = cli("render", "1111", "--trajectory", "0").output
    assert rendered.startswith("# Session 11111111-aaaa")
    assert "Run the tests" in rendered and "metadata record(s) without readable content" in rendered
    assert not cli("render", "1111", "--no-header").output.startswith("# Session")
    assert "Run the tests" in cli("render", "33333333ccccdddd").output  # collector run ID


def test_trajectories_and_render_formats(cli, claude_dir):
    cli("sync", str(claude_dir))
    listed = cli("trajectories", "1111").output.splitlines()
    assert listed[0] == "11111111-aaaa: 1 trajectories, 0 unassigned events"
    assert listed[1].split()[:3] == ["0", "end_of_stream", "2"] and "Run the tests" in listed[1]
    codex = cli("render", "1111", "--format", "codex").output.splitlines()
    assert all(json.loads(line) for line in codex)
    assert cli("render", "1111", "--trajectory", "0", "--through").output.startswith("# Session")


def test_show_an_event_and_its_family_found_by_query(cli, claude_dir):
    cli("sync", str(claude_dir))
    users = json.loads(cli("query", "--json", "role:user").stdout)["results"]
    assert len(users) == 2 and len({result["data"]["session_id"] for result in users}) == 2
    first = users[0]["data"]
    shown = cli("show", first["id"], "--context", "1").output.splitlines()
    assert first["id"] in {json.loads(line)["id"] for line in shown}
    threads = json.loads(cli("query", "--json", f"family:{first['run_id']} select:thread").stdout)["results"]
    assert [thread["data"]["id"] for thread in threads] == [first["run_id"]]
    for removed in ("search", "trace", "family", "add", "list", "sources"):
        result = cli(removed, "x", ok=False)
        assert result.exit_code != 0 and f"No such command '{removed}'" in result.output


def test_sync_picks_up_new_transcripts(cli, claude_dir):
    cli("sync", str(claude_dir))
    write_jsonl(claude_dir / "project" / "44444444-eeee.jsonl", claude_session("44444444-eeee", "Third"))
    assert json.loads(cli("sync").output)["events_added"] > 0
    assert "Third" in cli("render", "4444").output


def test_errors_are_reported_without_tracebacks(cli, claude_dir):
    assert "No sessions are indexed" in cli("render", ok=False).output
    cli("sync", str(claude_dir))
    for args, message in [
        (("render", "missing"), "matches no indexed session"),
        (("render", "1111", "--trajectory", "5"), "Session has 1 trajectories; use 0..0"),
        (("render", "1111", "--through"), "--through requires --trajectory"),
        (("show", "nope"), "Unknown event: nope"),
        (("sync", str(claude_dir), str(claude_dir), "--source-id", "x"), "--source-id applies to a single path"),
    ]:
        result = cli(*args, ok=False)
        assert result.exit_code != 0 and message in result.output, (args, result.output)
        assert "Traceback" not in result.output


def files_of(folder):
    """Every file under ``folder``, git's own included, with its content."""
    return {path: path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def test_uses_shows_each_session_and_each_target_and_writes_nothing(cli, tmp_path, project, workspace):  # noqa: F811
    record(tmp_path, project, "2026-02-10", READ, native="between")
    record(tmp_path, project, "2026-03-10", READ, native="after")
    record(tmp_path, project, "2026-03-11", native="idle")
    cli("sync", str(tmp_path / "store"), "--harness", "claude")
    before = files_of(workspace)

    sessions, targets = cli("uses", str(workspace)).output.split("\nSessions per target\n")
    between, after, idle = (block.splitlines() for block in sessions.strip().split("\n\n"))
    assert "2026-02-10T10:00:00  1.0.1@rev_" in between[0]
    # 1.0.2 renamed Usage to Asking and removed Examples.
    assert between[1:] == ["  skill:graphify  read", "  skill:graphify#Asking  read",
                           "  skill:graphify#Examples (removed)  read"]
    assert "2026-03-10T10:00:00  1.0.2@rev_" in after[0]
    assert after[1:] == ["  skill:graphify  read", "  skill:graphify#Asking  read"]
    assert "2026-03-11T10:00:00" in idle[0] and idle[1:] == ["  no uses"]
    assert [line.split(maxsplit=1) for line in targets.splitlines()] == [
        ["2", "skill:graphify"], ["2", "skill:graphify#Asking"], ["1", "skill:graphify#Examples (removed)"]]
    assert files_of(workspace) == before


def test_uses_needs_a_project_for_a_workspace_that_belongs_to_none(cli, tmp_path, project, workspace):  # noqa: F811
    record(tmp_path, project, "2026-03-10", READ)
    cli("sync", str(tmp_path / "store"), "--harness", "claude")
    alone = workspace.rename(tmp_path / "alone")
    failed = cli("uses", str(alone), ok=False)
    assert failed.exit_code == 1 and "belongs to no project: name one with --project" in failed.output
    assert "skill:graphify#Asking  read" in cli("uses", str(alone), "--project", str(project)).output


def test_uses_without_sessions_to_show_says_why(cli, tmp_path, project, workspace):  # noqa: F811
    record(tmp_path, project.parent / "other", "2026-03-10", READ, native="other")
    cli("sync", str(tmp_path / "store"), "--harness", "claude")
    assert "run `honed sessions sync`" in cli("uses", str(workspace)).output
    record(tmp_path, project, "2025-12-31", READ, native="older")
    cli("sync")
    skipped = cli("uses", str(workspace)).output
    assert "honed sessions sync" not in skipped and "older than the workspace" in skipped


def test_uses_of_a_folder_that_is_no_workspace_is_an_error(cli, project):  # noqa: F811
    failed = cli("uses", str(project), "--project", str(project), ok=False)
    assert failed.exit_code == 1 and failed.output.startswith("Error: ")
