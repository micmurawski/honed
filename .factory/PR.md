# Learn on the job, then run the first and last version on LAB

## What and why

honed evolves an agent's configuration from its own reflections, but nothing showed whether the agent gets better: in
the benchmark recipe a score decides which changes are kept. This adds an **experiment** on Harvey's Legal Agent
Benchmark (LAB). The agent learns without a score, then its first and its last version run the same held-out tasks.
This is milestone 1 of the spec.

```text
learn.sh FOLDER --model MODEL
  for each task (up to 24, dev split, order drawn from the seed)
    run a new session with the installed version        # the agent reflects when it sees fit
    session failed, or left a reflection unfinished?   → stop; the same command repeats the session
    import its reflections into the experiment's index
    group of --evolve-every episodes complete?
      curate from the group's reflections only
      no reflection, or nothing changed                → keep the version, record why
      quotes a test task                               → throw the change away, record the quote
      otherwise                                        → release and install the next version
  print honed's own measure (helpful and harmful ratings)

test.sh FOLDER [--sample N]
  learning unfinished, nothing learned, or another setup? → refuse, and say why
  run each test task with the first and the last version  # only the missing runs, never graded
```

```diff
 honed/
+├── experiment/          # settings, project, sessions, evolution, learning, testing, measure
 ├── verification/
+│   ├── setup.py         # what a run was made with, its key, and the comparison
+│   ├── task.py          # one case run once, without grading
 │   └── verifier.py      # now runs its cases through task.py
 └── benchmark/           # LAB's own system prompt, folders and variables; the source cache notes its paths
 examples/legal-bench/
+├── learn.sh, test.sh, needs.sh
 └── Dockerfile           # the tools of LAB's skills, pinned Claude Code, honed
```

Not in this change (milestone 2): `grade.sh` and the result table, repeated test attempts, a round and
`honed evolve apply` that are safe to repeat, and runs folders of the recipe named by the setup. Until then the
example's README says how to grade the runs by hand with LAB's `run_eval`.

**Base:** this change starts at `1220f8f`, the tip of `origin/adaptation-benchmark`. That branch is not in `main`, so a
pull request against `main` also shows its earlier work (benchmarks, sandboxes, roles).

## Checks

- [x] A test that fails without this change
- [x] `./lint.sh` and `python -m pytest -q` pass (ruff and mypy run directly, with the script's commands: this checkout
  has no `.venv`)
- [x] Docs updated (Concepts for concepts, the guide for what users see), if needed

## Evidence

- **Before:** `1220f8f` has none of the files below, so tests such as `tests/test_experiment_learn.py`
  (`from honed.experiment.learn import learn`) cannot even import what they test. This was read from git; the new tests
  were not run on the old commit.

  ```text
  $ git diff --name-status --diff-filter=A 1220f8f -- honed examples
  A	examples/legal-bench/learn.sh
  A	examples/legal-bench/needs.sh
  A	examples/legal-bench/test.sh
  A	honed/experiment/__init__.py
  A	honed/experiment/__main__.py
  A	honed/experiment/evolution.py
  A	honed/experiment/learn.py
  A	honed/experiment/measure.py
  A	honed/experiment/project.py
  A	honed/experiment/session.py
  A	honed/experiment/settings.py
  A	honed/experiment/testing.py
  A	honed/verification/setup.py
  A	honed/verification/task.py
  ```

- **After:** the new tests drive the whole path with scripted runtimes and curators. For example:

  ```text
  test_each_episode_uses_the_version_the_one_before_released
  test_learning_never_sees_the_criteria_and_needs_no_judges_keys
  test_a_change_that_quotes_a_test_task_is_thrown_away
  test_a_stopped_session_starts_again_with_the_same_version
  test_a_sample_runs_the_same_first_tasks_with_the_first_and_the_last_version
  test_finished_runs_of_another_setup_are_refused_and_named
  ```

  Tests:

  ```text
  $ python -m pytest -q -x
  976 passed, 2 skipped in 438.07s (0:07:18)
  ```

  The two skipped tests need what this machine does not have ready: the pinned LAB source in the benchmark cache, and
  Docker with `HONED_DOCKER_IMAGE`.

  Lint and types:

  ```text
  $ ruff check honed && mypy
  All checks passed!
  Success: no issues found in 128 source files
  ```

  Docs (`-q` prints nothing when the build passes):

  ```text
  $ python -m mkdocs build --strict -q -d <temporary folder>
  ```

**Not run:** a real experiment, with the image, a model and LAB's tasks. Before the first full one, the maintainer runs
`honed benchmark check` on the example's benchmark (it needs the network once), then `learn.sh --tasks 3` and
`test.sh --sample 3`, and grades those runs by hand.

## Merge Danger

**Door:** two-way

Reverting the change is enough. Workspaces, journals, session indexes and `.honed/installed.json` keep their format, and
an experiment lives in a folder of its own, outside honed's repository.

**Blast Radius:** benchmarks

- `lab` benchmarks get LAB's own prompt, so their scores do not compare with earlier ones. The runs folders of the
  recipe and of `honed benchmark test` are not yet named by the setup, so earlier runs of the same configuration can
  still be reused as if they matched: use a new project or remove those runs after the upgrade.
- A `lab` benchmark without `lab_core` in `source.paths` stops loading; the error says what to add.
- Cached benchmark sources are fetched again once, and the `honed-legal` image has to be built again.
- The Verifier now runs its cases through the new task run, so a mistake there would reach every verification.
- `learn.sh` and `test.sh` spend real tokens: 24 sessions and up to 24 curations, then 200 sessions, for a full
  experiment.
