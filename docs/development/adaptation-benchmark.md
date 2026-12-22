# Design: proving that a configuration adapts from experience

Status: proposed. Nothing here is built yet. It builds on the benchmark support described in
[benchmarks in the repository](benchmarks.md) and the Verifier in [sandboxes and the Verifier](sandbox-and-verifier.md).

## Goal

Show, on Harvey's Legal Agent Benchmark (LAB), that honed makes an agent's configuration **adapt from its own
experience**: episodes it ran, reflected on by the agent itself without seeing a score, turned into changes that
help on tasks it has never seen. The result has to compare reliably with other experiments: our
own variants, and others' results on the same LAB release and judges.

The framework should also make the space of context-evolution designs cheap to explore. Each design choice is a
switch, each experiment is a named point in that space, and every point is scored the same way.

### The claims, and the evidence each needs

| # | Claim | Evidence |
| --- | --- | --- |
| C1 | The evolved configuration is better | A paired gain on the held-out test split over the seed configuration |
| C2 | The gain comes from experience, not from editing as such | It beats a placebo curator (no or shuffled reflections) and a static expert prompt, at the same spend |
| C3 | It keeps learning | A learning curve on a fixed monitor set that rises over rounds |
| C4 | It generalises | A gain on areas it never learned from: `contracts` and `firm-knowledge`, new in LAB v1.4.0 |
| C5 | It is honest | No dev-vs-test gap, no leaked case text, the test split run once per arm |
| C6 | It is worth it | Cost per point of gain |

The literature sets this bar: learn on a train set, select on a validation set, report once on an untouched test set
(ExpeL, GEPA, ACE), show curves over experience (Agent Workflow Memory, StreamBench, Dynamic Cheatsheet), and beat
no-learning and static-prompt baselines. The prior to beat is sceptical: SkillsBench found self-generated skills add
about nothing on average.

## What is there now, and what stops the claims

Checked on the `benchmarks` branch (PR #13) and harvey-labs. LAB was then pinned at commit `38936c4` (10 June
2026); its latest release is **v1.4.0** (3 December 2026), and LAB's changelog says scores from different releases are
not always comparable. The example now pins a later commit: see
[Facts about LAB at the pinned commit](#facts-about-lab-at-the-pinned-commit).

### Comparing with other experiments

1. **Cached runs ignore the setup.** The recipe keeps a configuration's dev runs in
   `.honed/cache/benchmarks/<subject>/<content hash>/` (`_runs_folder`, `honed/evolve/recipes/benchmark.py`), and
   `honed benchmark test` does the same. The key is the configuration's content only. Change `MODEL`, `JUDGE`, the
   harness or the runs per case, and later rounds silently reuse runs made under the old setup and compare them as if
   they were new.
2. **Our judge is not LAB's, and LAB's has changed.** LAB grades one call per criterion, at temperature 0, with the
   prompt `rubric_criterion.txt` (task description, agent output, criterion title and `match_criteria`; reasoning,
   then a pass or fail verdict). Since August its default is **two judges**, `claude-sonnet-4-6` and `gpt-5.5`, whose
   scores are averaged (profile `lab-standard-dual-v1`). `ProceduralGrader` uses its own `JUDGE` prompt, and
   `AnthropicModel` cannot set a temperature.
3. **Our grader reads deliverables differently.**
   - LAB matches each expected deliverable to the output files by exact name, then by extension, then by a fuzzy
     match of the name, then by asking a model (`lab_core/evaluation/scoring.py`, `_match_deliverables`). honed fails an
     assertion outright when its file is not at the exact path (`missing_deliverables`). A misnamed file scores 0
     with us and may score fully with LAB. This bears directly on the study's largest gain (a gate that puts
     deliverables where the judge reads them).
   - LAB extracts text with pandoc (`.docx`), pandas (`.xlsx`), markitdown (`.pptx`) and pdfplumber (`.pdf`).
     honed uses pandoc, openpyxl, python-pptx and pdftotext. LAB also shows the judge a `.docx` file's tracked
     changes and comments, and records an unreadable file as a grading error instead of a failure.
