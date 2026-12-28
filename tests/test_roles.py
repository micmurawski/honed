"""Procedural reflectors, curators, mergers and graders: honed's code does the work, with a scripted model where one
is called. The agentic kinds are tested with scripted harnesses in their own modules."""

import json
import subprocess

import pytest

from honed.curation import (
    BaseCurator,
    BaseMerger,
    Curator,
    Merger,
    ProceduralCurator,
    ProceduralMerger,
    prune_harmful,
)
from honed.models import AnthropicModel, ScriptedModel, parse_json
from honed.reflection import BaseReflector, ProceduralReflector, ReflectionError, Reflector
from honed.verification import AgenticGrader, BaseGrader, Evals, ProceduralGrader, Verifier
from honed.verification.record import all_verifications

from .sessions.test_round_trip import SESSION
from .test_reflection import GOOD, SCHEMA, Scripted, answer, usefulness
from .test_verification import Agent, write_evals


def test_each_role_has_an_agentic_and_a_procedural_kind():
    pairs = [(BaseReflector, Reflector, ProceduralReflector), (BaseCurator, Curator, ProceduralCurator),
             (BaseMerger, Merger, ProceduralMerger), (BaseGrader, AgenticGrader, ProceduralGrader)]
    for base, agentic, procedural in pairs:
        assert issubclass(agentic, base) and issubclass(procedural, base)
        assert (agentic.kind, procedural.kind) == ("agentic", "procedural")


def test_json_is_read_from_an_answer_with_text_around_it():
    assert parse_json('{"a": 1}') == {"a": 1}
    assert parse_json('Here:\n```json\n[1, 2]\n```\nDone.') == [1, 2]
    assert parse_json('The result is {"a": [1]} as asked.') == {"a": [1]}
    with pytest.raises(ValueError):
        parse_json("no json here")


# --- Grader -----------------------------------------------------------------------------------------------------------

CASES = [{"id": 1, "prompt": "Chart the sales in evals/files/sales.csv", "files": ["evals/files/sales.csv"],
          "deliverables": ["chart.txt"],
          "assertions": [{"contains": "title:"}, "The chart is about sales", "The chart has an axis",
                         {"text": "A legend file is written", "deliverables": ["legend.txt"]}]}]


def judge(prompt, *, system, context, schema):
    """Passes an assertion when the run's text holds its last word."""
    asked = [line[2:] for line in prompt.splitlines() if line.startswith("- ")]
    return json.dumps({"results": [{"text": text, "passed": text.split()[-1].lower() in context.lower(),
                                    "evidence": "read the chart"} for text in asked]})


def test_a_procedural_grader_checks_in_code_what_it_can_and_asks_a_model_one_criterion_at_a_time(agent, tmp_path):
    workspace = agent.init_workspace(tmp_path / "ws")
    evals = Evals.load(write_evals(tmp_path / "skill", CASES))
    model = ScriptedModel(judge)
    benchmark = Verifier(runtime=Agent(), grader=ProceduralGrader(model), unsafe_host=True).verify(
        workspace, evals, configurations=(True, False), into=tmp_path / "out")
    (run,) = benchmark.runs
    results = {result.text: result for result in run.grading.results}
    assert results["the output contains 'title:'"].passed  # Checked in code: no model call.
    assert "chart.txt contains" in results["the output contains 'title:'"].evidence
    assert results["The chart is about sales"].passed and not results["The chart has an axis"].passed
    assert not results["A legend file is written"].passed  # A missing deliverable fails before any judging.
    assert results["A legend file is written"].evidence == "deliverable not found: legend.txt"
    assert len(model.calls) == 2 and all("title: Sales" in call["context"] for call in model.calls)
    assert model.calls[0]["context"] == model.calls[1]["context"]  # One shared, cached prefix.
    assert model.calls[0]["schema"]["properties"]["results"]["items"]["properties"]["text"]["enum"] == [
        "The chart is about sales"]
    assert run.grading.usage.cache_read > 0
    (recorded,) = all_verifications(workspace)
    assert recorded["grader"] == {"kind": "procedural", "model": "scripted", "batch": 1}


