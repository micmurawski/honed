# Tasks: learn on the job, then measure it on LAB (milestone 1)

Split of `.factory/SPEC.md`, limited to its section "Scope of this build: milestone 1". Everything the spec marks
"(milestone 2)" is left out: no task builds or tests it. That includes `grade.sh`, LAB grading inside honed, the
`lab` extra, the result table, test attempts and `--again`, making the round's `run` and `apply` safe to repeat (and
the eight stop points), runs folders keyed by the setup, `Benchmark.load` and `Verifier` refusing old runs, old copies
of the recipe, and the `honed benchmark check` changes. Read the spec first; each task names the parts it builds.

Order: the LAB pin and its facts first (everything about LAB rests on them), then the setup record and the task run
(foundations), then LAB's text and folders, then the experiment package (learning, then testing), then the scripts
and the documents.

Shared decisions, used by several tasks:

- **Setup record fields** (JSON names): `configuration`, `harness`, `harness_version`, `model`, `task_text`,
  `source`, `split`, `runs`, `image`, `protocol`, `effort`, `timeout` (all keyed), `honed`, `experiment` (recorded
  only). `"unknown"` and `null` as in the spec's table. Messages name fields by these names.
- **Experiment folder layout:** `experiment.json` (settings), `steps.jsonl` (finished steps, one JSON line each),
  `.lock`, `project/` (git repository with `.honed/workspace`), `index/learning.sqlite`, `learning/episode-NN/`
  (one run folder per episode, NN two digits from 01; a set-aside run is renamed `episode-NN.aside-K`),
  `evolution/group-NN.json` (a group's outcome, written by the experiment's recipe), `tests/runs.jsonl` (one line per
  finished test run) and `tests/<eval name>/<first|last>/` (one run folder per task and version).
- **Steps** in `steps.jsonl`: `{"step": "session", "episode": N, …}` after a session and its import, and
  `{"step": "evolution", "group": G, "made": <version or null>, "reason": <text or null>}` when a group's evolution is
  finished. A group is finished only when its `evolution` step is written.
- **An experiment's runs** (learning and test) are task runs made with `keep_sessions=True`, so each run's folder
  keeps the session's transcript (`store/`), and with a setup record made by `setup_record(..., runs=1,
  experiment=<the experiment's name>)`, written into `run.json`.
- **Order of tasks:** a split's ids as `split.json` lists them, shuffled by `random.Random(seed).shuffle`.
- **The experiment's entry point** is `python -m honed.experiment learn|test FOLDER --example DIR …`, not a
  documented command: the scripts call it. `--example` is `examples/legal-bench`: the bare configuration is
  `DIR/project`, the benchmark is `DIR/project/benchmarks/lab`.
- **The experiment package's modules**, so tasks built at the same time do not edit one file: `settings`
  (experiment-settings, experiment-guards), `project` (experiment-project), `session` (learning-run,
  reflection-import), `evolution` (group-evolution), `learn` (learn-episodes, learn-resume-session,
  learn-resume-evolution), `measure` (honed-measure), `testing` (test-runs, test-failures, test-resume), `__main__`
  (learn-script, test-script). Names are imported from their module; the package's `__init__` holds only a docstring.
- **Opening an experiment:** `learn` and `run_tests` both open it with their runtime. That runtime is checked with
  `check_runtime` (Claude Code only, no `"unknown"` keyed value), and its image ID and harness version are compared
  with the stored settings; a difference is refused and named before any run. honed's own version is recorded, never
  compared.
- **Exact strings:** the curator's extra instruction is "Never write a matter's facts, names, figures or wording into
  the configuration."
- The spec's two open questions keep the spec's answer: any reflection begun and never accepted makes the session
  fail, even when a later one was accepted; a test task that always fails stops `test.sh` and names the run.

## lab-pin

Move the example's LAB benchmark to the pinned commit `d2c8fbbb91f381591e27ce7ed08d2a22969b0a00`, and record what
milestone 1 needs to know about LAB before anything is built on it. Read the pinned commit (fetch it with honed's
source fetch or git) and answer: the exact text and path of `system_prompt.md`, that it has no placeholders, and the
three variables it names; the paths of the `docx`, `pptx` and `xlsx` skills, whether any of their files is binary,
and which tools their scripts call; whether either starting configuration (`bare`, and `lab-parity`'s skills) shares
eight words with a test task; which of the 124 split tasks have a `docs_dir`; the paths outside the 24 practice areas
that the skills and the system prompt need. For the README's section on grading by hand, also: the options of
`lab_core.evaluation.run_eval`, the folder layout and files it expects for a run and where it writes, the names of the
judges' key variables, and what it needs installed (Python version, pandoc version, libraries). Write the answers as a
section of the adaptation design note, with file paths in LAB.

Change the example's `benchmark.json` (the commit, and `paths` holding `lab_core`, the 24 practice areas of the
split, and any other path the facts require), `split.json` (the same commit in `source`; ids unchanged) and the
example's `NOTICE.md` (the new commit; LAB's text and skills are fetched, not committed). `run.sh` keeps working with
the new pin.

If LAB cannot be read, or a fact differs from what the spec assumes (a skill holds a binary file that must be
shipped, the system prompt has placeholders, or a split task has a `docs_dir`), finish this task blocked and say
which fact and what decision it needs.

**Acceptance:**
- The example's `benchmark.json` pins `d2c8fbbb91f381591e27ce7ed08d2a22969b0a00` with `lab_core` in `paths`, and
  its `split.json` names the same commit; the dev and test fingerprints (`Split.fingerprint`) equal those before the
  change (a test).
