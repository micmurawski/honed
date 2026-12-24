# What to build for RL environments and training of coding agents, and in what order

> **Status:** draft. The research run ended after three audit rounds with two factual objections left. Both were corrected afterwards against the cited
> sources, but the corrections have not been audited again. "The library" means honed; `research/CONTEXT.md` is a working file that is not published here.

*24 December 2026. Nobody ran any tool: this rests on reading. "Checked" means a second reader opened the source and it says this, not that anyone reproduced it. "Unchecked" means one reader reported it. Facts about the library come from research/CONTEXT.md, uncited. Legal points are a reading, not advice.*

## Recommendation

**Build a small layer that makes a task's verdict trustworthy, and deliver it inside Harbor.** It should report "no result" separately from "failed", export Harbor tasks, call the checks Harbor already has, and add one check missing from the four tools we read: whether the fix is still in the image's git history. Fix the crash handling first, because the library gets it wrong today and everything else depends on it.

The proposal is wrong in four places:

1. **A general mining command** would be a late entry. Several free tools do this, and at least one documents working from a local checkout [1-6].
2. **Auditing as the identity** is not an open niche. Frameworks ship checks, a vendor sells them, and a near copy of the proposed command has 0 stars [7-9]. Keep auditing as a gate.
3. **Exporters, plural,** is too many. Harbor comes first; verifiers needs at most a small adapter.
4. **The published training result** should come last and be optional. A small budget may show nothing, and closed-model terms limit how the set can be built.

The order below is our judgement. **The weakest point is demand:** we found almost no first-hand evidence that teams with private code want this.

## Build, integrate or skip

| Part | Decision | Why |
| --- | --- | --- |
| "No result" outcome | **Build first** | The library lacks it; Harbor has it only in part [10] |
| Harbor task export | **Build** | Widest reach |
| Git-history check | **Build**, offer upstream | Missing from the tools read [7, 9, 11] |
| No-op, reference, repeat runs | **Integrate** Harbor | Exists |
| `openenv validate` | **Integrate** where it fits | Skips many task shapes [7] |
| verifiers | **Small adapter** | No local-folder setting [13] |
| Public mining command | **Skip**; keep the miner private | Crowded, thin demand |
| ATIF export | **Defer** | Converters exist [14] |
| SFT or preference export | **Defer** | The library's labels are untested |
| Token capture, trainer | **Skip** | Others do it [15-17] |

## Ordered plan

Thresholds are our choice, not derived from data.

| Step | Work | Cheap test that could stop it |
| --- | --- | --- |
| 0. Now, in parallel | Ask three to five teams with private code what they use and whether they would run this | If none would, do step 1 for the library's own sake, then stop |
| 1 | Add "no result", using exit codes, test reports and missing test names as well as the reward file | Hand-label a sample of the 206 existing runs. If none is a hidden crash, make the small fix and move on |
| 2 | Export the 46 tasks to Harbor; run the no-op and reference three times each | If over a fifth fail, repair tasks first. If Harbor and the library disagree on rewards, stop and find out why |
| 3 | Add the git-history check; call OpenEnv where it fits | Scan 50 published images from several generators. If at most one holds the fix, drop the check |
| 4 | Decide on mining: run the library's miner, RepoTrials and Repo2RLEnv on the same 50 commits | Publish the miner only if it clearly yields more **and** a team from step 0 asks |
| 5 | Release one small audited set with provenance per task | If a closed model did any build step, redo it or do not release |
| 6. Optional | SFT pilot on a weak open model, several seeds: the library's step mask against no mask and a random mask of equal size | If it does not beat the random mask, drop training exports |

**Strongest counter-argument.** Wrapping existing checks may add little, and low use of similar tools may mean low need. Steps 0 and 3 test this.

## 1. Mining

**Turning public pull requests into tasks with hidden tests is a commodity** (checked). Repo2RLEnv, SelfBench, SWE-gen, Change2Task and an AWS sample are public under permissive licences [1-5].

For private code it is less settled:

- **RepoTrials** documents the whole path from a local checkout to a Harbor export. It supports only Python tests, with pytest as the default runner, has 1 star, and shows only demo evidence [6].
- **SelfBench** reads private GitHub repositories and outputs Harbor tasks, but needs a server, an OAuth app and keys [2].
- **Repo2RLEnv** cannot produce executable tasks from private repositories today; a draft fix is unreviewed [18, 19]. By code reading, it probably fails on local checkouts too [20].