def test_a_procedural_grader_asks_again_when_its_answer_is_refused(agent, tmp_path):
    answers = iter(['{"results": []}', json.dumps({"results": [
        {"text": "The chart is about sales", "passed": True, "evidence": "it says Sales"}]})])
    model = ScriptedModel(lambda prompt, **_: next(answers))
    grader = ProceduralGrader(model, batch=5)
    evals = Evals.load(write_evals(tmp_path / "skill", [{**CASES[0], "assertions": ["The chart is about sales"]}]))
    benchmark = Verifier(runtime=Agent(), grader=grader, unsafe_host=True).verify(
        agent, evals, configurations=(True, False), into=tmp_path / "out")
    assert benchmark.runs[0].grading.results[0].passed
    assert "refused" in model.calls[1]["prompt"] and "missing" in model.calls[1]["prompt"]


def test_without_a_model_only_what_code_checks_is_graded(agent, tmp_path):
    evals = Evals.load(write_evals(tmp_path / "skill", CASES))
    benchmark = Verifier(runtime=Agent(), grader=ProceduralGrader(), unsafe_host=True).verify(
        agent, evals, configurations=(True, False), into=tmp_path / "out")
    results = {result.text: result for result in benchmark.runs[0].grading.results}
    assert results["the output contains 'title:'"].passed
    assert results["The chart has an axis"].evidence == "needs a judge: no model to grade it"


def test_a_pattern_assertion_matches_the_answer_when_no_deliverable_is_named(agent, tmp_path):
    cases = [{"id": 1, "prompt": "Say done.", "assertions": [{"pattern": r"^Do\w+\.$"}, {"contains": "nope"}]}]
    evals = Evals.load(write_evals(tmp_path / "skill", cases))
    benchmark = Verifier(runtime=Agent(), grader=ProceduralGrader(), unsafe_host=True).verify(
        agent, evals, configurations=(True, False), into=tmp_path / "out")
    first, second = benchmark.runs[0].grading.results
    assert first.passed and "the answer matches" in first.evidence
    assert not second.passed and "'nope' not found in the answer" == second.evidence


# --- Reflector ----------------------------------------------------------------------------------------------------

def test_a_procedural_reflector_rates_lines_it_was_shown_and_is_checked_like_any_other(agent):
    bad = {**GOOD, "ref": "skills/retry/SKILL.md#L999"}
    answers = iter([json.dumps([bad]), "```json\n" + json.dumps({"items": [GOOD]}) + "\n```"])
    model = ScriptedModel(lambda prompt, **_: next(answers), name="judge-1")
    reflection = ProceduralReflector(model).reflect("Review.", agent, SCHEMA, evidence="The retry looped.")
    assert [str(item.ref) for item in reflection] == ["skills/retry/SKILL.md#L17"] and reflection.attempts == 2
    assert reflection.reflector["kind"] == "procedural" and reflection.reflector["model"] == "judge-1"
    assert reflection.mode == "attached" and reflection.evidence["attached"] is True
    first, second = model.calls
    assert "17 | max 3" in first["context"]  # The configuration, line-numbered: the cached prefix.
    assert "The retry looped." in first["prompt"] and "L999" in second["prompt"]
    agent.add_reflection(reflection)  # Journaled like an agentic reflection.


def test_a_procedural_reflector_reads_a_session_as_text(agent):
    model = ScriptedModel(lambda prompt, **_: json.dumps([GOOD]))
    reflection = ProceduralReflector(model).handoff("Review.", SESSION.trajectories[0], agent, SCHEMA,
                                                    provenance="Installed from main.")
    assert reflection.mode == "rendered" and reflection.evidence["digest"] and reflection.evidence["events"]
    assert "## The session" in model.calls[0]["prompt"] and "Installed from main." in model.calls[0]["prompt"]
    with pytest.raises(ReflectionError, match="max_chars"):
        ProceduralReflector(model, max_chars=10).handoff("Review.", SESSION, agent, SCHEMA)


def test_a_procedural_reflector_gives_up_after_its_attempts(agent):
    model = ScriptedModel(lambda prompt, **_: "I cannot tell.")
    with pytest.raises(ReflectionError, match="no accepted reflection"):
        ProceduralReflector(model, attempts=2).reflect("Review.", agent, SCHEMA)
    assert len(model.calls) == 2


# --- Curator ------------------------------------------------------------------------------------------------------