- A test, skipped unless the pinned source is already in the benchmark cache, loads the example's suite and finds all
  124 task ids of the split (`Suite.check()` returns no problem).
- The adaptation design note has a section answering each question above, and the docs build with `--strict`.

**Interfaces:**
- Provides: the facts section of the adaptation design note, read by lab-text, lab-check, experiment-project,
  example-image, example-readme and adaptation-docs.

## source-paths

A pinned source's cached checkout notes which `paths` it holds, and a checkout that lacks a wanted path is fetched
again. Today a checkout is found by repository and commit only, so adding `lab_core` to an existing pin keeps
returning the old checkout. A cached checkout without a note of its paths (fetched by an earlier honed) is fetched
again once. A source without `paths` (the whole repository) is satisfied only by a checkout of the whole repository.

**Acceptance:**
- A cached checkout fetched with `paths ["tasks"]`, asked for with `paths ["tasks", "lab_core"]`, is fetched again and
  then holds `lab_core`; asked for again, it is not fetched again (a test on a local synthetic git repository, as the
  pinned source test does).
- A cached checkout whose `.honed-fetched` note has no paths is fetched again once.
- A checkout holding more paths than asked is reused.

**Depends on:** lab-pin

**Interfaces:**
- Provides: `honed.benchmark.fetch(source: Source, folder: Path, *, cache: Path | None = None) -> Path` (unchanged
  signature; the `.honed-fetched` note gains the paths it holds).

## task-variables

A case can name environment variables for the agent's process and folders to create before the run. `Eval` gains
`variables` (name to value; `{project}` in a value is replaced by the project's absolute path, as the agent sees it)
and `folders` (paths relative to the project, created empty before the run). `Runtime.task` gains an optional
`env`, passed to the agent's process by all four harnesses that run tasks (Claude Code, Codex, Pi, OpenCode), on
the host and in Docker. The Verifier creates the folders and passes the variables; it passes `env` only when the case
has variables, so runtimes written for the old signature keep working. Existing calls and `evals.json` files work
unchanged.

**Acceptance:**
- For each of the four harnesses, `task(project, prompt, env={"OUTPUT_DIR": "/p/output"})` puts the variable in the
  command's environment: `--env=OUTPUT_DIR=/p/output` in Docker's command, and in the process's environment on the
  host (tests with the recorded commands, as `tests/test_verification.py` and `tests/test_sandbox.py` do).
- A verified case with `folders: ["output"]` and `variables: {"OUTPUT_DIR": "{project}/output"}` has an empty
  `output/` in its project before the agent starts, and the agent's runtime receives `OUTPUT_DIR` set to the
  project's absolute path plus `/output`.
- An `evals.json` without the new fields, and a scripted runtime whose `task` has no `env` parameter, verify as
  before.

**Interfaces:**
- Provides: `Runtime.task(self, project: Path, prompt: str, *, home: Path | None = None, unsafe_host: bool = False,
  env: Mapping[str, str] | None = None) -> TaskRun`.
- Provides: `Eval.variables: dict[str, str]` (default empty), `Eval.folders: list[str]` (default empty),
  `Eval.environment(project: Path) -> dict[str, str]` (the variables with `{project}` filled in).

## setup-record

The setup record, its key and the comparison, public in `honed.verification`, depending on none of honed's other
modules. A record holds the fields of the spec's table (see the shared field names above). Its key is a hash of the
keyed fields only. Two values stand for a missing one: `null` (equals only `null`) and `"unknown"` (in a comparison
it equals nothing). `RUN_PROTOCOL` is a constant with a comment that says to raise it by hand when honed changes how
it prepares or runs a task. Comparing takes two records and the fields allowed to differ (default: `configuration`),
and returns the other fields that differ; none means comparable. The recorded-only fields (`honed`, `experiment`)
never count. A missing record gives `["no setup recorded"]`. A field that is `"unknown"` on either side, and not
allowed to differ, is returned as `"<field> (unknown)"`. docs/concepts.md gains **Setup record** and **Run protocol**,
describing what milestone 1 builds: the record of every experiment run and the comparison (not runs folders).

**Acceptance:**
- Changing each keyed field in turn changes `SetupRecord.key`; changing `honed` or `experiment` does not.
- `compare_setups` of two records that differ in `model` returns `["model"]`; of two that differ only in `honed` and
  `experiment` returns `[]`; of two whose `model` is `"unknown"` returns `["model (unknown)"]`; of `None` and a record
  returns `["no setup recorded"]`.
- `SetupRecord.from_dict(record.to_dict()) == record`.

**Interfaces:**
- Provides (in `honed.verification`): `RUN_PROTOCOL: int = 1`, `UNKNOWN = "unknown"`, `NO_SETUP = "no setup recorded"`.
- Provides: `@dataclass(frozen=True) class SetupRecord` with fields `configuration: str`, `harness: str`,
  `harness_version: str`, `model: str`, `task_text: str | None`, `source: str`, `split: str | None`, `runs: int`,
  `image: str | None`, `protocol: int`, `effort: str | None`, `timeout: float | None`, `honed: str`,
  `experiment: str | None`; `KEYED: tuple[str, ...]`; property `key -> str` (16 hex digits); `to_dict() -> dict[str,
  Any]`; `classmethod from_dict(data: Mapping[str, Any]) -> SetupRecord`.
- Provides: `compare_setups(first: SetupRecord | Mapping[str, Any] | None, second: SetupRecord | Mapping[str, Any] |
  None, *, allow: Collection[str] = ("configuration",)) -> list[str]`.

## task-run

Split the Verifier's run into a task run that knows nothing about grading: it takes a case, a configuration, a
runtime and a folder, makes a fresh project, copies the case's files, creates its folders, installs the
configuration, runs the agent once with the case's variables, and keeps the project, the final answer
(`.verifier/answer.md`), the session's store (with `keep_sessions`), the usage, the time, and the setup record when
given (in `run.json`, as `"setup"`). A run is finished only when its `run.json` is written. A run without a grading
says so: it is never shown or counted as failed, and code that needs a grading (`Benchmark.summary`, `per_eval`,
`assertions`, the record) refuses it. The Verifier becomes "task run, then grade", with the same results as today.
docs/concepts.md: **Verifier** says its runs are task runs, which can also be made without grading, and that an
ungraded run is not a failed one.

**Acceptance:**
- `run_task` with a scripted runtime and a setup record writes `project/`, `project/.verifier/answer.md` holding the
  runtime's answer, `timing.json` and a `run.json` holding the setup, and no `grading.json`; `Run.graded` is `False`,
  and `Benchmark([run]).summary(...)` raises `Ungraded`.
- A runtime that hits a usage limit raises `LimitReached` from `run_task` and leaves no `run.json`; a runtime that
  times out gives a finished run whose `error` starts with `timeout`.
- The existing Verifier tests in `tests/test_verification.py` and `tests/test_benchmark.py` pass unchanged.

**Depends on:** task-variables, setup-record

**Interfaces:**
- Provides (in `honed.verification`): `run_task(evals: Evals, case: Eval, agent: AgentConfig, runtime: Runtime,
  into: Path, *, configuration: str = WITH_SKILL, index: int = 1, setup: SetupRecord | None = None,
  keep_sessions: bool = False, unsafe_host: bool = False, prepare: Callable[[Path], None] | None = None,
  variables: Mapping[str, str] | None = None, finish: bool = True) -> Run`. `prepare` is called with the project
  after the configuration is installed; `variables` are added to the case's; with `finish=False` the caller writes
  `run.json` (the Verifier, after grading).
- Provides: `class Ungraded(ValueError)`, `class LimitReached(Exception)` (replaces `_LimitHit`), `Run.graded ->
  bool`, `Run.setup: SetupRecord | None`; reading `Run.grading` of an ungraded run raises `Ungraded`.

## setup-facts

What an experiment run's setup record is made from, and the function that makes it. `Runtime.version_of(program)`
runs `program --version` in the runtime's sandbox and returns its first line, or `"unknown"` when it cannot;
`Runtime.version()` is the harness's own version (scripted and custom runtimes: `"unknown"` unless they report one).
`Sandbox.image_id()` is `None` for `Host`, the local image's ID (`docker image inspect --format {{.Id}}`) for
`Docker`, `"unknown"` for another sandbox or an ID that cannot be read. `Evals` carry their provenance: the hash of the
task text around the instructions, the source, and the split's fingerprint (always of the whole split, also after
`select`). A suite sets it: the source is `<git>@<commit>`, or `sha256:<hash>` of the whole benchmark for one
committed with the project. `setup_record` puts it together (no model: `"unknown"`; no effort: `null`; no
experiment: `null`).

