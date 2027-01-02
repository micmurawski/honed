"""Benchmarks kept in a repository, without model calls: a LAB-format source in a local git repository (or committed in
the project), its split, the held-out guard, the score, the CLI, and a round of the benchmark recipe with a scripted
agent, grader, reflector and curator."""

import dataclasses
import hashlib
import json
import shutil
import subprocess
import uuid
from contextlib import contextmanager
from pathlib import Path

import pytest
from click.testing import CliRunner

from honed.benchmark import (
    HeldOutError,
    Source,
    SourceError,
    Split,
    Suite,
    Weights,
    build,
    decide,
    fetch,
    lab_task,
    leaks,
    score,
)
from honed.benchmark.source import FETCHED, cache_root
from honed.cli import main
from honed.reflection import Conversation, Runtime, TaskRun, Usage
from honed.resources import MCP, AgentConfig, AgentResource, Extension, Hook
from honed.resources.rejections import read_rejections
from honed.sandbox import Docker
from honed.sessions.stores import claude_project_folder
from honed.verification import WITH_SKILL, Benchmark, Run, Verifier, run_task, setup_record
from honed.verification.record import record_verification, verification_record

from .test_evolve import make_project

AREAS = {"antitrust": 3, "banking": 3, "real-estate": 2, "tax": 2}
RECIPE = Path(__file__).resolve().parents[1] / "honed" / "evolve" / "recipes" / "benchmark.py"
LAB_EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "legal-bench" / "project" / "benchmarks" / "lab"
LAB_COMMIT = "d2c8fbbb91f381591e27ce7ed08d2a22969b0a00"
SYSTEM_PROMPT = "# Synthetic workspace\n\nRead `$DOCUMENTS_DIR`, write to `$OUTPUT_DIR` — {nothing} to fill in.\n"


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True,
                          capture_output=True, text=True).stdout.strip()


def write_tasks(root: Path) -> None:
    """LAB's layout: its harness's system prompt, and tasks/<area>/<task>/task.json and documents/. Bigger tasks have
    more criteria and documents."""
    (root / "lab_core" / "harness").mkdir(parents=True)
    (root / "lab_core" / "harness" / "system_prompt.md").write_text(SYSTEM_PROMPT, encoding="utf-8")
    for area, count in AREAS.items():
        for index in range(count):
            folder = root / "tasks" / area / f"review-{area}-matter-{index}"
            (folder / "documents").mkdir(parents=True)
            for doc in range(index + 1):
                (folder / "documents" / f"exhibit-{doc}.eml").write_text(f"{area} exhibit {doc} " * (20 * (index + 1)))
            criteria = [{"id": f"C-{n:03d}", "title": f"Point {n}", "deliverables": ["memo.md"],
                         "match_criteria": f"PASS if the memo flags the {area} {['indemnity', 'escrow', 'lien'][n % 3]}"
                                           f" clause numbered {index}{n} as a risk to the buyer in this matter."}
                        for n in range(2 + index)]
            (folder / "task.json").write_text(json.dumps({
                "title": f"Review the {area} matter {index}", "work_type": ["review", "draft"][index % 2],
                "instructions": f"Review the {area} matter.\n\nOutput: `memo.md`.",
                "deliverables": {"memo.md": "memo.md"}, "criteria": criteria}))


@pytest.fixture
def source(tmp_path):
    """A git repository with LAB-format tasks and a file outside them; returns it and its commit."""
    repo = tmp_path / "harvey-labs"
    write_tasks(repo)
    (repo / "README.md").write_text("not a task\n")
    git(repo, "init", "-q", "-b", "main")
    git(repo, "config", "uploadpack.allowFilter", "true")
    git(repo, "config", "uploadpack.allowAnySHA1InWant", "true")
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "tasks")
    return repo, git(repo, "rev-parse", "HEAD")


def bench_folder(root: Path, source: dict, split: dict | None, runs: int = 1) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "benchmark.json").write_text(json.dumps({
        "name": "lab", "source": source, "format": "lab", "runs": {"dev": runs, "test": 1},
        "setup": {"model": "m", "judge": "j", "image": "honed-legal"},
        "score": {"pooled": 1.0, "all_pass": 0.5, "tokens_per_million": 0.005, "min_delta": 0.01}}))
    if split is not None:
        (root / "split.json").write_text(json.dumps(split))
    return root


def test_a_pinned_source_is_fetched_once_only_the_paths_asked(source, tmp_path):
    repo, commit = source
    pinned = Source(git=repo.as_uri(), commit=commit, paths=["tasks"])
    cache = tmp_path / "cache"
    folder = fetch(pinned, tmp_path, cache=cache)
    assert (folder / "tasks" / "tax" / "review-tax-matter-1" / "task.json").is_file()
    assert not (folder / "README.md").exists()  # Sparse: only what the benchmark reads.
    assert git(folder, "rev-parse", "HEAD") == commit
    shutil.rmtree(repo)
    assert fetch(pinned, tmp_path, cache=cache) == folder  # Cached: the source is not asked again.
    with pytest.raises(ValueError, match="full commit"):
        Source(git=repo.as_uri(), commit=commit[:12])
    with pytest.raises(ValueError, match="a path, or a git"):
        Source()
    with pytest.raises(SourceError):
        fetch(Source(git=(tmp_path / "gone").as_uri(), commit="0" * 40), tmp_path, cache=cache)


