# Design: proving that a configuration adapts from experience

Status: milestone 1 is built: an experiment learns on up to 24 tasks without a score, then its first and its last
version run the same held-out tasks. It is in `honed.experiment`, with `learn.sh` and `test.sh` in
`examples/legal-bench`, and is tested without model calls. Grading those runs is done by hand with LAB's own grader,
outside honed. [Milestone 2](#not-built-milestone-2) and [what comes after it](#not-built-left-for-later) are not
built.

It builds on [benchmarks in the repository](benchmarks.md) and the Verifier in
[sandboxes and the Verifier](sandbox-and-verifier.md). [Concepts](../concepts.md#experiment) defines the terms used
here, and the example's README (`examples/legal-bench/README.md`) says how to run an experiment.

## Goal

Show, on Harvey's Legal Agent Benchmark (LAB), that honed makes an agent's configuration **adapt from its own
experience**: the agent works on tasks, reflects on its work without seeing a score, and those reflections become
changes that help on tasks it has never seen.

The benchmark recipe (`honed/evolve/recipes/benchmark.py`) cannot show this:

- A score on the dev split decides which changes are kept, and the recipe reflects on runs of the same split. So dev
  is both the lesson and the exam.
- A separate reflector reviews the worst runs. The agent that did the work never reflects on it.
- Its grader is honed's, not LAB's: another prompt, other judges and another way to read the deliverables.
- It finds earlier runs by the configuration's content alone, so runs made with another model or judge are reused.

An experiment avoids all four. The recipe and `honed benchmark test` still work this way.

### The claims, and the evidence each needs

| # | Claim | Evidence | Today |
| --- | --- | --- | --- |
| C1 | The evolved configuration is better | A gain on the held-out test split over the starting configuration | The runs are made; grading is by hand |
| C2 | The gain comes from experience, not from editing as such | It beats a placebo curator (no or shuffled reflections) and a static expert prompt, at the same spend | Not built |
| C3 | It keeps learning | A learning curve on a fixed monitor set that rises | Not built |
| C4 | It generalises | A gain on areas it never learned from, such as `contracts` and `firm-knowledge` | Not built |
| C5 | It is honest | Learning sees no score, and a change that quotes a test task is thrown away | Built |
| C6 | It is worth it | Cost per point of gain | Not built; each run keeps its usage |

The literature sets this bar: learn on a train set, select on a validation set, report once on an untouched test set
(ExpeL, GEPA, ACE), show curves over experience (Agent Workflow Memory, StreamBench, Dynamic Cheatsheet), and beat
no-learning and static-prompt baselines. The prior to beat is sceptical: SkillsBench found self-generated skills add
about nothing on average.

## What is built: milestone 1

### Learning without a score

`learn.sh` works through the dev split's 24 tasks, or the first `--tasks N` of them, in an order drawn from a seed.
Each task is an **episode**: a new session with the installed version, then an evolution (with `--evolve-every N`,
after every N tasks).

- **The agent decides when to reflect.** A learning run's project has the reflect skill, and `honed` is in the image.
  Neither the prompt nor a hook asks for a reflection, because a forced one invites filler, which the curator would
  take as evidence. No separate reflector fills the gap when a session has none.
- **The agent sees no earlier ratings.** The project has no evolution workspace, whose journal holds them. Each run
  writes to a session index of its own (`HONED_INDEX`), which honed copies into the experiment's index when the session
  has finished.
- **An evolution is one `/evolve` round** with a recipe of the experiment's. It curates from the group's reflections on
  the installed version, then releases and installs the change at once, without a person.
- **No score is involved.** Nothing is graded and no judge's key is needed. The project holds no `task.json`. The
  curator runs in the sandbox, because on the host its read tools could reach the cached tasks and their criteria.
- **A change that quotes a test task is thrown away.** The curator is told never to write a matter's facts, names,
  figures or wording into the configuration, and each change is checked for text of the test split. The starting
  configuration is checked too, before the first run.

A learning run that failed, reached a limit or left a reflection unfinished is set aside, and the same command starts
that task again with the same version. An evolution that failed runs again from the reflections already kept. If it
left a proposal open or a release unfinished, `learn.sh` stops and says how to finish or discard it by hand.

At the end `learn.sh` prints honed's own measure: how many ratings were helpful and how many harmful, by episode and by
version. It is not LAB's score.

### Freezing

After the last episode the configuration is **frozen**: running `learn.sh` again shows the result and changes nothing.
The settings are fixed from the first start. Another model, seed, number of tasks, image, harness version or benchmark
is refused and named.

### The test before and after

`test.sh` runs the **first version** (the starting configuration) and the **last version** (the frozen one) once each
on the 100 tasks of the test split, or on a sample of them.

- It is refused before learning is finished, and when the last version has the first one's content.
- Test runs have no reflect skill and learn nothing, so reflecting never changes a run that is compared.
- The two versions of a task run next to each other, so a change at the provider affects both.
- A larger sample contains a smaller one. The same command makes only the runs that are missing.
- A run that reached its time limit is a result, since what it left can be graded. A run that failed in another way is
  tried again twice; then the test stops and names it.

The runs are not graded, and an ungraded run is never counted as failed.

### The setup record

Every learning and test run of an experiment records its setup in its `run.json`: the configuration's content, the
harness and its version, the model, the effort and the time limit, the task text, the benchmark's commit, the split,
the runs per task, the image and the run protocol. honed's version and the experiment's name are recorded too, but do
not count. `honed.verification.compare_setups` names the fields that make two runs not comparable. See
[Setup record](../concepts.md#setup-record).

Only an experiment's runs have one so far. The recipe's runs and those of `honed benchmark test` do not.

### LAB as it is

- **The pin:** the example's `benchmark.json` and `split.json` name LAB's commit
  `d2c8fbbb91f381591e27ce7ed08d2a22969b0a00`; the first pin was `38936c4`. The dev and test task ids are still those of
  the harness-optimization study. LAB says that scores from different releases are not always comparable, so the
  baseline is the experiment's own first version, not the study's numbers.
- **The text:** a task's prompt is LAB's `system_prompt.md`, word for word, then the task's instructions. It is not
  part of the configuration. The project has `documents/` and an empty `output/`, and `WORKSPACE_DIR`, `DOCUMENTS_DIR`
  and `OUTPUT_DIR` hold the paths of the project and of these two folders.
- **The skills:** the default starting configuration, `lab-parity`, adds LAB's `docx`, `pptx` and `xlsx` skills to the
  example's `CLAUDE.md`. Without them, a gain might only win back what LAB's harness gives for free. `bare` is that
  `CLAUDE.md` alone.
- **Fetched, not committed:** the text and the skills come from the pinned checkout. The cache notes which paths it
  holds, and fetches again when one is missing. A `lab` benchmark without `lab_core` in its `paths` gets an error that
  says what to add.
- **`docs_dir`:** a task that has one is refused when it is selected to run.

The agent is still Claude Code, not LAB's own. LAB's text is in the prompt and not in the system prompt, skills load
when they are needed, there is no `finish` tool, and the container has network access.

## Grading by hand

LAB's grader, `lab_core.evaluation.run_eval`, scores the test runs. The person who runs the experiment starts it, from
the LAB checkout in honed's cache, on copies of the runs' `output/` folders. honed does not start it, read its scores
or add them up. The README has the steps and a script for all runs of a test.

- **It is LAB's own code,** so matching the deliverables, extracting their text, the judge prompt and the verdicts are
  LAB's. honed's grader differs in each of these.
- **It has a Python environment of its own,** outside honed's, with Python 3.12 or 3.13. The package `lab-core` on PyPI
  is not Harvey's and must not be installed.
- **It works with `anthropic` 2.** An earlier version of this note asked for an older one, because LAB v1.4.0's judge
  calls that set a temperature fail with version 2. The pinned commit has the fix, and its lock file has 2.18.0.
- **The judges are LAB's standard pair,** `claude-sonnet-4-6` and `gpt-5.5`, whose scores are averaged. Their keys are
  kept apart from the agent's credentials, which its container gets.
- **A criterion without a verdict is not a failed one.** LAB then writes no average, and the run has to be graded
  again.

The options, folders and requirements are in [Grading by hand with `run_eval`](#grading-by-hand-with-run_eval).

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

## Not built: milestone 2

- **Automatic grading.** `grade.sh` will start LAB's `run_eval` for each test run in a separate process, check that
  every criterion has a verdict from every judge, and try a failed grading again. Then one **result table** shows the
  two versions side by side: the pooled criterion pass rate (the main measure), the all-pass rate, and the tokens and
  cost per task.
- **The `lab` extra.** `honed[lab]` will install the libraries LAB's grader imports, with `anthropic` 2, so that
  grading runs with honed's own Python.
- **Test attempts and `--again`.** A finished test cannot be repeated in the same experiment today. An attempt will be
  a new set of runs, kept beside the earlier ones.
- **A round that is safe to repeat.** A stop inside a round's `run` or `apply` can leave a proposal open or a release
  half made, which a person has to finish or discard. Both will go on from where they stopped, for `/evolve` too.
- **Runs folders keyed by the setup.** The recipe and `honed benchmark test` will name their runs folders by the setup
  record's key and the grader, so another model, image or judge makes new runs. `Benchmark.load` and a resumed
  `Verifier.verify` will refuse old runs that have no setup record.
- **`honed benchmark check`** will report a split's tasks that have a `docs_dir`, and a missing `lab_core`, as problems
  of the benchmark.

## Not built: left for later

None of these is specified in detail.

- **Train and monitor splits.** Learning uses the dev split's 24 tasks. The same 24 practice areas have 1,127 more
  tasks that are in neither dev nor test. A `train` split would draw fresh tasks from them, and a `monitor` split would
  be held out from learning. A `transfer` split would come from areas never learned from (C4).
- **The learning curve.** Versions between the first and the last are never tested. Running some of them on `monitor`
  would show whether the configuration keeps improving (C3).
- **Arms and the placebo.** An arm is a named set of design choices: what feeds the curator (the reflections, none, or
  shuffled ones as a placebo), what it may change, and static configurations that are only run. A gain over the placebo
  would show that it comes from experience (C2). Today `--arm` only names an experiment.
- **`honed benchmark compare`.** Arms side by side on the tasks they share, with paired differences, intervals and cost
  per point. It would refuse runs whose setup records differ in anything but what the arms vary.
- **A report for every round.** `report.html` is written only for a round with a proposal.

## Out of scope

- Reflecting after grading, with the score. Real sessions have no score, and the claims do not need it.
- Harnesses other than Claude Code in an experiment.
- Vals' HLAB leaderboard: it scores a private task set honed cannot run.
- Publishing runs to a shared store, and running experiments on several machines.

## Decisions

- The agent decides when to reflect, inside the session, and does not know a score. That is how honed is used, and it
  supports the stronger claim. The risk is a weak signal: on open-ended work the agent may not see that it did badly.
- Learning has no gate: every change that quotes no test task is released, also one that makes the agent worse. The
  test shows what the changes came to together.
- Dev and test keep the harness-optimization study's task ids.
- The pooled criterion pass rate is the primary measure. The all-pass rate is too sparse to decide on: 5% of 100 tasks
  is five tasks.
- Grading uses LAB's own code rather than a copy that has to follow each of its releases.
- The baseline is the experiment's own first version, on the same pin and judges. Moving the pin means a new
  experiment.