**Acceptance:**
- `setup_record` for a scripted runtime with a fake sandbox records the runtime's `version()`, the sandbox's
  `image_id()`, the configuration's content hash, `runs`, `RUN_PROTOCOL`, the runtime's timeout and effort (`null`
  when none), `"unknown"` for no model, and the experiment's name.
- `Suite.evals("dev")` and a `select` of three of its ids have the same `split` fingerprint and `source`; a committed
  benchmark's `source` changes when one of its case files changes.
- `Docker("img").image_id()` returns the ID printed by a stand-in `docker` on the path, and `"unknown"` when it fails.

**Depends on:** task-run

**Interfaces:**
- Provides: `Runtime.version_of(self, program: str) -> str`, `Runtime.version(self) -> str`,
  `Sandbox.image_id(self) -> str | None`.
- Provides: `@dataclass(frozen=True) class Provenance` (`task_text: str | None`, `source: str`, `split: str | None`)
  in `honed.verification`; `Evals.provenance -> Provenance` (computed from the cases when none was set);
  `Evals.with_provenance(provenance: Provenance) -> Evals`.
- Provides: `setup_record(agent: AgentConfig, evals: Evals, runtime: Runtime, *, runs: int, experiment: str | None =
  None) -> SetupRecord`.

## lab-text

A `lab` task runs as LAB runs it: its prompt is LAB's `system_prompt.md` from the checkout, word for word, then a
blank line, then the task's instructions; `LAB_CONTRACT` is removed. The text is not part of the configuration. The
task's case has `folders` `documents` and `output` (the documents copied into `documents/`, `output/` empty) and the
variables `WORKSPACE_DIR`, `DOCUMENTS_DIR` and `OUTPUT_DIR` holding those paths as the agent sees them. Its
provenance's `task_text` is the sha256 of the system prompt's text. The project holds no `task.json`.
docs/concepts.md **Benchmark suite** says that the `lab` format uses LAB's own text.

