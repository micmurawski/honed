"""A project's sessions: the harness stores that hold them, and the cwd / tool-call filters that pick them."""

import json
import re

from honed.sessions import Sessions
from honed.sessions.stores import claude_project_folder, store_folders


def line(native, cwd, content, kind="user"):
    return {"type": kind, "sessionId": native, "cwd": cwd, "timestamp": "2026-10-18T10:00:00Z",
            "message": {"role": kind, "content": content}}


def write(path, *records):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(record) + "\n" for record in records))


def test_a_projects_claude_sessions_are_found_and_evolve_runs_left_out(tmp_path):
    project = tmp_path / "work" / "app"
    (project / "src").mkdir(parents=True)
    home = tmp_path / "claude-home"
    store = home / "projects"
    mangled = str(project).replace("/", "-").replace("_", "-").replace(".", "-")
    write(store / mangled / "a.jsonl", line("a", str(project), "Fix the bug"))
    write(store / f"{mangled}-src" / "b.jsonl", line("b", str(project / "src"), "Add a test"))
    write(store / f"{mangled}-src" / "c.jsonl", line("c", str(project / "src"), "Evolve"),
          line("c", str(project / "src"), [{"type": "tool_use", "id": "t", "name": "Bash",
                                            "input": {"command": "honed evolve --json"}}], kind="assistant"))
    write(store / f"{mangled}x" / "d.jsonl", line("d", f"{project}x", "Elsewhere"))  # A sibling, not below.
    write(store / "-other" / "e.jsonl", line("e", "/other", "Unrelated"))

    folders = store_folders("claude", project, home=home)
    assert [f.name for f in folders] == [mangled, f"{mangled}-src"]
    with Sessions(tmp_path / "index.sqlite") as sessions:
        for folder in folders:
            sessions.add(folder, harness="claude")
        sessions.add(store / f"{mangled}x", harness="claude")
        found = {s.native_id for s in sessions.list(cwd=project)}
        assert found == {"a", "b", "c"}
        assert {s.native_id for s in sessions.list(cwd=project, without_call="honed evolve")} == {"a", "b"}
        assert {s.native_id for s in sessions.list(cwd=project / "src")} == {"b", "c"}


def test_pi_folders_and_codex_store(tmp_path):
    project = tmp_path / "app"
    pi = tmp_path / "pi" / "sessions"
    name = "--" + str(project).strip("/").replace("/", "-") + "--"
    (pi / name).mkdir(parents=True)
    (pi / (name.removesuffix("--") + "-lib--")).mkdir()
    (pi / "--elsewhere--").mkdir()
    assert [f.name for f in store_folders("pi", project, home=tmp_path / "pi")] == sorted(
        [name, name.removesuffix("--") + "-lib--"])
    (tmp_path / "codex" / "sessions").mkdir(parents=True)
    assert store_folders("codex", project, home=tmp_path / "codex") == [tmp_path / "codex" / "sessions"]


def test_a_claude_project_with_a_long_path_is_found_by_its_shortened_name(tmp_path):
    # Claude Code keeps a folder name to 200 characters and adds a hash: seen with Claude Code 2.1 in a container.
    project = tmp_path / ("a" * 110) / ("b" * 110)
    home = tmp_path / "claude-home"
    mangled = re.sub(r"[^A-Za-z0-9]", "-", str(project))
    (home / "projects" / claude_project_folder(project)).mkdir(parents=True)
    (home / "projects" / f"{mangled[:200]}-other").mkdir()  # Another project, cut to the same 200 characters.
    assert [f.name for f in store_folders("claude", project, home=home)] == [claude_project_folder(project)]
    # The name Claude Code 2.1 gave a 227-character working directory in a container.
    seen = "/work/" + "a" * 110 + "/" + "b" * 110
    assert claude_project_folder(seen) == re.sub(r"[^A-Za-z0-9]", "-", seen)[:200] + "-ggm1ts"
    assert claude_project_folder("/home/me/app_1") == "-home-me-app-1"
