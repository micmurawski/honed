"""The report page's script, run in Node against a minimal DOM: every view renders, selection and toggles work."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from honed.curation import Merger
from honed.resources import AgentConfig, CategoricalScale
from honed.resources.evolution import evolution
from honed.resources.report import render_report, write_report

from .test_curation import ScriptedCurator, edit

NODE = shutil.which("node")
HARNESS = Path(__file__).with_name("report_page.js")


@pytest.mark.skipif(NODE is None, reason="needs Node.js to run the page's script")
def test_the_page_renders_every_view(candidates, tmp_path):
    def merger(root, tool):
        edit(root, "max 3", "max 2")
        assert not tool("commit_change", message="Combine the limits")["error"]
        tool("finish", summary="Combined.")

    idle = AgentConfig.from_workspace(candidates.workspace.workspace).to_worktree(tmp_path / "idle")  # Changed nothing.
    Merger(runtime=ScriptedCurator(merger)).merge("Merge.", [candidates.one, candidates.two, idle]).agent.release()
    page = write_report(candidates.workspace.workspace, tmp_path / "report.html")
    result = json.loads(subprocess.run([NODE, str(HARNESS), str(page)], check=True, capture_output=True,
                                       text=True, timeout=60).stdout)

    assert result["graphRows"] >= 4  # Two candidates' commits, the merger's, the release, the base.
    assert result["mergedFromEdges"] == 3 and result["idleRows"] == 1  # The idle candidate still shows.
    assert result["gridCells"] > 0 and result["changeCommits"] > 0 and result["sectionVersions"] >= 3
    assert result["selected"] and result["detail"] > 0
    assert result["documentLines"] > 0  # File texts resolve from the dataset's shared table.
    assert result["theme"] == "light"  # Dark by default here; one click switches.
    assert result["graphRowsWithBookkeeping"] > result["graphRows"]
    assert result["usageEmpty"] and not result["tokensStat"]  # Scripted runs report no usage.
    charts = result["charts"]  # The opened section's chart, in each view; the last one chosen is remembered.
    assert all(view["pressed"] for view in charts.values()) and result["chartStored"] == "score"
    assert charts["rounds"]["bars"] > 0 and charts["versions"]["bars"] > 0 and charts["score"]["dots"] > 0


@pytest.mark.skipif(NODE is None, reason="needs Node.js to run the page's script")
def test_the_charts_draw_any_scale_in_its_own_colours(candidates, tmp_path):
    importance = CategoricalScale(
        "importance", ["meaningless", "significant", "important", "very important", "critical"],
        values={"meaningless": 0, "significant": 1, "important": 2, "very important": 3, "critical": 4},
        colors={"critical": "#c0392b"})
    renamed = {"harmful": "meaningless", "neutral": "important", "helpful": "critical"}
    dataset = evolution(candidates.workspace.workspace, scales=[importance])
    for rating in dataset["ratings"]:  # The fixture's usefulness ratings, read as importance.
        rating["scale"], rating["value"] = "importance", renamed[rating["value"]]
    for revisions in dataset["cells"].values():
        for cell in revisions.values():
            counts = cell["ratings"].pop("usefulness", {})
            cell["ratings"]["importance"] = {renamed[value]: n for value, n in counts.items()}
    dataset["scales"] = [scale for scale in dataset["scales"] if scale["name"] == "importance"]
    assert dataset["scales"][0]["values"]["critical"] == 4 and dataset["scales"][0]["colors"] == {"critical": "#c0392b"}
    page = tmp_path / "report.html"
    page.write_text(render_report(dataset), encoding="utf-8")
    result = json.loads(subprocess.run([NODE, str(HARNESS), str(page)], check=True, capture_output=True,
                                       text=True, timeout=60).stdout)

    chart = result["scoreChart"]
    assert result["charts"]["score"]["dots"] > 0 and "#c0392b" in chart  # Its own colour, in the legend and dots.
    assert ">0.5</span>" in chart and ">-1</span>" not in chart  # A sequential scale's score runs from 0 to 1.


@pytest.mark.skipif(NODE is None, reason="needs Node.js to run the page's script")
def test_the_usage_view_sums_agent_runs(candidates, tmp_path):
    dataset = evolution(candidates.workspace.workspace)
    run = dataset["graph"]["runs"][0]
    dataset["usage"] = [
        {"kind": "reflection", "id": "reflection_aaaa1111", "at": "2026-10-01T10:00:00+00:00", "revision": "r",
         "harness": "claude", "model": "opus", "run": run["id"],
         "usage": {"input": 1200, "output": 300, "cache_read": 40000, "cache_write": 0, "reasoning": 0, "cost": 0.5}},
        {"kind": "curation", "id": "curation_bbbb2222", "at": "2026-10-01T11:00:00+00:00", "revision": "r",
         "harness": "codex", "model": None, "run": None,
         "usage": {"input": 800, "output": 700, "cache_read": 0, "cache_write": 0, "reasoning": 100}},
    ]
    page = tmp_path / "report.html"
    page.write_text(render_report(dataset), encoding="utf-8")
    result = json.loads(subprocess.run([NODE, str(HARNESS), str(page)], check=True, capture_output=True,
                                       text=True, timeout=60).stdout)

    assert result["tokensStat"] and not result["usageEmpty"]
    usage = result["usage"]
    assert "By kind" in usage and "By round" in usage and "By harness and model" in usage and "Every agent run" in usage
    assert "43k" in usage and "$0.50" in usage  # The total of both runs; cost only where reported.
    assert run["label"] in usage and "outside a round" in usage


@pytest.mark.skipif(NODE is None, reason="needs Node.js to run the page's script")
def test_the_lineage_places_verified_candidates_and_links_pushed_branches(candidates, tmp_path):
    from honed.resources.git import _git
    from honed.verification import record_verification, verification_record
    from honed.verification.grading import AssertionResult, Grading
    from honed.verification.verifier import WITH_SKILL, WITHOUT_SKILL, Benchmark, Run

    def merger(root, tool):
        edit(root, "max 3", "max 2")
        assert not tool("commit_change", message="Combine the limits")["error"]
        tool("finish", summary="Combined.")

    merged = Merger(runtime=ScriptedCurator(merger)).merge("Merge.", [candidates.one, candidates.two]).agent

    def verify(agent, passes):  # A benchmark of two runs: the candidate passes `passes` of 2, the baseline 1 of 2.
        results = lambda n: [AssertionResult("works", i < n, "seen") for i in range(1)]
        runs = [Run(1, WITH_SKILL, i, tmp_path, Grading(results(1 if i <= passes else 0))) for i in (1, 2)]
        runs += [Run(1, WITHOUT_SKILL, i, tmp_path, Grading(results(i == 1))) for i in (1, 2)]
        record_verification(agent, verification_record(Benchmark("retry", runs), agent, None, harness="claude",
                                                       model="m", sandbox="docker:honed-agent", isolated=True, runs=2))

    verify(candidates.one, 1)
    verify(merged, 2)
    root = candidates.workspace.workspace
    _git(root, "remote", "add", "origin", "git@github.com:acme/demo-agent-honed.git")
    merge_branch = _git(merged.workspace, "rev-parse", "--abbrev-ref", "HEAD").decode().strip()
    _git(root, "update-ref", f"refs/remotes/origin/{merge_branch}", merge_branch)  # Pushed; the candidates are not.

    dataset = evolution(root)
    assert {v["skill"] for v in dataset["verifications"]} == {"retry"} and len(dataset["verifications"]) == 2
    assert dataset["remote"] == {"web": "https://github.com/acme/demo-agent-honed", "pushed": [merge_branch]}
    page = tmp_path / "report.html"
    page.write_text(render_report(dataset), encoding="utf-8")
    result = json.loads(subprocess.run([NODE, str(HARNESS), str(page)], check=True, capture_output=True,
                                       text=True, timeout=60).stdout)["lineage"]

    assert result["nodes"] == 4  # The base, two candidates, the merge.
    assert result["linked"] == 1 and f"https://github.com/acme/demo-agent-honed/tree/{merge_branch}" in result["html"]
    assert result["skills"] == 1 and "100%" in result["html"]  # The merge is the best, so it is selected.
    assert "docker:honed-agent" in result["html"] and result["unverifiedBand"]  # The base and one candidate.
    assert result["local"] >= 1  # The merge's parents have no GitHub branch to link.
    assert result["selectedAfter"] and result["tokensPressed"] and result["tokensAxis"]


@pytest.mark.skipif(NODE is None, reason="needs Node.js to run the page's script")
def test_the_lineage_scores_benchmark_runs_as_the_loop_does_and_marks_held_out_ones(candidates, tmp_path):
    from honed.benchmark.score import Weights
    from honed.verification import record_verification, verification_record
    from honed.verification.grading import AssertionResult, Grading
    from honed.verification.verifier import WITH_SKILL, Benchmark, Run

    def merger(root, tool):
        edit(root, "max 3", "max 2")
        assert not tool("commit_change", message="Combine the limits")["error"]
        tool("finish", summary="Combined.")

    merged = Merger(runtime=ScriptedCurator(merger)).merge("Merge.", [candidates.one, candidates.two]).agent

    def bench(agent, passes, split, **weights):  # Two trials of one case: the first `passes` of them pass.
        runs = [Run(1, WITH_SKILL, i, tmp_path, Grading([AssertionResult("works", i <= passes, "seen")]))
                for i in (1, 2)]
        labels = {"name": "lab", "split": split, "held_out": split == "test", "weights": Weights(**weights).model_dump()}
        record_verification(agent, verification_record(
            Benchmark(f"lab-{split}", runs, (WITH_SKILL, "baseline")), agent, None, harness="claude", model="m",
            sandbox="docker:honed-legal", isolated=True, runs=2, suite=labels))

    bench(candidates.one, 1, "dev", all_pass=0.5)
    bench(merged, 2, "dev")
    bench(merged, 0, "test")  # A held-out run never places the node: the merge stays best on dev.
    dataset = evolution(candidates.workspace.workspace)
    assert {v["benchmark"]["split"] for v in dataset["verifications"]} == {"dev", "test"}
    page = tmp_path / "report.html"
    page.write_text(render_report(dataset), encoding="utf-8")
    result = json.loads(subprocess.run([NODE, str(HARNESS), str(page)], check=True, capture_output=True,
                                       text=True, timeout=60).stdout)["lineage"]

    html = result["html"]
    assert result["scorePressed"] and "benchmark score (dev)" in html  # The loop's own score by default.
    # The all-pass rate has no weight. The first run recorded an older one; the latest weights score every run.
    assert "· 1.000" in html and "· 0.500" in html and "· 0.750" not in html
    assert html.count('class="ln-test"') == 1 and "held-out test run" in html
    assert "test · held out" in html and "lab <span" in html  # The selected merge lists both runs.