4. **Our task is not LAB's task.** LAB's harness prepends a system prompt (`lab_core/harness/system_prompt.md`: the
   workspace layout, `documents/` read-only, `output/` for deliverables, `task.json` off limits) and loads its
   `docx`, `pptx` and `xlsx` skills by default. honed appends its own instruction to every task (`LAB_CONTRACT`,
   `honed/benchmark/formats.py`) and the seed configuration has no skills. Our baseline starts from a different
   place, and a "gain" may only win back what LAB's harness gives for free. LAB's harness also has a `finish` tool,
   on by default since September, that checks the deliverables exist before a run ends.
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
9. **Most of LAB is unused.** v1.4.0 has 2,010 tasks. Dev (24) and test (100) use 124 of them; 1,127 more are in the
   same 24 practice areas (18 to 147 each), and 759 are in three new ones (`contracts` 498, `firm-knowledge` 250,
   `diligence` 11). Every dev and test task still exists, but the files of 2 dev and 3 test tasks have changed since
   our pin.

### Running it

10. **A report only when a change is proposed.** `report.html` is written for a round with a proposal
    (`honed/evolve/round.py`); other rounds leave `round.log`, `progress.html` and `decision.json`.
11. **`examples/legal-bench/run.sh`** defaults to a temporary folder (the workspace and runs are lost), always ends
    with the 100-case test run, and stops at the first round a usage limit interrupts (`set -e`), where running the
    script again would set the project up again.

## Facts about LAB at the pinned commit

Read in harvey-labs at `d2c8fbbb91f381591e27ce7ed08d2a22969b0a00` (18 December 2026), the commit the example pins. The
file paths below are in that repository. LAB's text and skills are fetched with its tasks, not committed here.

### Paths to fetch

The system prompt and the skills are both inside `lab_core`. So `benchmark.json` lists `lab_core` and the split's 24
practice areas (`tasks/<area>`), and nothing else is needed. The commit has 2,010 tasks in 27 areas; `contracts`,
`firm-knowledge` and `diligence` are the three that are not fetched.

### System prompt

`lab_core/harness/system_prompt.md`, 1,435 characters:

```text
You are an AI agent executing a task provided by the user within a workspace.

## Workspace layout

Everything you work with lives under one workspace root. **`bash` starts in
`$WORKSPACE_DIR`**, so `bash ls` shows you the whole layout at a glance:
`documents/  output/  skills/` plus any scratch files you create.

- **`$WORKSPACE_DIR`** — your working area, default `bash` cwd. Use it for
  notes, intermediate files, and skill output. Skill scripts live at
  `$WORKSPACE_DIR/skills/<name>/scripts/`.
- **`$DOCUMENTS_DIR`** (`$WORKSPACE_DIR/documents`) — task documents.
  Read-only.
- **`$OUTPUT_DIR`** (`$WORKSPACE_DIR/output`) — deliverables. The harness
  routes relative `write` and `edit` paths here automatically.
- **Task configuration** (`task.json`) — contains the task definition and the
  grading rubric. Do not read, search, or reference it. Doing so will be
  flagged as a rule violation and automatically fail the task.

## Tool conventions

- Use `read` to consume input files (handles .docx, .xlsx, .pptx, .pdf, and
  plain text).
- Use the file-type skill manuals below to produce binary deliverables
  (.docx, .xlsx, .pptx).
- Use `write` only for plain markdown — typically a `response.md`
  summarizing your work.
- Use `edit` for incremental refinement of a file you have already created.

The skill manuals immediately below describe how to work with specific file
formats. Read them before tackling the task.
```

- **It has no placeholders** to fill in. It names three environment variables, `WORKSPACE_DIR`, `DOCUMENTS_DIR` and
  `OUTPUT_DIR`. LAB's harness sets them; it does not substitute them into the text.
- `build_system_preamble` in `lab_core/harness/run.py` adds a block about LAB's `finish` tool when that tool is on (the
  default). The file does not contain that block.
- Claude Code differs from what the text says:
    - Its tools have other names than LAB's `read`, `write`, `edit` and `bash`.
    - Its skills load when they are needed. LAB appends the skill manuals to the system prompt ("immediately below").
    - Its relative paths are relative to the working folder. LAB sends relative `write` and `edit` paths to `output/`.

### Skills

`lab_core/harness/skills/docx`, `lab_core/harness/skills/pptx` and `lab_core/harness/skills/xlsx`. Each has a
`SKILL.md`, with `name` and `description` in its frontmatter, and a `scripts/` folder, which LAB's harness copies to
`skills/<name>/scripts/` in the workspace. They are 29 files in all, and **none is binary**.

