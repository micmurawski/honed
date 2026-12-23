"""The legal example's README, read as text: it takes a reader from nothing to graded test runs."""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

BASH = "/bin/bash" if Path("/bin/bash").exists() else shutil.which("bash")  # On macOS, bash 3.2.

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "legal-bench"
README = (EXAMPLE / "README.md").read_text(encoding="utf-8")


def section(title: str) -> str:
    """The text under a heading, on one line."""
    return " ".join(README.split(f"\n## {title}\n")[1].split("\n## ")[0].split())


def test_the_steps_come_in_the_order_a_reader_needs_them():
    titles = re.findall(r"^## (.+)$", README, re.MULTILINE)
    steps = ["Install honed", "Build the image", "Write the credentials file", "Learn", "Test", "Grade by hand"]
    assert [title for title in titles if title in steps] == steps


def test_it_names_the_scripts_and_the_credentials_file():
    assert "pip install -e ." in section("Install honed")
    credentials = section("Write the credentials file")
    assert "HONED_BENCHMARK_ENV" in credentials and "CLAUDE_CODE_OAUTH_TOKEN=" in credentials
    assert "learn.sh" in section("Learn") and "test.sh" in section("Test")
    assert "examples/legal-bench/run.sh" in README


def test_grading_by_hand_uses_labs_own_grader_from_the_pinned_checkout():
    grading = section("Grade by hand")
    assert "python -m lab_core.evaluation.run_eval --run-id" in grading and "--task" in grading
    commit = json.loads((EXAMPLE / "project/benchmarks/lab/benchmark.json").read_text())["source"]["commit"]
    assert f"/github-com-harveyai-harvey-labs-{commit[:12]}" in grading  # Where honed's source fetch keeps it.
    for needed in ("HONED_BENCHMARK_CACHE", "3.12 or 3.13", "pandoc 3.5", "ANTHROPIC_API_KEY", "OPENAI_API_KEY",
                   "judges.env", "tests/runs.jsonl", "results/", "output/", "scores_dual.json"):
        assert needed in grading
    assert re.search(r"[Nn]ever install `lab-core` from PyPI", grading)
    assert not re.search(r"pip install[^`]*\blab[-_]core", grading)


GRADER = """
import argparse, os, pathlib
options = argparse.ArgumentParser()
options.add_argument("--run-id")
options.add_argument("--task")
given = options.parse_args()
run = pathlib.Path("results") / given.run_id
print(given.run_id, given.task, *(file.name for file in (run / "output").iterdir()), os.environ["OPENAI_API_KEY"])
(run / "scores_judge.json").write_text("{}")
if given.task != "area/ungraded":
    (run / "scores_dual.json").write_text("{}")
"""


def test_the_grading_script_grades_the_runs_that_have_no_scores_yet(tmp_path):
    """Against a stand-in for LAB's grader, as the facts describe it: it leaves no average when a criterion fails."""
    evaluation = tmp_path / "cache/github-com-harveyai-harvey-labs-d2c8fbbb91f3/lab_core/evaluation"
    evaluation.mkdir(parents=True)
    (evaluation / "run_eval.py").write_text(GRADER)
    python = tmp_path / ".venvs/lab-grading/bin/python"
    python.parent.mkdir(parents=True)
    python.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$@"\n')
    python.chmod(0o755)
    keys = tmp_path / ".config/honed/judges.env"
    keys.parent.mkdir(parents=True)
    keys.write_text("OPENAI_API_KEY=key\n")
    experiment, runs = tmp_path / "my trial", []
    for task, version in [("area/task/scenario-02", "first"), ("area/ungraded", "first"),
                          ("area/task/scenario-02", "last")]:
        output = experiment / "tests" / f"eval-{task}" / version / "project/output"
        output.mkdir(parents=True)
        (output / "memo.docx").write_text("a memo")
        runs.append({"task": task, "version": version, "folder": f"eval-{task}/{version}"})
    (experiment / "tests/runs.jsonl").write_text("".join(json.dumps(run) + "\n" for run in runs))
    script = next(block for block in re.findall(r"^```sh\n(.*?)^```", README, re.DOTALL | re.MULTILINE)
                  if block.startswith("EXPERIMENT=/tmp/legal-experiment\n"))
    script = script.replace("/tmp/legal-experiment", f'"{experiment}"', 1)

    def grade() -> subprocess.CompletedProcess[str]:
        return subprocess.run([BASH, "-c", script], capture_output=True, text=True, check=False, env={
            "PATH": os.environ["PATH"], "HOME": str(tmp_path), "HONED_BENCHMARK_CACHE": str(tmp_path / "cache")})

    result = grade()
    assert result.stdout.splitlines() == ["first-area_task_scenario-02 area/task/scenario-02 memo.docx key",
                                          "first-area_ungraded area/ungraded memo.docx key",
                                          "last-area_task_scenario-02 area/task/scenario-02 memo.docx key"]
    assert result.stderr == "Not graded: area/ungraded, first version\n"
    assert (experiment / "scores/last-area_task_scenario-02/scores_dual.json").is_file()
    assert grade().stdout.splitlines() == ["first-area_ungraded area/ungraded memo.docx key"]


@pytest.mark.parametrize("difference", ["in the prompt, not in the system prompt", "skills load when the agent needs",
                                        "no `finish` tool", "network access"])
def test_it_lists_what_differs_from_labs_harness(difference):
    assert difference in section("What differs from LAB's harness")
