# Agentic and procedural roles

The reflector, curator, merger and grader each come in two kinds.

| Role | Agentic (an agent in a harness) | Procedural (honed's code) |
| --- | --- | --- |
| Reflector | `Reflector("codex")` reads the configuration and the session with its own tools, and hands in through `submit_reflection` | `ProceduralReflector(model)` renders the configuration (line-numbered) and the session (redacted Markdown), and makes one model call |
| Curator | `Curator("codex")` edits a clone and commits through `commit_change` | `ProceduralCurator(procedure)`: a function of yours, `prune_harmful(n)`, or `.with_model(model)` |
| Merger | `Merger("codex")` decides every changed section | `ProceduralMerger(policy)` merges file by file, as git would; conflicts by policy, or `.with_model(model)` |
| Grader | `AgenticGrader(runtime)` reads the run's project and hands in through `submit_grading` | `ProceduralGrader(model)` converts the deliverables to text and asks one cached call per criterion |

The agentic kind is thorough and costs an agent session per call. The procedural kind costs one direct request per
reflection, edit plan, conflicting file or criterion (or nothing, without a model). It repeats more reliably, but it
is only as good as its procedure. Both kinds hand in the same record (`Reflection`, `Curation`, `Merge`, `Grading`),
and the same checks apply to both:

- a rating must cite lines that exist, and must not rate frozen lines;
- a commit must read back, and must not touch protected or frozen files;
- a grading must answer every assertion.

A recipe can swap one kind for the other, and the record says which kind did the work: `kind`, plus a model or a
procedure.

## Direct model calls

Procedural roles call a `honed.models.Model`:

```python
from honed.models import AnthropicModel

judge = AnthropicModel("claude-sonnet-5-5", effort="low")
```

`AnthropicModel` needs `pip install 'honed[api]'` and credentials (`ant auth login`, or `ANTHROPIC_API_KEY`). The
part that many calls share goes first and is cached:

- for a grader, the run's deliverables;
- for a reflector, the configuration.

So the second criterion of a run reads the deliverables at the cached price. JSON answers use structured outputs where
the schema allows, and every answer is checked and asked again with its problems. A declined request falls back to
another model in the same call, on the models that offer it.

`ScriptedModel(function)` is a model that is a function: use it for tests, or for answers from elsewhere.

## A cheaper grader

```python
from honed.verification import ProceduralGrader, Verifier

grader = ProceduralGrader(AnthropicModel("claude-sonnet-5-5", effort="low"), sandbox=sandbox, batch=1)
Verifier(runtime=runtime, grader=grader).verify(candidate, evals, into=...)
```

Every grader settles what code can check first, in this order:

1. An assertion whose deliverable is missing fails.
2. A `script` assertion runs.
3. A `contains` or `pattern` assertion is matched against the deliverables, or else the answer.

The procedural grader then reads the deliverables. It converts `.docx`, `.pdf`, `.xlsx` and `.pptx` files to text in
the sandbox, so the tools must be in its image, as they are in `examples/legal-bench`. It asks the model about
`batch` criteria per call. One criterion per call (`batch=1`) is what the harness-optimization study did. A run too
large for `max_chars` is refused rather than cut: grade that run agentically.

In the benchmark recipe, set `JUDGE` (or `HONED_JUDGE_MODEL`). On the command line, use
`honed benchmark test --judge claude-sonnet-5-5`. Keep the judge the same across rounds and for the held-out run;
otherwise the scores do not compare.

## A procedural curator

```python
from honed.curation import ProceduralCurator, prune_harmful

ProceduralCurator(prune_harmful(min_harmful=2)).curate(PROMPT, reflections, agent)
ProceduralCurator.with_model(AnthropicModel("claude-sonnet-5-5")).curate(PROMPT, reflections, agent, scales=[...])
```

`prune_harmful` deletes each section that the given reflections rated harmful at least `min_harmful` times and never
helpful, in one commit per section. It leaves alone:

- whole resources;
- hooks and MCP entries;
- frozen sections.

`with_model` asks the model, in one call, for `{path, old, new, reason}` edits. Each edit is applied and committed
with its reason. An edit that does not apply goes back to the model with the reason.

Your own procedure is a function of a `CurationContext`. It edits files in `context.clone`, calls
`context.tools.commit_change(reason)` once per change, and returns the summary. `context.items` holds each rating
with the sections it landed on, and `context.files` the configuration as it stands.

## A procedural merger

```python
from honed.curation import ProceduralMerger

ProceduralMerger("first").merge(PROMPT, [preferred, other])
```

The merger works file by file:

- A file that one candidate changed is taken from that candidate.
- A file that several candidates changed is merged three-way (`git merge-file`), when their edits do not overlap.
- When the edits overlap, `"base"` keeps the base, and `"first"` takes the first candidate that changed the file.

A function, or `.with_model(model)`, can settle the overlapping files instead: one call per file, given the base, each
version, and the curators' reasons.

## Mechanisms

A check that runs as code (a hook, or a script a skill runs) is followed every time; an instruction only when the
agent remembers it. The harness-optimization study's largest gain was a Stop hook that refused to finish until every
deliverable was where the grader reads it. honed nudges curators that way:

- The `/evolve` curate prompt (version 2) prefers a hook or script for mechanical failures.
- The benchmark recipe adds `honed.curation.MECHANISMS`: the hook format, and the Stop-hook protocol.

honed also offers mechanisms as code:

```python
from honed.curation import ProceduralCurator, deliverables_gate, failures_named, install_mechanism

gate = deliverables_gate("output", patterns=["*.docx"])        # A Stop hook, for Claude Code.
curator = ProceduralCurator(install_mechanism(gate, when=failures_named("deliverable", "output/", at_least=2)))
```

`deliverables_gate` blocks the agent's stop while `output/` is empty or lacks a file matching each pattern. It exits
with 2, and stderr gives the reason. It lets the second stop through (`stop_hook_active`), so it never loops.
`install_mechanism` adds the hook in one commit when `when` gives a reason. `failures_named` gives one when enough
ratings name the failure in the fields beside them. `add_hook(context, hook, reason)` does the same inside your own
procedure.