def test_a_checkout_that_lacks_a_wanted_path_is_fetched_again(source, tmp_path):
    repo, commit = source
    cache = tmp_path / "cache"

    def fetched(*paths: str) -> Path:
        return fetch(Source(git=repo.as_uri(), commit=commit, paths=list(paths)), tmp_path, cache=cache)

    assert not (fetched("tasks") / "lab_core").exists()
    folder = fetched("tasks", "lab_core")
    assert (folder / "lab_core" / "harness" / "system_prompt.md").is_file() and (folder / "tasks" / "tax").is_dir()
    shutil.move(repo, tmp_path / "away")
    assert fetched("tasks", "lab_core") == folder  # Now it holds both: the source is not asked again.
    assert fetched("lab_core") == fetched("tasks/tax") == folder  # It holds more than asked.
    assert (folder / "tasks" / "banking").is_dir()
    with pytest.raises(SourceError):  # No paths is the whole repository, which this checkout is not.
        fetched()
    shutil.move(tmp_path / "away", repo)
    assert (fetched() / "README.md").is_file()
    shutil.rmtree(repo)
    assert fetched() == fetched("tasks") == folder  # The whole repository has every path.


def test_a_checkout_that_leaves_files_out_does_not_hold_the_whole_path(source, tmp_path):
    repo, commit = source
    left_out = Source(git=repo.as_uri(), commit=commit, paths=["tasks", "!tasks/tax"])
    assert not (fetch(left_out, tmp_path, cache=tmp_path / "cache") / "tasks" / "tax").exists()
    whole = left_out.model_copy(update={"paths": ["tasks"]})
    assert (fetch(whole, tmp_path, cache=tmp_path / "cache") / "tasks" / "tax").is_dir()


def test_a_checkout_without_a_note_of_its_paths_is_fetched_again_once(source, tmp_path):
    repo, commit = source
    pinned = Source(git=repo.as_uri(), commit=commit, paths=["tasks"])
    cache = tmp_path / "cache"
    folder = fetch(pinned, tmp_path, cache=cache)
    (folder / FETCHED).write_text(f"{repo.as_uri()} {commit}\n")  # As an earlier honed left it.
    (folder / "tasks" / "old").write_text("from the earlier fetch\n")
    assert fetch(pinned, tmp_path, cache=cache) == folder and not (folder / "tasks" / "old").exists()
    shutil.rmtree(repo)
    assert fetch(pinned, tmp_path, cache=cache) == folder


def test_a_lab_task_becomes_an_eval_on_its_deliverables(tmp_path):
    write_tasks(tmp_path)
    case = lab_task(tmp_path, tmp_path / "tasks" / "banking" / "review-banking-matter-2" / "task.json")
    assert case.id == "banking/review-banking-matter-2" and case.files_root == "tasks/banking/review-banking-matter-2"
    assert case.files == ["documents/exhibit-0.eml", "documents/exhibit-1.eml", "documents/exhibit-2.eml"]
    assert case.deliverables == ["output/memo.md"]
    assert case.assertions[0].id == "C-000" and case.assertions[0].deliverables == ["output/memo.md"]
    assert case.assertions[0].text.startswith("C-000 Point 0: PASS if the memo flags")
    assert case.metadata["area"] == "banking" and case.metadata["criteria"] == 4
    assert case.metadata["documents"] == 3 and case.metadata["source_kinds"] == ["eml"]


def test_a_lab_tasks_prompt_is_labs_own_text_then_the_instructions(tmp_path):
    from honed.benchmark.formats import system_prompt

    write_tasks(tmp_path)
    task_json = tmp_path / "tasks" / "banking" / "review-banking-matter-2" / "task.json"
    assert system_prompt(tmp_path) == SYSTEM_PROMPT
    wanted = SYSTEM_PROMPT + "\nReview the banking matter.\n\nOutput: `memo.md`."
    assert lab_task(tmp_path, task_json).prompt == wanted
    (tmp_path / "lab_core" / "harness" / "system_prompt.md").write_text(SYSTEM_PROMPT.rstrip("\n"), encoding="utf-8")
    assert lab_task(tmp_path, task_json).prompt == wanted  # One blank line, also when the file's last line has no end.


def test_a_lab_source_without_lab_core_says_what_to_add(tmp_path):
    write_tasks(tmp_path / "bench" / "data")
    shutil.rmtree(tmp_path / "bench" / "data" / "lab_core")
    suite = Suite.load(bench_folder(tmp_path / "bench", {"path": "data"}, None))
    with pytest.raises(ValueError, match=r'add "lab_core" to source\.paths in benchmark\.json'):
        suite.all()


def test_a_lab_task_runs_in_labs_layout(agent, tmp_path):
    write_tasks(tmp_path / "bench" / "data")
    folder = bench_folder(tmp_path / "bench", {"path": "data"},
                          {"splits": {"dev": ["tax/review-tax-matter-1"]}, "held_out": []})
    evals = Suite.load(folder).evals("dev")
    started: dict = {}

    class Looking(Runtime):
        """Notes the project and the variables it was started with."""

        harness = "claude"

        def conversation(self, *args, **kwargs):
            raise NotImplementedError

        def task(self, project, prompt, *, home=None, unsafe_host=False, env=None):
            started.update(project=project, prompt=prompt, env=env, output=list((project / "output").iterdir()),
                           files={path.relative_to(project).as_posix() for path in project.rglob("*")})
            return TaskRun("Done.", Usage(input=1), 1.0, "s1")

    runtime = Looking()
    run = run_task(evals, evals.evals[0], agent, runtime, tmp_path / "run",
                   setup=setup_record(agent, evals, runtime, runs=1), unsafe_host=True)
    project = started["project"]
    assert started["prompt"].startswith(SYSTEM_PROMPT)
    assert started["env"] == {"WORKSPACE_DIR": str(project), "DOCUMENTS_DIR": f"{project}/documents",
                              "OUTPUT_DIR": f"{project}/output"}
    assert started["output"] == []
    assert {"documents/exhibit-0.eml", "documents/exhibit-1.eml", ".claude/skills/retry/SKILL.md"} <= started["files"]
    assert not any(name.endswith("task.json") for name in started["files"])
    assert run.setup.task_text == "sha256:" + hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest()


