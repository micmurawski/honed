# Requirements: learn on the job, then measure it on LAB

Agreed in an interview on 21 December 2026. Starting point: `docs/development/adaptation-benchmark.md` (a proposal,
not built). Where the two differ, this document wins, and R14 brings that one in line.

## Problem

honed evolves an agent's configuration from its own reflections, but nothing shows whether the agent gets better.
Today's benchmark recipe cannot show it either:

- It keeps a change only when a judge scores it higher, so the score steers the learning. We want an agent that
  adapts from its own experience, with no score.
- It reuses earlier runs by the configuration's content alone. Runs made with another model, judge or image are
  silently compared as if they were the same.
- Its judges are honed's, not those of Harvey's Legal Agent Benchmark (LAB), and its task text is not LAB's.
- In-session reflection does not work inside a benchmark run: the reflect skill is not installed there, `honed` is not
  in the image, the project is not a git repository, and the reflections are deleted with the container's home.

## What we build

An experiment in three steps, each a bash script in `examples/legal-bench`:

1. **Learn.** The agent works through 24 LAB tasks, one session each. It reflects during the session when it sees fit.
   After each session honed evolves the configuration from those reflections and installs it; the next task starts in
   a new session with it. No score is involved. Then the configuration is frozen.
2. **Test.** The first and the last version each run the same 100 held-out tasks, without learning.
3. **Grade.** LAB's own grader scores those runs, outside the learning, and the two versions are shown side by side.

This follows the design of the [harness-optimization
study](https://huggingface.co/spaces/joelniklaus/harness-optimization) (24 development tasks to improve on, one
before-and-after test on 100 unseen tasks), with one deliberate difference: the study used LAB scores to reject bad
changes, and we do not.

## Users

- **The maintainer**, who runs the experiment on their own machine and wants to know whether evolving helps.
- **Others who evolve a configuration with honed**, who can repeat the experiment. Their `/evolve` and `/reflect` do
  not change.

## Terms

- **Episode:** one task, worked on in one session, with the evolution that follows it.
- **Experiment folder:** the folder given to the scripts. It holds the project, every version, the runs and the
  scores of one experiment.
- **First and last version:** the configuration before the first episode, and after the last one.

## Requirements

### Learning

**R1. An episode learns from its own work.** `learn.sh` gives the agent one task in a new session with the current
version and the reflect skill. After the session, honed curates a new version from the reflections made in it,
releases it and installs it. The next episode uses it. Nobody approves the change.
- *Accept:* in a test with a scripted agent and curator, three episodes with reflections give three new versions, and
  each episode's project holds the version released by the one before it. No episode continues an earlier session.

**R2. Reflection works inside a run, and is the agent's choice.** The reflect skill's description is the only trigger:
neither the task nor a hook asks for a reflection, and no separate reflector fills a gap. For this, a learning run has
the reflect skill installed beside the configuration (not as part of it), `honed` in the image at the host's version,
a git repository as its project, and a session index (`HONED_INDEX`) in the experiment folder, so that reflections
outlive the container.
- *Accept:* a scripted run that calls `honed reflect begin` and `submit` leaves its reflection in the experiment
  folder after the container is gone, with the version it judged and its trigger. The run's saved answer is the
  answer to the task, not the reflection. When the image's `honed` version differs from the host's, `learn.sh` stops
  before the first run and says how to rebuild the image.

**R3. No reflection, no evolution.** When a session leaves no reflection, the version stays as it is and the next
episode starts. The episode is recorded as having none.
- *Accept:* a scripted episode without a reflection makes no curator call and no new version.

**R4. Learning never sees a score.** No LAB score, criterion or judge output is in the agent's project, its prompt, or
what the curator reads. Learning does not run a grader, and does not need the judges' keys.
- *Accept:* a test checks that the project, prompt and curator input of an episode hold no text of the task's
  criteria, and that `learn.sh` runs without the judges' keys.

**R5. A change that quotes a test task is thrown away.** The existing check (`Suite.leaks`) runs on each new version
before it is released.
- *Accept:* when the curator copies a passage from a test task, no version is released, the episode records why, and
  the next episode uses the version before.

