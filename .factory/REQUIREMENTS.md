# Requirements: rating measures, uses, and ratings that decay with use

Source: `docs/development/rating-measures-and-decay.md` (pull request #31), changed by an interview with the owner.
**Where this document and the design differ, this document wins.** The differences are listed under
[Changes from the design](#changes-from-the-design).

## Problem

1. **The report's Lineage view cannot place most versions.** Every metric it offers comes from verifications. A version
   without one lies in a flat band, although reflections rated it. Releases made straight from a candidate, without a
   merge, are not drawn at all: this affects every experiment and every workspace of the default `/evolve` recipe.
   Their candidates show as "never merged".
2. **A harmful rating counts until its section is edited**, however many sessions later used the section without
   trouble. Counting episodes instead would be wrong: a session that never loaded a section says nothing about it.
3. **Nothing says which parts of the configuration a session used.**

## Users

- **Recipe authors and pipeline developers** define rating scales, their measures and their decay, and may add use
  detectors.
- **People who run `/evolve` or an experiment** read the report, and see which sections their sessions use.
- **Curators and mergers** (agents) read ratings and must not be biased by ones that have expired.

## Terms

- **Measure:** a named function from a scale's rating summary to a number, or to nothing when it is undefined.
- **Use:** the fact that a session used a target (a resource, or a section of one), seen by a detector.
- **Signal:** the name of the detector that saw a use.
- **Decay:** a rule, declared on a rating scale for one label, giving a rating's weight from the number of uses since.
- **Dropped rating:** a rating whose decayed weight is 0.
- **Decaying scale:** a scale with at least one decay rule.

## Requirements

### Measures

**R1. Scales have named measures.** Each measure has a name, a label, a function and whether higher is better. A
developer gives a scale more measures by name; one with a built-in's name replaces it. A measure may return any finite
number, negative ones included, or `None`. honed adds no rules about what a sensible measure is.

- *Accept:* a custom measure appears next to the built-in ones; one named `net` replaces the built-in; one returning −3
  is kept as −3; one returning `None` gives no value.

**R2. Built-in measures.**

- `CategoricalScale`: a count per label. With label positions (`values`, or an ordered scale) also `net`,
  Σ position × count.
- `LabelScale`: a count per label.
- `NumericScale`: `mean` and `count`.
- `share`, helpful / (helpful + harmful), is **not** built in. The docs show it as the example of a custom measure.

- *Accept:* harmful −1 × 1, neutral × 2, helpful +1 × 3 gives `net` 2 and the counts 1, 2, 3. An unordered categorical
  scale has counts only. A numeric scale with no ratings has no `mean`.

**R3. Inferred scales have fixed values.** For scales rebuilt from ratings alone (`scales_from_ratings`, and the report
without scales): `harmful`, `bad`, `negative`, `wrong` are −1; `neutral`, `mixed`, `unclear` are 0; `helpful`, `good`,
`positive` are +1. Several labels may share a value there. Scales a developer declares with `values` are checked as
today (values must rise with the label order).

- *Accept:* with only `harmful` and `helpful` seen, `net` is helpful − harmful, and stays so once `neutral` appears.
  Ratings with both `harmful` and `bad` load and render.

### Report: Lineage view

**R4. Measures in the report's data.** `evolution()` gives, for each scale, its measures (name, label, whether higher
is better), and for each revision its rating counts and measure values per scale. Values are computed in Python, so
custom measures work. One reflection item counts once per scale, however many sections it cites.

- *Accept:* on a workspace with two rated releases, the counts and values per revision are the expected ones, and an
  item citing two sections counts once.

**R5. A rating metric.** The Lineage view can place nodes by a measure of their ratings. The person picks the measure,
and the scale when there are several. Ratings are matched to a node by the configuration's **content**, as
verifications are, so a candidate released unchanged shares its release's ratings. Counts are always full: decay never
moves a node. Nodes without a rating, or whose measure is undefined, go to a band named "not rated".

- *Accept:* two rated releases stand at their `net`. A candidate with a release's content stands at the same value. An
  unrated candidate is in the "not rated" band. A decaying scale gives the same positions as one without decay.

**R6. Curation tokens.** The view can place a node by the tokens of the curation or merge that made it.

- *Accept:* a node made by a curation of several commits gets that curation's tokens, once.
- *Fact:* `usage` records the revision of the run's **first** change, not of its result, so matching by revision finds
  no node. In the quickstart example report none of the curations match. Match by the curation or merge itself.

**R7. Releases without a merge are drawn.** A release made straight from a candidate is drawn as a release, joined to
that candidate, and is the base of the next round, so consecutive versions form one connected line. The candidate no
longer shows as never merged. Workspaces with merges are drawn as before.

- *Accept:* an experiment with versions 1.0.0, 1.0.1 and 1.0.2 shows all three, connected in order; so does a default
  `/evolve` workspace made by an earlier honed. A discarded candidate still shows as never merged.
- *Fact:* such workspaces do have rounds. `graph.runs` holds one per evolution with an empty `merges`, and
  `graph.releases` holds the releases with `merge: null`. The design's "no rounds or candidates" is wrong.

**R8. Metrics without values.** A metric that has no value for any node is shown disabled, with what it needs as its
title. When the chosen metric places no shown node, the view says so and what the metric needs, instead of drawing a
flat row. Tokens or seconds of 0 are not a measurement and place no node. The view opens on the first metric that has
values, verification metrics first.

- *Accept:* a workspace with ratings and no verifications opens on the rating metric with the verification metrics
  disabled. One with neither shows the message. A verification of 0 tokens and 0 seconds places no node by tokens or
  time.

### Uses

**R9. A `UseFinder` with detectors.** A class runs a list of detectors over a session and combines what they find. Each
detector has a name, which is the signal it reports. It returns the targets it saw used. A developer can add, replace
or remove detectors, in Python and in the recipe. No detector calls a model. The built-in ones:

| Signal | Sees | Counts as a use of |
| --- | --- | --- |
| `skill` | the harness's skill tool, or a user typing `/<skill>` | the skill's `SKILL.md` and every section in it |
| `read` | a file-reading tool | the file and its sections; with a line range, the sections in those lines |
| `shell-read` | `cat`, `head`, `tail`, `less`, `sed -n A,Bp`, and `grep -n` by the line numbers in its result | the same |
| `run` | a shell command that runs a file of a skill | that file |
| `context` | every session | each context document installed for the harness, and its sections |

- *Accept:* a test per signal on hand-made tool calls; a custom detector's signal appears; a removed one's does not.

**R10. Harnesses.** Detection works for Claude Code, Codex, Pi and OpenCode: their tool names, argument names, skills
folders and context file names. Antigravity is left out because it cannot evolve, and `docs/reference/runtimes.md`
says so.

- *Accept:* for each of the four harnesses, a synthetic session that reads a skill gives the expected uses.
- *Fact:* `honed/sessions/scanner/skills.py` (`SkillUsage`) and `scanner/shell.py` already recognise most of this
  across harnesses, Codex's wrapped commands included. Extend or reuse them; do not write a second parser. They lack
  line ranges, `less`, `grep` and context documents.

**R11. Paths and lines.** Installed paths map to targets (`.claude/skills/<name>/<path>` is `skills/<name>/<path>`,
`CLAUDE.md` is `context/CLAUDE.md`). Relative paths, resolved from the recorded working folder, and absolute paths both
match. Line ranges map to sections with the files of the version the session used. A path honed cannot resolve, such as
one built from a variable, is missed, never guessed.

- *Accept:* relative and absolute paths give the same use; `sed -n 144,158p` gives only the sections in those lines;
  `cat $DIR/SKILL.md` gives none.

**R12. What counts.**

- A failed read is not a use. A script that ran and failed is.
- Subagents' tool calls count as their session's.
- The turns of an in-session reflection, and sessions that ran `/evolve`, do not count.
- A use of a target that contains others, such as a whole `SKILL.md`, is a use of every section in it.

- *Accept:* a test for each.

**R13. Which version a session used.** The revision of its reflection; else the version an experiment recorded for its
episode; else the release that was current when the session started (`release_at` in `honed/evolve/round.py`). When none
is known, only uses of whole files are found. Sessions that started before the workspace existed are skipped.

- *Accept:* a session between the releases 1.0.1 and 1.0.2 is mapped with the files of 1.0.1, also when 1.0.2 is
  installed now. A session without a known version gives no use from a line range.

**R14. Recorded uses.** The journal file keeps one line per session, beside the entries as `reflected` lines are, not
one per target. It holds the session's ID, the revision, when the session ended, and the lineage IDs used with their
signals. It never holds commands, tool output, prompts, or paths outside the configuration.

- Recording the same session again changes nothing. If the session went on since, a new line is added, and readers take
  the newest line of each session.
- Recorded uses survive renames, a discarded proposal, a round without a proposal, and a merge. Every parallel candidate
  sees them.

- *Accept:* recording twice leaves the file unchanged; a resumed session counts once, with its later uses; a renamed
  section keeps its uses; uses are in the journal after a discard and after a merge; a test asserts the exact fields of
  a line.

**R15. When uses are recorded.** A round records the uses of the project's sessions not recorded yet, before it curates,
**only when one of its scales decays**. Otherwise nothing is written. Turning decay on later records earlier sessions
from the local index. `--estimate` records nothing.

- *Accept:* a round with the packaged recipe leaves a journal without use lines. The first round after a recipe gets a
  decaying scale records earlier sessions too.

**R16. `honed sessions uses WORKSPACE`** (alias `u`). Uses are a feature of their own: the command works with or without
a decaying scale. It **shows**, without writing anything, which sections each indexed session of the project used, by
which signals, and how many sessions used each section.

- `--project DIR`: the project; by default the one the workspace belongs to.
- `--json`: the same as JSON.
- `--record`: also write the uses to the journal (R14), for pipelines without `/evolve`.

- *Accept:* without `--record` the workspace is unchanged; with it, recorded once; the alias test passes; a workspace
  that belongs to no project, without `--project`, gives an error saying to name one.

### Decay

**R17. Decay is declared on the scale.** A scale takes an optional `decay`, one rule per label. A numeric scale takes
one rule for all its values. Labels without a rule never decay. honed supplies no rates.

```python
USEFULNESS = CategoricalScale("usefulness", {...}, values={...},
    decay={"harmful": Decay(after=3), "helpful": Decay(half_life=10, signals={"skill", "read"})})
```

- A rule is exactly one of `after=N` (dropped from N uses on), `half_life=H` (weight × 0.5 ** (uses / H)), or a function
  from the number of uses to a weight.
- `signals` names the signals that count. By default: all except `context`.
- A rule for an unknown label, none or several of the three forms, a rate that is not above 0, or a function's weight
  that is negative or not finite is an error that names the problem.

- *Accept:* a test for each form, for `signals`, and for each error. A session that only had `CLAUDE.md` in context does
  not decay its ratings by default, and does with `signals={"context"}`.

**R18. What is counted.** For each rating: the distinct sessions, other than the judged one, that used its section and
ended after the **judged session** ended. When the judged session's end is unknown, after the rating's own time.

- *Accept:* sessions A, B, C and D run last week, in that order; a reflection made today rates A harmful. The uses in B,
  C and D count.

**R19. Decay works with the rating policies.** The policy (by default `since_last_modification`) still chooses which
ratings count, and the decay then weights them. Editing a section starts it afresh, as today. Changing a scale's decay
applies to all history, since weights are computed when read.

- *Accept:* the worked example below, and an edit that starts the count afresh.

Worked example: the `docx` section "Out of scope", with `decay={"harmful": Decay(after=3)}`.

| Episode | Uses of the section | Uses since the rating | The harmful rating counts? |
| --- | --- | --- | --- |
| 1 | `shell-read`; rated harmful | 0 | yes |
| 2, 3, 4 | none: `docx` never loaded | 0 | yes |
| 5 | `skill` | 1 | yes |
| 6 | `read` | 2 | yes |
| 7 | `read` | 3 | no: dropped |

**R20. Curators and mergers never see a dropped rating.**

- The ratings list leaves it out, without a note. A rating with a reduced weight counts at that weight, without saying
  that it decayed.
- A reflection they are given is shown without its dropped ratings. Its written analysis stays, unless all its ratings
  are dropped: then the reflection is left out.
- The `journal.jsonl` they can read holds no dropped ratings, no reflection that contains one, and no use lines.
- The ratings a merger is shown with each proposal follow the same rule.
- The journal on the resulting branch is complete: nothing is lost from the real one.

- *Accept:* with a dropped rating, neither the prompt nor the readable `journal.jsonl` contains it, for a curator and a
  merger, and the resulting branch's journal does. Without a decaying scale, the prompt and the files are what they are
  today.

**R21. `RATINGS.md`** leaves dropped ratings out in the same way, without a note. `honed evolve apply` uses the scales of
the recipe that made the proposal, also when the round ran with `--recipe FILE`.

- *Accept:* after a round with a decaying scale, the release's `RATINGS.md` has the decayed counts.

**R22. The report shows decay.** The Ratings view and a section's history show a decayed rating faded, with its weight
and the number of uses behind it, not as missing. A round's report uses all scales its recipe rates on, whatever they
are called. `honed report` takes `--recipe FILE` to use a recipe's scales, measures and decay. Without it, ratings show
undecayed, and the report says so when the workspace has recorded uses. The Python functions take them from `scales=`.

- *Accept:* a decayed rating is in the report's data with its weight and uses. A recipe's scale with another name than
  `USEFULNESS` is used. The note shows only without scales and with recorded uses.
- *Fact:* `_write_report` in `honed/evolve/round.py` looks only for `USEFULNESS` and `FAILURE_MODES` today.

### Compatibility and documentation

**R23. Existing data keeps working.** Workspaces, journals, session indexes, `.honed/installed.json`, installed recipes
and experiments made by earlier versions work without a migration. The packaged recipe, `USEFULNESS`, `FAILURE_MODES`
and experiments have no decay, and behave as before.

- *Accept:* the existing tests pass without weakening them. A recipe without decay or detectors runs unchanged.

**R24. The one incompatibility is documented.** Honed versions before this one refuse a journal that holds use lines.
The changelog and the evolve guide say so: everyone who shares a workspace needs this version before decay is turned on
or `--record` is used.

**R25. Documentation changes with the code.** `docs/concepts.md` (measure, use, detector, decay, journal, curation,
merging, lineage), the guides on reports, reflections, curation and `/evolve`, `docs/reference/cli.md`,
`docs/reference/runtimes.md`, the changelog, and the status of the design document, corrected where this document
differs from it. The guides show a recipe with a decaying scale, a custom detector, and `share` as a custom measure.

- *Accept:* the strict docs build passes.

## Out of scope

- Expiring sections (flagging those used but never rated).
- Grading, or anything that needs a score.
- What the reflector relied on: no change to the reflection schema or the `/reflect` skill.
- A decay option for `learn.sh`, or a decay setting in experiments.
- Use detection for Antigravity, and experiments on harnesses other than Claude Code.

## Decisions

| Question | Decision |
| --- | --- |
| Journal size (open question 1) | One line per session, with lineage IDs. |
| Version of a session (open question 2) | The release current when it started. `honed reflect begin` does not change. |
| What the reflector relied on (open question 3) | Left out. |
| Harnesses (open question 4) | The four that can evolve. |
| `learn.sh --decay-after` (open question 5) | No. |
| Who decides on decay | The developer, operator or recipe: which label, at what rate. honed has no default. |
| Where decay lives | On the rating scale, not in a policy or command option. |
| Being in context | Recorded as a signal, but does not decay ratings unless the rule asks for it. |
| Uses and decay | Separate features. Uses have their own class, detectors and command. |
| The curator | Must not be biased: it never sees a dropped rating, nor a note about one. |
| Measures | Defining a sensible one is the developer's responsibility. `share` is only an example. |
| Lineage | Matched by content, never decayed. |

## Changes from the design

- The `decaying(...)` policy is replaced by `decay` on the scale (R17). The policy type does not change.
- The `Used` entry per target is replaced by one line per session (R14).
- `share` is not built in (R2).
- `context` uses do not decay ratings by default (R17).
- Uses are counted from the judged session's end, not from the rating's time (R18).
- R7 is about releases without a merge, not about workspaces without rounds.
- Ratings match nodes by content, not by exact revision (R5).
- `honed sessions uses` shows; it writes only with `--record` (R16). Experiments do not record uses by themselves.

## How we know it works

- Every acceptance criterion above has a test. No test calls a model. Fixtures are small and synthetic, with
  placeholder paths such as `/Users/alice`.
- The full test suite, ruff, mypy and the strict docs build pass.
- By hand: the report of a scripted experiment workspace shows its versions as one connected line, placed by `net`.
