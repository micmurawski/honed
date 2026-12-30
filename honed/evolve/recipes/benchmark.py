# A /evolve recipe that learns from a benchmark instead of the project's sessions. Copy it into the project and edit
# freely; run a round with `honed evolve --recipe <this file>`, and keep what it proposes with `honed evolve apply`.
"""A round against a benchmark kept in the project (``honed.benchmark``): run the release on the dev split, reflect on
the runs it did worst on, curate one change, check the change quotes no test case, run it on dev, and propose it only
if it scores better by the benchmark's margin.

    release ── dev runs (once per release, reused) ── reflect on the worst ── curate ── guard ── dev runs ── decide

It follows the loop of the harness-optimization study (https://huggingface.co/spaces/joelniklaus/harness-optimization):
the dev split is the gate, the test split is never read (``honed benchmark test`` reports on it, once per release),
each round adds one change, and a candidate is promoted on the score ``pooled − w × tokens`` (plus the all-pass rate, if
the benchmark weighs it), computed from raw results with today's weights. Every dev run is recorded in the
configuration's ``verifications.jsonl``, so the report's Lineage view places each candidate by its score, the ones
not promoted included. A refused change is recorded in the workspace's ``rejections.jsonl`` with its score, and the next
rounds' curators are shown it. In a loop (``honed evolve loop``), the winner must also gain on cases no round has used.

Three functions hold the strategy, and are yours to change: ``choose_runs`` (what is reflected on),
``choose_reflections`` (what the curator works from) and ``loop`` (what follows a round).
"""

import os
from collections import Counter
from pathlib import Path

from honed.benchmark import Suite, decide, estimate_round, history, score
from honed.curation import MECHANISMS, Curator, Merger, ProceduralMerger  # noqa: F401  (ProceduralMerger: for MERGER)
from honed.evolve import FAILURE_MODES, SCHEMA, USEFULNESS, Evolution, Rounds
from honed.flow import Flow
from honed.flow.decorators import node
from honed.reflection import Prompt, Reflection, ReflectionError, Reflector, Usage
from honed.resources import AgentConfig
from honed.sandbox import Docker
from honed.verification import WITH_SKILL, Benchmark, Incomplete, Run, Verifier
from honed.verification.record import same_content

BENCHMARK = Path("benchmarks/lab")  # The benchmark's folder, in the project.
HARNESS = "claude"  # The harness the configuration is evolved for, and runs in on the benchmark.
MODEL = None  # The model under test (None: the harness's default). A weaker one leaves more to learn.
RUNTIME = "claude"  # Reflects, curates, and grades.
# Where the agent under test and the grader run (required: they run commands). The image needs the harness and the
# tools the benchmark's files need; examples/legal-bench/Dockerfile is one for LAB.
SANDBOX = Docker(os.environ.get("HONED_BENCHMARK_IMAGE", "honed-legal"),
                 env_file=os.environ.get("HONED_BENCHMARK_ENV", "~/.config/honed/claude.env"))
PARALLEL = 4  # Runs at once.
RETRIES = 2  # A run whose harness failed without output (a provider hiccup) is run again.
TASK_TIMEOUT = 3600  # Seconds a benchmark run may take.
TIMEOUT = 1800  # Seconds a reflection, curation or grading turn may take.
# The judge: None grades each run agentically (a RUNTIME agent reads the deliverables in the sandbox); a Claude model
# id (e.g. "claude-sonnet-5-5") grades procedurally: the deliverables converted to text in the sandbox, then one
# direct, cached call per criterion: much cheaper on a rubric of ~60 criteria. Keep it the same across rounds and for
# the held-out run, or the scores do not compare. Needs `pip install 'honed[api]'` and `ant auth login` (or a key).
JUDGE = os.environ.get("HONED_JUDGE_MODEL") or None
BUDGET = None  # In USD: stop before any run when the round's runs are estimated to cost more (e.g. 40.0).
BUDGET_TOKENS = None  # The same in tokens, for harnesses that report no cost (e.g. 20_000_000).
# Spend a little at a time: at most this many new benchmark runs per `honed evolve` (None: no cap). A round that stops
# on it, or on a usage limit, keeps every finished run and its own state; run `honed evolve` again to carry on.
MAX_RUNS = int(os.environ["HONED_BENCHMARK_MAX_RUNS"]) if os.environ.get("HONED_BENCHMARK_MAX_RUNS") else None
# Only the first SAMPLE dev cases (None: all of dev): a cheap, rough first look. Its scores compare only with the same
# sample's.
SAMPLE = int(os.environ["HONED_BENCHMARK_SAMPLE"]) if os.environ.get("HONED_BENCHMARK_SAMPLE") else None
REFLECT_ON = 6  # How many runs choose_runs picks: of the dev cases the release did worst on.
# Candidates a round curates, each from its share of the reflections (the i-th takes every CANDIDATES-th), so they
# differ. Each runs on dev; when more than one beats the release, MERGER merges those, the merge runs on dev too, and
# the best-scoring of them is proposed. More candidates cost more runs: see `honed benchmark estimate --candidates`.
CANDIDATES = 1
MERGER = None  # None: an agentic Merger(RUNTIME); or a merger, e.g. ProceduralMerger("first") (no model).
# Cases outside every split, new ones each time, that a change that won on dev must also gain on (it and the release
# both run them, as often as dev's). None: as many as dev in a loop (`honed evolve loop`), where nobody reviews the
# change, and none in a round of its own. 0: never; a loop then leaves its first winner open instead of releasing it.
CONFIRM = None
REFUSE_DEV_QUOTES = True  # A change that quotes a dev case is fitted to it: not proposed.

