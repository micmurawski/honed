# Design: proving that a configuration adapts from experience

Status: proposed. Nothing here is built yet. It builds on the benchmark support described in
[benchmarks in the repository](benchmarks.md) and the Verifier in [sandboxes and the Verifier](sandbox-and-verifier.md).

## Goal

Show, on Harvey's Legal Agent Benchmark (LAB), that honed makes an agent's configuration **adapt from its own
experience**: episodes it ran, reflected on by the agent itself without seeing a score, turned into changes that
help on tasks it has never seen. The result has to compare reliably with other experiments: our own variants, the
harness-optimization study, and LAB's published numbers.

The framework should also make the space of context-evolution designs cheap to explore. Each design choice is a
switch, each experiment is a named point in that space, and every point is scored the same way.

### The claims, and the evidence each needs

| # | Claim | Evidence |
| --- | --- | --- |
| C1 | The evolved configuration is better | A paired gain on the held-out test split over the seed configuration |
| C2 | The gain comes from experience, not from editing as such | It beats a placebo curator (no or shuffled reflections) and a static expert prompt, at the same spend |
| C3 | It keeps learning | A learning curve on a fixed monitor set that rises over rounds |
| C4 | It generalises | A gain on practice areas it never learned from |
| C5 | It is honest | No dev-vs-test gap, no leaked case text, the test split run once per arm |
| C6 | It is worth it | Cost per point of gain |

The literature sets this bar: learn on a train set, select on a validation set, report once on an untouched test set
(ExpeL, GEPA, ACE), show curves over experience (Agent Workflow Memory, StreamBench, Dynamic Cheatsheet), and beat
no-learning and static-prompt baselines. The prior to beat is sceptical: SkillsBench found self-generated skills add
about nothing on average.

## What is there now, and what stops the claims

Checked on the `benchmarks` branch (PR #13) and harvey-labs at commit `38936c4`.

### Comparing with other experiments

1. **Cached runs ignore the setup.** The recipe keeps a configuration's dev runs in
   `.honed/cache/benchmarks/<subject>/<content hash>/` (`_runs_folder`, `honed/evolve/recipes/benchmark.py`), and
   `honed benchmark test` does the same. The key is the configuration's content only. Change `MODEL`, `JUDGE`, the
   harness or the runs per case, and later rounds silently reuse runs made under the old setup and compare them as if
   they were new.
2. **Our judge is not LAB's.** LAB grades with `claude-sonnet-4-6` at temperature 0, one call per criterion, with
   the prompt `evaluation/prompts/rubric_criterion.txt` (task description, agent output, criterion title and
   `match_criteria`; a pass or fail verdict with reasoning). `ProceduralGrader` uses its own `JUDGE` prompt, and
   `AnthropicModel` cannot set a temperature.
3. **Our grader reads deliverables differently.**
   - LAB matches each expected deliverable to the output files by exact name, then by extension, then by a fuzzy
     match of the name, then by asking a model (`evaluation/scoring.py`, `_match_deliverables`). honed fails an
     assertion outright when its file is not at the exact path (`missing_deliverables`). A misnamed file scores 0
     with us and may score fully with LAB. This bears directly on the study's largest gain (a gate that puts
     deliverables where the judge reads them).
   - LAB extracts text with pandoc (`.docx`), pandas (`.xlsx`), markitdown (`.pptx`) and pdfplumber (`.pdf`).
     honed uses pandoc, openpyxl, python-pptx and pdftotext.
4. **Our task is not LAB's task.** LAB's harness prepends a system prompt (`harness/system_prompt.md`: the
   workspace layout, `documents/` read-only, `output/` for deliverables, `task.json` off limits) and loads its
   `docx`, `pptx` and `xlsx` skills by default. honed appends its own instruction to every task (`LAB_CONTRACT`,
   `honed/benchmark/formats.py`) and the seed configuration has no skills. Our baseline starts from a different
   place, and a "gain" may only win back what LAB's harness gives for free.
5. **Records miss parts of the setup.** `verifications.jsonl` records the harness, model, sandbox, grader and the
   benchmark's labels, but not the image digest, honed's version, the judge prompt, the task contract, the document
   extractor or the split's fingerprint.

### Learning from experience

6. **Dev is both the lesson and the exam.** The recipe reflects on the release's worst dev runs (`reflect`) and gates
   candidates on the same dev runs (`verify`). What is learned from 24 cases is judged on those 24 cases.
7. **Reflection is not the agent's own.** A separate reflector, started by the recipe, reviews the worst runs. The
   agent that did the work never reflects on it. In-session `/reflect` cannot work in a run today: the skill is not
   installed in the run's project, `honed` is not in the image, the run's project is not a git repository (which
   `honed reflect` requires), and `honed reflect submit` writes to `~/.honed/learning.sqlite` inside the container's
   temporary home, which is deleted. The skill also waits for a user to say the work is done, and a headless run has
   no user.
8. **A round that is not promoted repeats itself.** The next round reflects on the same release runs again, and the
   curator does not see the change that lost.
9. **1,127 of LAB's 1,251 tasks are unused.** They are in neither dev (24) nor test (100), across all 24 practice
   areas (18 to 147 each).

