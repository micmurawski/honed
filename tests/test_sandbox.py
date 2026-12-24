"""Sandboxes without Docker: the commands they build, and how runtimes and reflectors use them.

One test runs a real container; it needs Docker and ``HONED_DOCKER_IMAGE`` (an image with ``python3``).
"""

import json
import os
import subprocess
import urllib.request
from contextlib import contextmanager
from pathlib import Path

import pytest

from honed.reflection import ReflectionError, Reflector, runtimes
from honed.reflection.mcp import ToolSpec, serve
from honed.reflection.runtimes import (
    AntigravityRuntime,
    ClaudeRuntime,
    CodexRuntime,
    OpenCodeRuntime,
    PiRuntime,
    ToolEndpoint,
)
from honed.sandbox import Docker, Host, Room, Sandbox, SandboxError, home_for
from honed.sessions import InstalledSession
from honed.verification.grading import run_in_sandbox

from .sessions.test_round_trip import SESSION
from .test_reflection import GOOD, SCHEMA, Scripted, answer


def mounts(command):
    return [part.removeprefix("--mount=") for part in command if part.startswith("--mount=")]


def variables(command):
    """The container's variables; ``None`` for one only named, whose value comes from the docker client."""
    parts = [part.removeprefix("--env=").partition("=") for part in command if part.startswith("--env=")]
    return {name: value if equals else None for name, equals, value in parts}


@pytest.fixture
def docker(monkeypatch):
    """A Docker sandbox whose image counts as checked, so nothing starts a container."""
    monkeypatch.setattr(Docker, "check", lambda self: None)
    return Docker("honed-agent", env_file=None, env={"LANG": "C.UTF-8"})


@pytest.fixture
def calls(monkeypatch):
    seen = []

    def fake_run(command, *, cwd, timeout, stdin=None, env_overrides=None):
        seen.append({"command": command, "cwd": cwd, "env": env_overrides})
        return "\n".join(json.dumps(event) for event in (
            {"type": "thread.started", "thread_id": "t1"},
            {"type": "item.completed", "item": {"id": "i", "type": "agent_message", "text": "ok"}}))

    monkeypatch.setattr(runtimes, "_run", fake_run)
    return seen


def test_docker_shows_the_workspace_read_only_unless_it_edits_and_keeps_the_home_at_its_own_path(docker, tmp_path):
    workspace, home, notes = tmp_path / "agent", tmp_path / "home", tmp_path / "notes"
    for folder in (workspace, home, notes, workspace / "inside"):
        folder.mkdir(parents=True)
    room = Room(workspace, home=home, read_only=(notes, workspace / "inside", home))
    command = docker.wrap(["claude", "-p"], room, env={"OPENCODE_CONFIG": "/x.json"}, name="honed-1")
    assert command[:3] == ["docker", "run", "--rm"] and command[-3:] == ["honed-agent", "claude", "-p"]
    assert mounts(command) == [f"type=bind,src={workspace},dst={workspace},readonly",
                               f"type=bind,src={home},dst={home}",
                               f"type=bind,src={notes},dst={notes},readonly"]  # Nothing shown twice.
    assert variables(command) == {"HOME": str(home), "TERM": "dumb", "LANG": None, "OPENCODE_CONFIG": "/x.json"}
    assert "PATH" not in variables(command)  # This machine's environment stays out.
    assert f"--workdir={workspace}" in command and "--name=honed-1" in command and "--cap-drop=ALL" in command
    assert "--add-host=host.docker.internal:host-gateway" in command and docker.tool_host == "host.docker.internal"
    writable = docker.wrap(["x"], Room(workspace, writable=True), env={}, name="n")
    assert mounts(writable) == [f"type=bind,src={workspace},dst={workspace}"] and "HOME" not in variables(writable)


def test_docker_options(tmp_path):
    credentials = tmp_path / "claude.env"
    credentials.write_text("CLAUDE_CODE_OAUTH_TOKEN=x\n")
    sandbox = Docker("img", env_file=credentials, network="host", cpus=2, memory=None, extra_args=["--init"])
    command = sandbox.wrap(["pi"], Room(tmp_path), env={}, name="n")
    assert f"--env-file={credentials}" in command and "--network=host" in command and "--cpus=2" in command
    assert sandbox.tool_host == "127.0.0.1" and not any(part.startswith("--add-host") for part in command)
    assert not any(part.startswith("--memory") for part in command)
    with pytest.raises(SandboxError, match="comma"):
        sandbox.wrap(["pi"], Room(tmp_path / "a,b"), env={}, name="n")
    with pytest.raises(SandboxError, match="does not exist"):
        Docker("img", env_file=tmp_path / "missing.env").check()