PROMPTS = Path(__file__).resolve().parent / "prompts"
_PACKAGED = Path(__import__("honed.evolve").evolve.__file__).parent / "skills" / "evolve" / "prompts"
REFLECT = Prompt.load(PROMPTS / "reflect.md" if (PROMPTS / "reflect.md").is_file() else _PACKAGED / "reflect.md")
CURATE = (_PACKAGED / "curate.md").read_text(encoding="utf-8").split("---", 2)[-1].strip() + """

These sessions are runs of a benchmark, each graded criterion by criterion; how each run was graded is with it.
Make one change: the mechanism that would fix the most failures across cases (where deliverables land, how documents
are read, a check before finishing), not a fix for one case. Never write a case's facts, names, figures or wording
into the configuration: it is judged on cases it has never seen. This goes before anything above.

""" + MECHANISMS


def choose_runs(evolution: Evolution, runs: Benchmark) -> list[Run]:
    """Which of the release's dev runs are reflected on. Yours to change: a random sample, one per practice area, the
    cases whose runs disagree, … Here, the worst run of each of the REFLECT_ON cases with the lowest pass rate.

    ``runs.per_eval(WITH_SKILL)`` has each case's pass rate, and ``runs.of(WITH_SKILL)`` every run, with its
    ``eval_id``, ``grading``, ``tokens`` and ``error``.
    A stopped round asks again: give the same answer for the same runs."""
    worst = sorted(runs.per_eval(WITH_SKILL).items(), key=lambda item: (item[1], item[0]))[:REFLECT_ON]
    chosen = [min((run for run in runs.of(WITH_SKILL) if str(run.eval_id) == case and run.error is None),
                  key=lambda run: run.grading.pass_rate, default=None) for case, _ in worst]
    return [run for run in chosen if run is not None]


def choose_reflections(evolution: Evolution, reflections: list[Reflection]) -> list[Reflection]:
    """Which reflections the curator works from. Yours to change; here, all of them. Each has its ratings
    (``for item in reflection``: ``item.rating``, ``item.scale``) and its session (``reflection.evidence["session"]``).
    The ratings of one left out still count in the outline the curator sees: leave its run out to avoid that."""
    return reflections


def loop(rounds: Rounds) -> str | None:
    """What ``honed evolve loop`` does. Yours to change: iterating runs a round and gives its proposal, which you
    ``rounds.release()``, ``rounds.refuse(reason)`` or leave open, which ends the loop. Return why it ends.

    Here: release what is confirmed, and stop after ``rounds.patience`` rounds in a row that released nothing. The
    spending cap, usage limits and --rounds end the loop whatever this does."""
    idle = 0
    for proposal in rounds:
        if proposal.confirmed:  # It also gained on cases no round has used (CONFIRM).
            rounds.release()
            idle = 0
        else:
            idle += 1
        if idle >= rounds.patience:
            return f"{idle} round(s) in a row released nothing"
    return None


def _suite(evolution: Evolution) -> Suite:
    return Suite.load(evolution.project / BENCHMARK)


