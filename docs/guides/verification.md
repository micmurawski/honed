# Verify a candidate's skills

A curator changes skills because reflections say they hurt. Verification checks that the change helps: it runs a
skill's test prompts with the candidate and with a baseline, grades every run, and compares them, as described in
[evaluating skills](https://agentskills.io/skill-creation/evaluating-skills).

```python
from honed.sandbox import Docker
from honed.verification import Evals, Verifier

verifier = Verifier("claude", sandbox=Docker("honed-agent", env_file="~/.config/honed/claude.env"))
evals = Evals.load("evals/csv-analyzer/evals/evals.json")
benchmark = verifier.verify(candidate, evals, baseline=release, runs=3, into="verify/iteration-1")
benchmark.delta          # {"pass_rate": 0.5, "time_seconds": 13.0, "tokens": 1700.0}: candidate minus baseline
benchmark.assertions()   # always_pass, always_fail, flaky: assertions worth a second look
```

## Evals

One `evals.json` per skill, in the guide's format. Files are relative to the folder above `evals/` (the skill's
folder, in the guide's layout), and are copied into each run's project at the same paths.

```json
{
  "skill_name": "csv-analyzer",
  "evals": [
    {
      "id": 1,
      "prompt": "I have a CSV of monthly sales in data/sales.csv. Chart revenue by month.",
      "expected_output": "A bar chart image of revenue by month, with labelled axes.",
      "files": ["data/sales.csv"],
      "assertions": [
        "The chart has labelled axes",
        "Revenue for March matches the CSV",
        {"script": "test -f chart.png"}
      ]
    }
  ]
}
```

A plain assertion is judged by the grader. A `script` is a shell command run in the project after the run, which
passes when it exits with 0. `{"contains": "…"}` (case ignored) and `{"pattern": "…"}` (a regular expression) are
matched against the deliverables, or else the final answer. Use these for anything code checks better than a model.
The grader is an agent by default; [a procedural grader](roles.md#a-cheaper-grader) judges with direct model calls,
which is much cheaper on a large rubric.

Keep evals out of the agent's files, so the curator cannot change what judges it.

### A configuration's evals

Evals can test a whole configuration instead of one skill. Give `benchmark` (a name) in place of `skill_name`, and
pass the configuration to compare with as `baseline`: the runs are then `with_skill` (the candidate) and `baseline`.
A [benchmark](benchmarks.md) kept in the repository makes such evals from its source. They may use the fields the
guide does not have:

- `deliverables`: the files, relative to the project, a run must leave. An assertion's own `deliverables` name the
  files it is about: when one is missing, the assertion fails without the grader, and the grader judges only those
  files.
- `id` on an assertion (a rubric's criterion id), `metadata` on an eval (what splits are drawn by), and `files_root`:
  the folder of the source an eval's `files` are relative to, and keep their path under in the project.
- `folders` on an eval: folders, relative to the project, created empty before the run.
- `variables` on an eval: environment variables for the agent's process, name to value. `{project}` in a value is
  replaced by the project's absolute path, as in `{"OUTPUT_DIR": "{project}/output"}`.
- `unsupported` on an eval: why it cannot run. The evals load, but verifying a selection that holds it is refused.

## What runs

For every eval, in each configuration, `runs` times:

1. A new project folder gets the eval's files and the configuration installed: `with_skill` is the candidate,
   `old_skill` the baseline you pass, or `without_skill` the candidate without the skill.
2. The agent works on the prompt as its user would (`Runtime.task`): the project's own settings, skills and hooks,
   every tool, no permission prompts. That is why a sandbox is required; `unsafe_host=True` runs it on your machine.
3. Script assertions run, then a grader (default: the same harness and model, in the same sandbox) reads the project
   read-only and hands in every other assertion with `submit_grading`. The tool refuses a grading that leaves one
   out, answers one twice, or gives no evidence.

A run that reaches its time limit counts as failing every assertion. A run stopped by anything else (the harness, the
sandbox, the provider or the grader failed) has **no result**: it is not graded and not in any rate or mean, since it
says nothing about the configuration. Both are listed under `errors`, and `no_result` counts the second kind for each
configuration. While it is above 0, the two configurations may be scored on different cases, so do not trust the
delta: fix the cause and verify again with `resume=True`, which makes only those runs (or only grades them, when it
was the grader that failed).

Options for many runs:

- `parallel=N` runs N at once.
- `retries=N` runs again a run whose harness exited without output, a provider or container hiccup, at most N times.
  Each run's `run.json` says how many attempts it took.
- `configurations=(True, False)` runs only the candidate, when the baseline's runs are known already. Its summary is
  empty then.
- `keep_sessions=True` keeps each run's session (the harness's own record of it, copied out of the run's sandbox home,
  never the home itself) under `store/`, so the sessions can be indexed and reflected on.
  `Evolution.run_sessions(harness, runs)` does that in a recipe.

`Benchmark.load(into)` reads a verification back, with its runs, to reuse them.

When the candidate was read from a workspace, the benchmark's summary is also committed to its `verifications.jsonl`
(`record=False` turns that off): the revision verified, the baseline, the harness, the sandbox it ran in, and the
`run_summary`, flagged assertions and errors. The configuration and its revision do not change. The report's
[Lineage view](report.md#lineage) reads it from every branch.

Each configuration's `run_summary` has the mean and standard deviation of `pass_rate` (per run), `time_seconds`
and `tokens`, and of two rates per trial (the n-th run of every eval): `pooled_pass_rate`, every assertion of the
trial counted together, and `all_pass_rate`, the share of evals whose every assertion passed. Their spread is the
noise between trials. `per_eval` has each eval's mean pass rate.

The folder `into` gets the guide's layout:

```text
eval-1/with_skill/run-1/project/       the project after the run; the agent's answer in .verifier/answer.md
                        timing.json    {"total_tokens": 84852, "duration_ms": 23332}
                        grading.json   {"assertion_results": [{"text", "passed", "evidence"}], "summary": {...}}
                        run.json       the session's ID, its kept store (keep_sessions), attempts, the error if any
benchmark.json                         run_summary (mean and stddev per configuration, delta), per_eval, assertions,
                                       errors, no_result
```

Claude Code, Codex, Pi and OpenCode can run tasks, each with the project's own setup and no permission prompts (the
sandbox is the only limit):

- Pi and OpenCode reach models that Claude Code and Codex do not, such as an open model through a router.
  `Verifier("pi", model="openrouter/…")` tunes a configuration for one.
- Pi's sessions are kept for reflection, as Claude Code's and Codex's are.
- OpenCode keeps its sessions in a database, so its runs' sessions are not kept.

Add your own notes on the outputs to `feedback.json` in each run's folder, as
the guide suggests, and verify the next iteration into a new folder.

## In /evolve

Set `EVALS` in the recipe to a folder of `<skill>/evals/evals.json`, and `SANDBOX` to a container: without one the
round logs why and does not verify, since the agent under test runs commands. After curation, each
skill the proposal has is verified against the release, `RUNS` times per eval, into the round's folder under
`verify/<skill>/`; the round's log shows the change in pass rate, time and tokens. A worse result does not stop the
proposal: applying it stays your decision.