def rate(workspace, times):
    reflections = []
    for _ in range(times):
        reflection = Reflector(runtime=Scripted(answer(GOOD))).reflect("Review.", workspace, SCHEMA)
        workspace.add_reflection(reflection)
        reflections.append(reflection)
    return reflections


def test_prune_harmful_deletes_a_section_rated_harmful_often_enough(agent, tmp_path):
    workspace = agent.init_workspace(tmp_path / "ws")
    reflections = rate(workspace, 2)
    curation = ProceduralCurator(prune_harmful(min_harmful=2)).curate("Prune.", reflections, workspace)
    (change,) = curation.commits
    assert change.changed == ("Removed skill:retry#Retry > Limits",) and "rated harmful 2 times" in change.message
    assert "max 3" not in curation.candidate().skills["retry"].instructions
    assert curation.curator["kind"] == "procedural" and curation.curator["procedure"] == "prune_harmful(2)"
    assert curation.entries[0].extra["author"] == "curator (prune_harmful(2))"


def test_prune_harmful_keeps_what_was_not_rated_harmful_often_enough(reviewed):
    workspace, reflection = reviewed
    curation = ProceduralCurator(prune_harmful(min_harmful=2)).curate("Prune.", [reflection], workspace)
    assert not curation.commits and {entry.kind for entry in curation.entries} == {"kept"}
    assert "none was" in curation.summary


def test_a_model_curator_applies_each_edit_as_its_own_commit_and_retries_what_did_not_apply(reviewed):
    workspace, reflection = reviewed
    answers = iter([
        {"edits": [{"path": "skills/retry/SKILL.md", "old": "max 3", "new": "max 1", "reason": "One retry."},
                   {"path": "skills/retry/SKILL.md", "old": "ex9", "new": "ex2", "reason": "Better example."}],
         "summary": "Tightened the limit."},
        {"edits": [{"path": "skills/retry/SKILL.md", "old": "ex1", "new": "ex2", "reason": "Better example."}],
         "summary": "Tightened the limit; fixed the example."},
    ])
    model = ScriptedModel(lambda prompt, **_: json.dumps(next(answers)), name="editor")
    curation = ProceduralCurator.with_model(model).curate("Fix it.", [reflection], workspace, scales=[usefulness])
    assert [commit.message for commit in curation.commits] == ["One retry.", "Better example."]
    assert "max 1" in curation.candidate().skills["retry"].instructions
    assert "did not apply" in model.calls[1]["prompt"] and "ex9" not in model.calls[1]["prompt"].split("apply")[0]
    assert "harmful" in model.calls[0]["prompt"] and "Ratings so far" in model.calls[0]["prompt"]
    assert curation.summary == "Tightened the limit; fixed the example." and curation.curator["model"] == "editor"


def test_a_model_curator_cannot_edit_what_is_protected(reviewed):
    workspace, reflection = reviewed
    model = ScriptedModel(lambda prompt, **_: json.dumps({"edits": [
        {"path": "../outside.md", "old": "x", "new": "y", "reason": "Escape."}], "summary": "Tried."}))
    curation = ProceduralCurator.with_model(model, attempts=1).curate("Fix it.", [reflection], workspace)
    assert not curation.commits and "could not be applied" in curation.summary


# --- Merger -------------------------------------------------------------------------------------------------------

def test_a_procedural_merger_takes_the_first_candidates_file_when_edits_overlap(candidates):
    merge = ProceduralMerger("first").merge("Merge.", [candidates.one, candidates.two])
    (change,) = [commit for commit in merge.commits]
    assert "took candidate/c1's" in change.message and "One retry is enough" in change.message
    instructions = merge.agent.skills["retry"].instructions
    assert "max 1" in instructions and "ex1" in instructions
    assert merge.merger["kind"] == "procedural" and len(merge.agent.journal.ratings()) == 2