def _verifier() -> Verifier:
    from honed.reflection.runtimes import RUNTIMES

    runtime = RUNTIMES[HARNESS](model=MODEL, timeout=TASK_TIMEOUT, sandbox=SANDBOX)
    if JUDGE:
        from honed.models import AnthropicModel
        from honed.verification import ProceduralGrader

        return Verifier(runtime=runtime, grader=ProceduralGrader(AnthropicModel(JUDGE, effort="low"), sandbox=SANDBOX))
    return Verifier(runtime=runtime, grader=RUNTIMES[RUNTIME](timeout=TIMEOUT, sandbox=SANDBOX))


def _runs_folder(evolution: Evolution, subject: str, agent: AgentConfig) -> Path:
    """Where the dev runs of a configuration go: one folder per configuration (by content), reused by later rounds
    and carried on by a stopped one."""
    content = (agent.revision or "unknown").rsplit("@", 1)[-1]
    return evolution.project / ".honed" / "cache" / "benchmarks" / subject / content


def _dev_evals(suite: Suite):
    evals = suite.evals("dev")
    if SAMPLE is None or SAMPLE >= len(evals.evals):
        return evals
    return evals.select([str(case.id) for case in evals.evals[:SAMPLE]], benchmark=_subject(suite))


def _subject(suite: Suite) -> str:
    return suite.subject("dev") + (f"-sample{SAMPLE}" if SAMPLE else "")


def _labels(suite: Suite) -> dict:
    """What the dev runs record of the benchmark. A sample says so: its scores compare only with the same sample's."""
    return {**suite.labels("dev"), **({"sample": SAMPLE} if SAMPLE else {})}


def _progress(evolution: Evolution):
    """Logs each new run and counts what it used, which stops the round once its budget is spent."""
    def report(run: Run) -> None:
        evolution.log.info(f"  {run.eval_id} run {run.index}: " + (
            "no result" if run.no_result else f"{run.grading.passed}/{len(run.grading.results)}")
            + (f" ({run.error})" if run.error else ""))
        grading = run.grading.usage if run.graded else Usage()
        evolution.spend(run.usage + grading, f"the run of {run.eval_id}", unknown=run.tokens is None)

    return report


def _fresh_count(evolution: Evolution, suite: Suite) -> int:
    if CONFIRM is not None:
        return CONFIRM
    return len(_dev_evals(suite).evals) if evolution.unattended else 0


def _estimate(evolution: Evolution, suite: Suite, evals, candidates: int):
    folder = evolution.project / ".honed" / "cache" / "benchmarks" / _subject(suite)
    return estimate_round(evals, suite.runs("dev"), history(folder), candidates=candidates)


def _dev(evolution: Evolution, suite: Suite, agent: AgentConfig, record_on: AgentConfig) -> Benchmark:
    """``agent``'s dev runs: the ones made before for the same configuration, or new ones, recorded on
    ``record_on`` (a workspace's configuration with the same content)."""
    subject = _subject(suite)
    folder = _runs_folder(evolution, subject, agent)
    if (folder / "benchmark.json").is_file():
        made = Benchmark.load(folder)
        if not made.no_result[WITH_SKILL]:
            evolution.log.info(f"{subject}: reusing the runs of {agent.version} in {folder}")
            return made
        evolution.log.info(f"{subject}: {made.no_result[WITH_SKILL]} run(s) of {agent.version} have no result; "
                           "making them again")
    evals = _dev_evals(suite)
    kept = len(list(folder.rglob("run-*/run.json"))) if folder.is_dir() else 0
    evolution.log.info(f"{subject}: {len(evals.evals)} case(s) × {suite.runs('dev')} run(s) with {agent.version}"
                       + (f", carrying on from {kept} finished" if kept else "") + "…")
    try:
        return _verifier().verify(record_on, evals, into=folder, runs=suite.runs("dev"), configurations=(True, False),
                                  parallel=PARALLEL, retries=RETRIES, keep_sessions=True, resume=True,
                                  max_runs=MAX_RUNS, suite=_labels(suite), progress=_progress(evolution))
    except Incomplete as stopped:  # The round stays open: `honed evolve` again resumes it, these runs included.
        evolution.log.warning(f"{subject}: stopped, {stopped}")
        raise


def _summary(evolution: Evolution, label: str, benchmark: Benchmark) -> dict[str, dict[str, float]]:
    summary = benchmark.summary(WITH_SKILL)
    evolution.log.info(f"{label}: pooled {summary['pooled_pass_rate']['mean']:.1%} "
                       f"(± {summary['pooled_pass_rate']['stddev']:.1%} between trials), all-pass "
                       f"{summary['all_pass_rate']['mean']:.1%}, {summary['tokens']['mean']:,.0f} tokens a run")
    if missing := benchmark.no_result[WITH_SKILL]:
        evolution.log.warning(f"{label}: {missing} run(s) have no result and are not in these rates")
    return summary


