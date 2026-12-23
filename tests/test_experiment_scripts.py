"""The example's scripts and the entry point they call. Stand-in commands take the place of Docker and Python, and a
scripted learner and curator that of Claude Code: no model call and no container."""

import os
import re
import shutil
import subprocess
from importlib import metadata
from pathlib import Path
from types import SimpleNamespace

import pytest
from click.testing import CliRunner

from honed.experiment.__main__ import main
from honed.reflection.runtimes import ClaudeRuntime
from honed.sandbox import Docker

from .test_experiment_learn import Worker, adding, example  # noqa: F401 -- the fixture
from .test_experiment_testing import Examinee, Failing

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "legal-bench"
HOST = metadata.version("honed")
BASH = "/bin/bash" if Path("/bin/bash").exists() else shutil.which("bash")  # On macOS, bash 3.2.


@pytest.fixture
def claude(monkeypatch):
    """Make Claude Code and its image scripted: the worker, the log of its sessions and curations, and what the image's
    ``honed --version`` prints."""
    log = []
    worker, curator = Worker(log), adding(log)
    scripted = SimpleNamespace(log=log, worker=worker, honed=f"honed, version {HOST}")
    monkeypatch.setenv("HONED_BENCHMARK_IMAGE", "my-image")
    monkeypatch.setattr(Docker, "image_id", lambda self: "sha256:box")
    monkeypatch.setattr(ClaudeRuntime, "version_of",
                        lambda self, program: scripted.honed if program == "honed" else "2.1.0")
    monkeypatch.setattr(ClaudeRuntime, "task", lambda self, *args, **kwargs: scripted.worker.task(*args, **kwargs))
    monkeypatch.setattr(ClaudeRuntime, "conversation",
                        lambda self, *args, **kwargs: curator.conversation(*args, **kwargs))
    return scripted


def run(folder, source, *options):
    return CliRunner().invoke(main, ["learn", str(folder), "--example", str(source), *options])


START = ("--model", "m", "--seed-config", "bare")


@pytest.mark.parametrize("version", ["honed, version 0.0.1", "unknown"])
def test_an_image_with_another_honed_stops_before_anything_is_made(tmp_path, example, claude, version):  # noqa: F811
    claude.honed, source = version, example(1)
    result = run(tmp_path / "trial", source, *START)
    assert result.exit_code != 0 and claude.log == [] and not (tmp_path / "trial").exists()
    assert f"docker build -t my-image {source}" in result.output and HOST in result.output


def test_learning_prints_its_sessions_and_the_measure_also_when_run_again(tmp_path, example, claude):  # noqa: F811
    source, folder = example(3), tmp_path / "trial"
    first = run(folder, source, *START, "--tasks", "2")
    assert first.exit_code == 0, first.output
    assert "2 sessions to run" in first.output and claude.log == ["session", "curator"] * 2
    claude.honed = "honed, version 0.0.1"  # After learning, honed can be upgraded without a new image.
    again = run(folder, source)
    assert again.exit_code == 0 and len(claude.log) == 4
    for output in (first.output, again.output):
        assert "learning is finished. Episodes: 2, with a reflection: 2, new versions: 2" in output
        assert re.search(r"^episode +helpful +harmful +difference\n1 +1 +0 +1\n2 +1 +0 +1$", output, re.MULTILINE)
        assert re.search(r"^version +helpful +harmful +difference\n1\.0\.0 +1 +0 +1\n1\.0\.1 +1 +0 +1$", output,
                         re.MULTILINE)
    refused = run(folder, source, "--tasks", "25")
    assert refused.exit_code != 0 and "tasks is 2, not 25" in refused.output


def test_a_stopped_experiment_says_how_to_go_on(tmp_path, example, claude, monkeypatch):  # noqa: F811
    source, folder = example(2), tmp_path / "trial"
    claude.worker.stops = {2: KeyboardInterrupt(), 3: OSError("no space left")}
    for why in ("interrupted", "no space left"):
        stopped = run(folder, source, *START)
        assert stopped.exit_code != 0 and str(folder) in stopped.output
        assert why in stopped.output and "The same command continues" in stopped.output
    assert "1 session to run" in stopped.output
    monkeypatch.setattr("honed.experiment.__main__.honed_version", lambda: "9.9.9")  # honed was upgraded since.
    upgraded = run(folder, source)
    assert upgraded.exit_code != 0 and len(claude.log) == 4
    assert f"started with honed {HOST}" in upgraded.output and "docker build -t my-image" in upgraded.output


def run_test(folder, source, *options):
    return CliRunner().invoke(main, ["test", str(folder), "--example", str(source), *options])


