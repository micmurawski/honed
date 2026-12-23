# Spec: rating measures, uses, and ratings that decay with use

Source: `REQUIREMENTS.md` (R1–R25). Where this spec and `docs/development/rating-measures-and-decay.md` differ, this
spec follows the requirements. "R…" marks the requirement a statement answers. Choices the requirements left to the
design are marked **Decided**.

## Problem and solution

Reflections rate the configuration, but honed makes little of those ratings. The report's Lineage view places versions
only by verifications, so rated but unverified versions lie in a flat band. Releases made straight from a candidate are
not drawn at all, which affects every experiment and every default `/evolve` workspace. A harmful rating counts until
its section is edited, however many later sessions used the section without trouble. Nothing records which parts of the
configuration a session used.

The solution has three parts, each useful without the others:

1. **Measures.** A rating scale names the numbers that can be computed from its ratings, such as `net`. The report
   places each version in the lineage by a measure of the ratings its content received, and draws releases without a
   merge.
2. **Uses.** A `UseFinder` reads a session's recorded tool calls, without a model, and says which sections the session
   used and by which signal. `honed sessions uses` shows them. They can be recorded in the journal, one line per
   session.
3. **Decay.** A rating scale may declare, per label, how a rating's weight falls with the uses of its section since.
   A rating whose weight reaches 0 is dropped: curators and mergers never see it, `RATINGS.md` leaves it out, and the
   report shows it faded. The journal keeps every rating.

Nothing decays unless a developer declares it. The packaged recipe and experiments behave as before.

## User stories

### Measures

**1. As a recipe author I give a scale my own measures** (R1, R2).

- Given a categorical scale with values −1, 0, +1 and the ratings harmful × 1, neutral × 2, helpful × 3, when its
  measures are computed, then `net` is 2 and the counts are 1, 2 and 3.
- Given an unordered categorical scale or a label scale, then it has counts only.
- Given a numeric scale without ratings, then `mean` has no value.
- Given a custom measure `share`, then it appears next to the built-in ones. Given one named `net`, then it replaces the
  built-in one. One that returns −3 gives −3; one that returns `None` gives no value.

**2. As a report reader I get stable values without giving scales** (R3).

- Given only `harmful` and `helpful` ratings, when the scale is inferred, then `net` is helpful − harmful. When a
  `neutral` rating is added, then `net` does not change.
- Given ratings with both `harmful` and `bad`, then they load and render, both at −1.
- Given a scale a developer declares with `values` that do not rise with the labels, then it is refused as today.

### Lineage

**3. As a report reader I see versions placed by their ratings** (R4, R5).

- Given two rated releases, when I choose the rating metric and `net`, then each stands at its `net`.
- Given a candidate with the same content as a release, then it stands at the same value.
- Given an unrated candidate, then it is in the "not rated" band.
- Given a reflection item that cites two sections, then it counts once.
- Given the same ratings on a scale with decay and on one without, then the positions are the same.

**4. As someone running experiments I see one connected line** (R7).

- Given an experiment with versions 1.0.0, 1.0.1 and 1.0.2, then all three are drawn, connected in order. The same holds
  for a default `/evolve` workspace made by an earlier honed.
- Given uses were recorded on `main` between two rounds, then the line is still connected.
- Given a discarded candidate, then it still shows as never merged.
- Given a workspace whose releases come from merges, then its lineage is drawn as before.

**5. As a report reader I am told why a metric places nothing** (R6, R8).

- Given ratings and no verifications, when the report opens, then the rating metric is chosen and the verification
  metrics are disabled, with what they need as their title.
- Given neither, then a message replaces the plot and says what the metric needs.
- Given a verification with 0 tokens and 0 seconds, then it places no node by tokens or time.
- Given a node made by a curation with several commits, when I choose curation tokens, then it stands at that curation's
  tokens, counted once.

### Uses

**6. As a person running `/evolve` I see which sections my sessions use** (R9–R13, R16).