**Acceptance:**
- On a synthetic LAB source (the fixture gains a `lab_core` with a synthetic `system_prompt.md` at the path from
  lab-pin's facts), a task's prompt equals the system prompt's text plus a blank line plus the instructions, and
  contains no text of `LAB_CONTRACT`.
- A synthetic task run with `run_task` has a project holding `documents/` with its files, an empty `output/`, the
  configuration's skills, and no `task.json`; its runtime got `WORKSPACE_DIR`, `DOCUMENTS_DIR` and `OUTPUT_DIR`.
- The setup record of a `lab` run has `task_text` equal to the hash of the synthetic system prompt; an `evals`
  format run has `task_text` `null`.

**Depends on:** lab-pin, source-paths, setup-facts

**Interfaces:**
- Provides: `honed.benchmark.formats.system_prompt(root: Path) -> str`.

## lab-check

Refuse what would make a LAB run wrong. A task with a `docs_dir` is refused by name when it is selected to run (by
the Verifier or a task run), not when the benchmark is loaded. A `lab` benchmark whose checkout has no `lab_core`
fails on load with an error that says to add `"lab_core"` to `source.paths` in `benchmark.json`.

**Acceptance:**
- A synthetic task with a `docs_dir` loads; `run_task` or `Verifier.verify` on it raises a `ValueError` naming the
  task id and `docs_dir`, before any runtime call.
- Loading a synthetic `lab` source without `lab_core` raises an error containing `lab_core` and `benchmark.json`.

**Depends on:** lab-text

**Interfaces:**
- Provides: `Eval.unsupported: str | None` (default `None`; why the case cannot run), set by the `lab` format for a
  task with `docs_dir`.

## experiment-settings

Create the experiment package with its folder and settings. At the first start the settings are written: model,
seed, tasks, evolve-every, starting configuration, image ID, time limit, harness version, LAB commit, split
fingerprint, the experiment's name (`--arm`, default the folder's name), and honed's version (recorded, used in
messages, never compared). An option left out on resume keeps its stored value; `--model` is required only at the
first start. An option given with another value is refused and the setting is named. The experiment is always opened
with a runtime: `check_runtime` refuses one with `"unknown"` in a keyed value (harness version, image ID), and its
image ID and harness version are compared with the settings; a difference is refused and named. The order of learning
tasks is the `dev` split shuffled by the seed; `--tasks` takes the first N, at most the size of the split (24 for
LAB). honed's process uses the experiment's index (`HONED_INDEX` set to it while the experiment's code runs), so
`~/.honed/learning.sqlite` is never opened. docs/concepts.md gains **Experiment** (learning and testing of one
configuration in one folder; grading is not part of it in milestone 1).

**Acceptance:**
- An experiment started with `tasks=5, seed=3` and resumed with neither keeps 5 tasks and seed 3; the same seed gives
  the same order twice, and another seed another order.
- Opened again with another `model`, `seed`, `tasks` or `arm`, or with a runtime whose image ID or harness version
  differs from the stored one, it raises `ExperimentError` naming that setting, and `experiment.json` is unchanged; a
  different honed version alone is not refused.
- `tasks=25` with the 24-task split, and a runtime whose `version()` is `"unknown"`, are refused before
  `experiment.json` is written.

**Depends on:** lab-check, setup-facts

**Interfaces:**
- Provides (`honed.experiment.settings`): `class ExperimentError(RuntimeError)`; `@dataclass(frozen=True) class
  Settings` (`model: str`, `seed: int`, `tasks: int`, `evolve_every: int`, `seed_config: str`, `image: str`,
  `timeout: float`, `harness_version: str`, `lab_commit: str`, `split: str`, `name: str`, `honed: str`).
- Provides: `class Experiment` with `folder: Path`, `settings: Settings`, `suite: Suite`, properties `project`,
  `index`, `learning`, `tests` (paths of the shared layout), `steps() -> list[dict[str, Any]]`,
  `finish_step(step: dict[str, Any]) -> None` (appends one line to `steps.jsonl`, after its results are on disk).
- Provides: `open_experiment(folder: Path, *, example: Path, runtime: Runtime, given: Mapping[str, Any] = {},
  create: bool = False) -> AbstractContextManager[Experiment]` (`create=False` refuses a folder that has no
  experiment).
- Provides: `check_runtime(runtime: Runtime) -> None` (raises `ExperimentError`).
- Provides: `drawn_order(suite: Suite, split: str, seed: int) -> list[str]`.
- Provides: `DEFAULTS = {"tasks": None (the split's size), "evolve_every": 1, "seed": 0, "seed_config":
  "lab-parity", "timeout": 3600}`.

## experiment-guards

What may not work on an experiment folder: a second command while one holds the folder's lock, a folder inside
honed's own repository (so LAB's texts cannot be committed there by accident), and a harness other than Claude Code
(refused by name in `check_runtime`, so it applies to the runtime of `learn` and of `run_tests`).

**Acceptance:**
- While one `open_experiment` holds `.lock`, a second one raises `ExperimentError` saying another command is working
  on the folder.
- A folder inside the repository honed is installed from (a git checkout containing `honed/` and `pyproject.toml`
  named `honed`) is refused before anything is written.
- `check_runtime` of a runtime whose `harness` is `codex` raises `ExperimentError` naming `codex` and Claude Code.

**Depends on:** experiment-settings

## experiment-project