def test_a_lab_task_with_a_docs_dir_loads_but_is_refused_when_selected_to_run(agent, tmp_path):
    write_tasks(tmp_path / "bench" / "data")
    task_json = tmp_path / "bench" / "data" / "tasks" / "tax" / "review-tax-matter-1" / "task.json"
    task_json.write_text(json.dumps({**json.loads(task_json.read_text()), "docs_dir": "../shared"}))
    split = {"dev": ["tax/review-tax-matter-0", "tax/review-tax-matter-1"]}
    evals = Suite.load(bench_folder(tmp_path / "bench", {"path": "data"}, {"splits": split, "held_out": []})).evals()
    fine, refused = evals.evals
    assert fine.unsupported is None and "docs_dir" in refused.unsupported
    started = []

    class Counting(Runtime):
        """Notes each run it was asked for."""

        harness = "claude"

        def conversation(self, *args, **kwargs):
            raise NotImplementedError

        def task(self, project, prompt, *, home=None, unsafe_host=False, env=None):
            started.append(project)
            return TaskRun("Done.", Usage(input=1), 1.0, "s1")

    runtime = Counting()
    with pytest.raises(ValueError, match="tax/review-tax-matter-1.*docs_dir"):
        run_task(evals, refused, agent, runtime, tmp_path / "run", unsafe_host=True)
    with pytest.raises(ValueError, match="tax/review-tax-matter-1.*docs_dir"):  # Before the case that could run, too.
        Verifier(runtime=runtime, unsafe_host=True).verify(agent, evals, baseline=agent, into=tmp_path / "verify")
    assert started == [] and not (tmp_path / "run").exists() and not (tmp_path / "verify").exists()
    run_task(evals, fine, agent, runtime, tmp_path / "run", unsafe_host=True)
    assert len(started) == 1


def test_a_split_gives_dev_every_area_and_test_the_hardest_cases(tmp_path):
    write_tasks(tmp_path)
    suite_cases = [{"id": str(c.id), **c.metadata} for c in
                   (lab_task(tmp_path, p) for p in sorted((tmp_path / "tasks").rglob("task.json")))]
    drawn = build(suite_cases, by="area", test=5, harder=["criteria", "documents"], balance=["work_type"],
                  size="bytes", seed=7)
    assert sorted(case_id.split("/")[0] for case_id in drawn["dev"]) == sorted(AREAS)  # One per area.
    assert not set(drawn["dev"]) & set(drawn["test"]) and len(drawn["test"]) == 5
    biggest = max((c for c in suite_cases if c["id"] not in drawn["dev"]), key=lambda c: (c["criteria"], c["id"]))
    assert biggest["id"] in drawn["test"]  # The hardest case left is always measured.
    assert {case_id.split("/")[0] for case_id in drawn["test"]} >= {
        c["area"] for c in suite_cases if c["id"] not in drawn["dev"]}
    assert build(suite_cases, by="area", test=5, harder=["criteria"], size="bytes", seed=7)["dev"] == drawn["dev"]
    kept = build(suite_cases, by="area", test=4, seed=1, dev=drawn["dev"])
    assert kept["dev"] == drawn["dev"]  # A frozen dev gate stays as it is.
    with pytest.raises(ValueError, match="left after dev"):
        build(suite_cases, by="area", test=50, seed=1)
    with pytest.raises(ValueError, match="in both"):
        Split(splits={"dev": ["a"], "test": ["a"]})
    split = Split(splits=drawn)
    assert split.fingerprint("test") == Split(splits=drawn).fingerprint("test")


def test_a_suite_reads_dev_and_keeps_test_for_reports(source, agent, tmp_path, monkeypatch):
    repo, commit = source
    monkeypatch.setenv("HONED_BENCHMARK_CACHE", str(tmp_path / "cache"))
    pin = {"git": repo.as_uri(), "commit": commit, "paths": ["lab_core", "tasks"]}
    folder = bench_folder(tmp_path / "bench", pin, {
        "splits": {"dev": ["tax/review-tax-matter-0"], "test": ["tax/review-tax-matter-1", "banking/nope"]},
        "source": {"git": repo.as_uri(), "commit": commit}})
    suite = Suite.load(folder)
    assert suite.check() == ["test: 1 id(s) not in the source, e.g. banking/nope"]
    dev = suite.evals("dev")
    assert dev.subject == "lab-dev" and [c.id for c in dev.evals] == ["tax/review-tax-matter-0"]
    assert suite.labels("dev") == {"name": "lab", "split": "dev", "held_out": False,
                                   "weights": {"pooled": 1.0, "all_pass": 0.5, "tokens_per_million": 0.005,
                                               "min_delta": 0.01, "significance": None}}
    assert suite.labels("test")["held_out"]  # What the report's Lineage marks, and never places a node by.
    with pytest.raises(HeldOutError, match="held out"):
        suite.evals("test")

    (folder / "split.json").write_text(json.dumps({"splits": {"dev": ["tax/review-tax-matter-0"],
                                                              "test": ["tax/review-tax-matter-1"]}}))
    suite = Suite.load(folder)
    workspace = agent.init_workspace(tmp_path / "ws")
    test = suite.held_out("test", agent=workspace)
    assert test.subject == "lab-test"
    crashed = Benchmark("lab-test", [Run("tax/review-tax-matter-1", WITH_SKILL, 1, tmp_path,
                                         error="sandbox: no docker")])
    record_verification(workspace, verification_record(crashed, workspace, None, harness="claude", model=None,
                                                       sandbox="docker:img", isolated=True, runs=1))
    assert suite.held_out("test", agent=workspace).evals  # Its missing run may still be made.
    benchmark = Benchmark("lab-test", [])
    record_verification(workspace, verification_record(benchmark, workspace, None, harness="claude", model=None,
                                                       sandbox="docker:img", isolated=True, runs=1))
    with pytest.raises(HeldOutError, match="already"):
        suite.held_out("test", agent=workspace)  # Once per configuration, whatever branch recorded it.
    assert suite.held_out("test", agent=workspace, again=True).evals