@node(validate=False, metadata={"benchmark": str(BENCHMARK)})
def baseline(evolution: Evolution):
    """The benchmark checked against its source, and the release's dev runs: the score to beat."""
    suite = _suite(evolution)
    problems = suite.check()
    if problems:
        evolution.nothing("the benchmark does not match its source: " + "; ".join(problems))
        return None, "stop"
    if suite.leaks(evolution.release, "test"):
        evolution.nothing("the release quotes the held-out split: fix that before evolving it")
        return None, "stop"
    subject = _subject(suite)
    cached = (_runs_folder(evolution, subject, evolution.release) / "benchmark.json").is_file()
    needed, left = _fresh_count(evolution, suite), len(suite.unused(evolution.release))
    if needed > left:  # Said before anything is spent.
        evolution.nothing(f"{left} case(s) are left that no split or round has used, and confirming a change takes "
                          f"{needed}")
        return None, "stop"
    estimate = _estimate(evolution, suite, _dev_evals(suite),
                         max(1, CANDIDATES) + (0 if cached else 1))  # And the release's, if not run.
    evolution.log.info(f"this round: {estimate}")
    evolution.spending.affords(estimate, "the round")
    if reason := estimate.over(BUDGET, tokens=BUDGET_TOKENS):
        evolution.nothing(reason)
        return None, "stop"
    candidate = evolution.candidate()  # The release, as a worktree: its dev runs are recorded there.
    runs = _dev(evolution, suite, evolution.release, candidate)
    chosen = [run for run in choose_runs(evolution, runs) if not run.no_result]
    if not chosen:
        evolution.nothing("no run was chosen to reflect on")
        return None, "stop"
    rates = runs.per_eval(WITH_SKILL)
    for run in chosen:
        evolution.log.info(f"  to reflect on: {run.eval_id} run {run.index} ({run.grading.pass_rate:.0%} of its "
                           f"criteria; {rates[str(run.eval_id)]:.0%} over the case's runs)")
    return {"suite": suite, "candidate": candidate, "incumbent": _summary(evolution, "release", runs),
            "incumbent_cases": runs.per_eval(WITH_SKILL), "incumbent_no_result": runs.no_result[WITH_SKILL],
            "to_reflect": chosen}, "go"


@node(validate=False)
def stop():
    """Nothing to do this round."""


@node(batch=True, items_key="to_reflect", item="run", results_key="reflected", validate=False,
      metadata={"runtime": RUNTIME})
def reflect(run: Run, evolution: Evolution, candidate: AgentConfig):
    """One of the chosen runs, reviewed with how it was graded: which lines of the configuration made it
    miss what it missed."""
    sessions = evolution.run_sessions(HARNESS, [run])
    if not sessions:
        evolution.log.warning(f"{run.eval_id}: its session was not kept; not reflected on")
        return
    if sessions[0].id in {kept.session for kept in candidate.reload().journal.reflections}:
        evolution.log.info(f"{run.eval_id}: reflected on before this round stopped; kept")
        return
    missed = [r for r in run.grading.results if not r.passed]
    graded = "\n".join(f"- FAILED {r.text[:300]} — grader: {r.evidence[:300]}" for r in missed[:40])
    provenance = (f"The session is a benchmark run: case {run.eval_id}, with {evolution.release.name} "
                  f"{evolution.release.version} installed for {HARNESS}. It passed {run.grading.passed} of "
                  f"{len(run.grading.results)} criteria. The criteria it failed, and why the grader failed them:\n"
                  f"{graded}")
    try:
        reflection = Reflector(RUNTIME, timeout=TIMEOUT, sandbox=SANDBOX).handoff(
            REFLECT, sessions[0], candidate, SCHEMA, provenance=provenance)
    except ReflectionError as error:
        evolution.log.warning(f"{run.eval_id}: no reflection ({error})")
        return
    evolution.record(candidate, reflection)
    evolution.spend(reflection.reflector.get("usage"), "the reflection")
    rated = Counter(item.rating for item in reflection)
    evolution.log.info(f"{run.eval_id}: {len(reflection)} rating(s) "
                       f"({', '.join(f'{value} {label}' for label, value in rated.items()) or 'none'})")