def test_a_sandboxed_workspace_keeps_its_git_folder_read_only(docker, tmp_path):
    (tmp_path / ".git").mkdir()  # honed commits there on this machine afterwards: its hooks and config must not change.
    command = docker.wrap(["x"], Room(tmp_path, writable=True), env={}, name="n")
    assert mounts(command) == [f"type=bind,src={tmp_path},dst={tmp_path}",
                               f"type=bind,src={tmp_path / '.git'},dst={tmp_path / '.git'},readonly"]


def test_credentials_given_as_variables_stay_off_the_command_line(docker, calls, tmp_path):
    sandbox = Docker("honed-agent", env={"ANTHROPIC_API_KEY": "secret"})
    command = sandbox.wrap(["claude"], Room(tmp_path), env={}, name="n")
    assert "--env=ANTHROPIC_API_KEY" in command and not any("secret" in part for part in command)
    with CodexRuntime(sandbox=sandbox).conversation(tmp_path, ToolEndpoint("http://127.0.0.1:1/m")) as talk:
        talk.send("Review")
    assert calls[0]["env"] == {"ANTHROPIC_API_KEY": "secret"}  # The docker client passes the value on.


def test_a_grading_script_gets_the_variables_too(monkeypatch, tmp_path):
    seen = []
    monkeypatch.setattr(Docker, "check", lambda self: None)
    monkeypatch.setattr("honed.verification.grading.subprocess.run", lambda command, **kwargs: seen.append(
        (command, kwargs)) or subprocess.CompletedProcess(command, 0, "", ""))
    run_in_sandbox(["true"], tmp_path, Docker("img", env={"TOKEN": "secret"}))
    command, kwargs = seen[0]
    assert "--env=TOKEN" in command and kwargs["env"]["TOKEN"] == "secret"


def test_every_docker_sandbox_checks_its_own_files(monkeypatch, tmp_path):
    runs = []
    monkeypatch.setattr("honed.sandbox.shutil.which", lambda name: "/usr/bin/docker")
    monkeypatch.setattr("honed.sandbox.subprocess.run",
                        lambda command, **kwargs: runs.append(command) or subprocess.CompletedProcess(command, 0))
    Docker("cached-img").check()
    with pytest.raises(SandboxError, match="does not exist"):
        Docker("cached-img", env_file=tmp_path / "missing.env").check()
    Docker("cached-img").check()
    assert len(runs) == 1  # Only starting the image is done once.


def test_a_home_is_made_for_a_sandboxed_conversation_and_filled_from_the_template(docker, tmp_path):
    template = tmp_path / "template"
    (template / ".codex").mkdir(parents=True)
    (template / ".codex" / "auth.json").write_text("{}")
    sandbox = Docker("img", home=template)
    with home_for(sandbox) as home:
        assert home is not None and (home / ".codex" / "auth.json").is_file()
    assert not home.exists()
    with home_for(Host()) as none:
        assert none is None  # On this machine the harness keeps the user's own home.


def test_a_sandboxed_codex_turn_runs_in_docker_and_reaches_the_tool_server_by_its_docker_name(docker, calls, tmp_path):
    with CodexRuntime(sandbox=docker).conversation(tmp_path, ToolEndpoint("http://127.0.0.1:4000/s/mcp")) as talk:
        assert talk.send("Review") == "ok"
    command = calls[0]["command"]
    assert command[0] == "docker" and command[command.index("honed-agent") + 1:][:4] == ["codex", "exec", "-", "--json"]
    assert 'mcp_servers.honed.url="http://host.docker.internal:4000/s/mcp"' in command
    assert f"type=bind,src={tmp_path},dst={tmp_path},readonly" in mounts(command)
    assert calls[0]["env"] == {"LANG": "C.UTF-8"}  # Only the values of env=; the rest go into the container.
    home = Path(variables(command)["HOME"])
    assert not home.exists()  # The conversation's own home is gone with it.
    with CodexRuntime(sandbox=docker).conversation(tmp_path, ToolEndpoint("http://127.0.0.1:1/m"), edit=True) as talk:
        talk.send("Curate")
    assert f"type=bind,src={tmp_path},dst={tmp_path}" in mounts(calls[1]["command"])


def test_unsandboxed_runs_are_unchanged(calls, tmp_path):
    with CodexRuntime().conversation(tmp_path, ToolEndpoint("http://127.0.0.1:4000/s/mcp")) as talk:
        talk.send("Review")
    assert calls[0]["command"][:2] == ["codex", "exec"] and calls[0]["cwd"] == tmp_path
    assert 'mcp_servers.honed.url="http://127.0.0.1:4000/s/mcp"' in calls[0]["command"]