**R6. The tasks, their order, and the end.** The tasks are the 24 of the `dev` split, one per practice area, each used
once. A seed (default 0) sets the order. `--tasks N` uses the first N of that order. `--evolve-every N` (default 1)
evolves after every N episodes, from all their reflections; an unfinished group is evolved at the end. After the last
episode the configuration is frozen: `learn.sh` run again says that learning is finished and changes nothing.
- *Accept:* the same seed gives the same order twice. With `--tasks 5 --evolve-every 2` and scripted reflections, the
  curator runs three times. More than 24 tasks is refused.

**R7. Stop on failure, and resume.** When a task, a reflection or an evolution fails, or a usage limit is reached,
`learn.sh` stops with an error that says what failed and in which episode. The same command continues from there.
- A reflection has failed when it was begun and never accepted. That differs from a session with none (R3).
- A task that did not finish starts again from the beginning, with the same version. Finished work is never repeated:
  when only the evolution failed, only the evolution runs again.
- Changing a setting on resume (model, seed, tasks, image) is refused, with the setting named.
- *Accept:* tests stop an experiment in the task, in the reflection, in the evolution and on a limit. Each time the
  same command finishes it, with the same number of episodes and versions as an uninterrupted one.

**R8. honed's own measure.** For each episode and each version, the experiment shows how many ratings in the
reflections were helpful and how many harmful, and the difference. It is never combined with LAB's score.
- *Accept:* for scripted reflections with known ratings, the counts by episode and version are right. An episode
  without reflections shows none, not zero.

### Testing and grading

**R9. The before-and-after test.** `test.sh` runs the first and the last version on the 100 tasks of the `test` split,
once each, without the reflect skill and without evolving.
- `--sample N` runs only N of them, the same N for both versions, as a cheap trial. It is labelled as a sample
  everywhere. A later full run keeps the sample's runs.
- It refuses to start before learning has finished.
- It can be stopped and resumed. A version that has finished the full test is not run on it again without `--again`.
- When both versions have the same content (nothing was learned), it says so and stops before any run.
- *Accept:* scripted tests cover each point above, and check that both versions ran the same tasks.

**R10. Only LAB grades.** `grade.sh` starts LAB's own `lab_core.evaluation.run_eval` on finished runs, unchanged. honed
adds no judge, prompt or averaging of its own.
- LAB's standard pair of judges is the default (`claude-sonnet-4-6` and `gpt-5.5` at the pinned commit). `--judges`
  passes one or two others on to LAB.
- LAB's score files stay beside the run they grade, in the experiment folder, and are never committed.
- A grading that fails, or that leaves a criterion ungraded, is tried again twice. Then the command fails and names the
  run. The agent's work is kept, and an ungraded criterion is never counted as failed. The same command grades only
  what is missing.
- Grading again with other judges does not need new runs, and does not overwrite the first scores.
- *Accept:* with a local stand-in for both APIs, `grade.sh` gives the same scores as `run_eval` started by hand on the
  same files. An API that always fails gives an error, no score, and untouched runs.

**R11. The result.** `grade.sh` ends with one table: for the first and the last version, the pooled rate (the share of
all criteria passed: the main measure), the all-pass rate (tasks with every criterion passed), tokens and cost per
task, and the difference. It says when the numbers come from a sample.
- With two judges, each rate is worked out per judge and then averaged, as LAB does.
- *Accept:* on synthetic score files the table shows the known values and differences.

### Knowing what is compared

**R12. Every run records its setup.** The record holds: the configuration's content, the harness and its version, the
model, the hash of the task text around the instructions, the LAB commit, the split's fingerprint, the runs per task,
the image's digest, a run protocol number (raised by hand when honed changes how it runs tasks), honed's version, and
the experiment's name (the folder's, unless `--arm NAME` sets another).
- Runs are reused only when all of these are the same, except honed's version and the experiment's name, which are
  recorded only. An upgrade of honed therefore does not repeat finished runs; asking for it (`--again`) does.
