# Changelog

Notable changes, newest first. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
versions follow [Semantic Versioning](https://semver.org/).

## Unreleased

### Added

- `honed sessions check RULES` (Python: `check_rules`) tells in which sessions written instructions were followed or
  broken, and where the record cannot tell. A rule is one line of JSON in the query language, such as "every edit needs
  a test run after it"; no model is asked.
- `honed sessions represent` (Python: `create_representation(sessions, method).query(...)`) finds what a batch of
  sessions has in common and what goes with passing and failing, by three methods: `global_cot` (popular steps and
  paths), `divergent_paths` (will it fail, and when did it turn) and `deviance` (which actions separate failures from
  passes). Sessions of different harnesses can be compared together. Outcomes are yours: a JSON file, or graded
  benchmark runs (`--runs`). Pictures as HTML or PNG. `pip install honed` now also
  installs `sentence-transformers`, `torch`, `scikit-learn` and `resvg-py`, which
  brings an install to about 1 GB.
- A round takes the reflections made before a hand edit (by `/reflect`, or by a round you discarded) for the sections
  the edit left as they were, instead of paying for new ones. The log, the curator's prompt and the report say so.
- `honed evolve apply --push` without a proposal pushes the releases that were held back, e.g. a loop's. `honed evolve
  status` shows a release that was not installed as `unfinished`.
- A strategy can be a short script: `BASE = "benchmark"` and only what differs from honed's recipe. A misspelled name,
  or one that would change nothing, is refused. `prompts/curate.md` beside it is read, as `prompts/reflect.md` was.
- A benchmark's `setup` in `benchmark.json`: the harness, the model under test, the judge, the way of grading, the image
  and the time limit. Rounds and `honed benchmark test` both read it, so the test command needs no options. Runs are
  reused only for the same setup. **A `benchmark.json` must now name `model` and `judge`**, and the recipe's `HARNESS`,
  `MODEL`, `JUDGE` and `TASK_TIMEOUT` are gone, as is `HONED_JUDGE_MODEL` for benchmarks.
- `.honed/cache/rounds.jsonl` records, for each call that runs a round, the recipe's hashes, honed's version, the
  outcome and the spending. A loop says so when a round used a model without reporting it.
- The strategy is the operator's. A recipe can define `loop(rounds)`: what `honed evolve loop` releases, refuses, and when
  it stops; the benchmark recipe comes with the default one written out. `choose_runs` (benchmark recipe),
  `choose_sessions` (default recipe) and `choose_reflections` (both) decide what is reflected on and curated from, and
  an experiment takes a script with `choose_episodes` and `choose_reflections` (`learn.sh --recipe`), or a recipe. honed
  keeps the spending cap, the usage limits and never pushing. The default recipe now reports what it spends to a loop.
  An installed or copied recipe gets the functions when it is installed or copied again, and an edited one with
  `honed setup --replace-edited`.
- A scored loop: `honed evolve loop --recipe … --budget USD` (or `--budget-tokens`) runs rounds of the benchmark recipe
  and releases each winner before the next. A winner must also gain on cases drawn from outside every split, new ones
  for each decision. The loop stops at its cap, after 3 rounds in a row that release nothing, or at `--rounds`. It never
  pushes and never runs the test split. A recipe can confirm winners in a round of its own too (`CONFIRM`). A copy of
  the benchmark recipe made before this version has to be copied again to be used in a loop.
- Refused changes are remembered: the workspace's `rejections.jsonl` records what a benchmark round refused, with its
  verdict and scores, and what a person discarded, with the reason (`honed evolve discard -m WHY`). Every curator's
  prompt shows the newest 20, marked as rejected. A recipe records its own with `Evolution.reject`; a copy of the
  benchmark recipe made before this version records none until it is copied again.
- Ratings that decay with use. A rating scale can declare, per label, how a rating's weight falls with the sessions
  that used its section since (`Decay(after=…)`, `Decay(half_life=…)` or a function). A rating whose weight reaches 0
  is dropped: a curator sees it neither in its prompt nor in its files, and `RATINGS.md` leaves it out
  (`AgentConfig.release(scales=)`). The journal keeps every rating. Nothing decays unless a recipe declares it; the
  evolve guide shows how, and lists the limits of this version.
- Uses (`honed.sessions.UseFinder`, `find_uses`): which sections of the configuration a Claude Code session used, found
  from its recorded tool calls without a model. `honed sessions uses WORKSPACE` shows them. A round whose recipe has a
  decaying scale records them in the journal, one line per session.
  **Earlier versions of honed refuse a journal with these lines**: everyone who shares the workspace needs this version
  before a scale decays.
- A recipe can name the scales it rates on in `SCALES`. Without it, a round's report shows all the scales at the
  recipe's module level and in its `SCHEMA`, whatever they are called.
- `honed --help` opens with the thersi lockup in terminal half blocks: the dragon mark, its tail tip green on a
  colour terminal (`NO_COLOR` turns the colour off; piped output never has it), and the "thersi" caption beside it,
  or below it on terminals under 80 columns. Subcommand help and terminals narrower than the mark go without it.
- Experiments (`honed.experiment`, with `learn.sh` and `test.sh` in `examples/legal-bench`): a configuration learns on
  up to 24 LAB tasks from the agent's own reflections, without a score, then its first and its last version run the same
  held-out tasks. Run again, both scripts continue where they stopped; when `learn.sh` left a proposal open or a release
  half made, it first gives the commands that finish or drop it. Grading the runs is done by hand with LAB's own
  grader, as the example's README says.
- Setup records (`honed.verification.SetupRecord`, `setup_record`, `compare_setups`): what a run was made with, a key
  over the fields that make another setup, and the fields that keep two runs from being compared. An experiment's runs
  have one. `Runtime.version`, `Runtime.version_of`, `Sandbox.image_id` and `Evals.provenance` supply its facts.
- Task runs (`honed.verification.run_task`): one case run once, without grading it. An ungraded run is not a failed
  one: what needs its grading raises `Ungraded`.
- An eval can name `folders` to create and `variables` for the agent's process, and say why it cannot run
  (`unsupported`). `Runtime.task` takes `env`, for Claude Code, Codex, Pi and OpenCode.
- Benchmark budgets: `honed.benchmark.estimate_round` prices a round's runs from earlier runs of the benchmark, the
  agent's and the grader's usage (now kept in `grading.json` as `grader_usage`). `honed benchmark estimate` prints it,
  and the benchmark recipe logs it and stops before any run over `BUDGET` (USD) or `BUDGET_TOKENS`.
- Paired comparisons for benchmarks: `honed.benchmark.paired` compares two configurations' per-case pass rates, with
  wins, losses and ties, a bootstrap interval of the mean gain, and a one-sided sign test. The recipe's decision
  records it, and `score.significance` in `benchmark.json` promotes only a gain that holds case by case.
- Causal replay: `honed.verification.replay` (and `honed benchmark replay`) copies kept runs' projects, applies a fix
  (a shell command in the sandbox, or a function), grades them again, and compares the result with the originals,
  without running the agent.
- Pi and OpenCode run tasks (`Runtime.task`), so the Verifier, benchmarks and the benchmark recipe's `HARNESS` can
  test configurations on the models they reach. Each runs with the project's own setup, and Pi's sessions are kept
  for reflection.
- Mechanisms as code (`honed.curation.mechanisms`):
  - the curate prompts prefer a hook or script for mechanical failures (`/evolve`'s `curate.md` is now version 2;
    the benchmark recipe adds `MECHANISMS`);
  - `deliverables_gate` is a Stop hook that refuses to finish until the deliverables are in `output/`;
  - `install_mechanism`, `failures_named` and `add_hook` let a procedural curator add a hook when the reflections show
    the failure it prevents.
- Several candidates per benchmark round: the recipe's `CANDIDATES` curates that many, each from its share of the
  reflections, and runs each on dev. When more than one beats the release, `MERGER` (agentic by default, or a
  `ProceduralMerger`) merges them, the merge runs too, and the best-scoring winner is proposed.
- The report's Lineage view is benchmark-aware:
  - a benchmark run records its benchmark, split and score weights (`Suite.labels`, `Verifier.verify(suite=)`);
  - the view places nodes by the loop's blended dev score, or by the pooled or all-pass rate;
  - it marks held-out test runs without placing nodes by them;
  - each node's detail lists its benchmark runs.
- Agentic and procedural roles (`honed.roles`, `docs/guides/roles.md`). The reflector, curator, merger and grader
  each have a base class (`BaseReflector`, `BaseCurator`, `BaseMerger`, `BaseGrader`) and two kinds:
  - **agentic**: `Reflector`, `Curator` and `Merger` as before, and `AgenticGrader`;
  - **procedural**: `ProceduralReflector`, `ProceduralCurator` (with `prune_harmful` or `.with_model`),
    `ProceduralMerger` (merges file by file with git; conflicts by policy or `.with_model`) and `ProceduralGrader`.
  `ProceduralGrader` makes one cached call per criterion: the cheaper judge for rubric benchmarks (the recipe's
  `JUDGE`, `honed benchmark test --judge`). Procedural roles call `honed.models.AnthropicModel`; install it with
  `pip install 'honed[api]'`. Assertions can be `contains` or `pattern`, checked in code. `Verifier(grader=)`
  takes any grader, and its record names it.
- Sandboxes: `Reflector`, `Curator` and `Merger` take `sandbox=` to run their harness in a throwaway Docker container
  (`honed.sandbox.Docker`), one per turn, that sees only its workspace, a home of its own and the files honed hands
  it. The `/evolve` recipe has a `SANDBOX` setting. honed's tool server also answers to `host.docker.internal`.
- Verification (`honed.verification`): a `Verifier` runs a skill's evals (agentskills.io's `evals.json`) with the
  candidate and with the old skill or without it, grades each run by script or by a grader agent through
  `submit_grading`, and writes `grading.json`, `timing.json` and `benchmark.json` (means, deltas, assertions that do
  not discriminate or are flaky). `Runtime.task` runs an agent as its user would, for Claude Code and Codex. The
  `/evolve` recipe verifies its proposal when `EVALS` is set, and only in a `SANDBOX`.
- Verifications are committed with the candidate in `verifications.jsonl` (union-merged, like the journal), with the
  revision verified, the baseline, and the sandbox it ran in.
- The report has a **Lineage** view: every candidate, merge and release by round and by its verified score, best on
  top, joined to what it came from, with the best lineage drawn thick; a node shows its verification per skill and
  links its branch on GitHub when it is pushed.
- Benchmarks kept in the repository (`honed.benchmark`): `benchmark.json` pins a source (a git commit, fetched
  shallow and sparse into a cache, or a committed folder) and its format (`lab`: Harvey's Legal Agent Benchmark, or
  `evals`), and `split.json` lists the dev and held-out test case ids. Splits are drawn as the harness-optimization
  study drew LAB's; the held-out split is refused to a loop, run once per release (`honed benchmark test`), and a
  configuration quoting its cases is refused. `honed benchmark check | split | test`.
- A benchmark recipe (`honed/evolve/recipes/benchmark.py`, for `honed evolve --recipe`): the release's dev runs, a
  reflection on each of its worst runs with how it was graded, one curated change, a leakage guard, the change's dev
  runs, and a proposal only when its blended score beats the release's by a margin. `examples/legal-bench` runs it on
  LAB.
- The Verifier tests whole configurations (`Evals.benchmark` with a `baseline`), fails an assertion whose deliverable
  is missing without asking the grader, reports pooled and all-pass rates per trial and per-eval pass rates, and runs
  in parallel, retries harness failures, runs only the candidate when asked, and keeps each run's session for
  reflection (`keep_sessions`; `Evolution.run_sessions`). `Benchmark.load` reads a verification back.

### Changed

- A benchmark's score no longer counts the all-pass rate: `score.all_pass` is 0 by default, also in
  `examples/legal-bench`. The rate is still reported. A `benchmark.json` that sets a weight keeps it; set it to 0 to
  decide on the pooled rate. The report scores every run of a benchmark with its latest recorded weights.
- Curators and mergers no longer find held-out results in their clone's `verifications.jsonl`
  (`honed.verification.without_held_out`). The workspace keeps them. A `ProceduralMerger` leaves the candidates'
  verifications on their own branches, as the agentic one does.
- The evolve skill's `reflect` question (version 2) asks first what the user corrected, then what the result lacks and
  which tools failed. Its `curate` prompt (version 3) acts on one correction by the user, counts other problems over
  sessions, and keeps the project's own facts. Both are untested against scores. An experiment adds stricter rules: no
  facts of a task, a problem seen in two sessions, at most four edits.
- A run stopped by the harness, the sandbox, the provider or the grader has no result, instead of counting as failing
  every assertion: it is left out of a verification's rates and means, counted as `no_result`, and made (or graded)
  again by `resume=True`. A run that reaches its time limit still fails. A benchmark round promotes nothing while a run
  has no result. Kept verifications are read the same way.
- `lab` benchmarks give the agent LAB's own system prompt, an empty `output/`, and the variables `WORKSPACE_DIR`,
  `DOCUMENTS_DIR` and `OUTPUT_DIR`, so their scores do not compare with earlier ones. `source.paths` must include
  `lab_core`; without it, loading fails and says what to add. A task with a `docs_dir` is refused when it is selected
  to run.
- `examples/legal-bench` pins LAB at `d2c8fbb`, with the same dev and test tasks. Its image has the tools of LAB's
  `docx`, `pptx` and `xlsx` skills, a newer pandoc, a pinned Claude Code, and `honed`: build it again.
- A benchmark's cached source notes the paths it holds, and is fetched again when it lacks one. A checkout cached by an
  earlier honed is fetched again once.
- The `/reflect` skill lets the agent decide when to reflect, without being asked: also when it learns something new,
  and, in a non-interactive run, before its final answer, which stays the answer to the task. A missing or different
  `honed` skips the reflection instead of stopping the work. Run `honed setup` again to update an installed skill.

### Fixed

- Session graphs, failure findings and session representations no longer take a command's hidden failure for a pass.
  `pytest | tail` ends as `tail` did, so failing tests were recorded as a success. Such a step is now `TEST:unknown`,
  unless the test runner's own summary in the output says how it ended. The same goes for `; echo done`, `|| true`,
  background commands, and Codex's exit codes written as text. `uv run pytest`, `.venv/bin/pytest`, `npx vitest` and the
  like count as tests. **Graphs built before show other labels: build them again to compare.**
- `honed evolve apply` can be run again after it stopped or its push failed: it does what was left. Before, a stopped one
  said "no proposal is open", its release branch blocked the next release, and when the release was made but not installed,
  **the next round took the old files for hand edits and undid the release**. `discard` drops a half-made release whole.
- `honed evolve apply` checks that `main` has not moved before it releases, not after.
- `honed evolve rollback` goes back to the first version too, and names the releases there are when it finds none.
- Running `honed setup` again no longer overwrites a recipe or prompt you edited, or resets the runtime to the harness. It
  names the files it kept; `--replace-edited` puts honed's own back and saves yours in `.honed/cache/replaced/`. The first
  run on an older install cannot tell edits apart: it updates changed files and saves the old ones there.
- A benchmark round whose sandbox cannot work (no credentials file, no image) says so before any run, instead of "no run
  was chosen to reflect on"; runs that all fail give their error.
- A benchmark round that stopped after its curation, and was run again, proposed nothing ("no reflection succeeded").
  It now carries on with what was curated.
- The leak scan (`honed.benchmark.leaks`) reads hooks, MCP servers, rules, workflows, commands and extensions too. It
  read only context and skills, so a hook could quote a test case unseen.
- A run without token counts, such as one stopped by its time limit, no longer counts as 0 tokens in a verification's
  mean, a benchmark's score or a round's estimate. The mean is over the runs that reported them, and `tokens.unknown`
  counts the others.
- `patterntype:lexical` queries no longer hang on common words: the time grew with the square of the number of matches.
- A negated filter keeps results that have no value for it: `-action:shell` dropped every message.
- The copies of the index that reading sessions from Python makes, each as large as the index, are deleted when nothing
  reads them any more, or when the process ends. Copies that earlier versions left in the folder beside the index
  (`learning.artifacts/*.sqlite`), or that a killed process leaves, stay until you delete them.
- `at:child select:session` finds delegated sessions; it never found any. `title:` is an error instead of finding
  nothing, as the index records no titles yet.
- `honed sessions query` says when a filter's value is nowhere in the index (`status:failed`) and lists those that are,
  and notes when `status:` and a call's filters may hold for different events of a thread or session.
- Graders see the margin comments of a Word file, as LAB's do, after its text. They were left out, so an agent that
  wrote its analysis in comments lost the assertions about it. Scores of such runs can be higher than before.
- "You've hit your 5-hour limit" and the weekly one are recognised as usage limits. A run that met one was kept as a
  failed run; now it raises `LimitReached` and is made again.
- An experiment keeps every reflection in its journal, also from a group whose evolution released nothing. They went
  with the candidate, so a later curator could not see that a problem had come back.
- `honed.benchmark.decide` compares the rounded margin: a candidate exactly `min_delta` ahead (0.03 against 0.02) was
  refused by float error.
- The benchmark recipe tells an unchanged candidate by its content, not its version string.
- The benchmark recipe's several candidates are decided case by case when the score asks for `significance`, and its
  budget estimate counts every candidate (and uses the dev sample, with `HONED_BENCHMARK_SAMPLE`).
- Replayed runs keep their project in `project/`, like verified ones.

## 0.4.0

### Added

- `honed setup` (`hnd su`) sets a project up for `/evolve` in one command: `git init` when the folder is not a
  repository yet (never in the home folder; `--no-git-init` refuses instead), the harness detected from the project's
  files or the one agent on PATH (`--harness` otherwise), the evolve and reflect skills installed, and one commit of
  only what it installed (`--no-commit` leaves it to you; paths `.gitignore` ignores are listed, not committed). The
  harness is its own runtime. Safe to run again.
- `honed setup` asks where the workspace goes, in a terminal: a private GitHub repository it creates with `gh`
  (`--create-remote [OWNER/NAME]`, default `<owner>/<project>-honed`), a repository URL (`--remote URL`), or this
  machine only (`--local`).
- `honed skills install reflect --global` (and `uninstall reflect --global`) installs `/reflect` for every project,
  into the harness's own folder (`~/.claude/skills`, `$CODEX_HOME/skills`, `~/.pi/agent/skills`,
  `~/.config/opencode/skills`).

### Changed

- A workspace without a remote stays on this machine, in `.gitignore`, instead of becoming a submodule whose URL
  (`./.honed/workspace`) no clone could fetch. `honed evolve remote URL` pushes the workspace (`main` and its
  releases) and adds it to the project as a submodule with that URL. A project set up earlier without a remote keeps
  its placeholder submodule until you run `honed evolve remote URL`.
- `honed evolve apply` pushes the release when the workspace has a remote (`--no-push` holds it back); it pushed only
  with `--push`.
- The default `/evolve` recipe (`evolve.py`) is written as functions decorated with `@node`, one per step
  (`find_sessions`, `partition`, `source`, `reflect`, `curate`), instead of `Node` classes with `prep`/`exec`/`post`;
  the progress page names the steps after them. A recipe installed earlier keeps working as it is.
- `@node` (`honed.flow.decorators`) passes live objects through a flow: `validate=False` hands arguments over as they
  are in the shared state (annotations are still required), state a node returns keeps its objects instead of
  failing to serialize them, a batch node's `item=` names the parameter each element of the list is passed as, a
  and a value of `None` in the shared state counts as given.
- The progress page (`FlowTracker`) leaves a flow's nodes as they were once a run ends, so the same nodes can run
  (and be tracked) again: a recipe defines its steps and their graph once, at module level.
- The quickstart (`examples/quickstart/run.sh`) installs honed from the checkout with pip when it is missing, and sets
  its project up with `honed setup`.
- thearc is renamed **honed**: the package (`pip install honed`), the module (`import honed`), the command (`honed`,
  and `hnd` for short), the repository (`micmurawski/honed`) and the docs (`micmurawski.github.io/honed`). In
  projects and in your home folder `.thearc/` becomes `.honed/`, `$THEARC_INDEX` becomes `$HONED_INDEX`, and
  `$THEARC_JUDGE_MODEL` becomes `$HONED_JUDGE_MODEL`.
- Reflectors take the output model itself where they took a `ReflectionSchema`: `Reflector.reflect`,
  `reflect_with_tools`, `handoff`, `WorkGraphReflector`, `Reflection.from_dict` and `Reflection.load` wrap it with
  the new `ReflectionSchema.of`, so `handoff(prompt, session, agent, Lesson)` is enough. A `ReflectionSchema` still
  works as before. The rest of the pipeline takes it too: `Submission`, `fingerprint`, `schema_hash`, the
  `Evolution` methods, and a recipe's `SCHEMA`, which `/reflect` (`honed reflect begin`) used to ignore unless it
  was a `ReflectionSchema`. The default schema is `honed.evolve.SCHEMA = Lesson`.

### Migrating from thearc

- The session index thearc made stays in use: `$THEARC_INDEX` is read when `$HONED_INDEX` is unset, and
  `~/.thearc/learning.sqlite` while `~/.honed/learning.sqlite` does not exist. Move it with
  `mv ~/.thearc ~/.honed` when you like.
- A project thearc set up is moved by `honed setup`: `.thearc` becomes `.honed` (`git mv` for what git tracks, the
  local cache too), the install record's `thearc-*` agents become `honed-*`, `.gitignore` follows, and the skills are
  reinstalled (the installed `evolve.py` imported `thearc`). Other commands refuse such a project until then.
- Workspaces thearc made keep their branch names: the prefix is still read from `thearc.<agent>.prefix` in git
  config.
- `--format thearc` still exports sessions, as `honed`.

## 0.3.0

### Changed

- `pip install thearc` is the whole install: `mcp` (the tools reflectors, curators, and mergers hand their work in
  through) and `numpy` (session archetypes) are dependencies. The `mcp` and `aeg` extras remain, empty, so existing
  install commands keep working. thearc is installed from PyPI in the README and the docs.
- Codex reflectors, curators, and mergers run through the installed `codex` CLI (`codex exec --json`, `exec fork` to
  hand off a session, `exec resume` for later turns), like Claude Code and Pi, instead of the `openai-codex` SDK and
  the Codex binary it bundled. The `codex` extra is removed.
- `MetaAgent` is renamed `AgentConfig`: it is an agent's configuration, not an agent. `MetaAgent` still imports, as a
  deprecated alias that warns, until the next minor release.

### Fixed

- A handed-off Codex session's usage no longer includes the usage of the session it was forked from.

## 0.2.0

### Added

- In-session reflection: the reflect skill (`/reflect`), installed with `self-evolve` beside `/evolve`, lets the
  session's own agent reflect at a milestone, as a turn of the live session (its history read from the prompt cache).
  `thearc reflect begin|submit` (`--no-reflect` to leave the skill out). `thearc skills install reflect --harness H …` installs it
  on its own for any harness (Claude Code, Codex, Pi, OpenCode, Antigravity): it then judges the configuration
  installed for that harness, with no evolution workspace.
- Every reflection is kept in the session index (`$THEARC_INDEX`, else `~/.thearc/learning.sqlite`), beside the
  session it judged: prompt name,
  version and hash, schema hash, mode, segment, ratings, and coverage per question. `thearc sessions query` finds
  sessions by their reflections (`-reflected:yes`, `-prompt:reflect`, `NOT (prompt:reflect@1 coverage:full)`) and
  lists reflections (`select:reflection`).
- The default `/evolve` recipe partitions the window's sessions into covered, partly covered and not reflected on,
  takes the reflections made already (`SOURCE`, `SOURCE_MATCH`, `SOURCE_MODES`), and reflects only on the rest and on
  long uncovered tails (`TAILS`, `TAIL_MIN_EVENTS`). Prompts carry `id` and `version` in their frontmatter.
- A round reuses the reflections of an earlier one on the same session, revision, and question (a discarded proposal,
  or a round that changed nothing) instead of paying for them again; the estimate counts them apart.
- Redaction: secrets and home directories are taken out of a session before a reflector reads it
  (`Reflector(redaction=…)`, on by default); what was taken out is listed in the reflection.
- `thearc evolve --estimate` and `/evolve estimate`: a round's sessions, their size, and its cost from earlier rounds,
  before any model call. The recipe logs the estimate and stops over its `BUDGET`.
- Codex turns time out like Claude Code's and Pi's; the recipe's `TIMEOUT` bounds every reflection and curation turn.
- `examples/quickstart`: a toy project, three Claude Code sessions, and one `/evolve` round, end to end.
- Token usage of every reflector, curator, and merger run (and cost, where the harness reports it), recorded in
  the journal and shown in the evolution report's **Token usage** tab.
- `thearc agent install` / `uninstall`: install a MetaAgent from its workspace repository, at a release, into a
  project or a harness's own folder (`--global`).
- `/evolve`: a skill that reflects on a project's recent sessions, curates, and proposes a new version of its
  configuration (`thearc skills install self-evolve`).
- Evolution report: section charts by round, version, or score; rating scales with their own order and colours.
- Apache 2.0 license.

### Changed

- `thearc sessions search` is removed; use `thearc sessions query` (the Python `Sessions.search` stays).
- `thearc sessions trace` and `thearc sessions family` are removed; use the query field `family:<reference>` (`thearc sessions query 'family:abc123 select:thread'`, `… action:agent` for its delegation calls).
- `thearc sessions add` is folded into `sync` (`sync PATH…` registers and reads; `sync` alone reads what changed), whose report lists the registered sources (`sources` is removed). `list` is removed: use `query 'select:session'`. `install` takes references or piped query results instead of `--all`, `--harness`, `--since` and `--until`.
- Session index schema 3 (reflections); a schema-2 index is upgraded in place, keeping its events.
- Hooks another installed agent owns (e.g. `thearc-evolve`'s) are no longer imported into a project's agent as hand
  edits, and thearc's own tool agents (`thearc-evolve`, `thearc-reflect`) are never taken for the project's agent
  when its installation is imported.
- The evolve skill's sources moved to `thearc/evolve/skills/evolve/`.
- The glossary is now the [Concepts](docs/concepts.md) page of the docs.
- A round goes on without a reflection that failed, instead of stopping.

### Removed

- Training session logs from the repository; they stay local.

## 0.1.0

First tagged version.