@node(validate=False, metadata={"runtime": RUNTIME, "candidates": CANDIDATES})
def curate(evolution: Evolution, candidate: AgentConfig):
    """One change per candidate, where the reflections show the configuration made runs fail."""
    # Those of the release: a candidate that a stopped round curated has moved on from the revision they judged.
    made = candidate.reflections(SCHEMA, revision=evolution.release.revision)
    reflections = choose_reflections(evolution, made)
    evolution.log.info(f"curating from {len(reflections)} of {len(made)} reflection(s)")
    proposals = []
    for index in range(max(1, CANDIDATES)):
        name = "candidate" if index == 0 else f"candidate-{index + 1}"
        worktree = candidate if index == 0 else evolution.candidate(name)
        share = reflections[index::max(1, CANDIDATES)]
        if not evolution.curated(worktree):
            if not share:
                evolution.log.info(f"{name}: no reflection to curate from")
                continue
            if index > 0:
                for reflection in share:
                    if reflection.id not in {kept.id for kept in worktree.journal.reflections}:
                        worktree.add_reflection(reflection)
            curation = Curator(RUNTIME, timeout=TIMEOUT, sandbox=SANDBOX).curate(
                CURATE, share, worktree, scales=[USEFULNESS, FAILURE_MODES])
            for commit in curation.commits:
                evolution.log.info(f"  {name} {commit.sha[:10]} {commit.message.splitlines()[0]}")
            evolution.log.info(f"{name} curator: {curation.summary}")
            evolution.spend(curation.curator.get("usage"), "the curation")
        proposal = worktree.reload()
        if same_content(proposal.revision, evolution.release.revision):
            evolution.log.info(f"{name}: the curator changed nothing")
            continue
        proposals.append(proposal)
    if not reflections:
        evolution.nothing("no reflection was chosen to curate from" if made else "no reflection succeeded")
        return None, "stop"
    if not proposals:
        evolution.nothing("the curator changed nothing")
        return None, "stop"
    return {"proposals": proposals}, "go"


@node(validate=False)
def guard(evolution: Evolution, suite: Suite, proposals: list):
    """The changes that quote no case: never a test case, and (REFUSE_DEV_QUOTES) no dev case."""
    kept, refused = [], []
    for proposal in proposals:
        if (quotes := _quotes(evolution, suite, proposal)) is None:
            kept.append(proposal)
        else:
            refused.append(quotes)
            evolution.reject(proposal, quotes)  # Later curators are told; it names no case.
    if not kept:
        evolution.nothing(refused[0])
        return {"proposal": None}, "stop"
    return {"proposals": kept}, "go"


def _quotes(evolution: Evolution, suite: Suite, proposal: AgentConfig) -> str | None:
    for split in ("test", "dev"):
        found = suite.leaks(proposal, split)
        for leak in found:
            evolution.log.warning(f"{leak.file} quotes {split} case {leak.case}: {leak.text!r}")
        if found and (split == "test" or REFUSE_DEV_QUOTES):
            return f"the change quotes the {split} split ({len(found)} place(s)); not proposed"
    return None


@node(validate=False)
def verify(evolution: Evolution, suite: Suite, proposals: list, incumbent: dict, incumbent_cases: dict,
           incumbent_no_result: int = 0):
    """Each change's dev runs, and the decision: proposed only if it beats the release by the margin (and, with the
    score's ``significance``, case by case). With several that do, their merge runs too, and the best of them is
    proposed."""
    import json

    weights = suite.manifest.score

    def judged(label: str, agent: AgentConfig) -> tuple:
        """The candidate, the decision on it, and its summary. A refusal is recorded for later curators, unless runs
        without a result are the reason: that says nothing about the change."""
        runs = _dev(evolution, suite, agent, agent)
        summary = _summary(evolution, label, runs)
        decision = decide(summary, incumbent, weights, cases=(runs.per_eval(WITH_SKILL), incumbent_cases),
                          no_result=(runs.no_result[WITH_SKILL], incumbent_no_result))
        if decision.paired:
            evolution.log.info(f"{label} case by case: {decision.paired}")
        if not decision.promote and not runs.no_result[WITH_SKILL] and not incumbent_no_result:
            evolution.reject(agent, f"not better on {_subject(suite)}: {decision.reason}",
                             score=(decision.candidate, decision.incumbent))
        return agent, decision, summary

    decided = [judged(proposal.workspace.name if proposal.workspace else "candidate", proposal)
               for proposal in proposals]
    winners = [(proposal, decision, summary) for proposal, decision, summary in decided if decision.promote]
    if len(winners) > 1:
        merger = MERGER or Merger(RUNTIME, timeout=TIMEOUT, sandbox=SANDBOX)
        merge = merger.merge(CURATE, [proposal for proposal, _, _ in winners],
                             into=evolution.folder / "candidates" / "merged")
        evolution.spend(merge.merger.get("usage"), "the merge")
        evolution.log.info(f"merged {', '.join(merge.candidates)}: " + (merge.summary.splitlines() or [""])[0])
        if _quotes(evolution, suite, merge.agent) is None:
            decided.append(judged("merged", merge.agent))
            if decided[-1][1].promote:
                winners.append(decided[-1])
    for proposal, decision, _ in decided:
        name = proposal.workspace.name if proposal.workspace else "candidate"
        evolution.log.info(f"{name}: score {decision.candidate:.4f} against {decision.incumbent:.4f}: "
                           f"{decision.reason}")
    (evolution.folder / "decision.json").write_text(json.dumps(
        [{"name": proposal.workspace.name if proposal.workspace else None, **decision.to_dict()}
         for proposal, decision, _ in decided] if len(decided) > 1 else decided[0][1].to_dict(), indent=2) + "\n")
    if not winners:
        evolution.nothing(f"not better on {_subject(suite)}: {decided[0][1].reason}")
        return {"proposal": None}
    best = max(winners, key=lambda found: score(found[2], weights))[0]
    if not _gains_on_fresh(evolution, suite, best):
        return {"proposal": None}
    return {"proposal": best.reload()}