def test_a_procedural_merger_keeps_the_base_or_asks_a_model_on_conflict(candidates, tmp_path):
    kept = ProceduralMerger("base").merge("Merge.", [candidates.one, candidates.two], into=tmp_path / "kept")
    assert not kept.commits and "kept the base" in kept.summary

    def merged(prompt, *, system, context, schema):
        assert "One retry is enough" in prompt and "Never retry syntax errors" in prompt
        text = prompt.split("candidate/c2's version")[1].split("```text\n")[1].split("\n```")[0]
        return json.dumps({"text": text.replace("max 2, never on syntax errors", "max 1, never on syntax errors"),
                           "reason": "Combined."})

    model = ScriptedModel(merged, name="merger-model")
    merge = ProceduralMerger.with_model(model).merge("Merge.", [candidates.one, candidates.two],
                                                     into=tmp_path / "asked")
    instructions = merge.agent.skills["retry"].instructions
    assert "max 1, never on syntax errors" in instructions and "ex2" in instructions
    assert merge.merger["model"] == "merger-model" and len(model.calls) == 1


def test_a_procedural_merger_merges_edits_that_do_not_overlap_line_by_line(agent, tmp_path):
    from .pipelines import pipeline

    workspace = agent.init_workspace(tmp_path / "ws")
    one, two = workspace.to_worktree(tmp_path / "c1"), workspace.to_worktree(tmp_path / "c2")
    pipeline(one, ("max 3", "max 1", "One retry is enough"))
    pipeline(two, ("Use retries.", "Use retries for transient errors.", "Say which errors"))
    merge = ProceduralMerger("base").merge("Merge.", [one, two])
    (change,) = merge.commits
    assert "merged line by line" in change.message
    instructions = merge.agent.skills["retry"].instructions
    assert "max 1" in instructions and "transient errors" in instructions


# --- Models -------------------------------------------------------------------------------------------------------

class FakeMessages:
    def __init__(self, stop="end_turn"):
        self.requests, self.stop = [], stop

    def create(self, **request):
        from types import SimpleNamespace

        self.requests.append(request)
        usage = SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=7,
                                cache_creation_input_tokens=0)
        return SimpleNamespace(stop_reason=self.stop, content=[SimpleNamespace(type="text", text='{"ok": true}')],
                               usage=usage, model=request["model"])


def test_anthropic_model_caches_the_shared_context_and_asks_for_json():
    from types import SimpleNamespace

    plain, beta = FakeMessages(), FakeMessages()
    client = SimpleNamespace(messages=plain, beta=SimpleNamespace(messages=beta))
    model = AnthropicModel("claude-haiku-5-5", effort="low", client=client)
    done = model.complete("Q?", system="S", context="DOCS", schema={"type": "object"})
    (request,) = plain.requests
    assert request["messages"][0]["content"][0] == {"type": "text", "text": "DOCS",
                                                    "cache_control": {"type": "ephemeral"}}
    assert request["output_config"] == {"effort": "low", "format": {"type": "json_schema",
                                                                    "schema": {"type": "object"}}}
    assert done.text == '{"ok": true}' and done.usage.cache_read == 7
    AnthropicModel("claude-sonnet-5-5", client=client).complete("Q?")
    assert beta.requests[0]["fallbacks"] == "default"  # A declined request runs again on a fallback model.
    refused = SimpleNamespace(messages=FakeMessages("refusal"), beta=None)
    with pytest.raises(ReflectionError, match="declined"):
        AnthropicModel("claude-haiku-5-5", client=refused).complete("Q?")


def test_the_cli_runtimes_still_curate_and_merge_as_before(candidates):
    assert isinstance(Curator("codex"), BaseCurator) and isinstance(Merger("claude"), BaseMerger)
    assert subprocess.run(["git", "-C", str(candidates.workspace.workspace), "status", "--porcelain"],
                          capture_output=True, text=True, check=True).stdout == ""