- Given indexed sessions, when I run `honed sessions uses WORKSPACE`, then I see per session the sections used and their
  signals, and per section the number of sessions. The workspace is unchanged.
- Given Claude Code, Codex, Pi and OpenCode, then a synthetic session that reads a skill gives the expected uses in
  each.
- Given a relative and an absolute path to the same file, then they give the same use.
- Given `sed -n 144,158p` on a skill's file, then only the sections in those lines are used. Given `cat $DIR/SKILL.md`,
  then nothing is.
- Given a failed read, then it is no use. Given a script that ran and failed, then it is one.
- Given a subagent's read, then it counts as its session's. The turns of an in-session reflection, and sessions that ran
  `/evolve`, do not count.
- Given a session between releases 1.0.1 and 1.0.2, when 1.0.2 is installed now, then its lines are mapped with the
  files of 1.0.1.
- Given a session whose version is unknown, then a line range gives no use and a whole file does.
- Given a session that started before the workspace existed, then it is skipped. Given one without a start time, then it
  is kept.
- Given a workspace that belongs to no project and no `--project`, then the command fails and says to name one.

**7. As a pipeline developer I add, replace or remove detectors** (R9).

- Given a custom detector in Python or in the recipe, then its signal appears. Given `run` is removed, then no use has
  that signal.

**8. As a pipeline developer I record uses** (R14, R15, R16).

- Given `--record` twice, then the second run leaves the journal file unchanged.
- Given a session that went on after it was recorded, when it is recorded again, then a line is added and the session
  counts once, with its later uses.