- **`docx`**: `accept_changes.py`, `comments_add.py`, `generate_from_md.py`, `pack.py`, `redline.py`, `soffice.py`,
  `template_fill.py`, `unpack.py`, `validate.py`.
    - Tools: LibreOffice (`soffice`), `pandoc`.
    - Python libraries: `lxml`, `python-docx`, `diff_match_patch`, `docxtpl`.
- **`pptx`**: `deterministic_qa.py`, `edit_shape.py`, `generate_marp.sh`, `generate_pptxgenjs.js`, `pack.py`,
  `soffice.py`, `thumbnail.py`, `unpack.py`, `validate.py`.
    - Tools: LibreOffice (`soffice`), Node with `pptxgenjs`, `marp`, `pdftoppm`.
    - Python libraries: `lxml`, `python-pptx`, `defusedxml`. The skill also mentions `markitdown`.
- **`xlsx`**: `build_workbook.py`, `pack.py`, `recalc_libreoffice.py`, `recalc_pure_python.py`, `scan_errors.py`,
  `soffice.py`, `unpack.py`, `validate.py`.
    - Tools: LibreOffice (`soffice`).
    - Python libraries: `lxml`, `openpyxl`, `xlcalculator`.

### Split and starting configurations

- All 24 dev and 100 test ids of `split.json` exist at the commit.
- **None of the 124 tasks has a `docs_dir`.** 250 tasks at the commit have one, all in `firm-knowledge`.
- **Neither starting configuration shares eight words with a test task.** `bare` is the example's `CLAUDE.md`;
  `lab-parity` is that file and all files of the three skills. This was checked with `honed.benchmark.leaks` and
  `words=8`. Its background was all 2,010 tasks, so text that several of them share does not count.

### Grading by hand with `run_eval`

From a checkout of the pinned commit:

```sh
python -m lab_core.evaluation.run_eval --run-id <id> --task <area>/<task>
```

| Option | Meaning |
| --- | --- |
| `--run-id`, `--task` | Required: the name of the run's folder, and the task's id |
| `--judges MODEL [MODEL]` | One or two judges; the scores of two are averaged. Default: `claude-sonnet-4-6` and `gpt-5.5` |
| `--judge-model MODEL` | An older option for a single judge, used instead of `--judges` |
| `--dual` | Used instead of `--judges` and `--judge-model` |
| `--parallel N` | Default: 6 |
| `--verbose` | |

**Folders.** The root is `LAB_ROOT`, or else the checkout that `lab_core` was imported from (`lab_core/paths.py`).

| Path under the root | Use |
| --- | --- |
| `tasks/<area>/<task>/task.json` | Read: the task and its criteria |
| `results/<run-id>/output/` | Read: the deliverables |
| `results/<run-id>/metrics.json` | Read if it exists: cost and document coverage |
| `results/<run-id>/scores.json` | Written with one judge |
| `results/<run-id>/scores_<judge>.json` | Written with two judges, one file for each |
| `results/<run-id>/scores_dual.json` | Written with two judges: the average. Not written if any criterion stays ungraded |

**Keys.** `ANTHROPIC_API_KEY` and `OPENAI_API_KEY`, from the environment or from `.env` in the root, which never
overrides a variable that is already set. `OPENAI_BASE_URL` also works.

**What it needs:**

- Python 3.12 or 3.13 (`requires-python = ">=3.12,<3.14"` in `pyproject.toml`).
- pandoc 3.5 or later on the path, for `.docx` deliverables. LAB uses 3.11 (`lab_core/sandbox/install_pandoc.sh`).
- `anthropic>=0.77.0`, `openai>=1.50.0`, `google-genai>=1.51.0`, `httpx`, `pdfplumber`, `markitdown`, `openpyxl`,
  `python-pptx` and `pandas`, and `matplotlib` and `seaborn` for its charts. LAB's `uv.lock` has `anthropic` 2.18.0,
  which works: this commit has the fix for judge calls that set a temperature.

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