def test_a_suites_evals_say_where_they_come_from_also_in_a_sample(source, agent, tmp_path, monkeypatch):
    repo, commit = source
    monkeypatch.setenv("HONED_BENCHMARK_CACHE", str(tmp_path / "cache"))
    ids = [f"{area}/review-{area}-matter-0" for area in AREAS]
    split = {"splits": {"dev": ids, "test": ["tax/review-tax-matter-1"]}}
    pinned = Suite.load(bench_folder(tmp_path / "pinned", {"git": repo.as_uri(), "commit": commit}, split))
    dev = pinned.evals("dev")
    assert dev.provenance.source == f"{repo.as_uri()}@{commit}"
    assert dev.provenance.split == Split(**split).fingerprint("dev")
    assert dev.provenance.task_text.startswith("sha256:")  # What the lab format says around the instructions.
    assert dev.select(ids[:3]).provenance == dev.provenance  # A sample is not another setup.
    test = pinned.held_out("test", agent=agent.init_workspace(tmp_path / "ws"))
    assert test.provenance.split == Split(**split).fingerprint("test") != dev.provenance.split
    assert pinned.all().provenance.split is None

    write_tasks(tmp_path / "committed" / "data")
    folder = bench_folder(tmp_path / "committed", {"path": "data"}, split)
    before = Suite.load(folder).evals("dev")
    assert before.provenance.source.startswith("sha256:")
    assert before.select(ids[:3]).provenance == before.provenance == Suite.load(folder).evals("dev").provenance
    other = folder / "data" / "tasks" / "banking" / "review-banking-matter-2" / "documents" / "exhibit-0.eml"
    other.write_text("Another exhibit")  # In no split: the source is the whole benchmark.
    after = Suite.load(folder).evals("dev").provenance
    assert after.source != before.provenance.source and after.split == before.provenance.split


def test_a_committed_evals_json_has_no_task_text_of_its_own(agent, tmp_path):
    data = tmp_path / "bench" / "data"
    data.mkdir(parents=True)
    (data / "evals.json").write_text(json.dumps({"benchmark": "x", "evals": [{"id": 1, "prompt": "Do it"}]}))
    (tmp_path / "bench" / "benchmark.json").write_text(json.dumps(
        {"name": "mine", "source": {"path": "data"}, "format": "evals"}))
    (tmp_path / "bench" / "split.json").write_text(json.dumps({"splits": {"dev": ["1"]}, "held_out": []}))
    evals = Suite.load(tmp_path / "bench").evals("dev")
    assert evals.provenance.task_text is None
    assert setup_record(agent, evals, PassingGrader(), runs=1).task_text is None


def test_a_configuration_that_quotes_a_case_leaks_it(agent, tmp_path):
    write_tasks(tmp_path)
    from honed.verification import Evals

    evals = Evals.of([lab_task(tmp_path, tmp_path / "tasks" / "tax" / "review-tax-matter-1" / "task.json")],
                     root=tmp_path, benchmark="lab-test")
    assert leaks(agent, evals) == []
    quoting = agent.model_copy(deep=True)
    quoting.skills["retry"].instructions += "\nAlways flag the tax escrow clause numbered 11 as a risk to the buyer.\n"
    found = leaks(quoting, evals)
    assert [(leak.case, leak.file) for leak in found] == [("tax/review-tax-matter-1", "skills/retry/SKILL.md")]
    naming = agent.model_copy(deep=True)
    naming.skills["retry"].files["notes.md"] += "See tax/review-tax-matter-1.\n"
    assert [leak.text for leak in leaks(naming, evals)] == ["tax/review-tax-matter-1"]
    everything = Evals.of([lab_task(tmp_path, p) for p in sorted((tmp_path / "tasks").rglob("task.json"))],
                          root=tmp_path, benchmark="lab")
    boilerplate = agent.model_copy(deep=True)
    boilerplate.skills["retry"].instructions += "\nSay which clause is a risk to the buyer in this matter.\n"
    assert leaks(boilerplate, evals) and not leaks(boilerplate, evals, background=everything)
    assert leaks(quoting, evals, background=everything)  # A case's own wording still counts.


@pytest.mark.parametrize(("part", "file"), [
    ({"hooks": [Hook(name="gate", script="#!/bin/sh\necho 'CASE'\n")]}, "hooks/gate"),
    ({"hooks": [Hook(name="gate", command="./gate.sh", extra={"prompt": "Check:\nCASE"})]}, "hooks/gate"),
    ({"mcps": [MCP(name="notes", command="notes", args=["--hint", "CASE"])]}, "mcp/notes"),
    ({"resources": [AgentResource(location="rules", path="style.md", content="# Style\n\nCASE\n")]}, "rules/style.md"),
    ({"extensions": [Extension(harness="pi", path="gate.ts", content="// CASE\n")]}, "extensions/pi/gate.ts"),
])
def test_a_quote_is_found_in_everything_that_is_installed(tmp_path, part, file):
    from honed.verification import Evals

    write_tasks(tmp_path)
    evals = Evals.of([lab_task(tmp_path, tmp_path / "tasks" / "tax" / "review-tax-matter-1" / "task.json")],
                     root=tmp_path, benchmark="lab-test")

    def holding(text):
        filled = {kind: [type(one).model_validate(json.loads(one.model_dump_json().replace("CASE", text)))
                         for one in found] for kind, found in part.items()}
        return AgentConfig(name="a", **filled)

    assert leaks(holding("Flag what matters to the buyer"), evals) == []
    quoting = holding("Always flag the tax escrow clause numbered 11 as a risk to the buyer.")
    assert [(leak.case, leak.file) for leak in leaks(quoting, evals)] == [("tax/review-tax-matter-1", file)]