We found no independent proof that any works on an arbitrary private repository, the best reason to keep the library's miner alive.

| Pipeline (unchecked unless noted) | Reported yield or size | Reported cost | Languages | Reuse and upkeep |
| --- | --- | --- | --- | --- |
| Repo2RLEnv [1, 21] | "Unmeasured"; on old pull requests, hugo gave 2 of 185 and pydantic 0 of 360 (checked, v0.9.6) | Not reported for its pull-request and commit pipelines [74] | Six language families | Apache-2.0; released 22 Dec 2026 |
| SWE-gen [3, 83] | About 25% on average, after filtering (author's own estimate, no sample size) | Not reported | "Any" (vendor claim) | Apache-2.0; last commit July 2026 |
| Change2Task [22] | 79.6% of eligible changes | $1,924 to $2,683 for 900 tasks; excludes engineer labour, LLM cost not stated | Python, Java | MIT; you supply the environment |
| SWE-rebench V2 [23] | 29.5M pull requests to 32,079 tasks | About $1.9K for setup inference, plus 583,809 builds and 26.36 TiB of images | 20 | MIT code, CC BY data; no collector found |
| SWE-smith [24] | 50,137 synthetic tasks | $1,360 | Python | MIT; last commit March 2026 |
| SWE-Gym [25] | 2,438 tasks | Not reported in money | Python | Apache-2.0; no generic builder found |
| R2E-Gym [26] | Over 8,100 problems | Not reported | Python | Apache-2.0; last commit July 2025 |
| Nemotron-SWE-v1 [27] | Trajectories only | Not reported | Not checked | CC BY 4.0; no mining code |

Denominators differ, so these cannot be ranked. A checked reference point, from Kotlin repositories: "Roughly one merged pull request in five survives" [28].

**Gap left:** proven yield on private repositories, and tasks that keep working. In Repo2RLEnv's published set, 15 of 100 tasks stopped giving the reference patch full reward because pytest was not pinned (checked) [29].

**The belief that mining is a valuable asset is refuted for public code.** It is also unproven that real pull requests train better than synthetic bugs [24].

## 2. Auditing

| Defect | Measured rate | Strength |
| --- | --- | --- |
| Over-strict tests | 55% of 2,001 judged SWE-Gym tasks [30] | Checked; "too strict" is partly a model's judgement |
| Weak tests | 19.78% of passing SWE-bench Verified patches rejected by stronger tests [31] | Unchecked |
| Any defect | About 30% of 731 SWE-bench Pro tasks [32] | Unchecked; OpenAI's own audit |
| Fix left in git history | Removing future commits cut scores by 8.0, 5.0 and 2.0 points for three of eight models [33] | Unchecked; Poolside separately reports an agent mining the history (checked) [34] |
| Infrastructure errors | 5.8% at strict resource limits, 0.5% uncapped [35] | Unchecked |
| Flaky tests | 11.3% of problems in one study; 2 of 1,929 verdicts in another [36, 37] | Conflicting; no rate found for training sets |

On reward hacks, one user reports that two planted cheats scored 1.0 under a typical verifier [12].

**Effect on training is contested.** Cleaned SWE-Gym tasks gave 2.4 and 2.7 points more after RL, but that is one preprint with one 9B model, three seeds, no significance test and arms sharing only 314 of 512 tasks [30]. Against it, hardening leaky tests gave no detectable gain (+0.20 points, 90% interval -0.42 to +0.74), on short problems and models of 1 to 1.5B [38].

**Tools exist, but their coverage is narrow.**

- **OpenEnv** (v1.1.0) skips multi-step tasks, Compose files and, locally, separate verifiers. From its code we predict it would test 0 of 52 published tasks as they stand, and 26 if someone wrote the contract file it requires [7]. The sample covers four generators, so this is not a general rate.
- **Harbor's lint** is static, and its leak rule sees only explicit copy lines [11].
- **`envaudit`** covers no-op, repeats, mutants, leaks and over-strict tests, but has no licence, so do not depend on it [9].

**A caution for step 1:** all 13 SWE-gen tasks sampled write `0` on any test error, so crashes look like failures before any tool sees them (unchecked) [39].

**Demand.** HUD sells checks [8], and labs pay vendors partly for quality control [40]. We found no confirmed buyer of a separate audit. "Open niche" is refuted; "a better identity than mining" is unsupported.

## 3. Interoperability

| Format | What it requires (quotes unchecked unless noted) |
| --- | --- |
| Harbor | `instruction.md`, `task.toml`, `environment/`, `solution/`, `tests/`. "The `tests/test.sh` script is the entrypoint for the verifier"; it writes `reward.json` or `reward.txt` [41] |
| ATIF | A run, not a task: `schema_version`, `agent`, `steps` in v1 [42] |
| verifiers | "Always load tasks by implementing `Taskset.load()`" [43] |
| OpenEnv | A server class with `reset()`, `step()` and `state` [44] |
| NeMo Gym | `verify()` returning `reward: float`; `mask_sample` marks samples to exclude [45] |

**ATIF does have token-ID and logprob fields, and all are optional** (checked for v1.8) [42]. In Harbor v0.31.0, Terminus-2 and `computer_1` can fill both, with `collect_rollout_details` on [87, 89]. The OpenHands SDK agent can fill token IDs but not logprobs, with `collect_token_ids` on and an SGLang or vLLM backend [88]. Both options are off by default (checked in the code, not run). We found no trainer that takes ATIF as input.

**Export Harbor first.** It reaches the most trainers: 9 of the 11 we looked at, against 7 for OpenEnv, 6 for verifiers and 6 for NeMo Gym (our count, unchecked).

- **Native (5):** SkyRL, Tinker's cookbook, rLLM, AReaL and Miles [46, 47, 79-81].
- **Through adapters (4):** TRL via OpenEnv [75], verl via uni-agent [76], NeMo RL via NeMo Gym [78], and prime-rl via verifiers. The last is inferred: prime-rl trains on verifiers environments, but we saw no Harbor example [77].

**Second, a verifiers adapter, although OpenEnv reaches more trainers.** OpenEnv loads local Harbor folders itself, so the first export already covers it [82]. verifiers fetches through `harbor download`, so unpublished local tasks do not load. A short subclass should fix that, but it is untested [13].

Two traps:

- **Missing rewards.** Harbor marks one as invalid, but counts an agent timeout, a non-zero exit **or any unknown exception** as valid (checked) [10]. So the layer needs its own crash check. NeMo Gym task folders score a missing reward 0 (unchecked) [48].
- **Test isolation.** OpenEnv's local validation runs only a verifier that shares the agent's container; Harbor's lint prefers a separate one, which is harder to tamper with [7, 11]. Our judgement: emit a separate verifier and rely on Harbor's own runs.

## 4. Training

**What transcripts lack.** RL needs token IDs, logprobs and loss masks recorded while the model is served; hosted-model transcripts cannot supply them later. Polar, Agent Lightning and OpenEnv with TRL already capture them around real harnesses (unchecked) [15-17], so do not build capture or a trainer. An SFT export also needs (unchecked) tool schemas [84], the system prompt actually sent, since it changes between versions [86], one sample per branch [85], and the source of each outcome label, since filters depend on it [51].

**SFT on filtered trajectories** (unchecked). Teacher runs lift weak open models: 7.0% to 20.6% for SWE-Gym [25], 24.4% to 49.5% for SERA [49]. Filtering by passed tests helped in both direct comparisons we have: resolved-only runs beat an unfiltered mix, 30.9% to 28.5% [51], and SWE-Dev's rejection sampling on tasks with fail-to-pass tests beat a larger unfiltered set [90]. SERA found its verification mattered little, but it compared patch overlap, not test results, so it does not test this filter [49]. Dockerless beat random selection with a learned verifier that runs no tests; its environment-based arm (+1.8 to +4.0) is not a clean test-filter comparison [50].

**Do failure or critical-step labels help? Contested.**

- *For:* in one study, adding failed runs with harmful steps masked beat resolved-only training by 1.3 points; masking alone, on failed runs, gave +1.1 [51]. Filtering and masking by process quality helped in another [52].
- *Against:* the first had no random-mask control, and seeds differ by about 1.1%. The second changed scoring and masking together, and its judge saw the reference patch [51, 52].
- *Preference pairs* on critical steps help mainly when execution confirms the step; the evidence is mostly outside coding (unchecked) [53].
- *As rewards,* judge labels are unsafe when ungated, but can improve quality when paid only if tests pass (unchecked) [54]. "Unsafe as rewards" is too strong as a blanket rule.

**Provider terms**

| Provider | Position |
| --- | --- |
| OpenAI | **Restricted** (checked). It bars using its models for "training tasks, rubrics, or reinforcement-learning environments", and for labels or filtering, when the target is "intended" as a substitute for its own models. This applies "even if you do not train the resulting model" [55] |
| Anthropic | **Unclear for environments.** Training on outputs needs "prior authorization" [56]. A help article allows some non-competing models but contradicts itself [57] |
| Google | **Unclear for environments.** Its API and Cloud terms restrict developing competing or similar models [58, 59] |
| DeepSeek | **Expressly permits** distillation from its hosted API (unchecked) [60] |

Others publish environments built with closed models, such as Ai2's TMax-15K [61]; that is practice, not permission. For step 5, mine deterministically, keep human task text, and use open-weight models for anything that writes, sets up, repairs, audits, selects or labels. **This includes the Dockerfile**, which Repo2RLEnv has an LLM write unless you supply one [62].

## 5. Demand and competition

- **Who buys:** mainly frontier labs, from funded vendors under private contracts, at $200 to $2,000 for most tasks (unchecked, anonymous interviews) [40].
- **Bottleneck:** trustworthy rewards, then environments that run reliably. The ranking is contested: much of the support for first place is one interview study [40, 63].
- **Training on private code:** LinkedIn's SFT scored 12.3% against 15.1% for a hosted model, not a significant difference, and RL gains did not transfer (checked, thin) [64].
- **Evaluation:** Databricks benchmarked models and harnesses on its own code, not instructions [65].
- **Local mining:** we found one plain public request, closed as shipped [66]. Such companies rarely post, so this is weak evidence.

**Redundant with:** Repo2RLEnv, SelfBench and RepoTrials for mining [1, 2, 6]; OpenEnv, Harbor, HUD and `envaudit` for auditing [7-9, 11]; atif-make for session export [14]; SWE-Gym-Verified (1,087 tasks) for the published set, if it can be downloaded [30].

## 6. Instructions or weights

**On coding agents, two studies found harness search about equal to RL, and both together better than either** [67, 68]. The figures are checked but the support is weak: trainings were not repeated, and the optimiser rewrote executable code. **This is not evidence for editing instruction files.**

For text alone, results are modest:

- The closest precedent to this library optimised skills on mined tasks and found nothing separable from noise (checked). With 20 to 26 held-out tasks per repository, that does not prove no effect [28].
- Generated context files and most public skills changed coding success by about zero (unchecked) [69, 70].
- GEPA's win over RL was not on coding agents [71], and a later study did not replicate it broadly [72]. ACE has no fine-tuning or RL arm [73].

We found no coding study with separate arms for text-only instructions and weights.

**For the library's own claims:** the unfinished A/B run is too small for realistic gains, though a null result would rule out a large one. Detecting 5 points on new tasks needs roughly 139 tasks at three runs per arm (our estimate, unchecked).

## Still unknown

- **Settled by the plan:** demand (step 0), which signals reveal a hidden crash (1), how many images still hold the fix (3), miner yield (4), and whether the library's labels help training (6).
- **Does one task score the same everywhere?** Run a correct, an empty and a crashing case in Harbor, verifiers, OpenEnv and NeMo Gym.
- **Is an open-weight judge good enough?** Compare it with a human on 50 tasks.
- **Does closed-model help taint a published environment?** Ask the providers or a lawyer.
- **What does upkeep cost?** Track hours during steps 1 to 3.

## Sources

1. Repo2RLEnv v0.10.0, Hugging Face, 22 December 2026, https://github.com/huggingface/Repo2RLEnv
2. SelfBench repository, Mupt AI, read 23 December 2026, https://github.com/mupt-ai/self-bench
3. SWE-gen repository, Abundant AI, read 23 December 2026, https://github.com/abundant-ai/SWE-gen
4. Change2Task code and docs, Microsoft, December 2026, https://github.com/microsoft/SWE-bench-Live/tree/main/curation/change2task
5. sample-code-eval-harvester, pull request 16, AWS Samples, merged 26 November 2026, https://github.com/aws-samples/sample-code-eval-harvester/pull/16
6. RepoTrials v0.1.0, PozziTiv4ik, read 24 December 2026, https://github.com/PozziTiv4ik/Repo-Trials
7. OpenEnv v1.1.0, Harbor validation code, OpenEnv project, 17 December 2026, https://raw.githubusercontent.com/openenv/OpenEnv/v1.1.0/src/openenv/validation/harbor.py
8. QA agents documentation (vendor), HUD, read 23 December 2026, https://docs.hud.ai/platform/qa-agents.md
9. envaudit 0.4.0, aryanpatel-ctrl, 23 December 2026, https://github.com/aryanpatel-ctrl/envaudit
10. Harbor v0.31.0, trial error policy, Harbor project, 21 December 2026, https://raw.githubusercontent.com/harbor-framework/harbor/v0.31.0/src/harbor/models/trial/error_policy.py
11. Harbor lint documentation, Harbor project, read 24 December 2026, https://docs.harborframework.com/tasks/lint.md
12. OpenEnv issue 1613, user report, 12 November 2026, https://github.com/openenv/OpenEnv/issues/1613
13. verifiers v0.5.2, Harbor taskset code, Prime Intellect, 21 December 2026, https://raw.githubusercontent.com/PrimeIntellect-ai/verifiers/v0.5.2/verifiers/v1/tasksets/harbor/taskset.py
14. atif-make 0.10.0, PyPI, 28 August 2026, https://pypi.org/project/atif-make/
15. Polar: Agentic RL on Any Harness at Scale, arXiv, May 2026, https://arxiv.org/abs/2605.24220
16. Agent Lightning v1.0: Towards Harnessed Agentic RL, arXiv, August 2026, https://arxiv.org/abs/2608.17528
17. OpenEnv integration, TRL documentation, Hugging Face, read 23 December 2026, https://huggingface.co/docs/trl/main/en/openenv
18. Repo2RLEnv issue 296, private repositories, 4 December 2026, https://github.com/huggingface/Repo2RLEnv/issues/296
19. Repo2RLEnv draft pull request 360, 22 December 2026, https://github.com/huggingface/Repo2RLEnv/pull/360
20. Repo2RLEnv v0.10.0, pull-request validation code, Hugging Face, 22 December 2026, https://raw.githubusercontent.com/huggingface/Repo2RLEnv/v0.10.0/src/repo2rlenv/pipelines/pr_runtime_validate.py
21. Repo2RLEnv issue 253, yield on older pull requests, 11 November 2026, https://github.com/huggingface/Repo2RLEnv/issues/253
22. Change2Task: From Repository Changes to Executable Coding Agent Tasks and Environments, arXiv, 2026, https://arxiv.org/html/2607.28591
23. SWE-rebench V2: Language-Agnostic SWE Task Collection at Scale, Nebius, arXiv, 1 June 2026, https://arxiv.org/html/2602.23866v2
24. SWE-smith: Scaling Data for Software Engineering Agents, arXiv, 21 May 2025, https://arxiv.org/html/2504.21798v2
25. Training Software Engineering Agents and Verifiers with SWE-Gym, arXiv, December 2024 (v2 June 2025), https://arxiv.org/abs/2412.21139
26. R2E-Gym, arXiv, April 2025, https://arxiv.org/html/2504.07164
27. Nemotron-SWE-v1 dataset card, NVIDIA, 12 January 2026, https://huggingface.co/datasets/nvidia/Nemotron-SWE-v1
28. Skill Issue: Lessons from Optimizing Repository SKILLs for Coding Agents, JetBrains Research and others, arXiv, 11 September 2026, https://arxiv.org/html/2609.12742
29. Repo2RLEnv issue 322, reference patches losing full reward, 10 December 2026, https://github.com/huggingface/Repo2RLEnv/issues/322
30. What Makes Good Data for Training Coding Agents? A Systematic Study on SWE-Gym, arXiv, 23 November 2026, https://arxiv.org/html/2611.30207
31. SWE-ABS: Adversarial Benchmark Strengthening, arXiv, 28 February 2026, https://arxiv.org/abs/2603.00520
32. Separating signal from noise in coding evaluations, OpenAI, 8 July 2026, https://openai.com/index/separating-signal-from-noise-coding-evaluations/
33. Claw-SWE-Bench, arXiv, 28 September 2026, https://arxiv.org/html/2606.12344
34. Through the looking glass, Poolside, 11 May 2026, https://poolside.ai/blog/through-the-looking-glass
35. Quantifying infrastructure noise in agentic coding evals, Anthropic, 5 February 2026, https://www.anthropic.com/engineering/infrastructure-noise
36. Large Language Monkeys, arXiv, 30 December 2024, https://arxiv.org/html/2407.21787
37. Re-executing Coding-Agent Evaluations, arXiv, 10 October 2026, https://arxiv.org/html/2610.14460
38. When the Reward Suite Is Leaky, arXiv, 13 July 2026, https://arxiv.org/html/2607.11022
39. SWE-gen-JS task files, Abundant AI, 9 March 2026, https://github.com/abundant-ai/SWE-gen-JS
40. An FAQ on reinforcement learning environments, Epoch AI, 12 January 2026, https://epoch.ai/gradient-updates/state-of-rl-envs
41. Verifier documentation, Harbor project, read 23 December 2026, https://docs.harborframework.com/tasks/verifier
42. RFC 0001: Agent Trajectory Interchange Format v1.8, Harbor project, April 2026, https://raw.githubusercontent.com/harbor-framework/harbor/main/rfcs/0001-trajectory-format.md
43. verifiers v0.5.2, tasksets guide, Prime Intellect, 21 December 2026, https://github.com/PrimeIntellect-ai/verifiers/blob/v0.5.2/docs/tasksets.md
44. OpenEnv v1.1.0, server interfaces, OpenEnv project, 17 December 2026, https://github.com/openenv/OpenEnv/blob/v1.1.0/src/openenv/core/env_server/interfaces.py
45. NeMo Gym v0.7.1, base resources server, NVIDIA, 22 December 2026, https://github.com/NVIDIA-NeMo/Gym/blob/v0.7.1/nemo_gym/base_resources_server.py
46. Harbor integration documentation, SkyRL, read 23 December 2026, https://docs.skyrl.ai/docs/harbor
47. Tinker cookbook, Harbor RL recipe, Thinking Machines Lab, read 23 December 2026, https://github.com/thinking-machines-lab/tinker-cookbook/tree/main/tinker_cookbook/recipes/harbor_rl
48. Task folder verifiers, NeMo Gym documentation (main branch), NVIDIA, read 23 December 2026, https://docs.nvidia.com/nemo/gym/main/data/task-folders/task-folder-verifiers
49. SERA: Soft-Verified Efficient Repository Agents, Ai2, arXiv, 29 May 2026, https://arxiv.org/html/2601.20789
50. Dockerless: Environment-Free Program Verifier for Coding Agents, arXiv, June 2026, https://arxiv.org/abs/2606.28436
51. Step Rejection Fine-Tuning, JetBrains Research, arXiv, May 2026, https://arxiv.org/html/2605.10674
52. SWE-Prime: Fewer Trajectories, Better Performance, arXiv, August 2026, https://arxiv.org/html/2608.27449
53. Verified Critical Step Optimization for LLM Agents, Tencent AI Lab, arXiv, February 2026, https://arxiv.org/abs/2602.03412
54. What Makes a Good Rubric Reward? Reinforcement Learning for Coding Agents Beyond Correctness, Cohere, arXiv, December 2026, https://arxiv.org/abs/2612.16829
55. Usage Policies, OpenAI, effective 17 December 2026, https://openai.com/policies/usage-policies/
56. Usage Policy, Anthropic, effective 8 December 2026, https://www.anthropic.com/legal/aup
57. Can I use my Outputs to train an AI model?, Anthropic help center, 16 March 2026, https://support.claude.com/en/articles/12326764
58. Gemini API Additional Terms of Service, Google, effective 23 March 2026, https://ai.google.dev/gemini-api/terms
59. Service Specific Terms, Google Cloud, last modified 2 April 2026, https://cloud.google.com/terms/service-terms
60. Open Platform Terms of Service, DeepSeek, effective 29 April 2026, https://cdn.deepseek.com/policies/en-US/deepseek-open-platform-terms-of-service.html
61. TMax-15K dataset card, Ai2, June 2026, https://huggingface.co/datasets/allenai/TMax-15K
62. Command-line reference, Repo2RLEnv documentation, Hugging Face, read 24 December 2026, https://huggingface.github.io/Repo2RLEnv/reference/cli/
63. How to Stop Shipping Low-Quality RL Environments, Latent Space, 5 June (year not shown), https://www.latent.space/p/bad-envs
64. Agentic Reinforcement Learning for Real-World Code Repair, LinkedIn, arXiv, 24 October 2025, https://arxiv.org/html/2510.22075v1
65. Benchmarking coding agents on Databricks' codebase, Databricks, 8 July 2026, https://databricks.com/blog/benchmarking-coding-agents-databricks-multi-million-line-codebase
66. Repo2RLEnv issue 59, running on a local repository, 12 June 2026, https://github.com/huggingface/Repo2RLEnv/issues/59
67. Self-Evolving Coding Agents via Harness-Policy Optimization, arXiv, 16 October 2026, https://arxiv.org/html/2610.22791
68. CoHARL, arXiv, 27 October 2026, https://arxiv.org/html/2610.36469v1
69. Evaluating AGENTS.md, arXiv, 29 September 2026, https://arxiv.org/html/2602.11988
70. SWE-Skills-Bench, arXiv, 27 October 2026, https://arxiv.org/html/2603.15401
71. GEPA: Reflective Prompt Evolution Can Outperform Reinforcement Learning, arXiv, 14 February 2026, https://arxiv.org/html/2507.19457v2
72. Naive Prompt Optimization, Purdue University, arXiv, 27 August 2026, https://arxiv.org/html/2608.27266v1
73. Agentic Context Engineering, arXiv, 29 March 2026, https://arxiv.org/html/2510.04618
74. Yield and cost report, Repo2RLEnv documentation, Hugging Face, 30 September 2026, https://huggingface.github.io/Repo2RLEnv/pipelines/economics/
75. Harbor integration, TRL documentation, Hugging Face, read 24 December 2026, https://huggingface.co/docs/trl/main/en/harbor
76. uni-agent repository, verl project, read 24 December 2026, https://github.com/verl-project/uni-agent
77. Training documentation, prime-rl, Prime Intellect, read 23 December 2026, https://github.com/PrimeIntellect-ai/prime-rl/blob/main/docs/training.md
78. NeMo Gym v0.7.1, harbor_agent README, NVIDIA, 22 December 2026, https://github.com/NVIDIA-NeMo/Gym/blob/v0.7.1/responses_api_agents/harbor_agent/README.md
79. rLLM Harbor example, rLLM project, read 24 December 2026, https://github.com/rllm-org/rllm/tree/main/examples/harbor_swe
80. AReaL Harbor example, AReaL project, read 24 December 2026, https://github.com/areal-project/AReaL/tree/main/examples/harbor
81. Miles experimental Harbor example, RadixArk, read 24 December 2026, https://github.com/radixark/miles/tree/main/examples/experimental/harbor
82. OpenEnv v1.1.0, Harbor task loader code, OpenEnv project, 17 December 2026, https://github.com/openenv/OpenEnv/blob/v1.1.0/src/openenv/harbor/tasks.py
83. SWE-gen issue 37, reply by the author Rishi Desai, 4 February 2026, https://github.com/abundant-ai/SWE-gen/issues/37
84. Dataset formats, TRL documentation, Hugging Face, read 24 December 2026, https://huggingface.co/docs/trl/main/en/dataset_formats
85. Compaction, subagents, and recursive agents, Prime Intellect, undated, https://primeintellect.ai/rl-glossary/subagents-and-compaction
86. cchistory, Mario Zechner, 3 August 2025, https://mariozechner.at/posts/2025-08-03-cchistory/
87. Harbor v0.31.0, Terminus-2 agent code, Harbor project, 21 December 2026, https://github.com/harbor-framework/harbor/blob/v0.31.0/src/harbor/agents/terminus_2/terminus_2.py
88. Harbor v0.31.0, installed agents code, Harbor project, 21 December 2026, https://github.com/harbor-framework/harbor/tree/v0.31.0/src/harbor/agents/installed
89. Harbor v0.31.0, computer_1 agent code, Harbor project, 21 December 2026, https://github.com/harbor-framework/harbor/blob/v0.31.0/src/harbor/agents/computer_1/computer_1.py
90. SWE-Dev, arXiv, 2025, https://arxiv.org/html/2506.07636