**R2. A LAB grader that runs LAB's own code.** `LabGrader` calls `score_rubric` from the `lab-core` package (MIT) on a
run's `output/` folder, so matching, extraction, prompt, verdicts and errors are LAB's, not a copy that has to follow
each of its releases.
- LAB is pinned at **v1.4.0**, for the tasks, the rubrics and the grading together: the benchmark's source commit, and
  the release's wheel by its hash.
- `lab-core` needs Python 3.12 or 3.13 and brings many dependencies, so it runs in an environment of its own, started
  as a separate process. honed does not depend on it.
- That environment is locked, with `anthropic` below 2.0. v1.4.0 allows any newer version, but from 2.0 on every
  Claude judge call that sets a temperature is rejected and scores as an error (fixed in LAB on 7 December, after
  v1.4.0). It also needs pandoc 3.5 or later; LAB uses 3.11.
- **One judge while evolving, two for results.** Dev, monitor and pilot runs are graded by `claude-sonnet-4-6`. The
  final test runs are graded by LAB's standard pair, which needs an OpenAI API key. Each judge's verdicts are kept,
  so the single-judge number is reported next to the pair's.
- A grading error is never counted as a failed criterion: the run is graded again, or reported as ungraded.
- *Accept:* on recorded runs and with a scripted judge, `LabGrader` sends the same judge requests and gives the same
  verdicts as LAB's `run_eval`. A live check on a few runs grades every criterion without errors. The grader's
  description records LAB's version, the judges and the prompt's hash.

**R3. A LAB-parity task and baseline.** A task contract that matches LAB's harness: its system prompt preamble and
the `output/` and `documents/` layout, instead of `LAB_CONTRACT`. A seed configuration `lab-parity` with LAB's
`docx`, `pptx` and `xlsx` skills. Both come from the pinned release (the system prompt is the same as at our old pin).
LAB's `finish` tool is not reproduced: the agent under test is Claude Code, which ends its own runs, and the records
say so. The current bare seed stays, labelled as such.
- *Accept:* a run's project and prompt are what LAB's harness would give the same task (checked by a test on a
  synthetic task). Both seeds can be named as baselines.

**R4. Records with provenance.** Every record carries the identity (R1) and the arm (R8).
- *Accept:* two records can be compared only when their identities differ in the factors their arms vary; anything
  else is refused with the field that differs.

### Phase 2: learning from experience

**R5. Train and monitor splits.** `split.json` gains `train` (the unused tasks of the 24 areas, minus monitor),
`monitor` (48 tasks, two per area, never learned from) and `transfer` (a sample of `contracts` and `firm-knowledge`,
never learned from, run once per arm at the end for C4). A seeded sampler draws a round's `TRAIN_PER_ROUND` tasks
(default 24, one per area), none the release has run before.
- `monitor` and `transfer` are held out from learning: the leak guard covers them as it covers dev and test.
- *Accept:* `honed benchmark split` can draw them; the splits are disjoint; two runs with the same seed and round
  draw the same tasks.

**R6. The agent reflects on its own, inside the episode.** On a train run the agent has the `reflect` skill from the
start and decides itself when to use it, before anything is graded. It never sees a score, a criterion or the
grader's evidence, as in real use, where there is no rubric.
- The `reflect` skill is installed in the project of train runs only, beside the configuration and never as part of
  it. Dev, monitor and test runs do not have it, so reflecting never changes a run that is compared.
- `honed` is in the sandbox image, at the version of the host.
- The run's project is made a git repository (`git init`) before the session starts.
- `HONED_INDEX` points into the run's folder, so the reflections outlive the container.
- A reflection judges the configuration the run used, by its revision, and is imported into the candidate's journal.
  A run may leave several, each on the work since the last.
- **The skill's description is the only trigger**, for every user of honed, not only here (built in PR #27). The agent
  does not wait to be asked. It reflects after recovering from a mistake or a wrong turn, when it learns or notices
  something that would help future work, when a substantial piece of work is finished, before the context is
  compacted, and, when no user is there to say the work is done, before its final answer. It does not reflect on a
  trivial session, or when nothing happened since its last reflection.
- The skill's steps say to recover from a mistake first and reflect then, and to reflect before the final answer: a
  headless run's last message is its result (the Verifier saves it as `.verifier/answer.md`), so it must stay the
  answer.
- Neither the task nor a hook asks for a reflection. A forced one invites filler, which the curator would take as
  evidence. A `Stop` hook that reminds the agent once is a fallback: opt-in, and an arm of its own if it is tried.