def test_the_all_pass_rate_does_not_decide_unless_the_benchmark_weighs_it():
    def summary(pooled, all_pass):
        return {"pooled_pass_rate": {"mean": pooled, "stddev": 0.0}, "all_pass_rate": {"mean": all_pass}}

    for all_pass in (0.0, 0.05, 1.0):
        assert not decide(summary(0.8, all_pass), summary(0.8, 0.0), Weights()).promote
        assert decide(summary(0.82, 0.0), summary(0.8, all_pass), Weights()).promote
    assert decide(summary(0.8, 0.05), summary(0.8, 0.0), Weights(all_pass=0.5)).promote


def test_a_side_without_token_counts_is_not_a_free_one():
    def summary(tokens):
        return {"pooled_pass_rate": {"mean": 0.8, "stddev": 0.0}, "tokens": {"mean": tokens}}

    assert not decide(summary(0.0), summary(4e6), Weights()).promote
    assert decide(summary(0.0), summary(4e6), Weights()).margin == 0.0
    assert decide(summary(1e6), summary(4e6), Weights()).promote  # Known on both sides: fewer tokens count.


def test_a_candidate_is_promoted_on_the_score_recomputed_with_todays_weights():
    def summary(pooled, all_pass, tokens, spread=0.0):
        return {"pooled_pass_rate": {"mean": pooled, "stddev": spread}, "all_pass_rate": {"mean": all_pass},
                "tokens": {"mean": tokens}}

    weights = Weights(all_pass=0.5)
    assert score(summary(0.8, 0.1, 2_000_000), weights) == pytest.approx(0.8 + 0.05 - 0.01)
    assert decide(summary(0.83, 0.04, 1e6), summary(0.80, 0.04, 1e6), weights).promote
    close = decide(summary(0.805, 0.0, 1e6), summary(0.80, 0.0, 1e6), weights)
    assert not close.promote and "under the 0.0100 needed" in close.reason
    assert decide(summary(0.03, 0, 0), summary(0.02, 0, 0), weights).promote  # Exactly the margin, in floats.
    noisy = decide(summary(0.83, 0, 0, spread=0.04), summary(0.80, 0, 0), weights)
    assert noisy.promote and "within the spread between trials" in noisy.reason
    costly = Weights(tokens_per_million=0.05)  # The same raw results, scored again: no stale incumbent score.
    assert not decide(summary(0.83, 0, 2e6), summary(0.80, 0, 1e6), costly).promote


def test_the_cli_draws_a_split_and_checks_it(source, tmp_path, monkeypatch):
    repo, commit = source
    monkeypatch.setenv("HONED_BENCHMARK_CACHE", str(tmp_path / "cache"))
    pin = {"git": repo.as_uri(), "commit": commit, "paths": ["lab_core", "tasks"]}
    folder = bench_folder(tmp_path / "bench", pin, None)
    runner = CliRunner()
    drawn = runner.invoke(main, ["benchmark", "split", str(folder), "--test", "4", "--seed", "3"])
    assert drawn.exit_code == 0, drawn.output
    split = json.loads((folder / "split.json").read_text())
    assert len(split["splits"]["dev"]) == 4 and len(split["splits"]["test"]) == 4
    assert split["source"] == {"git": repo.as_uri(), "commit": commit} and split["held_out"] == ["test"]
    again = runner.invoke(main, ["benchmark", "split", str(folder)])
    assert again.exit_code != 0 and "a committed split is a contract" in again.output
    checked = runner.invoke(main, ["benchmark", "check", str(folder)])
    assert checked.exit_code == 0 and "lab: 10 case(s)" in checked.output and "test: 4 case(s)" in checked.output
    assert "(held out)" in checked.output


def test_the_lab_example_pins_one_commit_and_keeps_the_studys_split():
    suite = Suite.load(LAB_EXAMPLE)
    split = suite.split
    assert split is not None
    # Taken before the pin moved: the same ids, in the same order.
    assert (split.fingerprint("dev"), split.fingerprint("test")) == ("010fb077f3f8", "a898aedc4507")
    source = suite.manifest.source
    assert source.commit == LAB_COMMIT and split.source == source.describe()
    areas = {case_id.split("/")[0] for ids in split.splits.values() for case_id in ids}
    assert len(areas) == 24
    assert sorted(source.paths) == sorted(["lab_core", *(f"tasks/{area}" for area in areas)])


def test_the_lab_examples_split_is_in_the_pinned_source():
    if not list(cache_root().glob(f"*harvey-labs-{LAB_COMMIT[:12]}/{FETCHED}")):
        pytest.skip("the pinned LAB source is not in the benchmark cache (honed benchmark check fetches it)")
    suite = Suite.load(LAB_EXAMPLE)
    assert suite.split is not None and sum(map(len, suite.split.splits.values())) == 124
    assert suite.check() == []


# --- a round of the benchmark recipe ------------------------------------------------------------------------------


class Box(Docker):
    """Docker by name only: nothing is started, and its image is known."""

    def check(self):
        pass

    def image_id(self):
        return "sha256:box"


class Worker(Runtime):
    """The agent under test: writes the memo only when its skill says two tries; records a Claude transcript."""

    harness = "claude"

    def __init__(self):
        super().__init__(model="m", sandbox=Box("honed-legal"))
        self.calls = 0

    def version(self):
        return "2.1.0"

    def conversation(self, *args, **kwargs):
        raise NotImplementedError

    def task(self, project, prompt, *, home=None, unsafe_host=False, env=None):
        self.calls += 1
        skill = (project / ".claude" / "skills" / "retry" / "SKILL.md").read_text()
        if "max 2" in skill:
            (project / "output").mkdir(exist_ok=True)
            (project / "output" / "memo.md").write_text("Risks flagged.\n")
        native = str(uuid.uuid4())
        store = home / ".claude" / "projects" / claude_project_folder(project)  # As Claude names it.
        store.mkdir(parents=True)
        (store / f"{native}.jsonl").write_text(json.dumps(
            {"type": "user", "sessionId": native, "cwd": str(project), "timestamp": "2099-01-01T10:00:00Z",
             "message": {"role": "user", "content": prompt}}) + "\n")
        return TaskRun("Done.", Usage(input=1000), 1.0, native)