def test_a_finished_sample_is_a_success_also_when_run_again(tmp_path, example, claude):  # noqa: F811
    source, folder = example(1, tests=("tax/test-1", "tax/test-2", "tax/test-3")), tmp_path / "trial"
    assert run(folder, source, *START).exit_code == 0
    claude.worker = Examinee()
    first = run_test(folder, source, "--sample", "2", "--parallel", "1")
    assert first.exit_code == 0, first.output
    assert "sample of 2 of 3 tasks" in first.output and "4 new runs" in first.output
    assert len(claude.worker.projects) == 4
    again = run_test(folder, source, "--sample", "2")
    assert again.exit_code == 0 and "every run exists" in again.output and len(claude.worker.projects) == 4


def test_a_test_before_learning_is_finished_is_refused(tmp_path, example, claude):  # noqa: F811
    source, folder = example(2), tmp_path / "trial"
    claude.worker.stops = {2: OSError("no space left")}
    assert run(folder, source, *START).exit_code != 0
    claude.worker = Examinee()
    refused = run_test(folder, source, "--sample", "1")
    assert refused.exit_code != 0 and claude.worker.projects == []
    assert str(folder) in refused.output and "learning is not finished: 1 of 2 episodes" in refused.output


def test_a_stopped_test_says_how_to_go_on(tmp_path, example, claude):  # noqa: F811
    source, folder = example(1), tmp_path / "trial"
    assert run(folder, source, *START).exit_code == 0
    for error, why in ((KeyboardInterrupt(), "interrupted"), (OSError("no space left"), "no space left")):
        claude.worker = Failing(lambda run, error=error: error)
        stopped = run_test(folder, source)
        assert stopped.exit_code != 0 and f"testing in {folder}" in stopped.output
        assert why in stopped.output and "The same command continues" in stopped.output


def stand_in(folder, **commands):
    """A PATH whose ``commands`` are these scripts, with the system's own behind them."""
    folder.mkdir()
    for name, script in commands.items():
        (folder / name).write_text(f"#!/bin/sh\n{script}\n")
        (folder / name).chmod(0o755)
    return f"{folder}:/usr/bin:/bin"


def script(name, path, *arguments, **variables):
    return subprocess.run([BASH, EXAMPLE / name, *arguments], capture_output=True, text=True, timeout=60,
                          env={"HOME": os.environ["HOME"], "PATH": path, **variables})


@pytest.mark.parametrize("name", ["learn.sh", "test.sh"])
def test_the_script_lists_everything_missing(tmp_path, name):
    result = script(name, stand_in(tmp_path / "bin", docker="exit 1", python3="exit 1"), "trial",
                    HONED_BENCHMARK_IMAGE="my-image", HONED_BENCHMARK_ENV=str(tmp_path / "none.env"))
    assert result.returncode != 0
    assert f"docker build -t my-image {EXAMPLE}" in result.stderr
    assert str(tmp_path / "none.env") in result.stderr and "pip install" in result.stderr


@pytest.mark.parametrize(("name", "command", "options"), [("learn.sh", "learn", ("--model", "m")),
                                                          ("test.sh", "test", ("--sample", "3"))])
def test_the_script_calls_the_entry_point_with_its_arguments(tmp_path, name, command, options):
    (tmp_path / "claude.env").touch()
    path = stand_in(tmp_path / "bin", docker="exit 0",
                    python3='[ "$1" = -c ] && exit 0; printf "%s\\n" "$HONED_BENCHMARK_IMAGE" "$@"; exit 3')
    result = script(name, path, "my trial", *options, HONED_BENCHMARK_ENV=str(tmp_path / "claude.env"))
    assert result.returncode == 3
    assert result.stdout.splitlines() == ["honed-legal", "-m", "honed.experiment", command, "--example", str(EXAMPLE),
                                          "my trial", *options]


@pytest.mark.parametrize("name", ["learn.sh", "test.sh", "needs.sh"])
def test_the_script_works_with_bash_3(name):
    path = EXAMPLE / name
    assert subprocess.run([BASH, "-n", path], check=False).returncode == 0
    assert not re.search(r"declare -A|mapfile|readarray|\$\{\w+(,,?|\^\^?)\}|&>>|\|&", path.read_text())


def test_the_readme_says_how_to_learn_and_resume():
    learning = (EXAMPLE / "README.md").read_text().split("## Learn\n")[1].split("\n## ")[0]
    assert "examples/legal-bench/learn.sh" in learning and "same command" in learning
    for option in ("--model", "--tasks", "--evolve-every", "--seed", "--seed-config", "--timeout", "--arm"):
        assert f"`{option}" in learning


def test_the_readme_says_what_a_test_costs_and_how_to_resume():
    testing = (EXAMPLE / "README.md").read_text().split("## Test\n")[1].split("\n## ")[0]
    assert "examples/legal-bench/test.sh" in testing and "200 sessions" in testing and "same command" in testing
    for option in ("--sample", "--parallel"):
        assert f"`{option}" in testing