- Given a section renamed later, a discarded proposal, a round without a proposal, or a merge, then the uses are kept.
- Given a recorded line, then it has exactly the fields in [Data model](#data-model).
- Given the packaged recipe, when a round runs, then the journal has no use line. Given a recipe whose scale now decays,
  when its first round runs, then earlier sessions are recorded too. Given `--estimate`, then nothing is recorded.
- Given a round without decay that stopped, or an `--estimate` that failed, when a round with a decaying scale runs,
  then uses are recorded before any curator runs.

### Decay

**9. As a recipe author I declare decay on the scale** (R17–R19).

- Given `Decay(after=3)` on `harmful` and a harmful rating from episode 1, when episodes 2–4 never load the section and
  episodes 5, 6 and 7 use it, then the rating counts through episode 6 and is dropped after episode 7.
- Given `Decay(half_life=10)` and 10 uses since, then the weight is 0.5. Given a function, then its value is the weight.
- Given sessions that only had `CLAUDE.md` in context, then its ratings do not decay by default, and do with
  `signals={"context"}`.
- Given sessions A, B, C and D run in that order last week and a reflection made today on A, then the uses in B, C and D
  count.
- Given an edited section, then only ratings since the edit count, each with its own uses.
- Given a rule for an unknown label, none or several forms, a rate not above 0, or a function that gives a negative or
  non-finite weight, then an error names the problem.

**10. As a curator or merger I am not biased by dropped ratings** (R20).

- Given a dropped rating, when a curator or a merger runs, then neither its prompt nor any file of its clone's working
  tree shows the rating, and the resulting branch's journal holds it.
- Given a reflection with a dropped and a live rating, then it is shown with its analysis and the live rating. Given all
  its ratings are dropped, then it is left out.
- Given a rating with weight 0.5, then the ratings list counts 0.5, without a note.
- Given no decaying scale, then the prompt and the files are what they are today.

**11. As a person who applies a proposal I get matching ratings** (R21).

- Given a round run with `--recipe FILE` whose scale decays, when I run `honed evolve apply`, then `RATINGS.md` has the
  decayed counts.

**12. As a report reader I see what decayed** (R22).

- Given a decaying scale, then the Ratings view and the section's history show a decayed rating faded, with its weight
  and number of uses.
- Given a recipe whose scale is not called `USEFULNESS`, then the round's report uses it.
- Given `honed report` without a recipe on a workspace with recorded uses, then ratings are undecayed and the report
  says so. With `--recipe`, or without recorded uses, there is no such note.

## Design decisions

### Modules

| Module | Responsibility | New here |
| --- | --- | --- |
| Rating scales (`honed.resources`) | Which values a rating takes, and how they are summarised | measures, decay rules |
| Journal (`honed.resources`) | The history of targets and what is known about them | recorded uses, each rating's uses and weight, the readable view |
| Use finding (`honed.sessions`) | Which targets a session used | `UseFinder`, detectors, choosing sessions and their version |
| Evolution dataset, graph and report (`honed.resources`) | The history as data, and the page | measures, releases from candidates, decay, metric states |
| Curation and merging (`honed.curation`) | Running curators and mergers | the readable view, `scales` for a merger |
| Rounds (`honed.evolve`) | `/evolve` | recording uses, a recipe's scales and finder, remembering a proposal's recipe |

Direction of dependency: scales know nothing of the journal. The journal applies a scale's decay. Use finding reads
sessions and configurations and returns uses; it never reads ratings. Only the round and the command join them.

### Measures

```python
Measure(label, value, higher_is_better=True)      # value: summary -> number or None

CategoricalScale(..., measures={"share": Measure("helpful share", share)})
scale.measures(labels=())                         # {name: Measure}: the built-in ones, then the given ones
```

- Every scale kind takes `measures=`, a mapping from name to `Measure`. A given name replaces a built-in one.
- `labels` are the labels seen in the ratings. Only a `LabelScale` needs them, because its labels are not declared.
- A count's name and label are the rating label. A count of a label below zero is better when lower; every other
  built-in measure is better when higher.
- **Decided:** a measure that raises, or returns something that is not a finite number or `None`, gives no value and a
  warning that names the scale and the measure. A failing measure must not cost a finished round its report.
- Inferred scales use the fixed values of R3, matched without regard to case. Only they may have labels that share a
  value. When a label is not in the list, the scale is unordered, as today, and has counts only.
- Reflectors never see measures or decay: neither is in a scale's JSON Schema. So adding them changes no schema hash,
  and earlier reflections are still taken by a round.

### Uses

```python
Use(target, lines=None)            # lines: a range in the target's installed file
detector.name                      # the signal
detector.find(activity)            # the Uses it saw
UseFinder(detectors=...)           # default: the five built-in detectors
UseFinder().find(activity)         # {lineage ID or target: signals}
```

- An **activity** is what a detector is given: the session's events in order, subagents' included, tool calls paired
  with their results; the harness; the project folder; the configuration of the version used, or nothing when it is
  unknown; and a function that resolves a recorded path to a target. Detectors do no I/O.
- A `Use` without `lines` covers the target and everything inside it. With `lines` it covers the innermost targets those
  lines overlap, as reference resolution does. The finder does this expansion, not the detector. A `skill` use covers
  `SKILL.md` and its sections, not the skill's other files.
- Two detectors with one name, or a blank name, is an error.
- The built-in detectors reuse and extend the existing skill and shell recognition, Codex's wrapped commands included
  (R10). `SkillUsage` and `ShellCommand` keep their results for existing callers.

**Signals.** The five of R9, with these boundaries:

- `skill`: a typed `/<name>` counts only when `<name>` is a skill of the configuration. It must be recognised in the
  form the harness records. Claude Code writes a typed command as a `<command-name>` element, which today's recognition,
  a `/` at the start of the message, does not cover.
- `read`: the harness's `offset` and `limit` arguments give the lines. Whether the first line is 0 or 1 differs between
  harnesses and must be checked for each.
- `shell-read`: `head` without a count reads 10 lines, `tail` counts from the end of the version's file, and `less`
  reads the file. `grep -n` uses the line numbers printed in its result, with a file name before them when there are
  several files. A form whose lines honed cannot work out, such as `grep` without `-n` or `head -c`, is missed.
- `run`: a shell command that runs a file of a skill, whatever its status.
- `context`: the context documents that the harness reads (`HarnessLayout.context_files`) and the configuration has. A
  Claude session does not use `AGENTS.md`.
- The harness's own search tools, such as Claude Code's `Grep`, give no use: they are not in R9's table.

**Failures.** A read is dropped only when its result is recorded as failed. An unknown status, as in Codex's wrapped
commands, counts. A failed compound command counts as failed, because honed cannot tell which part failed.

**Paths** (R11). A path is resolved from the working folder recorded for the call. It must lie in the project folder the
session ran in, inside the skills folder or at a context document of the session's harness. The same layout under
another project, or in the user's home, is not this configuration. `~`, variables, substitutions and globs are missed.

**Lines.** The lines in a transcript are those of the installed file, not of the agent files. Installing can add lines:
a `version` line in a skill's frontmatter, or a stamp line in a document without headings. So a range is mapped on the
version's file **as the installer writes it**, then carried to the agent files. A context document that honed merged
into the project's own cannot be rebuilt for a past session, so a line range in it is missed. A read of the whole
document still counts.

**Which sessions.** One selection serves the command and the round:

- sessions of the harness, run in the project or below it, that did not run `honed evolve`, as `Evolution.sessions`
  selects them, but without its limits on age, number and installed release;
- a session of a subagent that the harness stores separately, as Codex does, is folded into the session that started it.
  Its uses are that session's, and the end is the latest of them;
- the harnesses are those the configuration is installed for in the project; when the install record names none, all four.

**Which version** (R13), the first that is known:

1. the revision of the session's latest reflection, when the workspace holds that revision;
2. the version an experiment recorded for the episode;
3. the release that was current when the session started. Before the first release, that is the configuration of the
   workspace's first commit.

A session without a start time, a reflection on a revision the workspace holds, or an experiment's record has no known
version.

A session that started before the workspace existed is skipped. One without a start time is kept, because honed cannot
tell that it is older. When its version is unknown, only its uses of whole files count.

**Experiments.** Their sessions ran in the episodes' own project folders and are in the experiment's own index. When the
workspace is an experiment's, the command reads that index, unless `--index` is given, and takes each episode's version
from the experiment's steps. Experiments never record uses by themselves.

### Data model

**A recorded use** is a journal line of kind `used`, beside the entries as `reflected` lines are. It is not an entry: it
has no target and no ID.

| Field | Holds |
| --- | --- |
| `kind` | `"used"` |
| `session` | the session's ID |
| `revision` | the revision used, or `null` when unknown |
| `ended_at` | when the session ended |
| `uses` | lineage ID → sorted list of signals |

It holds nothing else (R14).

- With a known revision, `uses` lists every target used, sections included, so a later rename or move changes nothing.
  Readers take the list as it is. The ID of a whole file can then mean only its lines outside any section.
- With `revision: null`, `uses` lists whole files only. Readers count such a use for every section the journal places in
  that file.
- A session and its end identify a line. Recording the same pair again adds nothing, also when the detectors have
  changed since; the guide says so. A later end adds a line, and readers take the line with the latest end.
- Two different lines for one session and end, as after merging two clones, are not an error. Readers take the same one
  of them in every order of the file.
- A session with no uses gets a line with an empty `uses`, so it is not examined again. A session without a recorded
  end is shown but not recorded, since no rating could count it.

The journal gains the recorded uses next to its reflections. Every path that rewrites or merges a journal keeps them,
including writing a workspace over an existing one. Functions that return entries, or entries and reflections, keep
their return values.

**A merge** also carries the use lines that only a candidate has.

### Decay

```python
Decay(after=N) | Decay(half_life=H) | Decay(function)     # each with signals=None
CategoricalScale(..., decay={"harmful": Decay(after=3)})   # LabelScale takes a mapping too
NumericScale(..., decay=Decay(half_life=10))
```

- The checks of R17 run when the rule or the scale is made. A function is called once with 0 then, and its result is
  checked again on every later call.
- A `LabelScale` has no declared labels, so any label is accepted, normalised as its ratings are.
- `signals=None` means every signal except `context`, custom ones included. An unknown signal name is not an error,
  because detectors can be custom.

**Uses since a rating** (R18). The journal answers, for each rating on a scale, its number of uses and its weight. A
session counts when it is not the judged one, its newest line has the rating's section with a signal of the rule, and
it ended after the judged session did.

- The judged session is the one its reflection names. Its end is in its own use line. Without a line, or without a named
  session, the rating's own time is used.
- **Decided:** "ended" is always the newest known end. When the judged session is resumed later, sessions that ended
  before its new end no longer count. This follows R18 literally and needs no second time per session.
- The section is followed by lineage ID.

**Weight.** The policy chooses ratings and gives each a weight, as today; the scale's decay multiplies it. A rating
whose decay weight is 0 is left out before summarising, so a section whose ratings are all dropped has no summary
rather than zeros. The policy type does not change, and roll-up policies work because each rating keeps the uses of its
own section. Whether a rating is dropped depends on its decay alone, not on the policy.

Summaries apply decay whenever the scale declares it, so the outline and `RATINGS.md` need no separate option. Weights
are computed when read and never stored.

### What curators and mergers see

`Curator.curate` keeps its signature: its `scales` still add every section's ratings so far to the prompt. `Merger.merge`
gains `scales=()`, used only to leave out dropped ratings: a merger gets no such list and computes no measures. A
pipeline passes both the scales it rates on; the rules below apply to the scales passed.

The packaged `honed/evolve/recipes/benchmark.py` merges the candidates that beat the release. It passes its merger the
same scales as its curators. The example in `docs/guides/merging.md` shows `scales=` in both calls.

The **readable view** is what an agent's clone holds and what its prompt is made from (R20):

- Its `journal.jsonl` lacks dropped ratings, reflections that contain one, and all use lines. Use lines are left out
  also without a decaying scale, since `--record` can write them.
- With a decaying scale it has no `RATINGS.md`. That file is the last release's snapshot and may show a rating dropped
  since. The curator's prompt has the current list, and a merger's proposals carry their ratings.
- An agent's edit to either file is undone to the view, never to the complete journal, and is reported as today.
- No commit contains the view. The resulting branch has the complete journal plus what the run recorded, and its
  `RATINGS.md` as it was.
- Commit reasons are history and are not rewritten, even when one cites a rating dropped since.

**Reflections in the prompt.** A rating is hidden when it is dropped on every section it landed on. If it still counts
on some, it is shown with only those sections.

- Hiding a rating removes its value. When its object holds no other rating, the whole object goes, with its reference
  and metadata. The rest of the output stays.
- The remaining ratings keep their item IDs, although their positions in the shown list change.
- A reflection that had ratings and has none left is not shown. One that never had ratings is shown as today.
- `Kept` entries are recorded only for sections whose ratings were shown.

**Procedural curators and mergers** get the same: the context's items, reflections and agent hold no dropped rating.
`prune_harmful` counts a rating with its weight.

### Rounds

**Recipe contract.** Both names are optional:

- `SCALES`: the scales the recipe rates on. Without it, they are the scales the recipe has at module level, then those
  in its `SCHEMA`. A module-level scale wins over one of the same name in the schema, so a recipe can add decay to
  `usefulness` and keep the packaged schema. Two different module-level scales with one name are an error when either
  decays; the error says to set `SCALES`.
- `USE_FINDER`: the `UseFinder` to use instead of the default.

`honed.evolve.run` keeps `scales=` for recipes given as a function and gains `use_finder=`.

**Recording** (R15). After committing drift and before the recipe runs, a round with a decaying scale indexes the
project's sessions, records the uses of those not recorded yet, and commits them to the workspace's `main`. The
candidates branch from that commit, so all of them see the uses, and a discarded proposal does not lose them. The round's
log says how many sessions it recorded.

- The state kept for a stopped round (`round.json`) also says whether uses were recorded for that round. The base it
  stores is the commit after recording. A round whose recording found nothing new counts as recorded.
- Whether to resume is decided before anything is recorded. As today, the stored base must be the current commit. In
  addition, uses must have been recorded for the round, or no scale decays. A resumed round records nothing, so its base
  and candidates stay valid; the sessions since are recorded by the next round.
- Otherwise the old state is not resumed: uses are recorded and a new round starts from the new commit, or from the same
  one when there was nothing to record. The stopped round's reflections are reused, as in any new round. This happens
  after a round without decay stopped, when decay is then added or another `--recipe` with a decaying scale is passed,
  and after an `--estimate` run that raised an error.
- `--estimate` and rounds without a decaying scale record nothing, and the state of a round they start says so.
- `main` can now be ahead of its remote without a release. When it has also fallen behind, a fast-forward is impossible.
  The error then says to merge `origin/main`; the journal merges by union.

**A proposal's recipe** (R21). When a round opens a proposal, it keeps the proposal's version, the recipe's path and
whether its scales decay, in the project's local cache. `apply` loads that recipe and uses its scales for `RATINGS.md`.

- No record, as for a proposal made by an earlier honed: the installed recipe is used.
- The recipe is gone or does not load: when its scales did not decay, or there is no record, `apply` releases as today.
  When they did, `apply` stops before changing anything and names the file to restore.
- A recipe given as a function cannot be loaded again. `apply` gains `scales=` for it, and asks for it when the scales
  decayed.
- `discard` removes the record. `rollback` uses the installed recipe's scales, or releases as today if it cannot load.

`AgentConfig.release` gains `scales=`. In `RATINGS.md`, a scale that decays is used as given. Every other scale is
inferred from the ratings as today, so files without decay do not change.

### The dataset and the report

**Dataset.** `evolution()` adds:

- to each scale, `measures`: a list of `name`, `label` and `higher_is_better`;
- to each revision, `ratings`: scale → `counts` and `measures` (name → value or `null`). They cover every rating given to
  **the same content**, whatever the version label, so a candidate and its release have the same values. An item counts
  once per scale. Decay is not applied;
- to each rating on a label with a decay rule, `weight` and `uses`;
- to each candidate and merge in the graph, the IDs of the curations or merges that made it, found by the entries
  recorded on its branch, not by revision (R6);
- to each release, the candidate it was made from when it has no merge, and to that candidate its release;
- whether to show the "undecayed" note: uses are recorded and no scales were given.

`write_report` and `evolution` take scales, measures and decay from `scales=`, as now. A round's report uses all scales
of its recipe.

**Releases without a merge** (R7).

- A release comes from the closest candidate or merge that it contains and the release before it does not. So a
  candidate that changed nothing is never taken for a source, and neither is an older merge.
- The candidate and its release are two joined nodes. The candidate no longer counts as never merged, in the Evolution
  graph view too.
- The next round starts from the release's node. A round's base can be a later commit on `main`: with the same content,
  as after recording uses, it is the release's node; after a hand edit it is a node of its own, joined to the release.
- A release from neither, such as a rollback, is drawn as today.

**Metrics.** Verification metrics first, then **rating**, then **curation tokens** (fewer on top).

- Rating has a measure picker, and a scale picker when there are several scales. It starts at `net` where the scale has
  it. The axis and the best line follow the measure's direction.
- A node's curation tokens are the sum over the curations that made it, each counted once. A release has the tokens of
  what it was made from.
- The band is named after the metric: "not verified", "not rated", or "no tokens recorded". The checkbox that hides
  nodes without a value follows the chosen metric too.
- A value that was not measured is no value: a missing field, and tokens or seconds of 0.
- Disabled metrics, the message, and the metric chosen first follow R8.

**Decay in the page.** Counts and charts stay full. A decayed rating is drawn faded in the grid and in the section's
history, with its weight and uses as text. A dropped one says that it no longer counts.

### CLI

```text
honed sessions uses WORKSPACE [--project DIR] [--json] [--record]     (alias: u)
honed report WORKSPACE … [--recipe FILE]
```

`honed sessions uses`:

- It reads the index as the other `sessions` commands do and does not sync. With no indexed session for the project it
  says to run `honed sessions sync`.
- It prints each session with its start, version and used targets with their signals, then each target with its number of
  sessions. Targets are shown at their current address.
- `--json` prints one object: `project`; `sessions`, each with `session`, `harness`, `started_at`, `ended_at`,
  `revision` and `uses` (`id`, `target`, `signals`); and `sections`, each with `id`, `target` and `sessions`.
- It uses the `USE_FINDER` of the project's installed recipe when the workspace is the project's own, so `--record`
  writes what a round would. Otherwise it uses the built-in detectors.
- `--record` also commits the new lines to the workspace's current branch. It takes the project's evolve lock, and is
  refused while a proposal is open, because discarding it would lose them, or with uncommitted edits. A round stopped
  before is then not resumed, as after any other commit to `main`; its reflections are still reused.

`honed report --recipe FILE` loads the recipe, which runs its Python code, and uses its scales.

### Alternatives rejected

| Alternative | Why not |
| --- | --- |
| A `decaying(...)` rating policy | The recipe's author decides per label; every reader of a scale would need the same policy. |
| One journal entry per used target | About 30 lines per session instead of one. |
| Uses in a table of the session index | It is local and can be rebuilt; branches, merges and teammates would not see them. |
| Recording on the candidate's branch | A discarded proposal would lose them. |
| Storing only whole files, and expanding them when read | A section moved to another file later would lose its uses. |
| Keeping the judged session's end in each rating | Ratings already recorded do not have it. |
| Committing the readable view to the clone | The resulting branch would lose ratings, or need its history rewritten. |
| Telling the curator that a rating decayed | The owner decided that it must not be biased by a note either. |
| Computing measures in the page | Custom measures are Python functions. |
| Reading the version from the current installation | It is wrong for sessions before the last release. |
| A copy of the recipe kept with the proposal | A recipe reads files beside itself, so a copy alone may not load. |

## Concepts

| Entry in `docs/concepts.md` | Change |
| --- | --- |
| Measure (new) | A named function from a rating summary to a number, or to nothing. |
| Use, signal, detector (new) | That a session used a target, the name of what saw it, and the code that sees it. |
| Decay, dropped rating (new) | A rating's weight from the uses since; a rating with weight 0. |
| Rating scale | It also names measures and may declare decay; inferred scales have fixed values. |
| Rating summary | The policy chooses ratings, the scale's decay weights them; decaying is no longer an example of a policy. |
| Journal | It keeps recorded uses, one line per session, beside whole reflections. |
| Version control | Curators and mergers see the journal without dropped ratings and use lines. |
| Curator, Curation prompt | They work with the readable view. |
| Merger, Proposals, Recording a merge | A merger takes scales; its ratings follow the same rule; use lines are carried over. |
| Versioning | `RATINGS.md` uses the given scales that decay. |
| Evolution graph, Evolution report | Releases from a candidate; the lineage's rating and curation-token metrics. |
| /evolve | A recipe's `SCALES` and `USE_FINDER`; when a round records uses. |

## Harnesses

| Harness | Change |
| --- | --- |
| Claude Code, Codex, Pi, OpenCode | Uses are detected with each one's tool names, arguments, skills folder and context document. |
| Antigravity | None. It cannot evolve, so no rating of its sessions could decay. `docs/reference/runtimes.md` says so. |

Curation and merging change in code that all runtimes share. Experiments stay limited to Claude Code.

## Compatibility

- **Workspaces, journals, session indexes, `.honed/installed.json`, installed recipes and experiments** work without a
  migration. The index schema does not change. Uses of past sessions are found from the events already indexed.
- **A journal with use lines is refused by earlier versions of honed.** This is the only incompatibility (R24). The lines
  appear only when decay is turned on or `--record` is used. The changelog and the evolve guide say that everyone who
  shares the workspace needs this version first.
- **Recipes** without `SCALES`, `USE_FINDER` or decay run unchanged, and their rounds write the same files as today.
  Only the local `round.json` gains a field. One written by an earlier honed lacks it, and counts as not recorded.
- **Copies of the benchmark recipe** made earlier keep working. If their author turns on decay, they need `scales=` added
  to the merge call; without it the merger sees dropped ratings.
- **Python API:** every new parameter is optional. `Merger.merge` stores unknown keyword arguments on its entries;
  `scales` is no longer one of them.
- **Reports without scales** change where R3 says so: a lone `harmful` label is at −1, not 0.
- **Existing tests** are not weakened. Two describe behaviour that the requirements change, and are updated to the new
  behaviour: the dataset test that expects `harmful` at 0.0 and no measures, and the page test that places nodes by
  scripted runs of 0 tokens. The latter gets a run with real tokens and keeps its assertions.

## Testing

No test calls a model. Fixtures are small and synthetic, with paths such as `/Users/alice`.

| Boundary | What is tested | Follow |
| --- | --- | --- |
| Scales | Built-in and custom measures, a failing measure, fixed values, each decay form and error, unchanged JSON Schemas | `tests/test_ratings.py` |
| Journal | The exact fields of a use line, recording twice, a resumed session, renames, two lines for one end, a workspace written over, the worked example, A–D, an edit | `tests/test_journal.py`, `tests/test_workspace.py` |
| Detectors | One test per signal, custom and removed detectors, and every boundary of R11 and R12 | `tests/sessions/test_skill_usage.py`, `tests/sessions/test_shell_matcher.py` |
| Harnesses | A synthetic transcript per harness, read through its adapter and the index | `tests/sessions/test_sessions.py`, `tests/sessions/test_opencode.py` |
| Lines and versions | A range in an installed file with an added `version` line, a session between two releases, an unknown version, a session without a start time, a merged context document | `tests/test_stamps.py`, `tests/test_harness.py` |
| Curator and merger | With a scripted runtime: the prompt, the clone's `journal.jsonl` and `RATINGS.md`, an attempted edit to them, and the resulting branch's journal; the same without decay; a procedural curator | `tests/test_curation.py`, `tests/test_merge.py`, `tests/test_roles.py` |
| Benchmark recipe | In a round with several candidates, the merger gets the same scales as the curators | `tests/test_benchmark.py` |
| Rounds | No use lines with the packaged recipe; first round with decay; `--estimate`; a discard; a resumed round; decay added after a stopped round; a failed `--estimate` followed by a real run; `apply` after `--recipe FILE`, after an amendment, and with the recipe gone | `tests/test_evolve.py` |
| Dataset and graph | Counts and values per content, item counted once, releases from candidates with recorded uses or a hand edit between them, rollback, mixed merges, curation IDs | `tests/test_report.py`, `tests/test_merge.py`, `tests/test_experiment_evolution.py` |
| Page | In Node: rating positions, bands, disabled metrics, the message, the metric chosen first, faded ratings, the note | `tests/test_report_page.py` |
| CLI | `sessions uses` with each option, an experiment's workspace, an open proposal, the alias, `report --recipe` | `tests/sessions/test_cli.py`, `tests/test_cli_aliases.py` |

The full suite, ruff, mypy and the strict docs build pass. By hand: the report of a scripted experiment workspace shows
its versions as one connected line, placed by `net`.

**Documentation** (R25): `docs/concepts.md` as above; the guides on reports, reflections, curation, merging and
`/evolve`; `docs/reference/cli.md` and `docs/reference/runtimes.md`; the changelog; and the design document, marked as
built and corrected where the requirements differ. The guides show a recipe with a decaying scale, a custom detector,
and `share` as a custom measure that returns `None` when nothing was counted.

## Out of scope

- Expiring sections, grading, and anything that needs a score.
- What the reflector relied on: the reflection schema and the `/reflect` skill do not change.
- A decay option for `learn.sh`, or a decay setting in experiments.
- Uses in Antigravity sessions; experiments on other harnesses.
- Finding uses again for recorded sessions after the detectors changed.
- Configurations installed globally: only sessions of a project are examined, against the files installed in it.
- Drawing rollbacks as part of the connected line.

## Open questions

None. The requirements settle every decision that needs a person.