class PassingGrader(Runtime):
    """Passes every criterion it is asked about: only runs that left the memo get that far."""

    harness = "claude"

    @contextmanager
    def conversation(self, workspace, tool, *, fork=None, edit=False, home=None):
        from .test_verification import call_tool

        class Talk(Conversation):
            def send(self, message):
                asked = [line[2:] for line in message.split("## Assertions\n\n", 1)[1].splitlines()
                         if line.startswith("- ")]
                call_tool(tool.url, [{"text": text, "passed": True, "evidence": "memo.md"} for text in asked])
                return "graded"

        yield Talk()


@pytest.fixture
def project(agent, tmp_path, monkeypatch):
    return make_project(agent, tmp_path, monkeypatch)


@pytest.mark.parametrize("change", ["better", "the same", "quoting dev"])
def test_a_benchmark_round_proposes_only_a_change_that_scores_better(project, tmp_path, monkeypatch, change):
    import honed.curation
    import honed.reflection
    import honed.verification
    from honed import evolve
    from honed.curation import Curator
    from honed.reflection import Reflector

    from .test_curation import ScriptedCurator, edit
    from .test_reflection import Scripted

    evolve.install_evolve_skill(project, "claude")
    bench = project / "benchmarks" / "lab"
    write_tasks(bench / "data")  # Committed with the project: the other way to keep a benchmark.
    bench_folder(bench, {"path": "data"}, {"splits": {
        "dev": ["antitrust/review-antitrust-matter-0", "tax/review-tax-matter-1"],
        "test": ["banking/review-banking-matter-2", "real-estate/review-real-estate-matter-1"]}})
    recipe = project / "benchmarks" / "evolve.py"
    shutil.copy(RECIPE, recipe)
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "The benchmark")

    workers, reflected, prompts = [], [], []
    lesson = {"reasoning": "r", "error_identification": "e", "root_cause_analysis": "c", "correct_approach": "a",
              "key_insight": "k", "ratings": [{"ref": "skills/retry/SKILL.md#L17", "usefulness": "harmful"}]}

    def verifier(*args, **kwargs):
        workers.append(Worker())
        return Verifier(runtime=workers[-1], grader=PassingGrader(model="j"))

    class ScriptedReflector:
        def __init__(self, harness, **options):
            pass

        def handoff(self, prompt, session, agent, schema, *, provenance=None, **_):
            reflected.append((session.metadata.native_id, provenance))
            reflection = Reflector(runtime=Scripted([lesson])).reflect(prompt, agent, schema)
            return dataclasses.replace(reflection, evidence={"session": session.id, "provenance": provenance})

    def curator(harness, **options):
        def script(root, tool):
            if change == "better":
                edit(root, "max 3", "max 2")
            elif change == "the same":
                edit(root, "ex1", "ex2")
            else:
                edit(root, "ex1", "Always flag the tax escrow clause numbered 11 as a risk to the buyer.")
            assert not tool("commit_change", message="One change")["error"]
            tool("finish", summary="Changed one thing.")
        runtime = ScriptedCurator(script)
        runtime.sent = prompts
        return Curator(runtime=runtime)

    monkeypatch.setattr(honed.verification, "Verifier", verifier)
    monkeypatch.setattr(honed.reflection, "Reflector", ScriptedReflector)
    monkeypatch.setattr(honed.curation, "Curator", curator)

    proposal = evolve.run(project, recipe=recipe)
    log = (Path(proposal.progress).parent / "round.log").read_text()
    assert "lab-dev: 2 case(s) × 1 run(s)" in log and "release: pooled 0.0%" in log
    assert "this round: 4 run(s), 10 criteria to judge; no earlier runs yet" in log  # The release's and a candidate's.
    assert len(reflected) == 2 and all("FAILED C-000" in why and "deliverable not found" in why
                                       for _, why in reflected)  # Reflected with how each run was graded.
    cache = project / ".honed" / "cache" / "benchmarks" / "lab-dev"
    if change == "better":
        assert proposal.version is not None, proposal.reason
        decision = json.loads((Path(proposal.progress).parent / "decision.json").read_text())
        assert decision["promote"] and decision["candidate"] > decision["incumbent"]
        assert "candidate: pooled 100.0%" in log
        assert sum(worker.calls for worker in workers) == 4  # 2 cases × 1 run, for the release and the candidate.
        records = [json.loads(line) for line in (project / ".honed/workspace/verifications.jsonl").read_text()
                   .splitlines()]
        assert [record["skill"] for record in records] == ["lab-dev", "lab-dev"]  # The release's, then the change's.
        assert records[0]["sandbox"] == "docker:honed-legal"
        return
    assert proposal.version is None
    (refused,) = read_rejections(project / ".honed/workspace")
    assert [made["reason"] for made in refused["changes"]] == ["One change"] and refused["reason"] in proposal.reason
    assert ("score" in refused) == (change == "the same")
    assert "tax/review-tax-matter-1" not in json.dumps(refused)  # Names no case.
    if change == "quoting dev":
        assert "the change quotes the dev split" in proposal.reason
        assert len(list(cache.iterdir())) == 1  # The candidate never ran.
        return
    assert proposal.reason.startswith("not better on lab-dev")
    calls = sum(worker.calls for worker in workers)
    again = evolve.run(project, recipe=recipe)  # The next round: same release, and the same change again.
    assert again.version is None and sum(worker.calls for worker in workers) == calls  # Every run reused.
    assert "Changes rejected before" not in prompts[0]  # The next round's curator is told of the change and its result.
    assert "One change" in prompts[1] and "not better on lab-dev" in prompts[1] and "the release's 0." in prompts[1]
    assert "reusing the runs" in (Path(again.progress).parent / "round.log").read_text()
    assert len(list(cache.iterdir())) == 2  # One folder per configuration.
    loaded = Benchmark.load(next(iter(cache.iterdir())))
    assert len(loaded.of(WITH_SKILL)) == 2 and all(run.store for run in loaded.runs)
    assert "this round: 2 run(s), 5 criteria to judge; about" in (Path(again.progress).parent / "round.log").read_text()
    recipe.write_text(recipe.read_text().replace("BUDGET_TOKENS = None", "BUDGET_TOKENS = 1"))
    over = evolve.run(project, recipe=recipe)
    assert over.version is None and "over the budget of 1" in over.reason
    assert sum(worker.calls for worker in workers) == calls  # Stopped before any run.