def test_a_replay_grades_kept_runs_again_after_a_fix_without_running_the_agent(agent, tmp_path):
    from honed.sandbox import Host
    from honed.verification import REPLAYED, WITH_SKILL, Benchmark, replay

    cases = [{"id": 1, "prompt": "Chart it.", "deliverables": ["out/chart.txt"],
              "assertions": [{"contains": "title:"}]}]
    evals = Evals.load(write_evals(tmp_path / "skill", cases))
    worker = Agent()
    Verifier(runtime=worker, grader=ProceduralGrader(), unsafe_host=True).verify(
        agent, evals, runs=2, configurations=(True, False), into=tmp_path / "out")
    source = Benchmark.load(tmp_path / "out")
    assert [run.grading.passed for run in source.of(WITH_SKILL)] == [0, 0]  # chart.txt is not where it must be.
    calls = worker.calls

    def move(project):
        (project / "out").mkdir()
        (project / "chart.txt").rename(project / "out" / "chart.txt")

    fixed = replay(source, evals, move, ProceduralGrader(), into=tmp_path / "replay-1")
    assert worker.calls == calls  # No run.
    assert [run.grading.passed for run in fixed.of(REPLAYED)] == [1, 0]  # Only the run that wrote a title gains.
    assert fixed.delta["pass_rate"] == 0.5 and (tmp_path / "replay-1" / "benchmark.json").is_file()
    assert (tmp_path / "out" / "eval-1" / WITH_SKILL / "run-1" / "project" / "chart.txt").is_file()  # Copies fixed.

    shell = replay(source, evals, "mkdir out && mv chart.txt out/", ProceduralGrader(sandbox=Host()),
                   into=tmp_path / "replay-2")
    assert [run.grading.passed for run in shell.of(REPLAYED)] == [1, 0]
    failing = replay(source, evals, "exit 3", ProceduralGrader(sandbox=Host()), into=tmp_path / "replay-3")
    assert "the fix exited with 3" in failing.of(REPLAYED)[0].grading.results[0].evidence
# --- Mechanisms ---------------------------------------------------------------------------------------------------

def test_the_deliverables_gate_blocks_a_stop_until_the_deliverables_are_there(tmp_path):
    from honed.curation import deliverables_gate

    hook = deliverables_gate(patterns=["*.docx"])
    assert hook.event == "stop" and hook.harnesses == ["claude"]
    script = tmp_path / "gate.sh"
    script.write_text(hook.script)

    def stop(active=False):
        return subprocess.run(["sh", str(script)], cwd=tmp_path, input=json.dumps({"stop_hook_active": active}),
                              capture_output=True, text=True, check=False)

    first = stop()
    assert first.returncode == 2 and "Nothing is in output/" in first.stderr
    assert stop(active=True).returncode == 0  # The second stop goes through: never a loop.
    (tmp_path / "output").mkdir()
    (tmp_path / "output" / "notes.md").write_text("x")
    assert stop().returncode == 2 and "matches *.docx" in stop().stderr
    (tmp_path / "output" / "memo.docx").write_text("x")
    assert stop().returncode == 0


def test_a_procedure_installs_a_mechanism_when_the_reflections_show_its_failure(reviewed):
    from honed.curation import deliverables_gate, failures_named, install_mechanism

    workspace, reflection = reviewed  # Its rating's insight: "The limit looped."
    hook = deliverables_gate()
    unmoved = ProceduralCurator(install_mechanism(hook, when=failures_named("deliverable", at_least=1))).curate(
        "Add checks.", [reflection], workspace)
    assert not unmoved.commits and "do not show" in unmoved.summary
    curation = ProceduralCurator(install_mechanism(hook, when=failures_named("looped", at_least=1))).curate(
        "Add checks.", [reflection], workspace)
    (change,) = curation.commits
    assert change.changed == ("Added hook:deliverables-gate",) and "1 rating(s) show the failure" in change.message
    installed = curation.candidate().hooks["deliverables-gate"]
    assert installed.event == "stop" and "stop_hook_active" in installed.script


def test_the_curate_prompts_prefer_mechanisms_for_mechanical_failures():
    from pathlib import Path

    import honed.evolve
    from honed.curation import MECHANISMS

    packaged = Path(honed.evolve.__file__).parent / "skills" / "evolve" / "prompts" / "curate.md"
    assert "hook or a script that checks it" in packaged.read_text() and "version: 3" in packaged.read_text()
    recipe = (Path(honed.evolve.__file__).parent / "recipes" / "benchmark.py").read_text()
    assert "+ MECHANISMS" in recipe and "stop_hook_active" in MECHANISMS


def test_only_an_experiment_keeps_the_projects_facts_out():
    from pathlib import Path

    import honed.evolve
    from honed.experiment.evolution import CURATE

    folder = Path(honed.evolve.__file__).parent / "skills" / "evolve" / "prompts"
    curate, reflect = ((folder / f"{name}.md").read_text() for name in ("curate", "reflect"))
    assert "the project's own facts" in curate and "once is enough" in curate and "Corrections:" in reflect
    for strict in ("Never write a task's own facts", "two or more sessions", "at most four edits"):
        assert strict in CURATE and strict not in curate
