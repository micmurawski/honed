# Design: rating measures in the lineage, and ratings that decay with use

Status: partly built. Ratings decay in Claude Code projects, by rules declared on the rating scale (`Decay`) and not by
the `decaying(…)` policy proposed below. [Concepts](../concepts.md#decay) and
[the evolve guide](../guides/evolve-skill.md#let-ratings-decay) say what works now, and its limits. Rating measures are
not built.

Two changes to how honed reads the ratings that reflections give:

1. **Rating measures:** a rating scale names what can be computed from its ratings, such as `net` (helpful − harmful)
   or `share` (helpful / (helpful + harmful)). The report's lineage view can place each version by one of them.
2. **Decay:** a rating stops counting, or counts less, after the section it rated has been **used** a number of times
   since. honed works out from the session index which parts of the configuration each session used.

[Expiring sections](#out-of-scope), which delete a section that is used but never rated, build on both and come
later.

It builds on [proving adaptation from experience](adaptation-benchmark.md): an experiment releases a version after
each group of episodes, from reflections alone, and has no score until its test runs are graded by hand.
[Concepts](../concepts.md) defines reflections, ratings, scales and the journal.

## Problem

### The lineage view has nothing to place most versions by

The report's lineage view (`honed/resources/report.html`, "Candidate lineage") places each candidate, merge and
release at its round (left to right) and at its value of a metric (best on top). Every metric it offers, the score,
pass rate, Δ against the baseline, tokens and time, comes from **verifications**: Verifier runs recorded in
`verifications.jsonl`, matched to a node by its configuration's content. A node without one goes into the "not
verified" band below the axis, so:

- The example report in the docs (`docs/examples/report.html`) has 4 rounds of 4 candidates and no verification.
  Every node sits in one flat row under the axis, whichever metric is chosen, and the chips change nothing.
- A report whose verifications come from scripted runs (in tests and examples) records 0 tokens and 0 seconds per
  run. On the tokens and time chips every verified node sits on one line.
- An experiment (`honed.experiment`) releases versions one after another and has no rounds or candidates, so its
  lineage view is empty. A trial on 3 LAB tasks released `1.0.0` and `1.0.1`; the report showed no lineage at all.

Yet every one of those versions was **rated**. Each rating records the revision it rated (`Rated.revision`, and the
reflection's own `Reflected.revision`), so the ratings a version received are known without any verification.

### A harmful rating counts for ever

Under the curator's default policy, `since_last_modification`, a rating counts until its section's text changes.
When the curator leaves a section alone, its harmful rating keeps counting however many sessions later used the
section without trouble. The other way round, a rating from a one-off failure, such as a network outage, stays on a
section that is fine.

Counting **episodes** would be wrong. In the trial, episode 1 rated the `docx` skill's note on PDF conversion
("Out of scope": a bare `soffice --convert-to pdf`) harmful, because LibreOffice failed without its own profile. If
the next three episodes produce spreadsheets and slides, they never load the `docx` skill: they say nothing about
the note. A rule that drops the rating after three episodes would forget a problem no session checked again.

What counts is how often the section was **used** since. Nothing records that today. The "coverage" the session
index keeps (`reflection_coverage`) is how much of a session's transcript its reflections reach, not which parts of
the configuration it used.

### Use is visible in the transcript, but not only through the Skill tool

The session index keeps every tool call (`events`: `tool_name`, and the call's input as JSON in `text`). In the trial's
three sessions:

| Session | Skill tool with `docx` | Read `skills/docx/SKILL.md` (Read, `cat`, `grep`) | Ran `skills/docx/scripts/*` | Ran `convert-to pdf` | Touched `xlsx` |
| --- | --- | --- | --- | --- | --- |
| episode 1 | 0 | 5 | 3 | 5 | 0 |
| episode 2 | 0 | 4 | 4 | 4 | 6 |
| episode 3 | 2 | 4 | 3 | 1 | 0 |

Two of the three sessions never called the Skill tool: they read the skill with `cat .claude/skills/docx/SKILL.md` in
Bash. Use has to be read from Read and Bash calls too.

## Requirements

**Measures**

- **R1.** A `RatingScale` has named **measures**: functions from its summary to a number, or nothing when they are
  undefined. Each says whether higher is better. A scale may be given more measures by name, which replace or add to
  its defaults.
- **R2.** Defaults: a `CategoricalScale` has a count per label. When its labels have positions (`values`, or an
  ordered scale), it also has `net`, Σ position × count, and `share`, the count of labels above zero over the count of
  labels other than zero. For `harmful` (−1) and `helpful` (+1) these are helpful − harmful and
  helpful / (helpful + harmful). A `NumericScale` has `mean` and `count`. A `LabelScale` has counts.
- **R3.** Scales the report infers from ratings alone (`scales_from_ratings`, when `honed report` is given no scales)
  get the same defaults, with fixed positions. Today an inferred ordered scale spaces the labels it has seen evenly
  around zero. With only `harmful` and `helpful` seen, that gives −0.5 and +0.5, and `net` would be half of
  helpful − harmful, changing once `neutral` appears. Sentiment words get values by group instead:
  `harmful`, `bad`, `negative` and `wrong` are −1; `neutral`, `mixed` and `unclear` are 0; `helpful`, `good` and
  `positive` are +1.

**Lineage**

- **R4.** The lineage view has a **rating** metric. It places each node by a measure of the ratings its own revision
  received: every `Rated` entry whose revision is the node's, across all sections, one reflection item counted once.
  The person picks the scale, if there are several, and the measure. Nodes with no rating go to a band named "not
  rated".
- **R5.** When the chosen metric places no shown node, the view says so and what the metric needs, such as "no
  verification of these versions: pass rate, Δ, tokens and time come from Verifier runs", instead of drawing a flat
  row. A chip with no value for any node is shown disabled, with that reason as its title. Tokens and seconds of 0 are
  not measurements, as scripted runs give them, and place no node.
- **R6.** The lineage view offers **curation tokens**: the tokens of the curation or merge that made a node's
  revision, from the usage the report already holds (`usage`, by revision).
- **R7.** A workspace with releases but no rounds, as an experiment leaves, draws its lineage as a line of its
  released versions in order, each placed by the chosen metric. Recommended, because experiments are what will be
  run next. Without it, R4 helps only the benchmark recipe.

**Use**

- **R8.** honed records which parts of the configuration each indexed session **used**, without model calls, from its
  tool calls:

  | Signal | From | Counts as a use of |
  | --- | --- | --- |
  | `skill` | the Skill tool, with the skill's name | the skill's `SKILL.md` and every section in it |
  | `read` | Read of a configuration file; with `offset`/`limit`, only those lines | the file, or the sections in those lines |
  | `shell-read` | a Bash command that reads a configuration file: `cat`, `head`, `tail`, `less`, `sed -n A,Bp`; `grep -n` by the line numbers in its result | the file, or the sections in those lines |
  | `run` | a Bash command that runs a file of a skill, such as `skills/docx/scripts/soffice.py` | that file |
  | `context` | every session | each context file (`CLAUDE.md`) and its sections: they are in every session's context |

- **R9.** Paths are matched to resource targets as the configuration is installed: `.claude/skills/<name>/<path>` is
  `skills/<name>/<path>`, and `CLAUDE.md` is `context/CLAUDE.md`. Relative and absolute paths under the session's
  working folder both match. Line ranges map to sections with the files of the version installed for that session.
- **R10.** Each use is stored once per session and target, with the session, the revision, the signal, and the time
  the session ended. Recording again changes nothing. Sessions indexed before this change can be recorded afterwards.

**Decay**

- **R11.** A new rating policy, `decaying`, gives each rating a weight that falls with the **uses** of its section in
  other sessions after the rating. `after=N` drops it after N uses; `half_life=H` halves its weight every H uses.
  `labels` limits decay to some values, such as `{"harmful"}`, and leaves the others at full weight. It wraps another
  policy, by default `since_last_modification`, so editing the section still starts it afresh.
- **R12.** A use of an enclosing target, such as a whole `SKILL.md`, is a use of every section in it.
- **R13.** Decay is opt-in. The curator, `RATINGS.md` and the report use it when given the policy: the curator through
  its `policy` argument, a release's `RATINGS.md` with the same policy, and `honed report` through options. The
  report shows a decayed rating as decayed, with the uses that made it so, not as missing.

## Design

### Measures on the scale

```python
@dataclass(frozen=True)
class Measure:
    label: str
    value: Callable[[Summary], float | None]
    higher_is_better: bool = True


class RatingScale(ABC):
    def measures(self) -> dict[str, Measure]: ...       # the defaults of R2, then those given


CategoricalScale("usefulness", ["harmful", "neutral", "helpful"], values={"harmful": -1, "neutral": 0, "helpful": 1},
                 measures={"risk": Measure("harmful share", lambda s: ..., higher_is_better=False)})
```

`share` is undefined (`None`) when no label other than zero was counted. Measures are computed in Python, so custom
ones work in the report: the report's data gets the values, not the functions.

### Ratings in the report's data

`honed.resources.evolution` adds:

- to each scale in `scales`: `measures: [{"name", "label", "higher_is_better"}]`;
- to each revision in `revisions`: `ratings: {scale: {"counts": {label: n}, "measures": {name: value}}}`, the ratings
  that revision received (R4).

The lineage view reads them by the revision it already maps to each node (`revOfCommit`).

### Lineage

- A "rating" chip, with a scale picker (when there are several) and a measure picker, next to the metric chips.
- The empty state of R5 replaces the plot. Chips with no value are disabled.
- "Curation tokens" (R6) is placed from `usage` entries of kind `curation` or `merge`, by revision.
- Without rounds (R7), nodes are the released versions, from the revisions whose version a release set, joined in
  order: `1.0.0 → 1.0.1 → …`.

### Recording use

A pure function reads a session's tool calls and the configuration's files, and returns its uses:

```python
def find_uses(calls: Sequence[ToolCall], files: AgentFiles, *, cwd: str) -> list[Use]: ...
# Use(target, signal, lines=None)
```

A use is kept as a journal entry, next to the ratings and edits of the same target:

```python
class Used(_Entry):
    kind: Literal["used"] = "used"
    session: str
    signal: Literal["skill", "read", "shell-read", "run", "context"]
```

Keeping uses in the journal means:

- policies see them in a target's lineage;
- they follow renames and moves;
- they travel with branches and merges as ratings do;
- their order against `Modified` entries gives the reset of R11 for free.

`at` is the session's end, not the time it was recorded.

**Which version a session used:**
- the reflection's revision, for a session that reflected;
- the version an experiment records for its episode;
- otherwise the version installed when the session was indexed.

When none is known, only uses of whole files are recorded (`skill`, `run`, and reads without a line range), since
line ranges cannot be mapped to sections.

**Where uses are recorded:**

- An experiment records them for every episode before its group is curated, whether or not the episode reflected. A
  session that used a section without rating it is the evidence decay needs.
- `honed evolve` records them for the sessions indexed since the last ones recorded, before it curates.
- `honed sessions uses WORKSPACE` records them for every indexed session of the workspace's project, including older
  ones.

### The policy

```python
def decaying(policy: RatingPolicy = since_last_modification, *, after: int | None = None,
             half_life: float | None = None, labels: Collection[str] | None = None) -> RatingPolicy: ...
```

For each rating the wrapped policy counts:
1. Count the `Used` entries of the target, or of a target containing it, with `at` after the rating's time, from
   distinct sessions other than the rating's own.
2. With `after`, the weight is 0 from N uses on. With `half_life`, it is multiplied by `0.5 ** (uses / H)`.
3. Values outside `labels` keep their weight.

Exactly one of `after` and `half_life` is given.

### Worked example

The `docx` note "Out of scope", with `decaying(after=3, labels={"harmful"})`:

| Episode | Task | Uses of the note | Harmful rating's uses so far | Counts? |
| --- | --- | --- | --- | --- |
| 1 | memo, `.docx` to PDF | `shell-read` of `SKILL.md`; the conversion failed | rated harmful | yes |
| 2 | spreadsheet | none: `docx` never loaded | 0 | yes |
| 3 | slide deck | none | 0 | yes |
| 4 | spreadsheet | none | 0 | yes |
| 5 | brief, `.docx` to PDF | `skill` | 1 | yes |
| 6, 7 | memos | `read` of `SKILL.md` | 2, then 3 | no: decayed after episode 7 |

If the curator edits the note at any point, the rating stops counting at once, as it does today.

## Decisions

- **Measures belong to the scale.** A measure only makes sense for the labels it reads, and the scale already gives
  their order and positions. The report computes nothing on its own, so a custom measure works everywhere.
- **Count uses, not episodes, and not sessions in which a rating was given.** A session that never loaded the section
  is no evidence about it.
- **Uses from the transcript, without a model.** Deterministic, free, and can be recorded for past sessions. A
  session that read all of `SKILL.md` counts as using every section in it. That overcounts, but the overcount only
  makes decay happen sooner for sections in files that are loaded often, never for sections that no session loaded.
- **Uses are journal entries,** not a table of the session index. Policies already read the journal, and the index
  may be rebuilt or kept elsewhere.
- **Decay is opt-in,** and wraps `since_last_modification`. Nothing changes for an existing workspace until a policy
  asks for it.
- **Zero tokens or seconds are not a measurement,** in the lineage view.

## Open questions

1. **Journal size.** The trial's `lab-parity` configuration has 63 targets: 26 of them are the `docx` skill's file,
   sections and scripts, and 2 the context. A session that loads one skill records about 30 `Used` entries, and one
   that loads all three up to 63. 24 episodes make about 700 to 1,500 lines. Is that acceptable, or should one entry
   per session list its targets?
2. **Which version, when none is recorded.** Is the version installed at indexing time good enough for in-session
   reflection outside an experiment, or should `honed reflect begin` record the installed version for every session?
3. **What the reflector relied on.** The reflect skill's output could list the sections the agent relied on, a sixth
   signal that tells reading from relying. It needs a change to the reflection schema and the skill. Left for a later
   milestone.
4. **Other harnesses.** The signals are Claude Code's tool names. Codex and others need their own mapping. Is Claude
   Code alone enough to start?
5. **Experiment option.** Should `learn.sh` take `--decay-after N`, and record it in the experiment's settings so a
   finished experiment cannot be resumed with another one?

## Out of scope

- **Expiring sections:** flagging a section that was used N times without a helpful or harmful rating, for the curator
  to delete, shorten, or keep with a reason. It needs the uses of R8–R10 and comes after this. Some sections work by
  preventing a mistake, so they are never rated when they work: expiry must be a flag the curator decides on, never a
  deletion by itself.
- **Grading**, and anything that needs a score. Neither change needs one.

## Testing

No test makes model calls. Fixtures are made by hand: CONTRIBUTING forbids real transcripts as fixtures.

- **Measures:** the defaults for categorical (with and without values), numeric and label scales; `share` with nothing
  counted; a custom measure replacing a default.
- **Report data:** `evolution()` on a workspace with two released versions, each rated: the per-revision counts and
  measure values, and the scales' measure list.
- **Lineage:** the page's existing render tests. A workspace with releases and no rounds draws a line of versions
  placed by `net`. One without verifications shows the empty state, not a flat row.
- **Uses:** `find_uses` on hand-made tool calls, one per signal. These cover:
  - `cat .claude/skills/docx/SKILL.md` and an absolute path under `cwd`;
  - Read with `offset`/`limit` mapped to sections;
  - `sed -n 144,158p` and `grep -n` with a result;
  - a script run;
  - a path built from a variable, which is missed.
- **Recording:** twice is the same as once. A session without a known version records whole files only.
- **Policy:** the worked example on a hand-built journal, `after` and `half_life`, `labels`, a use of an enclosing file,
  and an edit that starts the count afresh.
