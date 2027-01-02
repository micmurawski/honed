# Find patterns across sessions

What do many sessions do alike, and what do the failed ones do differently? Select sessions with a query, from any
harness, and ask:

```sh
honed s q --json 'after:30d select:session count:200' | honed s represent deviance explain_failure --outcomes passed.json
```

```python
from honed.sessions import Sessions
from honed.sessions.analysis.representations import create_representation

with Sessions() as sessions:
    batch = [sessions.get(m.id) for m in sessions.list(cwd="path/to/project")]
    found = create_representation(batch, "deviance", outcomes={"0f3c2a91-…": True, "77b1c0de-…": False})
    print(found.query("explain_failure"))
    found.plot().html("why.html")   # or .png("why.png")
```

## Which method for which question

| Your question | Method | Question name |
| --- | --- | --- |
| **How did the branches end? Which full paths recurred?** | `aeg` | `overview`, `variants` |
| **What followed a failed check? Where did the agent loop?** | `aeg` | `transitions state=TEST:fail`, `loops` |
| **Which failure modes did the graph flag?** | `aeg` | `failure_modes` |
| **Which activities and sequences recur? How many sessions contain them?** | `weighted` | `activities`, `patterns`, `transitions` |
| **Which individual calls or results support a finding?** | `workgraph` | `overview`, `events`, `signals` |
| **Which tool actions failed? What was each result?** | `decision-trace` | `overview`, `actions`, `signals` |
| **What steps and paths are popular?** | `global_cot` | `popular_steps`, `popular_paths` |
| **Will this session fail? When did it turn? How early can I tell?** | `divergent_paths` | `predict`, `timeline`, `early_warning` |
| **Which sessions went like this one?** | `divergent_paths` | `similar` |
| **Why do sessions fail? What did this one do differently?** | `deviance` | `explain_failure`, `check_session` |
| **How did sessions with and without a tool, program or skill turn out?** | `deviance` | `compare name=…` |
| Can I trust these predictions? | `global_cot`, `divergent_paths`, `deviance` | `reliability` |
| Which configuration sections did sessions use? | [`honed s uses`](sessions.md#which-sections-sessions-use) | |
| Was it good work? What did the user mean? | None: someone has to read the sessions. [Reflections](reflections.md) do | |

`honed s represent METHOD` lists the questions of a method. Asking the wrong one names the right one. Every answer is
computed, so the same sessions always give the same answer, and an agent can run the command as it runs any other.

## One interface for graphs and step comparisons

Each method builds a `Representation` from the same indexed sessions or threads. The shared `Analysis` interface
exposes the method name, `queries()` and `query()`. This lets an agent use `tools()` or `ask()` with several methods.
Every representation also has a `plot()` that writes HTML or PNG.

Use one view of each method per agent request. Two views of the same method would produce identical tool names,
so Honed rejects them before asking the model. To compare two cohorts, ask the same question of each separately.
In Python, a literal method name gives the concrete view type. For a method chosen at runtime, use `queries()`
to discover the questions available on the configured view.

```python
from honed.sessions import Sessions
from honed.sessions.analysis import create_representation
from honed.sessions.analysis.representations import tools

with Sessions() as store:
    histories = [store.get(m.id) for m in store.list()[:100]]
    graph = create_representation(histories, "aeg")
    print(graph.query("loops", top=5))
    graph.plot().html("transitions.html")
    counts = create_representation(histories, "weighted", pattern_lengths=(2, 3))
    print(counts.query("patterns", length=3, top=5))
    traces = create_representation(histories, "decision-trace")
    print(traces.query("actions", status="failure"))
    if len(histories) >= 2:
        steps = create_representation(histories, "deviance")
        print([tool["name"] for tool in tools([graph, counts, traces, steps])])
```

**`aeg`** builds the same Abstract Execution Graph as [`honed s g aeg`](sessions.md#graphs-of-what-a-query-selected).
It can analyze one session. Each branch becomes a separate path, including abandoned attempts. To find out what
usually happens next after a failed test, ask about departures from `TEST:fail` in a batch containing that state.

```sh
honed s represent aeg
honed s q --json 'harness:codex select:session' | honed s represent aeg overview
honed s q --json 'harness:codex select:session' | honed s represent aeg transitions state=TEST:fail top=5 --json
honed s q --json 'select:session' | honed s represent aeg loops --abstraction phase --html transitions.html
```

The default `phase+outcome` distinguishes `TEST:fail` from `TEST:ok`. Use `--abstraction phase` to group both
as `TEST`. The graph also supports `label` and `tail:K`. Transition probabilities count all departures from the
source, even with a small `top`. The chart counts each branch once per transition. For the full report, graph exports,
and optional judges use `honed s g aeg`.

**`weighted`** counts sequences of adjacent activities within one recorded run. If a shell call fails twice in
one session and once in another, the pair `action:shell.exec → result:failure` has three occurrences in two
cases. Cases default to sessions. Use `--case-scope trajectory` for prompt trajectories or `--case-scope thread`
for individual threads. A selection that includes explicit threads counts threads, expanding any selected
sessions into their threads. Both `weighted` and `aeg` count a stream once when the selection includes a session
and a thread it already contributes. Each pattern includes example event IDs.

```sh
honed s q --json 'select:session' | honed s rp weighted transitions source=action:shell.exec
honed s q --json 'select:session' | honed s rp weighted patterns --pattern-length 2 --pattern-length 3 length=3
```

By default the view counts pairs. Repeat `--pattern-length` to count several lengths. The `length` question
parameter selects among the lengths already counted. Include length 2 when asking about transitions.
For example, `honed s rp weighted --pattern-length 3` lists the questions available for triples.
Every length must be at least 2. A view that counts only triples omits the transitions tool.
In Python, `counts.patterns(length=3)` and `counts.query("patterns", length=3)` return the same answer.
Use `activity_counts`, `pattern_counts` and `transition_counts` for the underlying data.

**`workgraph`** and **`decision-trace`** keep one graph per selected session or thread. WorkGraph keeps the
tool call and its result as separate events. DecisionTrace joins them into an action with both event IDs when
the recording links them. Ask either method for `overview` or `signals`, or use `session=ID` to focus on one
selected session or thread. These two methods show the first 20 matches by default and tell you when more
are available. Use `top=100` to see more. In Python, `.graphs` gives the original graphs in input order.
Redaction covers graph content, including nested `cwd` arguments, command samples, file paths and messages.
Saved graphs use the masked session title and working directory. Top-level source IDs, event types and
statuses stay available for linking results back to the index.

Use `status=failure` for failures, `status=success` for successes and `status=unreported` for missing statuses.
A valid filter can match zero rows. Honed suggests corrections for misspellings such as `status=failed`
and accepts additional values recorded by the harness. Run `honed s rp workgraph` for filter examples.
When two harnesses use the same session ID, qualify it as `session=codex:ID`.
Choose a single copy when two snapshots from one harness conflict.

```sh
honed s q --json 'harness:codex select:session' | honed s rp workgraph events kind=tool_result status=failure
honed s q --json 'harness:codex select:session' | honed s rp decision-trace actions status=failure --json
```

All four graph methods work directly on indexed histories. Use [graph exports](sessions.md#graphs-of-what-a-query-selected)
for individual diagrams and reports, and [`honed s g query`](sessions.md#querying-graph-artifacts) to search
across saved graphs by shared evidence.

For Codex, a command started by `exec_command` may finish in a later `write_stdin` call. The index tracks the
process across syncs. WorkGraph keeps the running chunks and linked polls as `kind=tool_progress`.
DecisionTrace gives the action every supporting event ID. AEG, rule checks and step comparisons use the
command's final exit. Weighted patterns skip progress and developer context when counting adjacent activities.
An unfinished process or ambiguous exit stays unknown. Each original record is available by event ID.

After upgrading, run `honed s sync` with the original logs available and export the graphs again to refresh
saved search results. Case and walk IDs are opaque. Use the session, thread and event IDs to follow the evidence.

## Outcomes are yours

AEG infers endings from observed actions. For example, a final reply after a passing test can give a branch the
ending `completed` even if a different test is still broken. Its findings are signals to investigate. The four graph
methods use recorded evidence alone. Only the step-based methods accept `--outcomes`, `--tasks` or `--runs`
and offer `reliability`.

For the step-based methods, questions about popularity need no grades. Comparing outcomes needs at least four
distinct passing sessions and four distinct failing sessions. A session and its explicitly selected root contribute
one observation. Conflicting grades or tasks for the same recording produce an error. When assessing reliability,
threads of the same session stay together in the held-out fold. You can supply grades in either of these forms.

- `--outcomes passed.json`: a JSON object from session ID (the harness's, or the indexed one) to `true` or `false`.
  An ID that names none of the piped sessions is an error.
- `--runs DIR`: graded [benchmark runs](benchmarks.md). A run passed when all its assertions hold, and its eval is its
  task. Runs broken by the harness, the sandbox or the grader are left out. The sessions must be kept with the runs and
  indexed: `honed s sync DIR --harness claude`.

`--tasks tasks.json` says which sessions did the same task. Without it, a difference may come from the tasks, and
answers say so.

## Sessions of different harnesses

Sessions of Claude, Codex, Pi, OpenCode and Antigravity can be compared in one batch. The three step-based
methods read the final branch of each thread as **steps** with one vocabulary. Claude's `Bash` and Codex's
`exec_command` are both `shell`, and a skill counts as loaded whether a tool loaded it or the agent read its
`SKILL.md`. These methods also accept prepared `StepCase` objects. The graph methods need a `Session` or
`Thread` so they can work with the original events, stream boundaries and source references.

Harnesses still differ in what they can do. Codex reads files with shell commands, so it never "uses read". `deviance`
and `global_cot`'s `outcome_steps` therefore compare sessions within a harness when enough of its sessions passed and
failed. When they cannot, the answer names the harness as a possible cause.

A session selects its root threads. Use `select:thread -at:root` to analyze subagents directly.

## The step-based methods

**`global_cot`** groups steps with similar text and reads each session as a route through the groups. After
[Global CoT Analysis](https://github.com/Centrattic/global-cot-analysis). `--text` chooses the text: `actions`
(default), `messages`, `all`, `thinking`, or `skills`, which groups by exact skill name. It is weaker at explaining
failure: "right order number" and "wrong order number" read alike. `--llm` adds the original's second stage, which asks a
model whether two similar groups mean the same.

**`divergent_paths`** places each session, step by step, between the average pass and the average failure. After
[Divergent Paths](https://arxiv.org/abs/2610.19614). It gives a chance, not a reason. By default a session is the plain
average of its steps, the paper's baseline. `--encoder` takes one you trained with
`representations.encoder.train_encoder`, which needs many tasks: trained on 18, it did worse than the baseline. The
paper's own encoders need OpenAI embeddings, so they work from Python only (`embeddings=`).

**`deviance`** lists exact facts (ran this program, passed this value, got an error), takes the one that best separates
passes from failures, then the next best among sessions alike on it, and stops when shuffled outcomes would do as well.
Deviance mining is [a family of techniques](https://arxiv.org/abs/1608.08252); this one is honed's own. Add facts of your
own with `facts=`. What it finds goes together with failure. Only trying a change on new sessions shows that it helps.

## What it needs, and privacy

It comes with honed. `global_cot` and `divergent_paths` download a text model (about 420 MB) on first use, which runs
on your computer. `deviance` uses no model. Only `--llm` needs more: `pip install igraph leidenalg`, left to you because
both are GPL.

Session text leaves your computer only with `--llm`, which sends redacted steps through `claude -p`. Pages and PNGs hold
redacted text from your sessions: look before you share them.