Set up the experiment's project from a starting configuration. `lab-parity` (default) has LAB's `docx`, `pptx` and
`xlsx` skills as Claude Code skills, taken from the fetched checkout when the experiment is set up (paths from
lab-pin's facts; nothing of LAB committed here). `bare` is the example's present configuration (`project/CLAUDE.md`).
The project is a git repository with the configuration adopted into its evolution workspace at version 1.0.0 and
installed for Claude Code, without the evolve skill. The first version is checked for leaks of the `test` split
(`Suite.leaks`) before anything is written: if it quotes a test task, the start stops and names the file and the
passage. A stop while the project is being made is finished by the same command. docs/concepts.md gains **Starting
configuration** and **First and last version**.

**Acceptance:**
- On a synthetic LAB source with three synthetic skills, a `lab-parity` experiment's project has them installed
  under `.claude/skills/`, and its workspace's release is 1.0.0 with those skills; a `bare` one has the example's
  `CLAUDE.md`.
- A synthetic starting configuration that quotes eight words of a test task stops with an error naming the file and
  the words, and no `experiment.json` is written.
- A project left half-made (no workspace yet) is completed by opening the experiment again.

**Depends on:** experiment-guards, lab-pin

**Interfaces:**
- Provides: `starting_configuration(name: str, suite: Suite, example: Path) -> AgentConfig`;
  `Experiment.first() -> AgentConfig` (version 1.0.0), `Experiment.release() -> AgentConfig` (the installed one).

## learning-run

One learning session. A learning run is a task run made with `keep_sessions=True` (its folder keeps the session's
transcript) and with: a new git repository as its project, the reflect skill installed on its own beside the
configuration (as `honed skills install reflect` does), and `HONED_INDEX` pointing to an index in the run's home,
which is moved to the run's folder (`index/learning.sqlite`) before the home is removed. The run is given a setup
record made with `setup_record(..., runs=1, experiment=<the experiment's name>)`, written into its `run.json`. The
project never gets an evolution workspace. The prompt is the case's prompt and nothing else: no reflection is asked
for. The run's saved answer is the agent's final answer. A reflection begun with `honed reflect begin` and not
accepted when the session ends (its pending marker file still in the project) is a failed reflection.

**Acceptance:**
- A scripted runtime that, in the project, calls the real `honed.evolve.live.begin(trigger="mistake")` and
  `submit(...)` with a valid lesson, then answers "the memo is in output/", leaves a run whose
  `index/learning.sqlite` holds that reflection with trigger `mistake`, whose `.verifier/answer.md` is "the memo
  is in output/", and whose folder holds the session's store (`store/`, with the transcript the runtime wrote).
- The runtime received the case's prompt unchanged, and `HONED_INDEX` in its `env`; the project is a git
  repository with the reflect skill, and has no `.honed/workspace`; and the run's `run.json` holds a setup record
  whose `configuration` is the installed release's content hash and whose `experiment` is the experiment's name.
- A scripted runtime that begins a reflection and never submits gives a run whose failed reflections name its marker.

**Depends on:** experiment-project, task-run, setup-facts

**Interfaces:**
- Provides: `run_session(experiment: Experiment, episode: int, task: str, runtime: Runtime) -> Session` where
  `@dataclass(frozen=True) class Session` (in `honed.experiment.session`) has `run: Run`, `folder: Path`, `failed:
  tuple[str, ...]` (markers begun and not accepted).
- Provides: `run_task` gains `learning_index: bool = False`: the run gets a home even outside a sandbox,
  `HONED_INDEX` set to `<home>/.honed/learning.sqlite`, and that file is moved to `<into>/index/learning.sqlite`
  before the home is removed.
- Uses: `run_task(..., setup=..., keep_sessions=True, prepare=..., variables=...)` from task-run, and `setup_record`
  from setup-facts.

## reflection-import

When a session has finished, its session and reflections are copied from the run's index into the experiment's
index. Inside the run a reflection records only the content hash; on import honed compares that content with the
version the episode installed and records the full revision (`version@rev_…`), which the curator needs. A reflection
on other content (the agent edited its configuration during the task) is kept and shown, flagged, and never curated
from. Importing a session twice adds nothing. docs/concepts.md: **Reflections in the session index** says that an
experiment has an index of its own, filled from each run's.

**Acceptance:**
- After importing a scripted run's index, the experiment's index holds its session and its reflection, bound to the
  session, with `revision` equal to the installed release's full revision.
- A reflection whose content hash differs from the installed version's is imported with `judged == "other"` and is
  not returned by `curatable(...)`.
- Importing the same run twice leaves one copy of each.

**Depends on:** learning-run

**Interfaces:**
- Provides: `import_session(experiment: Experiment, session: Session, used: AgentConfig) -> list[EpisodeReflection]`;
  `@dataclass(frozen=True) class EpisodeReflection` (`id: str`, `trigger: str | None`, `revision: str`, `judged:
  Literal["this", "other"]`); `curatable(experiment: Experiment, ids: Sequence[str]) -> list[Reflection]`.

## group-evolution

One group's evolution: an existing `/evolve` round on the experiment's project, with a recipe of the experiment's,
whose proposal is applied at once with the existing `apply`. The recipe takes the group's curatable reflections
(none: no curator call, outcome "no change" with the reason "no reflection"; only other-content ones: the reason says
so), curates one candidate with the packaged curate prompt plus the shared instruction, runs `Suite.leaks` for the
`test` split on it, and writes the group's outcome (`evolution/group-NN.json`) before it returns: the candidate to
propose, no change (with the curator's reason), or thrown away (with which file quotes which task). The proposal is
then applied (released and installed). The curator runs in the sandbox with the agent's model. A thrown-away change
stays on its candidate branch. `evolve_group` does not write the `evolution` step: learn-episodes does.

**Acceptance:**
- With a scripted curator that changes a line, the group's outcome is a candidate and the project's installed
  release is version 1.0.1 holding the change; the curator was given the group's reflections and the shared
  instruction text.
- A scripted curator that copies eight words of a test task gives outcome "thrown away" naming the file and the task,
  no new version, and the release stays.
- A curator that changes nothing gives outcome "no change" with its summary as the reason; a group without
  curatable reflections makes no curator call.

**Depends on:** reflection-import

**Interfaces:**
- Provides: `evolve_group(experiment: Experiment, group: int, reflections: Sequence[str], curator: BaseCurator) ->
  Outcome`; `@dataclass(frozen=True) class Outcome` (`kind: Literal["candidate", "no change", "thrown away"]`,
  `version: str | None`, `reason: str | None`, `leaks: tuple[Leak, ...]`); `read_outcome(experiment: Experiment,
  group: int) -> Outcome | None` (the recorded `group-NN.json`, or `None`); `CURATE_INSTRUCTION` (the shared string).
- Uses: `honed.evolve.run(project, recipe=callable)`, `honed.evolve.apply(project, push=False)`.

## learn-episodes

Learning from end to end, uninterrupted: for each task in order, a session with the current release, its import (then
the `session` step), and, when its group is complete (`evolve_every` episodes, or the last episode), the group's
evolution (then the `evolution` step with the version made or why none). Each episode is recorded: task, version
used, result, reflections with their triggers, version made or why none. After the last episode the configuration is
frozen: `learn` called again says that learning is finished, returns the counts, and changes nothing. No score is
involved: learning runs no grader and needs no judges' keys. `learn` opens the experiment with its runtime
(`open_experiment(..., runtime=runtime, given=..., create=True)`). docs/concepts.md gains **Episode**, and **Round**
says that an experiment applies its round's proposal at once.

**Acceptance:**
- Three tasks, each session leaving a reflection, a curator that changes something each time: three new versions;
  episode 2's and 3's projects hold the version released by the episode before; each episode is a new session.
- `tasks=5, evolve_every=2` with a reflection in every session: the curator runs three times, after episodes 2, 4
  and 5; a session without a reflection makes no curator call and its episode records none.
- A synthetic task whose criteria hold a unique text: the text is not in any episode's project, the prompt given to
  the runtime, or anything the curator was given; no `task.json` is in the project; `learn` runs with no judges' keys
  in the environment.

**Depends on:** group-evolution

**Interfaces:**
- Provides: `learn(folder: Path, *, example: Path, model: str | None = None, tasks: int | None = None, evolve_every:
  int | None = None, seed: int | None = None, seed_config: str | None = None, timeout: float | None = None, arm: str
  | None = None, runtime: Runtime | None = None, curator: BaseCurator | None = None, echo: Callable[[str], None] =
  print) -> Learned`; `@dataclass(frozen=True) class Learned` (`finished: bool`, `episodes: list[Episode]`,
  `versions: list[str]`); `@dataclass(frozen=True) class Episode` (`number: int`, `task: str`, `used: str`,
  `result: str`, `reflections: tuple[EpisodeReflection, ...]`, `made: str | None`, `reason: str | None`);
  `Experiment.episodes() -> list[Episode]`.
- Default runtime when `None`: `ClaudeRuntime(model=…, timeout=…, sandbox=Docker(image,
  env_file=HONED_BENCHMARK_ENV))`; default curator: `Curator("claude", model=…, sandbox=` the same Docker`)`.

## learn-resume-session

Stopping in a session, and resuming. A session that ends with an error, a time limit or a usage limit, or after a
failed reflection, stops `learn` with an `ExperimentError` that names the step (`session`) and the episode (and the
reflection's marker for a failed reflection) and says that the same command continues. The unfinished run is set
aside (`episode-NN.aside-K`), never counted, and the same call again starts that task from the beginning with the
same version. Its reflections are not imported.

**Acceptance:**
- A runtime that fails (then a runtime that times out, then one that hits a usage limit) in episode 2: `learn`
  raises naming `session` and episode 2; run again with a working runtime, it finishes with as many episodes and
  versions as an uninterrupted experiment, and episode 2 used the same version both times.
- A session with a begun and never accepted reflection raises naming the marker; the repeated session's reflections
  are the only ones of episode 2 in the experiment's index.
- The set-aside folder exists and is not counted in the episodes.

**Depends on:** learn-episodes

## learn-resume-evolution

Resuming an evolution, by the spec's "Resuming in milestone 1" rules. A failed evolution (the curator fails, or hits a
usage limit) stops `learn` with an `ExperimentError` naming the step `evolution` and the group, and saying that the
same command continues. On the next call, for a group whose sessions are all recorded and whose `evolution` step is
not:

1. If the project's workspace has an open proposal or an unfinished release (uncommitted changes in the workspace, or
   a workspace `main` whose release is not the one installed), `learn` stops before anything runs and says to finish
   or discard the proposal by hand with `honed evolve apply` or `honed evolve discard`, then run it again.
2. Else, if the group's outcome is recorded (`read_outcome` returns one) and is "candidate", but the proposal was
   never opened, the evolution stopped between writing the outcome and checking the proposal out. That is the case
   when the round's state file (`.honed/cache/round.json`) or the proposal's branch is still there (`honed evolve
   discard` leaves neither), no proposal is open, and the installed version is still the one the group used. Then
   the recorded outcome is ignored and rule 4 applies: a second curator call is accepted here. Guaranteeing a single
   call, and changing the round's `run`, are milestone 2.
3. Else, if the group's outcome is recorded, the group is never curated again: the `evolution` step is written with
   `made` = the installed release's version when it differs from the version the group used (a proposal applied by
   hand), else `made` = `null` and `reason` = the outcome's reason (for "no change" and "thrown away"), or, for a
   candidate whose proposal was opened and not applied, "the proposal was not applied (discarded by hand)".
