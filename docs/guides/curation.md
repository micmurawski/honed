# Curate changes

A **curator** edits the configuration in response to reflections, like acting on a code review.

```python
from honed.curation import Curator

curation = Curator("codex").curate(PROMPT, reflections, agent, scales=[usefulness])
curation.commits      # one per change: sha, message (the reason), targets changed
curation.entries      # the journal entries recording them
curation.candidate()  # the curated configuration
```

The reflections must already be in the workspace's journal (`agent.add_reflection`). With `scales`,
the prompt also lists every section with its ID and its ratings so far (`agent_outline`); the files
themselves carry only IDs.

## How the curator works

- It edits a clone of the workspace at the current commit — the **base** — and runs no commands.
- It commits through a `commit_change(message)` tool: **one change per commit, the reason as the
  message**. The tool refuses edits to `journal.jsonl` or `agent.json`, a workspace that no longer
  reads back, and an empty message.
- It ends with `finish(summary)`, which refuses while edits are uncommitted.

The prompt shows each reflection as Markdown, followed by its ratings with the IDs and current
addresses of the sections they landed on.

When a scale in `scales` decays, the curator sees no dropped rating, and no note that one was
dropped: not in the reflections, the ratings list or the clone's files. A reflection whose ratings
are all dropped is left out. A rating with a reduced weight is shown, and the ratings list counts
that weight, such as `harmful: 0.5`. The journal on the candidate branch keeps every rating.

## The result

The commits after the base are recorded in the journal — Added, Modified, Moved, or Removed per
changed section, with the commit message as the reason and the IDs of every section that commit
touched. A curation that changes nothing records **Kept** entries with the curator's reason, for the
sections whose ratings it was shown.

The candidate lands on branch `curation/<id>` and your branch is left as it was — unless the agent
is a worktree (see [merging](merging.md)), which then moves forward to the candidate.