def test_a_container_that_times_out_is_removed(docker, monkeypatch, tmp_path):
    stopped = []

    def stalled(*args, **kwargs):
        raise ReflectionError("timeout", "codex did not finish within 1s")

    monkeypatch.setattr(runtimes, "_run", stalled)
    monkeypatch.setattr(Docker, "stop", lambda self, name: stopped.append(name))
    with (CodexRuntime(sandbox=docker).conversation(tmp_path, ToolEndpoint("http://x")) as talk,
          pytest.raises(ReflectionError, match="did not finish")):
        talk.send("Review")
    assert len(stopped) == 1 and stopped[0].startswith("honed-")


def test_a_sandbox_that_cannot_work_fails_the_turn_with_its_reason(monkeypatch, tmp_path):
    def broken(self):
        raise SandboxError("Docker: cannot use image 'gone'")

    monkeypatch.setattr(Docker, "check", broken)
    with (CodexRuntime(sandbox=Docker("gone")).conversation(tmp_path, ToolEndpoint("http://x")) as talk,
          pytest.raises(ReflectionError, match="cannot use image") as error):
        talk.send("Review")
    assert error.value.code == "sandbox"


def test_claude_continues_a_handed_off_session_in_its_recorded_folder_shown_read_only(docker, monkeypatch, tmp_path):
    project, home = tmp_path / "project", tmp_path / "home"
    transcript = home / ".claude" / "projects" / "p" / "s1.jsonl"
    project.mkdir()
    transcript.parent.mkdir(parents=True)
    transcript.write_text(json.dumps({"cwd": str(project)}) + "\n")
    seen = []
    monkeypatch.setattr(runtimes, "_run", lambda command, **kwargs: seen.append(command) or json.dumps(
        {"subtype": "success", "result": "ok", "session_id": "s2"}))
    fork = InstalledSession("claude", "s1", transcript, command="")
    with ClaudeRuntime(sandbox=docker).conversation(tmp_path / "agent", ToolEndpoint("http://127.0.0.1:9/m"),
                                                    fork=fork, home=home) as talk:
        talk.send("Reflect")
    command = seen[0]
    assert f"--workdir={project}" in command and f"type=bind,src={project},dst={project},readonly" in mounts(command)
    assert f"type=bind,src={home},dst={home}" in mounts(command) and variables(command)["HOME"] == str(home)
    servers = json.loads(command[command.index("--mcp-config") + 1])
    assert servers["mcpServers"]["honed"]["url"] == "http://host.docker.internal:9/m"


class Sandboxed(Scripted):
    """A scripted runtime that says it is sandboxed, and records the home it is given."""

    def __init__(self, *turns, harness="codex"):
        super().__init__(*turns, harness=harness)
        self.sandbox = Docker("img")
        self.home = None
        self.installed_at = None

    @contextmanager
    def conversation(self, workspace, tool, *, fork=None, home=None):
        self.home = home
        self.installed_at = Path(fork.path).relative_to(home).parts[:2] if fork is not None and home else None
        with super().conversation(workspace, tool, fork=fork) as talk:
            yield talk


@pytest.mark.parametrize(("harness", "store"), [("codex", (".codex", "sessions")), ("claude", (".claude", "projects"))])
def test_a_sandboxed_handoff_installs_the_session_where_the_harness_looks_in_its_own_home(agent, tmp_path, harness,
                                                                                          store):
    runtime = Sandboxed(answer(GOOD), harness=harness)
    user_store = tmp_path / "store"  # ``home`` names the harness's store on this machine, never the sandbox's home.
    reflection = Reflector(runtime=runtime, home=user_store).handoff("Review.", SESSION.trajectories[0], agent, SCHEMA)
    assert reflection.evidence["handoff"] == runtime.fork.session_id
    assert runtime.installed_at == store and not runtime.home.exists()  # A home of its own, removed afterwards.
    assert not user_store.exists()


def test_the_sandbox_is_given_to_the_runtime_once():
    assert Reflector("codex", sandbox=Docker("img")).runtime.sandbox == Docker("img")
    assert isinstance(Reflector("codex").runtime.sandbox, Host)
    with pytest.raises(ValueError, match="to the runtime"):
        Reflector(runtime=CodexRuntime(), sandbox=Docker("img"))


def stand_in(monkeypatch, folder, name, script):
    """Put a shell script called ``name`` first on the path."""
    folder.mkdir(exist_ok=True)
    (folder / name).write_text(f"#!/bin/sh\n{script}\n")
    (folder / name).chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")


def test_a_docker_image_is_known_by_its_local_id(monkeypatch, tmp_path):
    stand_in(monkeypatch, tmp_path / "bin", "docker",
             'if [ "$*" = "image inspect --format {{.Id}} img" ]; then echo sha256:abc; else echo; exit 1; fi')
    assert Docker("img").image_id() == "sha256:abc"
    assert Docker("gone").image_id() == "unknown"
    monkeypatch.setenv("PATH", str(tmp_path))
    assert Docker("img").image_id() == "unknown"  # No docker at all.