- Grading records its own setup beside the scores: the judges, the LAB commit, the hash of LAB's judge prompt, and
  pandoc's version.
- A Python function says whether two records can be compared: only when they differ in nothing but what the caller
  names (by default the configuration). Otherwise it names the fields that differ. `grade.sh` uses it before it
  prints a comparison.
- The benchmark recipe and `honed benchmark test` use the same key for their runs folders.
- *Accept:* changing each field in turn makes new runs. Changing only honed's version does not. Two records that differ
  in the model are refused, and the message names the model.

**R13. LAB as it is.** The benchmark is pinned to the newest LAB commit,
`d2c8fbbb91f381591e27ce7ed08d2a22969b0a00` (19 December 2026), and moves only when someone changes the pin.
- Tasks, grading code, task text and skills all come from that one commit. honed's source fetch gets `lab_core` and
  the 24 practice areas of the splits, not all of LAB (more than 1.4 GB).
- **Never install `lab-core` by name:** the package of that name on PyPI is not Harvey's.
- A new extra, `honed[lab]`, installs the libraries LAB's grader needs, in honed's own environment, with
  `anthropic` 2. It needs Python 3.12 or 3.13 and pandoc 3.5 or later; `grade.sh` checks both, and the judges' keys,
  before any model call. honed without the extra keeps working on Python 3.11.
- A `lab` task's prompt is LAB's own `system_prompt.md`, word for word, followed by the task's instructions. It
  replaces `LAB_CONTRACT` and is not part of the configuration, so it cannot evolve. `WORKSPACE_DIR`, `DOCUMENTS_DIR`
  and `OUTPUT_DIR`, which it names, are set in the sandbox.
- A new starting configuration, `lab-parity`, has LAB's `docx`, `pptx` and `xlsx` skills as Claude Code skills, so
  they can evolve. It is what `learn.sh` starts from. The example's bare configuration stays, and `--seed-config bare`
  starts from it. The example's image has the tools the skills' scripts call.
- What still differs from LAB's harness is listed in the example's README: the text is in the prompt and not the
  system prompt, skills load when needed, there is no `finish` tool, and the container has network access.
- A task whose documents honed would miss (one with `docs_dir`) is refused by name, not run without them.
- *Accept:* on a synthetic task the prompt is the pinned text plus the instructions, and the project holds
  `documents/`, `output/` and the skills, and no `task.json`. `honed benchmark check` finds all 124 task ids at the new
  commit.

### Documentation

**R14. The documents agree with the code.**
- `docs/development/adaptation-benchmark.md`: learning without scores, freeze and test, LAB's grading outside the
  loop, and what is left for later. Correct its claim that LAB's grader needs `anthropic` below 2: the pinned commit
  supports it.
- `docs/concepts.md`, `docs/guides/benchmarks.md`, `docs/reference/cli.md` (where a command changes), the example's
  README and `CHANGELOG.md`.
- The example's README takes a reader from nothing to a result: installing, building the image, the two key files, the
  three commands, what each costs in runs and judge calls, and how to resume.
- *Accept:* the documentation builds with `--strict`.

## How it is used

```sh
pip install -e '.[lab]'
docker build -t honed-legal examples/legal-bench

examples/legal-bench/learn.sh ~/lab/run1 --model claude-sonnet-5-5   # 24 tasks, evolving after each; then frozen
examples/legal-bench/test.sh  ~/lab/run1 --sample 10                 # optional: a cheap trial
examples/legal-bench/test.sh  ~/lab/run1                             # first and last version, 100 tasks each
examples/legal-bench/grade.sh ~/lab/run1                             # LAB's scores, side by side
```

`--model` is required, so that a changed default cannot change a result unnoticed. Each script checks what it needs
first (Docker, the image, keys, pandoc) and says what is missing. Before spending anything it prints how many runs or
judge calls it will make.

## Existing data

- **Cached runs, records and journals** from earlier versions are neither deleted nor migrated. Old runs have no setup
  record, so they are never reused as scores. `replay` and `estimate` still read them, and old records still show in
  the report. Comparing one is refused with "no setup recorded".
