# Design: benchmarks in the repository

Status: built. `honed.benchmark`, the Verifier's benchmark support, the benchmark recipe
(`honed/evolve/recipes/benchmark.py`) and the LAB example (`examples/legal-bench`) are tested without model calls.
The LAB source and the committed split were checked against harvey-labs at `38936c4`, the first pin: 1,251 tasks read,
every split id found. One real two-case LAB round has run (`HONED_BENCHMARK_SAMPLE=2`), and the bugs it found are
fixed. No full dev round has run with real models, so cost and gains at that scale are unmeasured.

honed evolves a configuration from what its sessions show. A benchmark adds what sessions cannot: the same cases, run
again for each candidate, graded the same way, so two configurations can be compared on a number. The
[harness-optimization study](https://huggingface.co/spaces/joelniklaus/harness-optimization) shows how far that goes
with a legal benchmark, and what it takes to keep the number honest.

## What the study did

- **The benchmark:** Harvey's Legal Agent Benchmark (LAB), 1,251 public tasks. Each task is a closed matter of
  documents (contracts, emails, spreadsheets, decks) and asks for deliverables (a memo, an issues list, a redline).
  An LLM judge grades each deliverable against a rubric of about 60 criteria per task.
  - Two metrics: the **pooled criterion pass rate** (every criterion of the run, counted together: dense) and the
    **all-pass rate** (tasks with every criterion met: LAB's headline, but sparse).
- **What changes:** the harness around a fixed open model (DeepSeek V4 Pro): its Python agent code, its prompt
  playbooks and its tool wrappers. The model does not change.
- **The loop:**
  - A Claude session acts as proposer. It reads the run history, adds exactly **one mechanism** to a copy of the
    current best harness, and checks it on a few dev tasks.
  - The loop then runs the candidate on all 24 dev tasks, 3 trials each.
  - It promotes the candidate when `pooled + 0.5 × all_pass − 0.005 × tokens per task (M)` beats the incumbent by
    1 point. Candidates that are not promoted stay in the history, where a later round can build on them.
- **The split:** Harvey does not publish its split, so the study drew its own from the public tasks, pinned to a
  harvey-labs commit and a seed.
  - **dev:** 24 tasks, one per practice area, spread over context sizes and frozen as an id list.
  - **test:** 100 tasks that follow the benchmark's distribution over practice area, work type, rubric size and file
    types. It is forced to include the hardest case along each dimension where more is harder: 1.58M tokens,
    194 criteria, 55 documents, 11 deliverables.
  - The loop never reads test, and an audit rejects any iteration that touched it.
- **Results:**

  | Harness | Split | Pooled | All-pass |
  | --- | --- | --- | --- |
  | Vanilla | dev | 63.1% | 0% |
  | Optimized | dev | 83.3% | 4.2% |
  | Optimized | test | 80.1% | 5.0% |

  - **What moved the score:** mostly deterministic code. A gate that puts deliverables where the judge reads them was
    worth +6.4 points on dev. A check that a draft is about the right matter, and the repair of malformed tool
    calls, also helped. Prompt playbooks helped early, then stopped, and did not transfer to another model family.
- **Lessons:**
  - Average 3 trials. One trial's pooled rate varies by 1.4 points; three bring that to 0.8.
  - Recompute both scores from raw results when the weights change. A candidate was once promoted against a stored
    score computed under older weights.
  - Retry provider failures: one model first scored 1/100 because of an adapter bug.
  - Never let the optimizer near the test split.

## The study in honed's terms

| Study | honed |
| --- | --- |
| Harness code, prompt playbooks | The configuration: context, skills, hooks. Deterministic mechanisms are hooks and skill scripts, not harness code. |
| Proposer reading the run history | A reflector per worst dev run, handed the run's session and how it was graded, then a curator making one change. |
| 24 dev tasks × 3 trials | `Verifier.verify(..., runs=3, parallel=N)` on a benchmark's dev `Evals`. |
| Pooled and all-pass rates | `Benchmark.summary`: `pooled_pass_rate`, `all_pass_rate`, with their spread between trials. |
| Promotion by a margin | `honed.benchmark.decide`, recomputed from raw summaries each time. |
| Frontier and orphan history | Candidate branches and their `verifications.jsonl` records. The report's Lineage view shows every candidate by its dev score, including those not promoted. |
| Split pinned to a commit and seed | `benchmark.json` (source and commit) and `split.json` (ids), committed. |
| `_touched_test()` | The loop is never given test cases (`Suite.evals("test")` refuses). Plus a leakage scan of each change, and a ledger of test runs. |
| Judge: one call per criterion, cached | `ProceduralGrader` (the recipe's `JUDGE`): the same, after converting the deliverables to text in the sandbox. By default, `AgenticGrader`: an agent per run, all of its criteria in one conversation. |
| Proposer reading orphans, stacking mechanisms | `CANDIDATES` per round, each curated from its share of the reflections; the winners are merged (`MERGER`) and the merge runs too. |

## Where to keep a benchmark

| Option | For | Against |
| --- | --- | --- |
| **Commit the data** (`"source": {"path": "data"}`) | Offline, reviewable, nothing to fetch. | Size: LAB is about 2 GB. Redistribution, which depends on the licence. Anything working in the project can read the cases, test included. |
| **Git submodule** at a commit | A git-native pin. | Everyone who clones the project pays for the whole benchmark, and submodule upkeep. |
| **Pinned manifest, fetched into a cache** (`"source": {"git", "commit", "paths"}`) | The project keeps only the pin and the split. The fetch is shallow and sparse (only `paths`, only that commit). The licence stays with the source. | Needs the network once. The source can disappear: pin a fork or mirror you control for anything long-lived. |
| **LFS, DVC, a dataset hub** | Large or private data. | More tooling. Not built: a source kind like `hf:` would add it. |

Built: the first and the third. The manifest is the default, and the example uses it. In every case the **split is
committed**, because it is the contract. Two runs on the same split print the same fingerprint (`honed benchmark
check`). Results are split the same way:
- **Committed:** the small summary, in `verifications.jsonl` on the branch it verified.
- **Kept locally:** per-run outputs and sessions, in `.honed/cache/benchmarks/<benchmark>-<split>/<content hash>/`,
  where later rounds reuse them, and where an interrupted round (Ctrl-C, a usage limit, `MAX_RUNS`) carries on with
  `honed evolve` again. Publishing them (the study used a Hugging Face bucket) is not built.

What `examples/legal-bench` commits for LAB:

```text
benchmarks/lab/benchmark.json   harvey-labs pinned at d2c8fbb, lab_core and 24 areas, format "lab", runs, weights
benchmarks/lab/split.json       the study's 24 dev and 100 test ids (MIT), so scores compare with its numbers
benchmarks/lab/NOTICE.md        both licences
benchmarks/evolve.py            the benchmark recipe, copied from honed/evolve/recipes/benchmark.py
```

## What was missing from honed

### Built in this change

1. **Evals for a whole configuration.** `Evals.benchmark` replaces `skill_name`. The Verifier then compares two
   configurations (`with_skill` and `baseline`), not one skill against no skill.
2. **Deliverables.**
   - `Eval.deliverables` names the files a run must leave, and an assertion can name the files it is about.
   - When such a file is missing, the assertion fails without asking the grader: the failure the study's biggest gain
     fixed.
   - The grader is told to judge only those files.
3. **Pooled and all-pass rates, per trial.** The spread between trials is the noise a promotion margin has to clear.
   `per_eval` shows which cases a change helped or hurt.
4. **Throughput and robustness.**
   - `parallel` runs at once.
   - `retries` re-runs a harness that failed without output.
   - `configurations=(True, False)` runs only the candidate, when the baseline's runs are known.
5. **Runs as evidence.**
   - `keep_sessions` copies each run's session store out of the sandbox home. It keeps the harness's record of the
     session, not the home, which may hold credentials.
   - `Evolution.run_sessions` indexes those sessions, so a reflector can be handed a failed benchmark run, with the
     criteria it failed and the grader's evidence as provenance.
6. **Benchmarks in a repository** (`honed.benchmark`):
   - pinned sources;
   - the LAB format;
   - splits drawn as the study drew them;
   - the blended score with the promotion rule;
   - the held-out guard: a leakage scan that ignores wording shared across cases, and a ledger of test runs;
   - `honed benchmark check | split | test`.
7. **Reuse.** `Benchmark.load` reads a verification back. The recipe keeps one runs folder per configuration (by
   content hash), so a release is run once and an identical candidate is never run twice.

### Built since

- **Cost control for benchmark rounds.** `estimate_round` prices a round from earlier runs (agent and grader usage),
  `honed benchmark estimate` prints it, and the recipe's `BUDGET` / `BUDGET_TOKENS` stop a round before it runs.
- **A cheaper judge.** `ProceduralGrader` makes one cached call per criterion, as the study did (the recipe's
  `JUDGE`, `honed benchmark test --judge`). See `docs/guides/roles.md`.
- **Statistics.** `honed.benchmark.paired` compares two configurations case by case: a sign test, and a bootstrap
  interval of the mean gain. `decide(..., cases=)` records it, and the score's `significance` makes it a gate.
- **Causal replay.** `honed.verification.replay` and `honed benchmark replay` grade kept runs again after a
  deterministic fix, which costs grading only, with no new runs.
- **Other models under test.** Pi and OpenCode run tasks too (`Runtime.task`, `Verifier("pi")`,
  `honed benchmark test --harness pi`), so an open model behind a router can be the model under test.
- **Mechanisms as code.** The curate prompts prefer hooks for mechanical failures (`honed.curation.MECHANISMS`).
  `deliverables_gate` is the study's Stop hook, and `install_mechanism` adds a hook procedurally when the reflections
  show its failure.
- **Several candidates a round.** The benchmark recipe's `CANDIDATES` curates several from shares of the
  reflections, runs each on dev, merges the winners (`MERGER`), runs the merge, and proposes the best. Each is
  decided with the paired comparison when the score asks for `significance`, and the budget estimate counts them.
- **Spending over several sessions.** `Verifier.verify(resume=True, max_runs=N)` keeps finished runs and raises
  `Incomplete` when runs are left. The recipe resumes its dev runs (`HONED_BENCHMARK_MAX_RUNS`), and
  `HONED_BENCHMARK_SAMPLE` runs only the first dev cases for a cheap first look, recorded as a sample.
  `honed benchmark test --max-runs` does the same for the held-out run.
- **Report.** Benchmark runs record their split and weights (`Suite.labels`). The Lineage view places nodes by the
  blended dev score (or by the pooled or all-pass rate), and marks held-out test runs without placing nodes by them.

### Not built

- **Contamination.** LAB is public, so models may have seen it. Scores compare configurations; they are not a clean
  measure of a model.