class Jail(Sandbox):
    """A sandbox of the user's own, which only runs the command."""

    def wrap(self, command, room, *, env, name):
        return list(command)


def test_this_machine_has_no_image_and_a_sandbox_of_ones_own_does_not_know_it():
    assert Host().image_id() is None
    assert Jail().image_id() == "unknown"


@pytest.mark.parametrize(("runtime", "program"), [
    (ClaudeRuntime, "claude"), (CodexRuntime, "codex"), (PiRuntime, "pi"), (OpenCodeRuntime, "opencode")])
def test_a_runtime_reports_its_harness_version_from_inside_its_sandbox(runtime, program, monkeypatch, tmp_path):
    class Labelled(Jail):
        def wrap(self, command, room, *, env, name):
            assert room.home is not None  # Never the user's own home.
            return ["env", "INSIDE=yes", *command]

    stand_in(monkeypatch, tmp_path / "bin", program, 'echo "2.1.0 $1 $INSIDE"; echo "a second line"')
    assert runtime(sandbox=Labelled()).version() == "2.1.0 --version yes"
    assert runtime().version() == "2.1.0 --version"  # On this machine.


def test_a_version_that_cannot_be_read_is_unknown(docker, monkeypatch, tmp_path):
    runtime = ClaudeRuntime(sandbox=Jail())
    stand_in(monkeypatch, tmp_path / "bin", "honed", "echo 0.4.3")
    stand_in(monkeypatch, tmp_path / "bin", "broken", 'echo "Usage: broken"; exit 2')
    stand_in(monkeypatch, tmp_path / "bin", "silent", "true")
    assert runtime.version_of("honed") == "0.4.3"
    assert [runtime.version_of(name) for name in ("broken", "silent", "not-installed")] == ["unknown"] * 3
    assert Scripted().version() == AntigravityRuntime().version() == "unknown"

    def broken(self):
        raise SandboxError("Docker: cannot use image 'gone'")

    monkeypatch.setattr(Docker, "check", broken)
    assert ClaudeRuntime(sandbox=docker).version() == "unknown"


def call(url, host=None):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                       "params": {"name": "ping", "arguments": {"text": "hi"}}}).encode()
    headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
    request = urllib.request.Request(url, body, {**headers, **({"Host": host} if host else {})})
    with urllib.request.urlopen(request) as response:
        return json.loads(response.read())["result"]["content"][0]["text"]


def ping(text: str) -> str:
    return f"pong {text}"


def test_the_tool_server_answers_to_the_name_containers_use_and_no_other(tmp_path):
    with serve([ToolSpec(ping, "Echo.")]) as endpoint:
        port = endpoint.url.split(":")[2].split("/")[0]
        assert call(endpoint.url) == "pong hi"
        assert call(endpoint.url, host=f"host.docker.internal:{port}") == "pong hi"
        with pytest.raises(urllib.error.HTTPError):
            call(endpoint.url, host=f"attacker.example:{port}")


@pytest.mark.skipif(not os.environ.get("HONED_DOCKER_IMAGE"), reason="needs Docker and HONED_DOCKER_IMAGE")
def test_live_a_container_reaches_the_tool_server_and_sees_only_its_room(tmp_path):
    sandbox = Docker(os.environ["HONED_DOCKER_IMAGE"])
    sandbox.check()
    (tmp_path / "file.txt").write_text("visible")
    script = (
        "import json, os, sys, urllib.request\n"
        "body = json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',"
        " 'params': {'name': 'ping', 'arguments': {'text': 'from inside'}}}).encode()\n"
        "headers = {'Content-Type': 'application/json', 'Accept': 'application/json, text/event-stream'}\n"
        "reply = urllib.request.urlopen(urllib.request.Request(sys.argv[1], body, headers)).read()\n"
        "print(json.loads(reply)['result']['content'][0]['text'])\n"
        "print(open('file.txt').read())\n"
        "try:\n    open('new.txt', 'w')\nexcept OSError:\n    print('read-only')\n"
        "print(os.path.exists(os.path.expanduser('~/.ssh')))\n"
    )
    with serve([ToolSpec(ping, "Echo.")]) as endpoint, home_for(sandbox) as home:
        command = sandbox.wrap(["python3", "-c", script, endpoint.seen_from(sandbox)], Room(tmp_path, home=home),
                               env={}, name="honed-live-test")
        result = subprocess.run(command, capture_output=True, text=True, timeout=120, check=False)
    assert result.stdout.split("\n")[:4] == ["pong from inside", "visible", "read-only", "False"], result.stderr