### Running it

10. **A report only when a change is proposed.** `report.html` is written for a round with a proposal
    (`honed/evolve/round.py`); other rounds leave `round.log`, `progress.html` and `decision.json`.
11. **`examples/legal-bench/run.sh`** defaults to a temporary folder (the workspace and runs are lost), always ends
    with the 100-case test run, and stops at the first round a usage limit interrupts (`set -e`), where running the
    script again would set the project up again.

## Requirements

Each requirement has an acceptance criterion a test or a pilot run can check.

### Phase 1: comparable numbers

**R1. Experiment identity.** One fingerprint of everything that changes a score: the configuration's content, the
harness and its version, the model under test, the grader (kind, model, prompt hash, temperature, extractor), the
task contract's hash, the benchmark's source commit, the split's fingerprint, runs per case, the sandbox image's
digest, and honed's version.
- It is the key of every runs folder and is written into `run.json`, `benchmark.json` and `verifications.jsonl`.
- *Accept:* changing any one of these and running again makes new runs instead of reusing old ones. `Benchmark.load`
  of a folder made under another identity is refused. A record lists every field.

**R2. A LAB-compatible grader.** `LabGrader`: LAB's judge prompt word for word, `claude-sonnet-4-6` by default at
temperature 0, one call per criterion, the agent's output built as LAB builds it (the criterion's deliverables
matched by LAB's rules, the same extractors, the whole output folder when a criterion names none).
- `AnthropicModel` gains `temperature`.
- *Accept:* on recorded runs, its verdicts agree with LAB's own `evaluation/run_eval.py` on at least 95% of
  criteria, and the report of that check is committed. The grader's description records the prompt's hash.

**R3. A LAB-parity task and baseline.** A task contract that matches LAB's harness: its system prompt preamble and
the `output/` and `documents/` layout, instead of `LAB_CONTRACT`. A seed configuration `lab-parity` with LAB's
`docx`, `pptx` and `xlsx` skills. The current bare seed stays, labelled as such.
- *Accept:* a run's project and prompt are what LAB's harness would give the same task (checked by a test on a
  synthetic task). Both seeds can be named as baselines.

**R4. Records with provenance.** Every record carries the identity (R1) and the arm (R8).
- *Accept:* two records can be compared only when their identities differ in the factors their arms vary; anything
  else is refused with the field that differs.

### Phase 2: learning from experience

**R5. Train and monitor splits.** `split.json` gains `train` (the unused tasks minus monitor) and `monitor` (48
tasks, two per area, never learned from). A seeded sampler draws a round's `TRAIN_PER_ROUND` tasks (default 24, one
per area), none the release has run before.
- `monitor` is held out from learning: the leak guard covers it as it covers dev and test.
- *Accept:* `honed benchmark split` can draw them; the splits are disjoint; two runs with the same seed and round
  draw the same tasks.

**R6. The agent reflects on its own, inside the episode.** On a train run the agent has the `reflect` skill from the
start and decides itself when to use it, before anything is graded. It never sees a score, a
criterion or the grader's evidence, as in real use, where there is no rubric.
- The `reflect` skill is installed in the project of train runs only, beside the configuration and never as part of
  it. Dev, monitor and test runs do not have it, so reflecting never changes a run that is compared.
- `honed` is in the sandbox image, at the version of the host.
- The run's project is made a git repository (`git init`) before the session starts.
- `HONED_INDEX` points into the run's folder, so the reflections outlive the container.
- A reflection judges the configuration the run used, by its revision, and is imported into the candidate's journal.
  A run may leave several, each on the work since the last.
- **The skill's description is the only trigger**, and it changes for every user of honed, not only here. The agent
  does not wait to be asked. It reflects after recovering from a mistake or a wrong turn, when it learns or notices
  something that would help future work, when a substantial piece of work is finished, before the context is
  compacted, and, when no user is there to say the work is done, before its final answer. It does not reflect on a
  trivial session, or when nothing happened since its last reflection.
- The skill's steps say to recover from a mistake first and reflect then, and to reflect before the final answer: a
  headless run's last message is its result (the Verifier saves it as `.verifier/answer.md`), so it must stay the answer.
- Neither the task nor a hook asks for a reflection. A forced one invites filler, which the curator would take as
  evidence. A `Stop` hook that reminds the agent once is a fallback: opt-in, and an arm of its own if it is tried.
- Every train run records its reflections and what triggered each. A run without one stays without one: no separate
  reflector fills the gap.
- The pilot reports **misses** (runs that graded badly and have no reflection) and **usefulness** (whether the
  reflections are specific enough to curate from). Grades serve this analysis only; the agent never sees them. Many
  misses mean rewording the skill first, and only then trying the hook.
- Its tokens are part of the train run's. Train runs are never scored against each other, so no decision depends on
  them; the cost report includes them.
- **Reflection after grading** is a switch (R8), used by arm A2. The skill is left out of the episode; once the run
  is graded, the Verifier installs it and resumes the session (`claude -p --resume <session id>`) with the criteria
  passed and failed, the grader's evidence, and a request to run `/reflect`. Its tokens are counted apart, and the
  run's grading does not change.