4. Else the evolution runs again from the reflections already kept, with no new session.

An episode whose `evolution` step is recorded is never run again.

**Acceptance:**
- A curator that raises an error, and one that hits a usage limit, make `learn` raise naming `evolution` and the
  group; the call again runs no session, calls the curator once more, and ends with the same episodes and versions as
  an uninterrupted experiment. The same holds for a stop injected after the outcome "candidate" is written and before
  the proposal is open: the result is not "discarded by hand".
- With a proposal left open (a stop injected after the round proposed and before `apply`), `learn` raises with a
  message containing `honed evolve apply` and `honed evolve discard`, and runs nothing.
- After `honed evolve apply` by hand, the next call records the group with `made` = the applied version and makes no
  curator call; after `honed evolve discard` by hand instead, it records `made` = `null` with the reason above and
  makes no curator call.

**Depends on:** learn-resume-session

## honed-measure

honed's own measure: for each episode and each version, the number of ratings on the `usefulness` scale that are
`helpful`, that are `harmful`, and their difference. Each judgment counts once, however many sections it cites. An
episode counts its session's reflections; a version counts every reflection that judged it. An episode without
reflections shows "none", not 0. Set-aside runs do not count. It is only text and data; the learn entry prints it.

**Acceptance:**
- Scripted reflections with known ratings give the known helpful, harmful and difference per episode and per
  version.