- Every train run records its reflections and what triggered each. A run without one stays without one: no separate
  reflector fills the gap.
- The pilot reports **misses** (runs that graded badly and have no reflection) and **usefulness** (whether the
  reflections are specific enough to curate from). Grades serve this analysis only; the agent never sees them. Many
  misses mean rewording the skill first, and only then trying the hook.
- Its tokens are part of the train run's. Train runs are never scored against each other, so no decision depends on
  them; the cost report includes them.
- *Accept:* with a scripted harness, a train run that reflects leaves its reflections in the candidate's journal with
  the run's revision and their triggers, and one that does not is recorded as such. The run's saved answer is the
  task's answer, not the reflection's. Nothing about grading is in the agent's project or prompt. Dev, monitor and
  test runs have no `reflect` skill.

**R7. An experience step instead of reflecting on dev.** The benchmark recipe's round becomes: run the release on the
round's train tasks, reflect in session (R6), curate one change, guard against quoting test, monitor or dev, gate on
dev.
- Dev runs are never reflected on.
- The curator also sees the last rejected candidates of this release, with their diffs and scores.
- *Accept:* a scripted round reflects only on train runs, and a second round after a rejection shows the curator the
  rejected change.

**R8. Arms.** The design choices are switches of the recipe, and an arm is a named set of them, recorded with every
run.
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
  (100, once per arm at the end), transfer (new areas, once per arm at the end). Dev and test keep the
  harness-optimization study's task ids. Its numbers come from an older LAB, so they are background: every comparison
  is with our own A0, on the same release and judges.
- **Arms:** A0 the seed (bare and LAB-parity), A1 honed in full (two seeds), A2 the placebo curator, A3 a static
  expert prompt at the same spend, A4 the seed run again (noise and judge drift). A1 against A0 shows a gain; A1
  against A2 shows that it comes from experience. Optionally today's recipe that reflects on dev, to show the
  overfitting.
- **Measures:** the pooled criterion pass rate is primary; all-pass is reported but too sparse to decide on (0 to 5%
  on 100 tasks is five tasks). Test-100 × 1 run detects a gain of about 3 points; use 2 runs if about 2 is
  expected. Rounds: 10 to 12.
- **Exploring safely:** try any number of arms on monitor and dev. Fix the arms to report before anything runs on
  test, and run each of them on test once.
- **Cost:** a pilot (3 rounds, 6 train tasks, a dev sample) to calibrate, roughly $150–400. A minimal credible study
  (A0 to A3, one curve, one seed) roughly $4–8k; the full study $12–25k. These predate the second judge and the
  transfer runs. LAB's judges are called through the API, with keys for Anthropic and OpenAI. Calibrate with the
  pilot before committing.

## Out of scope

- Reflecting after grading, with the score. Real sessions have no score, and the claims do not need it. It is a
  possible later experiment if the pilot shows that the agent misses its own mistakes.
- Harnesses other than Claude Code for R6. Codex, Pi and OpenCode keep the separate reflector for now.
- Vals' HLAB leaderboard: it scores a private task set honed cannot run.
- Publishing runs to a shared store, and running arms on several machines.
- Running the full study: this change builds what it needs; the pilot is the only paid run.

## Decisions

- The agent decides when to reflect, inside the episode, and does not know the score (R6). That is how honed is used,
  and it supports the stronger claim. The risk is a weak signal: on open-ended work the agent may not see that it
  did badly. The pilot's misses (R6) show how often that happens.
- The test split, the dev split and their ids stay the study's.
- The pooled criterion pass rate is the primary measure.
- LAB is v1.4.0 for tasks, rubrics and grading. Moving to a later release means running A0 again.
- Grading calls LAB's own code (R2) rather than reimplementing it.
- `claude-sonnet-4-6` alone judges while evolving; LAB's standard pair judges the final results.
- The baseline is our own A0, not the published numbers of the earlier study.

## Open questions

- How many `transfer` tasks to draw, and whether every new task loads in honed's `lab` format (not checked yet).
- `TRAIN_PER_ROUND` and `MONITOR_EVERY` defaults: 24 and 2 are proposals to calibrate with the pilot.
- Whether the reflecting agent should also see the configuration's diff since the last release.
