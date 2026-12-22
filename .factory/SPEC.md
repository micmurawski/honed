# Specification: learn on the job, then measure it on LAB

It covers requirements R1 to R14 of the interview of 21 December 2026. "LAB" is Harvey's Legal Agent Benchmark, at
commit `d2c8fbbb91f381591e27ce7ed08d2a22969b0a00`, called "the pinned commit" below.

**Not checked while writing:** LAB's repository could not be read from this checkout. What this spec says about LAB
comes from the requirements and from `docs/development/adaptation-benchmark.md`. [Facts to confirm in
LAB](#facts-to-confirm-in-lab) lists what to read at the pinned commit before building the parts that depend on it.

## Problem and solution

honed evolves an agent's configuration from its own reflections, but nothing shows whether the agent gets better. The
benchmark recipe cannot show it: a score decides which changes are kept, earlier runs are reused by the
configuration's content alone, the judges and the task text are not LAB's, and in-session reflection does not work in
a run's container.

We build an experiment in three steps, each a bash script in `examples/legal-bench`, all working on one **experiment
folder**:

1. `learn.sh`: the agent works through up to 24 LAB tasks, one session each, and reflects when it sees fit. After
   each session honed curates, releases and installs a new version from those reflections. No score is involved. At
   the end the configuration is frozen.
2. `test.sh`: the first and the last version each run the same 100 held-out tasks, without learning.
3. `grade.sh`: LAB's own grader, unchanged, scores those runs, and one table shows the two versions side by side.

Every run records its setup. Runs are reused, and scores compared, only when the setups allow it.

The scripts stay thin. The logic is Python in honed, so tests can drive it with scripted runtimes. It reuses the
existing round, curator, session index, leakage scan and runtimes. The new parts are a way to run tasks without
grading them, the setup record, the experiment, and the call to LAB's grader.

## Scope of this build: milestone 1

This build is **milestone 1**, a walking skeleton: learn on up to 24 tasks, then run the first and the last version on
the same test tasks. Everything else in this spec is **milestone 2**, built later on top of it. Where a section below
describes milestone 2 behaviour, the rule in this section applies instead, and the section is marked
"(milestone 2)". A task must not build or test milestone 2 behaviour.

**In milestone 1:**

- Stories 1, 2, 3, 4 and 6 in full.
- Story 5, simplified (see "Resuming" below): a stopped session starts again with the same version; a failed
  reflection repeats the session; changed settings are refused and named; an option left out keeps its stored value.
- Story 7, simplified: `test.sh` is refused before learning has finished; `--sample N` runs the same N tasks for both
  versions and says it is a sample; running it again makes only the missing runs, and a larger `--sample` or the full
  test keeps the finished ones; a last version with the first one's content stops before any run; test runs have no
  reflect skill. When every asked run exists, `test.sh` says so and makes none. There are no attempts and no
  `--again`.
- Story 10, for the experiment only: every learning and test run records its setup, and the comparison function
  exists and is tested. A setting that differs from the stored one on resume is refused and named.
- Story 11, except the `honed benchmark check` changes: LAB's text, folders, variables and skills, the new pin, the
  source fetch that notes its paths, `docs_dir` refused when a task is selected, and the error for a missing
  `lab_core`.
- Story 12, limited to: the example's README (learning, testing, how to grade the runs by hand with LAB's `run_eval`,
  the four differences from LAB's harness), `docs/development/adaptation-benchmark.md`, `docs/concepts.md` for the
  new terms, and `CHANGELOG.md`. `mkdocs build --strict` passes.

**Resuming in milestone 1.** The experiment records finished steps, as designed. On a new call:

- a session that did not finish, or that left a failed reflection, is set aside and run again with the same version;
- an evolution whose outcome is not recorded is run again from the reflections already kept, **if** the project's
  workspace has no open proposal and no unfinished release. Otherwise `learn.sh` stops and says how to finish or
  discard the proposal by hand (`honed evolve apply` or `honed evolve discard`), then run it again. Making a round's
  `run` and `apply` safe to repeat is milestone 2;
- an episode whose outcome is recorded is never run again.

**Milestone 2 (not built now):** stories 8 and 9 (`grade.sh`, LAB grading inside honed, the `lab` extra, the result
table); test attempts and `--again`; the image or setup changing between test calls beyond the refusal above; making
the round's `run` and `apply` safe to repeat, and the eight stop points between steps of an evolution; keying the
benchmark recipe's and `honed benchmark test`'s runs folders by the setup, `Benchmark.load` and `Verifier` refusing
old runs, and old copies of the recipe; the `honed benchmark check` changes; the other documents in the
Documentation table.

## User stories

"The maintainer" is whoever runs the experiment. Scripted runtimes stand in for the agent and the curator in every
automated scenario.

### 1. Learn from one's own work (R1, R2, R3)

As the maintainer, I want each task to improve the configuration for the next one, so that the agent learns on the
job.

- **Given** three tasks whose sessions each leave a reflection, and a curator that makes a change each time, **when**
  I run `learn.sh`, **then** three new versions are released, each episode's project holds the version released by the
  one before, and each episode is a new session.
- **Given** a run that calls `honed reflect begin --trigger …` and `honed reflect submit`, **when** its container is
  gone, **then** the reflection is in the experiment folder's session index with the version it judged and its
  trigger, and the run's saved answer is the answer to the task.
- **Given** a session without a reflection, **when** it ends, **then** no curator is called, no version is made, the
  episode is recorded as having none, and the next one starts.
- **Given** reflections after which the curator changes nothing, **when** the evolution ends, **then** the version
  stays and the episode records the curator's reason.
- **Given** an image whose `honed --version` differs from the host's, **when** I run `learn.sh`, **then** it stops
  before any run and prints the command that rebuilds the image.

### 2. Learn without a score (R4)

As the maintainer, I want learning to be blind to grading, so that the result supports the claim.

- **Given** a synthetic task whose criteria hold a unique text, **when** its episode runs, **then** that text is not
  in the project, the prompt or the curator's input, and the project holds no `task.json`.
- **Given** no judges' keys, and honed without the `lab` extra, **when** I run `learn.sh`, **then** it works.

### 3. Throw away a change that quotes a test task (R5)

- **Given** a curator that copies a passage of a test task, **when** its change is checked, **then** nothing is
  released, the episode records which file quotes which task, and the next episode uses the version before.

### 4. Choose the tasks and the pace (R6)

- **Given** the same seed, **when** the order is drawn twice, **then** it is the same.
- **Given** `--tasks 5 --evolve-every 2` and a reflection in every session, **when** learning finishes, **then** the
  curator has run three times: after episodes 2, 4 and 5.
- **Given** `--tasks 25`, **when** I run `learn.sh`, **then** it is refused.
- **Given** that learning has finished, **when** I run the same command again, **then** it says so, shows the
  counts, and changes nothing.

### 5. Stop and resume (R7)

Milestone 1 builds the simplified form in [Scope](#scope-of-this-build-milestone-1); the evolution cases below
are milestone 2.

- **Given** a task that fails or reaches its time limit, **when** `learn.sh` stops, **then** the error names the step
  and the episode, and the same command starts that task again from the beginning with the same version.
- **Given** a reflection that was begun and never accepted, **when** the session ends, **then** `learn.sh` stops with
  an error that names the reflection. The same command runs that episode's session again.
- **Given** an evolution that failed, **when** I run the command again, **then** only the evolution runs again.
- **Given** a usage limit in the task or in the evolution, **when** it is hit, **then** the same command finishes the
  experiment later.
- In each case the finished experiment has as many episodes and versions as an uninterrupted one.
- **Given** a started experiment, **when** I pass another model, seed, number of tasks, image or `--arm`, **then** it
  is refused and the setting is named.
- **Given** an experiment started with `--tasks 5`, **when** I resume it without `--tasks`, **then** it still has five
  tasks.

### 6. See honed's own measure (R8)

- **Given** reflections with known ratings, **when** `learn.sh` ends, **then** it prints, for each episode and each
  version, how many ratings were helpful, how many harmful, and the difference.
- **Given** an episode without reflections, **then** its row says "none", not 0.

### 7. Test before and after (R9)

Milestone 1 builds the simplified form in [Scope](#scope-of-this-build-milestone-1); attempts, `--again` and
`grade.sh` below are milestone 2.

- **Given** learning that has not finished, **when** I run `test.sh`, **then** it is refused.
- **Given** `--sample 10`, **when** the test runs, **then** both versions run the same 10 tasks, and every output
  says that it is a sample.
- **Given** a stopped test, **when** I run the command again, **then** only the missing runs are made.
- **Given** a finished `--sample 10`, **when** I run:
  - `test.sh`, **then** the same attempt makes the 90 missing runs of each version;
  - `test.sh --again`, **then** the same happens, because the full test was not finished yet;
  - `test.sh --sample 10 --again`, **then** a new attempt runs the 10 tasks again.
- **Given** `--sample 20` stopped halfway, **when** I run `test.sh`, **then** the same attempt goes on to all 100
  tasks and keeps the finished runs.
- **Given** a finished full test, **when** I run `test.sh` again, **then** no run is made. With `--again`, a new
  attempt runs both versions again and the earlier runs are kept.
- **Given** a finished full test and a newer attempt that is not finished, **when** I run `grade.sh`, **then** it
  grades the earlier attempt and says that a newer one is unfinished.
- **Given** an attempt with runs still missing, and an image that has changed since it started, **when** I run
  `test.sh`, **then** it is refused and the image is named. With `--again`, a new attempt makes new runs.
- **Given** a last version with the first one's content, **when** I run `test.sh`, **then** it says that nothing was
  learned and stops before any run.
- **Given** any test run, **then** its project has no reflect skill.

### 8. Grade with LAB's grader (R10) (milestone 2)

- **Given** a local stand-in for both judges' APIs, **when** I run `grade.sh`, **then** the scores equal those of
  `run_eval` started by hand on the same files.
- **Given** an API that always fails, **when** I run `grade.sh`, **then** each failed grading is tried three times in
  all, the command fails and names the run, no score is shown, and the run is unchanged.
- **Given** some graded runs, **when** I run `grade.sh` again, **then** only the missing gradings are made.
- **Given** finished scores, **when** I pass other `--judges`, **then** the same runs are graded again and the first
  scores stay.
- **Given** a missing key, an old pandoc or an unsupported Python, **when** I run `grade.sh`, **then** it says what is
  missing before any model call.

### 9. Read one result (R11) (milestone 2)

- **Given** synthetic score files with known verdicts, **when** the table is made, **then** it shows the known pooled
  rate, all-pass rate, tokens and cost per task for each version, and the differences.
- **Given** two judges, **then** each rate is worked out per judge and then averaged.
- **Given** a sample, **then** the table says so.

### 10. Compare only what is comparable (R12)

Milestone 1: the experiment's runs only. The recipe, `honed benchmark test` and old runs are milestone 2.

- **Given** finished runs of the benchmark recipe or of `honed benchmark test`, **when** any one keyed field of the
  setup changes, **then** new runs are made. (`honed benchmark test` still asks for `--again` first when the
  configuration was tested before.) **When** only honed's version changes, **then** the runs are reused.
- **Given** the runs of an experiment, **when** only honed's version differs, **then** they are reused. When a keyed
  field differs, `test.sh` refuses, as in story 7.
- **Given** two records that differ in the model, **when** they are compared, **then** the comparison is refused and
  names the model. Two that differ only in honed's version or the experiment's name are comparable.
- **Given** two runs with the harness's default model, **when** they are compared, **then** the comparison is refused
  because the model is unknown.
- **Given** a run from an earlier honed, **when** it is compared, or loaded or resumed to reuse its score, **then** it
  is refused with "no setup recorded", and nothing is deleted.

### 11. Run LAB as it is (R13)

- **Given** a synthetic task, **when** its project and prompt are made, **then** the prompt is the pinned text plus the
  instructions. The project holds `documents/`, `output/` and the skills, and no `task.json`.
- **Given** the example's benchmark, **when** I run `honed benchmark check`, **then** all 124 task ids are found.
- **Given** a selected task with a `docs_dir`, **when** it would run, **then** it is refused by name.
- **Given** a `lab` benchmark without `lab_core` in its `paths`, **when** it is loaded, **then** the error says what
  to add to `benchmark.json`.

### 12. Follow the documentation (R14)

- **Given** only the example's README, **when** a reader follows it, **then** they can install, build the image, write
  the two key files, run the three commands, resume them, and know what each costs in runs and judge calls.
- **Given** the example's README, **then** it contains the four differences from LAB's harness listed under
  [Documentation](#documentation).
- **Given** the changed documents, **when** `mkdocs build --strict` runs, **then** it passes, and no document says that
  LAB's grader needs `anthropic` below 2.

## Design decisions

### Modules

| Module | Responsibility | Depends on |
| --- | --- | --- |
| **Task run** (part of verification) | Prepare a fresh project with one configuration, run the agent once, and keep what it left. It knows nothing about grading. | runtimes, sandbox, evals |
| **Setup record** (part of verification) | What a run was made with: the record, its key, and whether two records can be compared. | none of the others |
| **Verifier** (exists) | As today, on top of the task run: it runs, then grades. | task run, setup record |
| **Suite and the `lab` format** (exist) | LAB's text, the folders a task needs, the pinned skills, and the refusal of `docs_dir`. | source fetch |
| **Experiment** (new package) | The experiment folder, learning, testing, and honed's own measure. | all of the above, evolve, curation, sessions |
| **LAB grading** (part of the new package) | Hand a finished run to LAB's grader in a separate process, check that it graded everything, read its scores, make the table. | setup record, source fetch |
| **The scripts** | Check what is needed, find the credentials, call the experiment. No other logic. | the experiment |

Sessions, reflection, curation and benchmark never import the experiment package.

- *Rejected: a `honed experiment` command group.* The requirements name three scripts as the interface, and a public
  command would have to stay stable.
- *Rejected: the logic in bash.* Resuming and refusing need tests that no shell script gives us.
- *Rejected: a mode of the benchmark recipe.* The recipe is built around its score check, which learning must not have.

### Running a task without grading it

A task run takes a case, a configuration, a runtime and a folder. It makes a fresh project, copies the case's files,
creates the folders the case asks for, installs the configuration, runs the agent, and keeps the project, the final
answer, the session's transcript, the usage, the time, and the setup record. A run is finished only when its
`run.json` is written, as today.

- **A run without a grading says so.** It is never shown or counted as failed. Code that needs a grading refuses such
  a run.
- **Variables:** a case can name environment variables for the agent's process. The runtime's `task` takes them, for
  all four harnesses that run tasks and in both sandboxes.
- **Learning runs** also get a new git repository as their project, the reflect skill (installed as its own agent
  beside the configuration, as `honed skills install reflect` does), and `HONED_INDEX`.
- *Rejected: a grader that passes or fails everything.* Its results would look like scores.

### Reflection inside a run

- `honed reflect` already works for a project without an evolution workspace: it judges the installed configuration,
  leaves honed's own skills out, and asks the default question. A learning run uses that. The project never gets the
  workspace, because its journal holds earlier ratings, which a reflector must not see.
- **One index per run, then one per experiment.** `HONED_INDEX` points to an index that belongs to this run, in a
  folder outside the project that the container can write to. When the session has finished, honed copies its session
  and reflections into the experiment's index. So the agent cannot read earlier reflections, the container and the
  host never write to one database at once, and the reflections of a run that is repeated do not count.
  - *Rejected: mounting the experiment's index into each container,* for those three reasons.
- **The version it judged.** Inside the run the reflection records only the hash of the content. On import honed
  compares that content with the version the episode installed, and records the full revision (`version@rev_…`), which
  the curator needs.
- A reflection on other content (the agent edited its own configuration during the task) is kept and shown, but it is
  not curated from: its citations are of other lines. An episode with only such reflections evolves nothing, and says
  why.
- **A failed reflection** is a marker that was begun and has no accepted answer when the session ends, even if
  another reflection in that session was accepted.
- Nothing else asks for a reflection: not the prompt, not a hook, not a separate reflector.

### Learning

**An episode** is a session, then the evolution when its group is complete. `--evolve-every N` groups N episodes. A
group's reflections all judged the same version, because the version changes only between groups.

**Evolution** is one existing `/evolve` round on the experiment's own project, with a recipe of the experiment's:

1. Take the group's reflections. With none, stop: no curator call.
2. Curate one candidate with the packaged curate prompt, plus one instruction: never write a matter's facts, names,
   figures or wording into the configuration.
3. Run `Suite.leaks` for the test split on the candidate. On a leak, propose nothing and record what was quoted.
4. Apply the proposal at once: release it and install it into the experiment's project.

Using a round keeps its journal, its report, its lock and its way of resuming.

Before the recipe returns, it writes the group's outcome to disk: the candidate to propose, no change (with the
curator's reason), or thrown away (with what was quoted). A group with an outcome is never curated again.

- A change that was thrown away stays on its candidate branch, and its reflections stay in the index. Later episodes
  do not see them.
- The curator runs in the sandbox, with the agent's model. On the host its read tools could reach the cached LAB
  tasks, criteria included.
- The first version is checked for leaks before the first run. If it quotes a test task, `learn.sh` stops and names
  the passage: otherwise every later version would be thrown away for text the curator did not write.

**Order:** the `dev` split, shuffled by the seed. `--tasks N` takes the first N.

**Resuming.** The experiment's state is a list of steps already finished, each written only after its results are on
disk. On a new call:

| Where it stopped | What happens next |
| --- | --- |
| In the session, by an error, a time limit or a usage limit | The unfinished run is set aside, never counted, and the session starts again with the same version |
| After the session, with a failed reflection | The same: the reflection is part of the session, and no episode continues an earlier session |
| In the evolution | Only the evolution runs again, from the reflections already kept |
| After the curation, before the proposal is open | The round is finished from the curated candidate, without a curator call |
| With the proposal open, or partly applied | The proposal is applied, from the first step not done yet. No second version is made |
| After the installation, before the episode is recorded | The episode is recorded; nothing else runs |
| After an outcome without a proposal, before the episode is recorded | The same |

Repeating the session after a failed reflection costs a whole task again. That follows from the rules: a reflection
cannot be added later, and a failed one must not be counted as none.

**Making a round safe to repeat (milestone 2).** Today a round has two gaps, so the round's `run` and `apply` change, for `/evolve`
too. A round that is not interrupted gives the same result as now.

- **`run`** creates the proposal's branch and forgets the round's state before it checks the proposal out. A stop there
  loses the curation. New order: create the branch, check it out, and only then remove the candidates' worktrees and
  the round's state. After an earlier stop the same round resumes, and its recipe finds the candidate already curated.
  If the state is left behind with the proposal already open, `apply` and `discard` remove it, so a discarded
  proposal cannot come back.
- **`apply`** releases, moves `main`, deletes the proposal's branch and installs. Repeated after a stop, it fails today:
  the release's branch exists, or no proposal is open any more. New: it first writes a note in the project's local
  cache with the version and the proposal's commit, and removes it as its last step. When the note is there, `apply`
  goes on from the first step not done:
  - a half-written release (edited files without a commit) is undone and made again;
  - a release commit without its branch gets the branch;
  - a release branch at that commit is taken as it is; one at another commit is still an error;
  - moving `main` and deleting the proposal's branch are skipped when done; installing and pushing are repeated.
- While the note is there, the other commands that change the workspace (a round, amend, discard, ignore, rollback)
  refuse and say to run `honed evolve apply` again. Otherwise the next round would take the old installed files for
  hand edits and undo the release.
- *Rejected: recovery in the experiment only.* It would repeat the round's knowledge of its branches, and `/evolve`
  users have the same two gaps.

**Settings** are written at the first start: model, seed, tasks, evolve-every, starting configuration, image digest,
time limit, harness version, LAB commit, split fingerprint, and the experiment's name.

- An option left out on resume keeps its stored value; it does not mean the default. `--model` is therefore required
  only at the first start.
- An option given with another value is refused and named. That includes `--arm`: finished runs already carry the
  name, so it cannot change.
- The image is looked up on every call, by `HONED_BENCHMARK_IMAGE` or its default name. An image rebuilt under the
  same name has another digest and is refused.

More rules for learning:

- **honed's version during learning.** The image must have the host's version, and the image's digest is a setting.
  So a learning run that has started must be finished with the honed it started with. The error says so and names
  that version. After learning, honed can be upgraded without a new image: test runs do not use `honed` in the
  container.
- One command at a time works on an experiment folder; a second one is refused.
- A folder inside honed's own repository is refused, so LAB's texts cannot be committed there by accident.

### honed's own measure

The number of ratings on the `usefulness` scale that are `helpful`, and that are `harmful`, and the difference. Each
judgment counts once, however many sections it cites. An episode counts the reflections of its session. A version
counts every reflection that judged it. `learn.sh` prints both tables at the end, and when it is run again.
`grade.sh` never shows them, so they cannot be mistaken for LAB's score.

### Testing

- **Which tasks:** the `test` split. A sample is the first N in an order drawn from the experiment's seed, because the
  split is sorted by practice area. A larger sample contains the smaller one.
- **Order of runs:** the two versions of a task run next to each other, so a change at the provider during the test
  affects both.
- **Finished:** a set of tasks is finished in an attempt when every one of its tasks has a result for both versions.
  Each call asks for one set: the first N tasks with `--sample N`, else all 100.
- **Attempts:** the first call starts attempt 1. After that, every call looks at the newest attempt only:

  | The set asked for, in the newest attempt | Without `--again` | With `--again` |
  | --- | --- | --- |
  | Not finished | Its missing runs are made in that attempt | The same |
  | Finished | No run is made | A new attempt is started for that set |

  So the same command always continues a stopped test, and `--again` only repeats what is finished. Earlier attempts
  are always kept. Before spending anything, the command prints the attempt and the number of new runs.
- **The setup is fixed when an attempt starts.** If runs are missing and the image or another keyed field has changed
  since, `test.sh` refuses, names the field, and says that `--again` starts a new attempt. This is the one case where
  `--again` starts one although the set is not finished.
- **What counts as a result:** a finished session, and a run that reached its time limit: LAB grades whatever is in
  `output/`.
- **What does not:** a run that failed in another way. It is tried again twice; then `test.sh` stops and names it.
  A usage limit stops at once. The same command continues.
- The experiment keeps its own list of test runs. They are not written to `verifications.jsonl`, whose records hold
  scores.

### Grading (milestone 2)

`grade.sh` works on the newest attempt in which a set that was asked for is finished, and there on the largest such
set: the full test, or else the largest sample. So an unfinished newer attempt does not hide an earlier result; the
command says that there is one. `--attempt N` picks another attempt. Without any finished set, it says to run
`test.sh`.

For each run and judge set, honed:

1. builds, in a folder of its own, the layout LAB's `run_eval` expects, from a copy of the run's output. The run
   itself is never written to;
2. starts `python -m lab_core.evaluation.run_eval` in a separate process, with honed's own Python and the fetched
   source on its path. LAB is never installed as a package. The judges' keys are given to this process only;
3. checks that every criterion of the task has a verdict from every judge. An error, a missing file or a missing
   verdict is a failed grading, tried again twice. A partial score is never kept as a score;
4. keeps LAB's files beside the run, under the key of the grading's setup, and writes that setup next to them.

The key of the grading's setup makes other judges a new set of scores beside the first.

If any run stays ungraded, the command grades the others, then fails, names the runs, and prints no table.

**The table.** For the first and the last version, and their difference:

| Row | Meaning |
| --- | --- |
| Pooled rate (main measure) | Criteria passed out of all criteria, per judge, then averaged over the judges |
| All-pass rate | Tasks with every criterion passed, per judge, then averaged |
| Tokens per task, cost per task | The agent's own usage in the test. The judges' cost is not included |

The heading names the experiment, the attempt, the versions, the number of tasks, the judges, and "sample" when it is
one. A run that reported no usage (a time limit) is left out of the usage averages, and the table says how many were.
Before the table is printed, the comparison below must accept the runs' setups and the gradings' setups.

- *Rejected: calling LAB's scoring functions from honed's process.* `run_eval` is the entry point a person would use,
  and the requirement is to match it.
- *Rejected: an environment of its own for LAB.* It was the proposal's design. The interview found that the libraries
  install together.

### The setup record

One record per run, written into `run.json`, and into the summary files of a verification.

| Field | Part of the key |
| --- | --- |
| Configuration's content (the hash, without the version label) | yes |
| Harness, and its version as the harness in the sandbox reports it | yes |
| Model | yes |
| Hash of the task text around the instructions | yes |
| Benchmark source and commit; without a commit, a hash of the cases and their files | yes |
| Split's fingerprint (always of the whole split) | yes |
| Runs per task | yes |
| Image digest | yes |
| Run protocol number | yes |
| Reasoning effort and time limit | yes |
| honed's version | no, recorded |
| Experiment's name | no, recorded |

- Effort and the time limit are not in the requirements' list. The Verifier can already change both, and both change
  a result.
- The digest is the local image's ID, because an image built on the machine has no registry digest. Rebuilding can
  change it, and then new runs are made.
- **Fields without a value.** Every Verifier run gets a record, also outside Docker and outside a benchmark. Two
  values stand for a missing one:
  - `null`: the field does not apply, or is left to a default that another field pins. It equals only `null`.
  - `"unknown"`: the field applies, but honed cannot tell its value. For reuse it equals `"unknown"`. In a comparison
    it equals nothing: the comparison is refused and names the field as unknown, unless the caller lets that field
    differ.

  | Case | What is recorded |
  | --- | --- |
  | No sandbox (`unsafe_host=True`) | Image `null` |
  | A sandbox other than `Docker`, or an image whose ID cannot be read | Image `"unknown"`, unless the sandbox reports one |
  | A skill's `evals.json` | Task text and split `null`; the source is the hash of the cases and their files |
  | A benchmark whose data is committed with the project | The source is the hash of the whole benchmark, since no commit pins it |
  | A format without text of its own around the task | Task text `null` |
  | No model given | Model `"unknown"` |
  | A scripted or custom runtime, or a version that cannot be read | Harness version `"unknown"`, unless the runtime reports one |
  | No effort given | Effort `null`: the default that belongs to the harness's recorded version |
  | No experiment | Experiment's name `null` |

- **The unknown model, decided:** runs with the harness's default model are reused for each other when everything else
  is the same, the harness's version and the image included. The recipe's default is `MODEL = None`: without this rule
  it would pay for the release again in every round, and no stopped verification could be resumed. The provider can
  still change the default behind it, so the recipe and `honed benchmark test` print a warning that says to name the
  model. The experiment does not accept `"unknown"` in any keyed field.
- **The run protocol number** is a constant, raised by hand when honed changes how it prepares or runs a task. A
  comment beside it, and the development docs, say when.
- A sample is a set of tasks, not another setup, so a full run keeps its runs.
- **The grading's setup:** the judges, the LAB commit, the hash of LAB's judge prompt, and pandoc's version.

**Comparing.** A Python function takes two records and the fields allowed to differ (default: the configuration). It
returns the other fields that differ; none means comparable. The two fields that are only recorded never count. A
missing record gives "no setup recorded". Gradings are compared with the same function, and none of their fields may
differ.

**(Milestone 2.) The benchmark recipe and `honed benchmark test`** name their runs folder by this key. They also grade inside that
folder, so the folder's name includes the grader too: kind, model, and the hash of its prompt. Otherwise runs graded
by one judge would be reused as if another had graded them. To grade kept runs with another judge without running the
agent again, `honed benchmark replay` with a fix that does nothing already works, and the guide will say so.

### LAB as a benchmark

- **Source:** the example's `benchmark.json` pins the new commit, with `lab_core` and the 24 practice areas in its
  `paths`, and `split.json` names the same commit. The task ids and fingerprints do not change.
- **The cache notes which paths it holds.** Today it is found by repository and commit only, so someone who adds
  `lab_core` to an existing pin would keep getting the old checkout. A checkout that lacks a wanted path is fetched
  again.
- **Prompt:** LAB's `system_prompt.md` from the checkout, word for word, then the task's instructions.
  `LAB_CONTRACT` is removed. The text is not part of the configuration.
- **Folders and variables:** `documents/` and an empty `output/` exist before the run. `WORKSPACE_DIR`,
  `DOCUMENTS_DIR` and `OUTPUT_DIR` hold their paths as the agent sees them.
- **`docs_dir`:** a task that has one is refused when it is selected to run, and `honed benchmark check` reports it
  for the tasks of a split. Loading the whole benchmark does not fail because of a task nobody runs.
- **Starting configurations:** `lab-parity` (default) has LAB's `docx`, `pptx` and `xlsx` skills, taken from the
  checkout when the experiment is set up. They are not committed to this repository. `bare` is the example's present
  configuration.
- **Image:** the tools the skills' scripts call, pandoc 3.5 or later, a pinned Claude Code version, and `honed`. The
  build takes the honed to install as an argument. Its default is the published release with the checkout's version
  number, so the documented build command stays as it is; a test keeps the two equal. For unreleased work, the
  argument can name a git reference or a wheel.
  - The check compares version numbers only. Unreleased code with an unchanged number passes it, and the README says
    so. The commands a run needs, and `HONED_INDEX`, exist in the last release (0.4.3).

### Command line

```text
learn.sh FOLDER --model MODEL [--tasks N] [--evolve-every N] [--seed N] [--seed-config lab-parity|bare]
                [--timeout SECONDS] [--arm NAME]
test.sh  FOLDER [--sample N] [--again] [--parallel N]
grade.sh FOLDER [--judges MODEL[,MODEL]] [--attempt N]
```

| Option | Default |
| --- | --- |
| `--tasks` | 24, the maximum |
| `--evolve-every` | 1 |
| `--seed` | 0 |
| `--seed-config` | `lab-parity` |
| `--timeout` | 3600 seconds, as in the recipe. `test.sh` uses the experiment's |
| `--arm` | the folder's name |
| `--parallel` | 4 |
| `--judges` | LAB's standard pair, `claude-sonnet-4-6` and `gpt-5.5` |
| `--attempt` | the newest attempt with a finished set |

These are the defaults of the first `learn.sh`; a resumed one keeps the stored settings.

- The image and the agent's credentials come from `HONED_BENCHMARK_IMAGE` and `HONED_BENCHMARK_ENV`, as for `run.sh`.
  The judges' keys come from a second file, `HONED_JUDGES_ENV`, by default `~/.config/honed/judges.env`. It is never
  given to a container.
- Each script first checks what it needs and lists everything that is missing. It then prints how many runs or judge
  calls it will make. It does not ask for confirmation.
- Exit status 0 means the step is complete. Any other status comes with what failed, where, and that the same command
  continues.
- The scripts work with the bash 3.2 of macOS.
- `honed benchmark` keeps its commands and options. `check` reports two more problems: a missing `lab_core`, and
  `docs_dir` tasks in a split.

### Python API

- The setup record, its key and the comparison are public in `honed.verification`.
- Learning, testing and grading are functions of the experiment package. They take the folder, the settings, and
  optionally the runtime and the curator. Tests pass scripted ones; the scripts pass none.
- `Runtime.task` gains an optional set of environment variables. `Eval` gains optional variables and folders to
  create. Existing calls and `evals.json` files work unchanged.

### The experiment folder

| Holds | Contents |
| --- | --- |
| Settings and progress | The settings, the name, and one record per episode: task, version used, result, reflections with their triggers, version made or why none |
| The project | The configuration as installed, and its evolution workspace with every version |
| The index | The experiment's sessions and reflections |
| Learning runs and test runs | One folder per run: project, answer, transcript, usage, setup record |
| Scores | Beside each test run, one folder per grading setup |

honed sets the index for its own process too, so the user's `~/.honed/learning.sqlite` is never opened.

### The extra (milestone 2)

`honed[lab]` lists the libraries LAB's grader imports, at the versions the pinned commit asks for, and `anthropic` 2.
It does not list `lab-core`: the PyPI package of that name is not Harvey's. honed itself still supports Python 3.11;
only `grade.sh` requires 3.12 or 3.13, and it checks that itself.

### Facts to confirm in LAB

Read these at the pinned commit before building the part that uses them. If one is different, change this spec.

| Fact | Used by |
| --- | --- |
| The options of `run_eval`, the folder layout and files it expects, where it writes, and what it does with existing files | Grading |
| How its score file shows verdicts per judge, an ungraded criterion and an error | The check for missing verdicts, the table |
| What it does when `output/` is empty (a run that reached its time limit early) | Grading. LAB's answer is taken as it is; if it is an error, such a run can never be graded and the design needs a decision |
| The names of the keys' variables, and whether the API addresses can be set by a variable | The key check, the stand-in APIs |
| That `system_prompt.md` has no placeholders to fill in, and names the three variables | The prompt |
| Whether the skills are text only. honed's skill files are text, so a binary file would have to be refused or left out by name | `lab-parity` |
| Whether either starting configuration shares eight words with a test task | The leak check of the first version |
| Whether any of the 124 tasks has a `docs_dir` | The split |
| The list of libraries, and the files outside `lab_core` that it reads | The extra, `paths` |

## Concepts

Changes to `docs/concepts.md`:

- **Experiment** (new): learning, testing and grading of one configuration, in one experiment folder.
- **Episode** (new): one task, worked on in one session, with the evolution that follows it.
- **First and last version** (new): the configuration before the first episode, and after the last one.
- **Starting configuration** (new): what an experiment starts from, `lab-parity` or `bare`.
- **Setup record** (new): what a run was made with; its key decides reuse, and the comparison decides what may be
  compared.
- **Run protocol** (new): the number that says how honed prepares and runs a task.
- **Verifier** (changed): its runs are task runs, which can also be made without grading.
- **Grading** (changed): LAB's grading is outside honed's graders, and an ungraded run is not a failed one.
- **Benchmark suite** (changed): the `lab` format uses LAB's own text, and runs folders are named by the setup.
- **Reflections in the session index** (changed): an experiment has an index of its own, filled from each run's.
- **Round** (changed): an experiment applies its round's proposal at once, without a person.

## Harnesses

| Part | Claude Code | Codex, Pi, OpenCode | Antigravity |
| --- | --- | --- | --- |
| Learning, the example, its image | yes | no: out of scope in the requirements; the skills, the image and the check of in-session reflection were designed for Claude Code | no: cannot run tasks |
| Setup record, runs folder key | yes | yes, through `honed benchmark test` and the recipe | no: cannot run tasks |
| LAB's text, folders and variables | yes | yes | no: cannot run tasks |

The experiment refuses a harness other than Claude Code by name. The reflect skill itself does not change for any
harness.

## Compatibility

Milestone 1 changes only the `lab` format (LAB's text, folders and variables, the new pin) and adds the
experiment. The runs-folder, `Benchmark.load` and recipe-copy rules below are milestone 2.

- **Workspaces, journals, indexes, `.honed/installed.json`:** no change and no migration. `/evolve` and `/reflect`
  behave as before, except that a round or an `apply` that was stopped can be run again. An `apply` that an earlier
  version left halfway has no note, and is still repaired by hand.
- **Cached benchmark runs:** never deleted, and never reused as scores. Two checks protect them, whoever calls:
  - `Benchmark.load` refuses a folder with a run that has no setup record. A caller that does not take the scores as
    current ones says so with an argument. `honed benchmark replay`, `honed benchmark estimate` and the function that
    reads the history for an estimate do that, so they still read old folders. Python code that loads an old folder
    needs the argument too; the error names it.
  - `Verifier.verify(resume=True)` compares each kept run's setup with the current one. If one has none, or another
    key, it stops before any run, names the folder and the field, and leaves the folder as it is.
    *Rejected: making those runs again in the same folder,* because it spends money unasked and mixes two setups.
- **An unfinished round or verification from before the upgrade** does not carry its benchmark runs on. The new recipe
  uses a new folder and makes them again.
- **`verifications.jsonl`:** new lines carry the setup. Old lines still load and still show in the report. Comparing
  one is refused with "no setup recorded".
- **`honed benchmark test`:** still refuses a second test of a configuration without `--again`, and old records count
  for that.
- **Copies of the recipe in a project** keep their old folder names, by content only:
  - Where a folder of old runs exists for a configuration, the copy stops with one of the two errors above. Both say
    to copy the recipe again.
  - Without old runs the copy works as before, and its new runs have a setup record.
  - One gap stays, because the check would have to be in the copy's own code: once its runs are finished, a copy whose
    model, judge or image is changed loads them and reuses them. **Users must copy the recipe again after
    upgrading.** The changelog and the guide say so.
  - `run.sh` copies the recipe each time it runs, so its projects get the new one.
- **`lab` benchmarks:** get LAB's text, so their scores do not compare with earlier ones; the setup record shows it.
  A benchmark without `lab_core` in its `paths` gets an error that says what to add.
- **Fetched sources:** a cached checkout without a note of its paths is fetched again once.
- **`run.sh`** stays and uses the new pin.

## Testing

Milestone 1 tests only milestone 1 behaviour; rows for milestone 2 parts are left for later. No test calls a model,
needs Docker or needs the network. Fixtures are small and synthetic, with no LAB text.

| Boundary | How it is tested | Follow |
| --- | --- | --- |
| Learning (stories 1 to 6) | A scripted runtime that works in the project and calls the real `honed reflect` functions, and a scripted curator that uses the real MCP tools. Stop in each step, resume, and compare with an uninterrupted experiment | `Worker` and the recipe rounds in `tests/test_benchmark.py`, `ScriptedCurator` in `tests/test_curation.py`, `tests/test_reflect_live.py` |
| Between steps of an evolution | Stop at each point listed below and run again: one version in the end, and one curator call | `tests/test_evolve.py` |
| `/evolve` rounds | The same stops in `run` and `apply` with the default recipe; the other commands refuse while an apply is unfinished; a discarded proposal does not come back; an uninterrupted round is unchanged | `tests/test_evolve.py` |
| Attempts | Every case of story 7, and which attempt `grade.sh` picks in each | new |
| Old copies of the recipe | A copy of the present recipe, kept as a fixture. With finished old runs, and with half-finished ones, it stops with the message and the folder is unchanged. Without old runs it finishes a round | the recipe tests in `tests/test_benchmark.py` |
| The split at the pinned commit | Missing ids, `docs_dir` and a missing `lab_core`, on a synthetic source. The real 124 ids in a test that is skipped unless the pinned source is already in the cache | `test_the_cli_draws_a_split_and_checks_it` |
| No score in learning | A unique text in the criteria is searched for in the project, the prompt and everything the curator was given | the same |
| Testing (story 7) | The tasks, versions, runs and refusals, with a scripted runtime, including a time limit and a failed run | the resume tests in `tests/test_verification.py` |
| Grading | A small stand-in for `lab_core` in a synthetic source: complete, partial, failing, and failing once. It checks the retries, that runs are unchanged, and that keys reach only its process | `write_tasks` in `tests/test_benchmark.py` |
| The real LAB grader | Against local stand-in APIs, compared with `run_eval` started by hand. It needs the fetched source, the extra and pandoc, so it is skipped without them; the maintainer runs it before the first paid run | new |
| The table | Synthetic score files with known values, one and two judges, a sample, missing usage | new |
| Setup record | Change each field in turn; compare records; each row of the table of missing values; the unknown model reused but not compared; an old run without a record | the recipe tests in `tests/test_benchmark.py` |
| Task text, folders, variables | The prompt and project of a synthetic task; the variables in the command of each of the four harnesses | the task tests in `tests/test_verification.py`, `tests/test_sandbox.py` |
| Source fetch | A cached checkout that lacks a path is fetched again | the pinned source test in `tests/test_benchmark.py` |
| Old data | Records written by the present version still load and show; `replay` and `estimate` read its folders; `Benchmark.load` and resuming refuse them | `tests/test_verification.py` |
| Scripts | Bash syntax, a missing requirement, and a refused option, with stand-in commands on the path | new |

The stop points between the steps of an evolution:

1. after the curator finished, before the outcome is written. The recipe finds the curated candidate and checks it
   for leaks again;
2. after the proposal's branch is created, before it is checked out;
3. after the proposal is checked out, before the round's state is removed;
4. in the release: after its files are written, after its commit, and after its branch is created, while `main` has
   not moved and the proposal's branch still exists;
5. after `main` moved, before the proposal's branch is deleted;
6. after the proposal's branch is deleted, before the installation;
7. after the installation, before the episode is recorded;
8. after a thrown-away change, before the episode is recorded.

Existing tests of the verifier and the recipe pass, except where they check the old folder name or `LAB_CONTRACT`.

After the tests, the maintainer:

1. runs `honed benchmark check` on the example's benchmark, which needs the network once. It must find all 124 task
   ids and report no `docs_dir` task;
2. runs the test of the real LAB grader against the stand-in APIs;
3. makes the small real run of the requirements: `learn.sh --tasks 3`, `test.sh --sample 3`, and grades it by hand
   with LAB's `run_eval` as the README says.

## Documentation

These documents change together with the code. Milestone 1 changes only those named in
[Scope](#scope-of-this-build-milestone-1); the rest come with milestone 2.

| Document | What changes |
| --- | --- |
| `docs/development/adaptation-benchmark.md` | Rewritten to agree with what is built: learning without scores, freezing and the before-and-after test, LAB's grading outside the loop and in honed's own environment, the new pin. Its claim that LAB's grader needs `anthropic` below 2 is corrected: the pinned commit supports `anthropic` 2. What is left for later is marked as not built: train and monitor splits, the learning curve, arms and the placebo, `honed benchmark compare`, a report for every round |
| `docs/concepts.md` | The entries under [Concepts](#concepts) |
| `docs/guides/benchmarks.md` | The new pin and `paths`, LAB's own task text, the setup record and what makes new runs, naming the model, copying the recipe again after an upgrade, grading kept runs with another judge, and a short section on the experiment that points to the example |
| `docs/reference/cli.md` | The new problems `honed benchmark check` reports, the runs folder and the warning of `honed benchmark test`, and that `honed evolve apply` finishes a stopped apply |
| `docs/guides/verification.md` | What resuming and `Benchmark.load` refuse, and the argument that reads old folders |
| `docs/guides/evolve-skill.md` | Running a stopped round or `apply` again |
| `docs/development/benchmarks.md` | The pin, the runs folder's name, and when to raise the run protocol number |
| `docs/development/index.md` | The experiment package in the layout, and the adaptation note no longer called "proposed" |
| `docs/start/installation.md` | The `lab` extra |
| `docs/examples/index.md` | The experiment, next to the recipe's example |
| `examples/legal-bench/README.md` | From nothing to a result: installing, building the image, the two key files, the three commands, what each costs in runs and judge calls, and how to resume. `run.sh` stays described. And the list below |
| The example's `NOTICE.md` | The new commit, and that LAB's text and skills are fetched, not committed |
| `CHANGELOG.md` | Under "Unreleased": what is added; what changes for `lab` benchmarks, runs folders and `Benchmark.load`; that copies of the recipe must be made again |

The README's list of what still differs from LAB's harness:

- LAB's text is in the prompt, not in the system prompt;
- the skills load when the agent needs them;
- there is no `finish` tool;
- the container has network access.

## Out of scope

- Agents other than Claude Code in the experiment.
- LAB's newer areas: `contracts`, `firm-knowledge` and `diligence`.
- A learning run without evolving, a placebo experiment, and a `honed benchmark compare` command.
- Repeating the harness-optimization study exactly.
- Changes to the report page.
- Running the paid experiment.
- Statistics on the result beyond the difference. `honed.benchmark.paired` exists for a later step.
- Judges, prompts or averaging of honed's own for LAB.

## Open questions

1. **A test task that the agent can never finish.** The requirements make a time limit a result, and say nothing about
   a session that Claude Code ends with an error every time (for example, documents too long for the model). This spec
   stops and names the run, so an outage is never graded as bad work. The price is that one such task blocks the
   result. The alternative is to accept it as a result after repeated failures. Which one do you want?
2. **A second reflection after an abandoned one.** Read literally, R7 stops learning when any reflection was begun and
   never accepted, even if the agent then made another that was accepted. This spec follows the text, at the price of
   repeating a whole task. Should an accepted later reflection be enough?