- An episode without reflections shows `none` in its row; a judgment citing two sections counts once.
- The reflections of a set-aside run (a session repeated after a failed reflection) are counted neither for its
  episode nor for its version.

**Depends on:** learn-resume-session

**Interfaces:**
- Provides: `measure(experiment: Experiment) -> Measure`; `Measure.episodes: list[tuple[int, int | None, int | None]]`
  (episode, helpful, harmful; `None` for none), `Measure.versions: dict[str, tuple[int, int]]`, `str(Measure)`: both
  tables.

## example-image

The example's image: the tools the skills' scripts call (lab-pin's facts), pandoc 3.5 or later, a pinned Claude
Code version, and `honed`. The build takes the honed to install as an argument (`HONED`), whose default is the
published release with the checkout's version number, so `docker build -t honed-legal examples/legal-bench` stays
the documented command; for unreleased work the argument can name a git reference or a wheel. The example's README
says how to build it, and that the version check compares numbers only (unreleased code with an unchanged number
passes).

**Acceptance:**
- A test reads the Dockerfile: the default of the `HONED` build argument names the version in `pyproject.toml`,
  Claude Code is installed at a pinned version, and pandoc is installed at 3.5 or later (a pinned release, not the
  distribution's).
- The README's build section shows `docker build -t honed-legal examples/legal-bench` and the build argument for a
  git reference or a wheel.

**Depends on:** lab-pin

## learn-script

`learn.sh FOLDER --model MODEL [--tasks N] [--evolve-every N] [--seed N] [--seed-config lab-parity|bare] [--timeout
SECONDS] [--arm NAME]`, with the entry point `python -m honed.experiment learn`. The script checks what it needs and
lists everything missing (docker, the image `HONED_BENCHMARK_IMAGE`, default `honed-legal`, the credentials file
`HONED_BENCHMARK_ENV`, default `~/.config/honed/claude.env`, and Python with honed), then calls the entry point. The
entry point checks that the image's `honed --version` equals the host's before any run (else it stops and prints
`docker build -t <image> <example folder>`, and, for a started experiment, names the honed version it started with),
prints how many sessions it will run, runs `learn`, and prints honed's measure at the end and when run again. Exit
status 0 means learning is finished; any other comes with what failed, where, and that the same command continues.
It works with bash 3.2. The README's section on learning says how to run and resume it.

**Acceptance:**
- With stand-in `docker` and `python3` commands on the path, `learn.sh` with no image, no credentials file and no
  honed lists all three and exits non-zero; `bash -n` passes and the script uses no bash 4 features (no `declare -A`,
  `mapfile`, `${x,,}`).
- The entry point with a runtime whose `version_of("honed")` differs from the host's stops before any session and
  prints the `docker build -t` command.
- The entry point on a finished experiment prints that learning is finished, the counts and both measure tables, and
  exits 0; given `--tasks 25` it exits non-zero and says why.

**Depends on:** learn-resume-evolution, honed-measure, example-image

**Interfaces:**
- Provides: `honed/experiment/__main__.py` click group with the command `learn`, taking `FOLDER` and `--example
  DIR` (test-script adds `test`).

## test-runs

The before-and-after test: the first and the last version each run the `test` split's tasks once, without the reflect
skill and without learning. A sample (`sample=N`) is the first N tasks of the order drawn from the experiment's seed,
so a larger sample contains a smaller one. The two versions of a task run next to each other. Refused while learning
is not finished; when the last version has the first's content it says that nothing was learned and stops before any
run. `run_tests` opens the experiment with its runtime, so `check_runtime` applies and a runtime whose image ID or
harness version differs from the stored settings is refused, naming the field, before any run; a different honed
version alone is not refused. Runs are task runs made with `keep_sessions=True` and a setup record made with
`setup_record(..., runs=1, experiment=<the experiment's name>)`, written to `tests/<eval name>/<first|last>/`; the
experiment keeps its own list of them (`tests/runs.jsonl`), not `verifications.jsonl`. Every output of a sample says
that it is a sample. Concurrency is `parallel` runs at once (default 4).

**Acceptance:**
- `sample=10`: both versions ran the same 10 tasks, the first 10 of `drawn_order(suite, "test", seed)`, with the
  first and last version installed respectively; no project has the reflect skill; each run's folder holds the
  session's store and a `run.json` whose setup record names the experiment; the printed lines say "sample"; no line is
  added to the workspace's `verifications.jsonl`.
- Before learning is finished `run_tests` raises `ExperimentError`; with a last version of the first's content it
  raises saying nothing was learned; a runtime whose `harness` is `codex` is refused by `check_runtime`; in each case
  no runtime call is made.
- A runtime whose image ID (then harness version) differs from the stored one makes `run_tests` raise naming `image`
  (then `harness_version`) with no runtime call; a runtime that differs only in honed's version runs.

**Depends on:** learn-episodes

**Interfaces:**
- Provides: `run_tests(folder: Path, *, example: Path, sample: int | None = None, parallel: int = 4, runtime: Runtime
  | None = None, echo: Callable[[str], None] = print) -> Tested`; `@dataclass(frozen=True) class Tested` (`tasks:
  int`, `sample: bool`, `made: int`).
- Provides: `test_runs(experiment: Experiment) -> list[TestRun]`; `@dataclass(frozen=True) class TestRun` (`task:
  str`, `version: Literal["first", "last"]`, `folder: Path`, `run: Run`).
- Uses: `open_experiment(..., runtime=runtime)`, `check_runtime` (experiment-settings), `run_task(..., setup=...,
  keep_sessions=True)` (task-run), `setup_record` (setup-facts).

## test-failures

What counts as a test result. A finished session, and a run that reached its time limit, are results. A run that
failed in another way is tried again twice; then `run_tests` stops and names it. A usage limit stops at once. In both
cases the same command continues with only the missing runs.

**Acceptance:**
- A run that times out is kept as a result (its `run.json` has the timeout error) and is not run again.
- A runtime that always fails on one task is called three times for it, and `run_tests` raises naming the task and
  the version; a call again with a working runtime makes only the missing runs.
- A usage limit stops at once with the finished runs kept.

**Depends on:** test-runs

## test-resume

Running the test again. Each call asks for a set of tasks: the first N with `sample=N`, else all of the `test` split.
It makes only the runs of that set that are missing, for both versions, and keeps every finished run. Before spending
anything it prints the number of new runs. When every asked run exists, it says so and makes none.

**Acceptance:**
- After a finished `sample=10`, `run_tests(sample=20)` makes only the 10 missing tasks of each version, and
  `run_tests()` makes only the missing ones of the full split; the first 10 tasks' run folders are unchanged.
- A test stopped halfway (a usage limit after some runs), run again, makes only the missing runs.
- After a finished full test, `run_tests()` prints that every run exists, makes no runtime call, and returns
  `made == 0`.

**Depends on:** test-failures

## test-script

`test.sh FOLDER [--sample N] [--parallel N]`, calling `python -m honed.experiment test`, with the same checks as
`learn.sh` (docker, image, credentials, Python with honed), the time limit taken from the experiment. Exit status 0
means the set asked for is finished. The README's section on testing gives what it costs in runs and how to resume.

**Acceptance:**
- With stand-in commands on the path, `test.sh` with a missing image lists it and exits non-zero; `bash -n` passes;
  no bash 4 features.
- The entry point exits 0 after a finished sample with a scripted runtime, prints "sample", and exits non-zero with
  the refusal's message before learning is finished.

**Depends on:** test-resume, learn-script

## example-readme

The example's README takes a reader from nothing to a result: installing honed, building the image, the credentials
file (`HONED_BENCHMARK_ENV`), `learn.sh` and `test.sh`, what each costs in runs, how to resume each, and how to grade
the test runs by hand with LAB's `run_eval` (from lab-pin's facts: the LAB checkout in honed's cache, the environment
it needs, the judges' key file, the layout `run_eval` expects, the command, and never installing `lab-core` from
PyPI). `run.sh` stays described. It lists the four differences from LAB's harness from the spec's Documentation
section.

**Acceptance:**
- A test reads the README: it contains `learn.sh`, `test.sh`, `HONED_BENCHMARK_ENV`, `run.sh`, a section on grading by
  hand that names `lab_core.evaluation.run_eval`, and the four differences (text in the prompt, not the system
  prompt; skills load when needed; no `finish` tool; network access).
- The docs build with `--strict`.

**Depends on:** test-script, example-image

## adaptation-docs

Bring the adaptation design note in line with what is built, keeping lab-pin's facts section. Rewrite it: milestone 1
as built (learning without scores, freezing, the before-and-after test runs, the setup record of every experiment
run, the new pin, LAB's text and skills); grading by hand with LAB's `run_eval`, outside honed; and as not built
(milestone 2): automatic grading with `grade.sh` and the result table, the `lab` extra, test attempts and `--again`,
making a round's `run` and `apply` safe to repeat, runs folders keyed by the setup and the refusal of old runs, the
`honed benchmark check` changes, and what was left for later before (train and monitor splits, the learning curve,
arms and the placebo, `honed benchmark compare`, a report for every round). The claim that LAB's grader needs
`anthropic` below 2 is corrected: the pinned commit supports `anthropic` 2.

**Acceptance:**
- The docs build with `--strict`.
- A test greps every file under docs/ and finds no text saying that LAB's grader needs `anthropic` below 2 (no
  `anthropic<2`, `anthropic below 2` or `anthropic` "below 2.0").

**Depends on:** example-readme, lab-pin
