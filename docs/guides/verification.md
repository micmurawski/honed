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

A plain assertion is judged by a grader agent. A `script` is a shell command run in the project after the run, which
passes when it exits with 0: use one for anything code checks better than a model.

Keep evals out of the agent's files, so the curator cannot change what judges it.

## What runs

For every eval, in each configuration, `runs` times:

1. A new project folder gets the eval's files and the configuration installed: `with_skill` is the candidate,
   `old_skill` the baseline you pass, or `without_skill` the candidate without the skill.
2. The agent works on the prompt as its user would (`Runtime.task`): the project's own settings, skills and hooks,
   every tool, no permission prompts. That is why a sandbox is required; `unsafe_host=True` runs it on your machine.
3. Script assertions run, then a grader (default: the same harness and model, in the same sandbox) reads the project
   read-only and hands in every other assertion with `submit_grading`. The tool refuses a grading that leaves one
   out, answers one twice, or gives no evidence.

A run that fails (a timeout, a crash) counts as failing every assertion, and is listed under `errors`.

When the candidate was read from a workspace, the benchmark's summary is also committed to its `verifications.jsonl`
(`record=False` turns that off): the revision verified, the baseline, the harness, the sandbox it ran in, and the
`run_summary`, flagged assertions and errors. The configuration and its revision do not change. The report's
[Lineage view](report.md#lineage) reads it from every branch.

The folder `into` gets the guide's layout:

```text
eval-1/with_skill/run-1/outputs/       the project after the run; the agent's answer in .verifier/answer.md
                        timing.json    {"total_tokens": 84852, "duration_ms": 23332}
                        grading.json   {"assertion_results": [{"text", "passed", "evidence"}], "summary": {...}}
benchmark.json                         run_summary (mean and stddev per configuration, delta), assertions, errors
```

Claude Code and Codex can run tasks. Add your own notes on the outputs to `feedback.json` in each run's folder, as
the guide suggests, and verify the next iteration into a new folder.

## In /evolve

Set `EVALS` in the recipe to a folder of `<skill>/evals/evals.json`, and `SANDBOX` to a container: without one the
round logs why and does not verify, since the agent under test runs commands. After curation, each
skill the proposal has is verified against the release, `RUNS` times per eval, into the round's folder under
`verify/<skill>/`; the round's log shows the change in pass rate, time and tokens. A worse result does not stop the
proposal: applying it stays your decision.