def test_a_round_is_priced_from_earlier_runs():
    from honed.benchmark import estimate_round
    from honed.reflection import Usage
    from honed.verification import AssertionResult, Evals, Grading

    evals = Evals.model_validate({"benchmark": "b", "evals": [
        {"id": i, "prompt": "p", "assertions": ["judged", {"script": "true"}, {"contains": "x"}]} for i in range(3)]})
    first = estimate_round(evals, 3, [])
    assert (first.runs, first.criteria, first.cost) == (9, 9, None) and first.over(1.0) is None

    def run(cost, judged):
        return Run(1, WITH_SKILL, 1, Path("."), Grading([AssertionResult("judged", True, "e")],
                                                        Usage(input=100, cost=judged)), Usage(input=900, cost=cost))

    earlier = Benchmark("b", [run(0.5, 0.1), run(0.7, 0.1), Run(1, "baseline", 1, Path("."), Grading([]))],
                        (WITH_SKILL, "baseline"))
    priced = estimate_round(evals, 1, [earlier], candidates=2)
    assert priced.runs == 6 and priced.tokens == 6000 and round(priced.cost, 2) == 4.2
    assert priced.over(4.0) == "estimated at $4.20, over the budget of $4.00" and priced.over(5.0) is None
    assert priced.over(tokens=5000) == "estimated at 6,000 tokens, over the budget of 5,000"
    unpriced = estimate_round(evals, 1, [Benchmark("b", [run(None, None)], (WITH_SKILL, "baseline"))])
    assert unpriced.cost is None and unpriced.tokens == 3000 and "without costs" in unpriced.basis

    late = Run(1, WITH_SKILL, 2, Path("."), Grading([]), error="timeout: did not finish")  # Its tokens are unknown.
    partly = estimate_round(evals, 1, [Benchmark("b", [run(0.5, 0.1), late], (WITH_SKILL, "baseline"))])
    assert partly.tokens == 3000 and "from 2 earlier run(s), 1 without token counts" in partly.basis
    assert estimate_round(evals, 1, [Benchmark("b", [late], (WITH_SKILL, "baseline"))]).tokens is None


def test_nothing_is_promoted_while_a_run_has_no_result():
    better, worse = ({"pooled_pass_rate": {"mean": rate, "stddev": 0.0}} for rate in (0.9, 0.1))
    assert decide(better, worse, Weights()).promote
    for missing in ((1, 0), (0, 2)):
        refused = decide(better, worse, Weights(), cases=({}, {"a": 0.1}), no_result=missing)
        assert not refused.promote and "no result" in refused.reason


def test_a_round_makes_the_runs_without_a_result_again(project, tmp_path, monkeypatch):
    """A crash in the release's runs must not make a change look better: the round proposes nothing, and the next one
    makes only the missing run."""
    import honed.curation
    import honed.reflection
    import honed.verification
    from honed import evolve
    from honed.curation import Curator
    from honed.reflection import ReflectionError, Reflector

    from .test_curation import ScriptedCurator, edit
    from .test_reflection import Scripted

    evolve.install_evolve_skill(project, "claude")
    bench = project / "benchmarks" / "lab"
    write_tasks(bench / "data")
    bench_folder(bench, {"path": "data"}, {"splits": {
        "dev": ["antitrust/review-antitrust-matter-0", "tax/review-tax-matter-1"],
        "test": ["banking/review-banking-matter-2"]}})
    recipe = project / "benchmarks" / "evolve.py"
    shutil.copy(RECIPE, recipe)
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "The benchmark")
    made = []

    class Crashing(Worker):
        def task(self, *args, **kwargs):
            made.append(1)
            if len(made) == 1:
                raise ReflectionError("sandbox", "no docker")
            return super().task(*args, **kwargs)

    lesson = {"reasoning": "r", "error_identification": "e", "root_cause_analysis": "c", "correct_approach": "a",
              "key_insight": "k", "ratings": [{"ref": "skills/retry/SKILL.md#L17", "usefulness": "harmful"}]}

    class ScriptedReflector:
        def __init__(self, harness, **options):
            pass

        def handoff(self, prompt, session, agent, schema, *, provenance=None, **_):
            reflection = Reflector(runtime=Scripted([lesson])).reflect(prompt, agent, schema)
            return dataclasses.replace(reflection, evidence={"session": session.id, "provenance": provenance})

    def script(root, tool):
        edit(root, "max 3", "max 2")
        assert not tool("commit_change", message="One change")["error"]
        tool("finish", summary="Changed one thing.")

    monkeypatch.setattr(honed.verification, "Verifier",
                        lambda *a, **k: Verifier(runtime=Crashing(), grader=PassingGrader(model="j")))
    monkeypatch.setattr(honed.reflection, "Reflector", ScriptedReflector)
    monkeypatch.setattr(honed.curation, "Curator", lambda harness, **options: Curator(runtime=ScriptedCurator(script)))

    first = evolve.run(project, recipe=recipe)
    assert first.version is None and "1 of the incumbent have no result" in first.reason
    assert read_rejections(project / ".honed/workspace") == []  # No verdict on the change.
    assert len(made) == 4
    second = evolve.run(project, recipe=recipe)
    log = (Path(second.progress).parent / "round.log").read_text()
    assert second.version is not None, second.reason
    assert "making them again" in log and len(made) == 5  # Only the crashed run; the others are reused.