def _gains_on_fresh(evolution: Evolution, suite: Suite, best: AgentConfig) -> bool:
    """Whether the change that won on dev also scores above the release on cases no round has used. Winning on dev is
    partly luck, and more so the more changes are tried there. Only the best change is tried: trying the next one when
    it fails would be looking for luck again."""
    import json

    count = _fresh_count(evolution, suite)
    if not count:
        return True
    content = (best.revision or "unknown").rsplit("@", 1)[-1]
    drawn = evolution.folder / f"fresh-{content}.json"  # Kept, so a stopped round carries on with the same cases.
    ids = json.loads(drawn.read_text()) if drawn.is_file() else None
    fresh = suite.fresh(count, agent=evolution.release, seed=content, ids=ids)
    drawn.write_text(json.dumps([str(case.id) for case in fresh.evals]))
    subject = suite.subject("fresh")
    estimate = _estimate(evolution, suite, fresh, 2)
    evolution.log.info(f"{subject}: {count} case(s) no round has used, for the change and the release: {estimate}")
    evolution.spending.affords(estimate, "confirming the change")
    runs = _verifier().verify(
        best, fresh, baseline=evolution.release, runs=suite.runs("dev"), parallel=PARALLEL, retries=RETRIES,
        into=evolution.project / ".honed" / "cache" / "benchmarks" / subject / f"{evolution.round}-{content}",
        resume=True, max_runs=MAX_RUNS, suite=suite.fresh_labels(fresh), progress=_progress(evolution))
    ours, theirs = runs.configurations
    weights = suite.manifest.score.model_copy(update={"min_delta": 0.0001, "significance": None})  # Any gain.
    decision = decide(runs.summary(ours), runs.summary(theirs), weights,
                      cases=(runs.per_eval(ours), runs.per_eval(theirs)),
                      no_result=(runs.no_result[ours], runs.no_result[theirs]))
    evolution.log.info(f"{subject}: score {decision.candidate:.4f} against {decision.incumbent:.4f}: {decision.paired}")
    (evolution.folder / "confirmation.json").write_text(json.dumps(decision.to_dict(), indent=2) + "\n")
    if decision.promote:
        evolution.confirm(f"{decision.margin:+.4f} on {count} case(s) no round had used")
        return True
    if any(runs.no_result.values()):
        evolution.nothing(f"better on {_subject(suite)}, but not confirmed: {decision.reason}")
        return False
    reason = f"better on {_subject(suite)}, but not on {count} case(s) no round had used ({decision.margin:+.4f})"
    evolution.reject(best, reason, score=(decision.candidate, decision.incumbent))
    evolution.nothing(reason)
    return False


baseline - "stop" >> stop
baseline - "go" >> reflect >> curate
curate - "stop" >> stop
curate - "go" >> guard
guard - "stop" >> stop
guard - "go" >> verify


def propose(evolution: Evolution) -> AgentConfig | None:
    return evolution.track(Flow(start=baseline), {"evolution": evolution}).get("proposal")