- **The benchmark recipe** (`honed/evolve/recipes/benchmark.py`) stays, with its own graders and its score check. Only
  its runs folder key changes (R12).
- **`lab` benchmarks** get LAB's text (R13). One pinned to a commit without `lab_core` in its `paths` gets an error
  that says what to change in `benchmark.json`. None of this is on `main` yet, so few people can be affected.
- **Workspaces, installs, `/evolve` and `/reflect`** do not change.

## Privacy

- The grader sends the agent's work on LAB's public tasks to Anthropic and OpenAI. The agent and the curator use
  Anthropic. No session of the user's own projects is read or sent.
- An experiment's sessions and reflections go into its own index, never into the user's `~/.honed/learning.sqlite`.
- The judges' keys are in a file of their own and never enter the agent's container.
- No LAB task text, transcript or score file is committed to this repository. Fixtures are small and synthetic.

## Out of scope

- Agents other than Claude Code: learning, the example and its image are for Claude Code only for now. The setup
  record is not tied to a harness, so `honed benchmark test` with Codex, Pi or OpenCode keeps working and gets it too.
  Antigravity cannot run tasks and stays refused.
- LAB's newer areas: `contracts`, `firm-knowledge` and `diligence`.
- A baseline learning run without evolving, a placebo experiment, and a general `honed benchmark compare` command.
- Repeating the study exactly (its model, its harness code, its LAB commit). That means running its own repository.
- Changes to the report page.
- Running the paid experiment. The maintainer starts it.

## How we know it works

1. Automated tests, which never call a model, cover every *Accept* above. Lint, types and the documentation build pass.
2. Then the maintainer runs it for real, small: `learn.sh --tasks 3`, `test.sh --sample 3`, `grade.sh`. It works when
   all three finish, every criterion is graded, and at least one reflection was made.
3. The experiment itself answers whether evolving helps. A negative answer is a valid result, not a defect.

## Decisions

1. **Scope:** the measuring part (R1 to R4 of the proposal) and the learning loop, both in this job.
2. **No scores in learning.** Every change is installed without a check that it helps. In the study most changes were
   rejected by such a check, so some of ours will hurt, and only later reflections can correct them. This is accepted.
3. **Evolve after every episode,** as the default.
4. **Stop after one pass over the 24 tasks,** fixed in advance. Stopping by test results would spoil the test.
5. **Compare the first and last version on 100 unseen tasks.** The study's 63.4% cannot be our baseline: it used
   another model, another agent and an older LAB. Its gain (16.7 points) is context, not a direct comparison.
6. **LAB's grading runs unchanged, from a bash script.** honed keeps no judges.
7. **LAB's newest commit, in honed's own environment.** Checked during the interview: honed and `lab-core` 1.4.0
   install together with `anthropic` 2.23 and no conflicts. v1.4.0's Claude judge fails with `anthropic` 2, by LAB's
   own report; commit `a04b5d4` fixes it, and the pinned commit includes that fix. The fix was tried here only against
   a stand-in API, and the pinned commit itself was not. The task files are the same as in v1.4.0.
8. **An upgrade of honed does not repeat paid runs** by default.
9. **Tests never call a model; benchmark commands do.**

### Defaults nobody discussed

Chosen while writing. Change them freely when the specification is reviewed.

- The curator uses the same model as the agent.
- Reaching a run's time limit fails the task while learning (R7). In the test it is a result: LAB grades whatever is
  in `output/`, as the study did.
- The names of the options `--sample`, `--seed-config` and `--arm`, and seed 0.
- A thrown-away change (R5) does not stop the experiment.

## Risks

- **Weak signal.** The agent may not notice that it did badly, so it may reflect little or on the wrong things. The
  episodes without a reflection (R3) and the counts (R8) show it.
- **Noise.** One run over 100 tasks shows a gain of about 3 points or more. A smaller one needs more runs.
- **Cost.** The study paid $120 to $160 per 100-task run with a cheaper model and one judge. We need two such runs, with
  two judges.
- **Size.** This is much more than the proposal's first phase, and may need more than the factory run's $30 budget.