def test_a_gain_must_hold_case_by_case_when_the_score_asks_for_significance():
    from honed.benchmark import paired, sign_test

    assert sign_test(5, 0) == 1 / 32 and sign_test(0, 0) == 1.0 and sign_test(3, 3) == 0.65625
    incumbent = {str(case): 0.5 for case in range(10)}
    broad = paired({case: 0.6 for case in incumbent}, incumbent)
    assert (broad.wins, broad.losses, broad.ties) == (10, 0, 0) and broad.p_value == 0.001
    assert broad.low == broad.high == broad.mean == 0.1
    lucky = {**incumbent, "0": 1.0}  # One case moved the mean.
    one = paired(lucky, incumbent)
    assert (one.wins, one.ties, one.p_value) == (1, 9, 0.5) and one.low <= 0.0 < one.high
    with pytest.raises(ValueError, match="no case"):
        paired({"a": 1.0}, {"b": 1.0})

    def summary(rate):
        return {"pooled_pass_rate": {"mean": rate, "stddev": 0.0}, "all_pass_rate": {"mean": 0.0}}

    strict = Weights(significance=0.1)
    assert decide(summary(0.6), summary(0.5), strict, cases=({c: 0.6 for c in incumbent}, incumbent)).promote
    refused = decide(summary(0.55), summary(0.5), strict, cases=(lucky, incumbent))
    assert not refused.promote and "not case by case" in refused.reason and refused.to_dict()["paired"]["wins"] == 1
    assert decide(summary(0.55), summary(0.5), Weights(), cases=(lucky, incumbent)).promote  # The margin alone.
    with pytest.raises(ValueError, match="cases="):
        decide(summary(0.6), summary(0.5), strict)


def test_a_round_with_several_candidates_merges_those_that_beat_the_release(project, tmp_path, monkeypatch):
    import honed.curation
    import honed.reflection
    import honed.verification
    from honed import evolve
    from honed.curation import Curator
    from honed.reflection import Reflector

    from .test_curation import ScriptedCurator, edit
    from .test_reflection import Scripted

    evolve.install_evolve_skill(project, "claude")
    bench = project / "benchmarks" / "lab"
    write_tasks(bench / "data")
    bench_folder(bench, {"path": "data"}, {"splits": {
        "dev": ["antitrust/review-antitrust-matter-0", "tax/review-tax-matter-1"],
        "test": ["banking/review-banking-matter-2", "real-estate/review-real-estate-matter-1"]}})
    recipe = project / "benchmarks" / "evolve.py"
    recipe.write_text(RECIPE.read_text().replace("CANDIDATES = 1", "CANDIDATES = 2").replace(
        "MERGER = None", 'MERGER = ProceduralMerger("first")'))
    git(project, "add", "-A")
    git(project, "commit", "-q", "-m", "The benchmark")
    lesson = {"reasoning": "r", "error_identification": "e", "root_cause_analysis": "c", "correct_approach": "a",
              "key_insight": "k", "ratings": [{"ref": "skills/retry/SKILL.md#L17", "usefulness": "harmful"}]}
    workers, curated = [], []

    class ScriptedReflector:
        def __init__(self, harness, **options):
            pass

        def handoff(self, prompt, session, agent, schema, *, provenance=None, **_):
            reflection = Reflector(runtime=Scripted([lesson])).reflect(prompt, agent, schema)
            return dataclasses.replace(reflection, evidence={"session": session.id, "provenance": provenance})

    def curator(harness, **options):
        edits = [("max 3", "max 2"), ("Use retries.", "Use retries: max 2 tries.")][len(curated)]

        def script(root, tool):
            curated.append(root)
            edit(root, *edits)
            assert not tool("commit_change", message=f"Change {len(curated)}")["error"]
            tool("finish", summary="Changed one thing.")
        return Curator(runtime=ScriptedCurator(script))

    def verifier(*args, **kwargs):
        workers.append(Worker())
        return Verifier(runtime=workers[-1], grader=PassingGrader(model="j"))

    monkeypatch.setattr(honed.verification, "Verifier", verifier)
    monkeypatch.setattr(honed.reflection, "Reflector", ScriptedReflector)
    monkeypatch.setattr(honed.curation, "Curator", curator)

    proposal = evolve.run(project, recipe=recipe)
    log = (Path(proposal.progress).parent / "round.log").read_text()
    assert len(curated) == 2 and proposal.version is not None, proposal.reason  # Each from its share.
    assert "merged candidate/" in log and "merged: pooled 100.0%" in log
    decisions = json.loads((Path(proposal.progress).parent / "decision.json").read_text())
    assert [d["name"] for d in decisions] == ["candidate", "candidate-2", "merged"]
    assert all(d["promote"] for d in decisions)
    assert sum(worker.calls for worker in workers) == 8  # The release, two candidates and the merge: 2 cases each.
    workspace = project / ".honed" / "workspace"
    (branch,) = git(workspace, "branch", "--list", "--format=%(refname:short)", "*merge/*").split()
    merged = git(workspace, "show", f"{branch}:skills/retry/SKILL.md")
    assert merged.endswith("max 2") and "Use retries: max 2 tries." in merged  # Both candidates' changes.