- *Accept:* with a scripted harness, a train run that reflects leaves its reflections in the candidate's journal with
  the run's revision and their triggers, and one that does not is recorded as such. The run's saved answer is the
  task's answer, not the reflection's. Nothing about grading is in the agent's project or prompt. Dev, monitor and
  test runs have no `reflect` skill. With the switch on, a graded run gets a second turn, and a harness without
  resume is refused with a clear error.

**R7. An experience step instead of reflecting on dev.** The benchmark recipe's round becomes: run the release on the
round's train tasks, reflect in session (R6), curate one change, guard against quoting test, monitor or dev, gate on
dev.
- Dev runs are never reflected on.
- The curator also sees the last rejected candidates of this release, with their diffs and scores.
- *Accept:* a scripted round reflects only on train runs, and a second round after a rejection shows the curator the
  rejected change.

**R8. Arms.** The design choices are switches of the recipe, and an arm is a named set of them, recorded with every
run.
- When to reflect: inside the episode, without the score (default), or after grading, with it.
- What feeds the curator: the reflections (default), none, or shuffled ones (placebo).
- What the curator may change: anything (default), instructions only, or mechanisms only.
- Candidates per round, and the gate (margin, significance).
- Static arms: a configuration that is only run, never evolved (the seed, a static expert prompt).
- *Accept:* each arm runs end to end in a scripted test, and its records name the arm.

**R9. The learning curve.** Every `MONITOR_EVERY` rounds (default 2) the release runs on monitor, recorded as such.
- *Accept:* the report shows each arm's monitor score by round.

### Phase 3: comparing and running

**R10. `honed benchmark compare`.** Arms side by side on the tasks they share: paired differences clustered by task,
bootstrap intervals and a sign test, the learning curve and its slope, the dev-vs-test gap, the gain on areas the arm
never trained on, context size over rounds, and cost per point.
- It refuses to compare records whose identities differ beyond what their arms vary (R4).
- *Accept:* on synthetic records it reproduces known differences and refuses a mismatched pair.

**R11. A report for every round.** `report.html` for every round, a proposal or not, with the round's decision.
- *Accept:* a round without a proposal leaves `report.html` beside `decision.json`.

**R12. A runner fit for long experiments.** `examples/legal-bench/run.sh` takes a persistent folder (required, or a
default under the user's home), `--no-test`, and carries on an interrupted round with `honed evolve` instead of
setting the project up again.
- *Accept:* stopping a round on `MAX_RUNS` and running the script again finishes it.

## The protocol these serve

- **Splits:** train (about 1,080 tasks, 24 drawn fresh each round), monitor (48), dev (24, the gate only), test
  (100, once per arm at the end). Dev and test are the harness-optimization study's, so its numbers stay comparable.
- **Arms:** A0 the seed (bare and LAB-parity), A1 honed in full (two seeds), A2 reflection after grading,
  A3 the placebo curator, A4 a static expert prompt at the same spend, A5 the seed run again (noise and judge
  drift). A1 against A0 is the claim; A2 against A1 is what knowing the score adds. Optionally today's recipe
  that reflects on dev, to show the overfitting.
- **Measures:** the pooled criterion pass rate is primary; all-pass is reported but too sparse to decide on (0 to 5%
  on 100 tasks is five tasks). Test-100 × 1 run detects a gain of about 3 points; use 2 runs if about 2 is
  expected. Rounds: 10 to 12.
- **Exploring safely:** try any number of arms on monitor and dev. Fix the arms to report before anything runs on
  test, and run each of them on test once.
- **Cost:** a pilot (3 rounds, 6 train tasks, a dev sample) to calibrate, roughly $150–400. A minimal credible study
  (A0, A1, A3, A4, one curve, one seed) roughly $4–8k; the full study $12–25k. Calibrate with the pilot before
  committing.

## Out of scope

- Harnesses other than Claude Code for R6. Codex, Pi and OpenCode keep the separate reflector for now.
- Vals' HLAB leaderboard: it scores a private task set honed cannot run.
- Publishing runs to a shared store, and running arms on several machines.
- Running the full study: this change builds what it needs; the pilot is the only paid run.

## Decisions

- The agent decides when to reflect, inside the episode, and does not know the score (R6). That is how honed is used,
  and it supports the stronger claim. The risk is a weak signal: on open-ended work the agent may not see that it
  did badly. Reflecting after grading, with the score, is arm A2 and measures how much that costs.
- The test split, the dev split and their ids stay the study's.
- The pooled criterion pass rate is the primary measure.
- The judge for comparable numbers is LAB's: `claude-sonnet-4-6` at temperature 0 with LAB's prompt.

## Open questions

- Should `LabGrader` call LAB's own evaluation code (a pinned dependency on harvey-labs) or reimplement it (R2)?
  Reimplementing avoids the dependency; calling it removes any doubt about fidelity.
- `TRAIN_PER_ROUND` and `MONITOR_EVERY` defaults: 24 and 2 are proposals to calibrate with the pilot.
- Whether the reflecting agent should also see the configuration's diff since the last release.
