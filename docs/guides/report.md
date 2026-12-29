# See how an agent evolved

```sh
honed report artifacts/graphify -o report.html --reflections artifacts/reflections
```

Runs, candidates, merges and releases come from the workspace's branches —
`candidate/<run>/<name>`, `merge/<id>`, `release/<version>` (and `curation/<id>`) — and the journal: a
merge's entries name the candidates it combined.

`report.html` is one self-contained file: open it in a browser, keep it with the run, or share it.
It combines every branch of the workspace (ratings recorded on one, a curator's changes on
another) and follows sections across renames by their lineage ID.

| View | Shows |
| --- | --- |
| **Evolution graph** | The workspace's history as the agent's evolution, newest first: each change commit a row (section changed, reason, branch, author), candidates as lanes forking from their base, merges joined to the candidates they drew on, releases as tags. The merged-from edges are dashed: they come from the journal, since git records a merge as a line from the base. Bookkeeping commits and dead branches can be shown or hidden. Select a row for its reason, diff, and — for a merger commit — the candidate commits it drew on. A run that forked from an older version than the latest release is flagged. |
| **Lineage** | Every candidate, merge and release by round (left to right) and by its verified score (best on top), joined to what it came from: where lines meet, candidates were merged. The best lineage is drawn thick; what was never verified sits in a band below the axis. Score by pass rate, change against the verifier's baseline, tokens or time (fewer on top); with benchmark runs, by the benchmark's score, pooled or all-pass rate, with held-out runs marked. Select a node for its verification per skill, with flaky assertions and failed runs, where it ran (a run outside a sandbox is flagged), and its branches; see [lineage](#lineage). |
| **Section versions** | One section's text at the base, in each candidate (new words in bold), and merged — coloured by where each phrase came from: a candidate, several, or the merger itself. |
| **Changes** | Every committed change per branch, with its reason and diff. |
| **Ratings** | A grid of every section against every revision, coloured by its ratings there (in the scale's colours) and marked with what happened (✎ modified, → moved, + added, ✕ removed, ✓ kept). Select a section for its history: a chart, then each change with its reason, commit, and diff, and each rating with the reflection that gave it. |
| **Documents** | Any configuration file at any revision, compared with another, with each heading's ratings beside it. |

From Python, with your scales for exact label order and meaning:

```python
from honed.resources.report import write_report
from honed.resources.evolution import evolution

write_report("artifacts/graphify", "report.html", scales=[USEFULNESS], reflections="artifacts/reflections")
data = evolution("artifacts/graphify")   # the same data as JSON, for your own tools
```

## A section's chart

Selecting a section shows its ratings and changes over the rounds that judged it, three ways:

- **Rounds**: a bar per round, with a lane underneath for the changes that round made (a dashed one was never
  released) and a ✓ when the round kept the section as it was.
- **Versions**: the rounds sit in bands for the version they judged, and the changes that made the next version
  are numbered gates between the bands, listed with their reasons below. A release no round has judged yet shows
  as an empty band.
- **Score**: each round as a dot at its mean rating, sized by its number of ratings, with the score before and
  after each gate.

On a diverging scale (harmful … neutral … helpful) good labels rise above the baseline and bad ones hang below it;
on a sequential one (meaningless … critical) every label rises. A scale's labels take their order and colours from
the scale (see [Reflections](reflections.md)). The report remembers the view you chose.

## Lineage

The Lineage view places each configuration by what [verification](verification.md) measured. A verification is kept
on the branch it verified, in `verifications.jsonl` at the workspace's root (one JSON line each, merged by union like
the journal), so the view finds it on any branch the report reads. A node takes the latest verification of each skill
of its configuration, matched by content, so a release shows its merge's; its score is the mean over those skills.

### Benchmarks

A run of a benchmark kept in the repository ([benchmarks](benchmarks.md)) records which benchmark and split it was,
and the weights of its score (the record's `benchmark` field). When there are such runs:

- The view scores nodes as the loop decides. The **score** is the pooled rate − a token cost (plus the all-pass
  rate, if the benchmark weighs it), and it is the default. Every run of a benchmark is scored with the weights its
  latest run recorded. **Pooled** and **all-pass** are the two rates on their own.
- Only dev runs place a node. A held-out (test) run is a diamond under the node, and its numbers are in the node's
  detail and the diamond's tooltip. A test score never moves a node, so the view never invites choosing by test.
- A node's detail lists each benchmark run: split, pooled rate ± its spread between trials, all-pass rate and score.

Branch names link to GitHub when the workspace's `origin` is a GitHub repository and the branch is pushed (as far as
the last fetch or push knows); other branches show their name and "local only".

## Token usage

Every reflector, curator, and merger run records what it used, as its harness reports it: uncached input, cache
reads and writes, output, and — where the harness reports it — the cost in USD. Claude Code and Pi report cost;
Codex reports tokens only. A reflection keeps its usage in its record (`reflector.usage`); a curation or merge
stamps it on each entry it records, and readers count it once per curation or merge ID.

The **Token usage** tab sums them by kind, by round, by harness and model, and lists every run; the header shows
the total. In code, `Reflection.reflector["usage"]`, `Curation.curator["usage"]` and `Merge.merger["usage"]` hold
the same numbers, and `honed.reflection.Usage.from_dict` reads them back. Runs made before honed recorded usage
show none.
