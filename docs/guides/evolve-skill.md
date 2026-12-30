# Evolve a project with /evolve

The **evolve skill** lets the people working in a project evolve its skills and instructions for one harness from
the sessions they have already run there. Typing `/evolve` in the agent runs a **round**: honed reads the
project's recent sessions of that harness, reflects on each, and curates the configuration from the reflections
into a **proposal**, a new version that is not installed yet. You review the diff, ask the agent for amendments,
and apply it.

## Set a project up

One command, in the project's folder:

```bash
honed setup                    # or: honed setup PATH --harness claude
```

It runs `git init` when the folder is not in a git repository yet (`--no-git-init` to refuse instead), detects the
harness from the project's files (`.claude/`, `CLAUDE.md`, `.codex/`, `.pi/`, `.opencode/`) or else the only agent on
PATH (`--harness` when it can't tell), installs the skills as below, and commits only what it installed
(`--no-commit` to leave that to you). Run it again after upgrading honed: it updates the skills.

**Files you edited are kept.** Setup leaves the recipe or a prompt alone once you have changed it, says so, and leaves the
edit for you to commit. A kept file does not get honed's changes: `--replace-edited` puts honed's own back and saves
yours in `.honed/cache/replaced/`, to copy your changes over from. An install made before honed recorded what it wrote
cannot tell edits apart: its changed files are updated once, with the old ones saved there too.

`honed skills install self-evolve --project . --harness claude` is the same install without the git steps: the
project must already be a git repository, and you commit. Either way, this:

1. **Adopts** the project's configuration for that harness (for Claude: `.claude/skills/*`, `CLAUDE.md`, its hooks
   and MCP servers) as an AgentConfig named after the project, version `1.0.0`.
2. Keeps it in a **workspace** at `.honed/workspace`: a repository of its own (`main`, `release/…`). With a remote
   (`--remote URL`, or `honed setup --create-remote` for a private GitHub repository made with `gh`; `honed setup`
   asks in a terminal) its `main` is pushed there and the project holds it as a git submodule with that URL, so each
   project commit pins the workspace commit its installed files came from, and a clone fetches it. Without one it is
   local: kept out of the project (in `.gitignore`), so no clone gets a submodule it can't fetch.
3. Installs the **evolve skill** into the harness's skills folder (`.claude/skills/evolve/`): `SKILL.md`, the recipe
   `evolve.py` and its prompts in `prompts/`. It is not part of the AgentConfig (`agent.json` holds
   `"ignore": ["skill:evolve"]`), so nothing evolves it.

A project evolves one harness: installing for another harness is refused. `--runtime` picks the harness that runs
reflections and curation (default: the installed recipe's, else `--harness`). Run the install again to update the
skills or change the runtime, which is set in an edited recipe too.

The workspace is where new versions are made; `.claude/` (or the harness's own folders) holds the installed copy the
harness reads. Commit the installed files, `.gitignore`, `.honed/installed.json` and, with a remote, `.gitmodules`
and `.honed/workspace` (`honed setup` commits them). A teammate who clones the project with `--recurse-submodules`
has the workspace; otherwise `honed evolve init` checks it out. `honed evolve remote URL` gives a local workspace a
remote later: it pushes the workspace there and adds the submodule. `honed evolve apply` pushes each release to the
remote (`--no-push` to hold it back).

## A round

| In the agent | Command line | Does |
| --- | --- | --- |
| `/evolve` | `honed evolve` | Run the recipe and create the proposal; show what it changes. |
| `/evolve estimate` | `honed evolve --estimate` | The round's sessions, their size, and its cost from earlier rounds; no model calls. |
| `/evolve diff` | `honed evolve diff` | The proposal against the installed version, with who changed what. |
| `/evolve amend` | `honed evolve amend -m WHY` | Commit the edits made in `.honed/workspace` to the proposal. |
| `/evolve apply` | `honed evolve apply [--push]` | Release the proposal and install it; `--push` pushes the workspace. |
| `/evolve discard` | `honed evolve discard [-m WHY]` | Drop the proposal, and tell later curators it was refused and why. |
| `/evolve ignore …` | `honed evolve ignore PATTERN… [--remove]` | Leave targets out of evolution. |
| `/evolve status` | `honed evolve status` | Version, open proposal, harness, runtime, what is evolved and ignored. |
| | `honed evolve rollback VERSION` | Install an earlier release again (the first version too), as a new version. |

**`apply` can be run again.** When it was stopped, or its push failed, the same command does what was left. Until then a
round, `ignore` and `rollback` refuse to start, and `status` shows the version under `unfinished`. `discard` still drops
a proposal whose release was only half made. `honed evolve apply --push` without a proposal pushes the releases you held
back with `--no-push`, or that a loop made.

Before the recipe runs, honed checks the installed files for **drift**: edits made by hand (or by another tool)
since the last install are committed to the workspace as your change, so a round never overwrites them.

The default recipe takes the harness's sessions run in the project in the last week (at most 20, never one that ran
`/evolve`), reflects on each against the installed version, and curates the configuration. It needs at least 3
sessions. Its reflections are kept whole in the journal, so a stopped round resumes where it stopped and the report
shows what each reflector said.

A session is paid for once. Once a proposal is applied, later rounds only read sessions run since. A round whose
proposal you discard, or that changes nothing, still keeps its reflections on its candidate branch, and the next round
reuses them instead of reflecting again. It does this when the session is unchanged (the same events), the installed
version is the same, and the reflection prompt and schema are the same. To reflect on them afresh, edit
`prompts/reflect.md` and raise its `version`.

A hand edit does not waste the reflections made before it, `/reflect`'s included. The round leaves out only what they
said of the sections you changed; a session is reflected on again when nothing its reflection rated is left. The round's
log, the curator's prompt and the report say which reflections were made before an edit.

What you refuse is remembered. `honed evolve discard -m "we need the third try on CI"` records the proposal's changes
and your reason in the workspace's `rejections.jsonl`, and the next rounds' curators are shown the newest 20 refusals,
marked as rejected. Without `-m` they are told that no reason was given. A recipe records its own refusals with
`evolution.reject(candidate, reason, score=…)`; the [benchmark recipe](benchmarks.md) does.

## Reflecting during a session

Setup also installs the `/reflect` skill, with which the session's own agent reflects while it has the whole session
in context. The agent decides when, without being asked: after recovering from a mistake, when it learns something
that would help future work, when a substantial piece of work is finished, and before the context is compacted. In a
non-interactive run (`claude -p`) no user says the work is done, so it reflects before its final answer. You can also
type `/reflect`. `/evolve` uses these reflections instead of reflecting on the same work again.

The skill's description is a request, not a guarantee: an agent may still finish without reflecting. `/evolve` then
reflects on that session itself.

## What a round costs

Before it reflects, the recipe estimates the round (`evolution.estimate(sessions, RUNTIME)`) and logs it: how many
sessions, how many tokens of evidence they are, and what that cost in this workspace's earlier rounds. The first round
has no history, so it shows the size alone; each run's cost is recorded (see
[token usage](report.md#token-usage)), and later rounds are estimated from it. `honed evolve --estimate` stops there,
before any model call. Sessions whose reflections will be reused cost nothing and are counted apart. Set `BUDGET` in the recipe (in USD) to stop a round whose estimate is over it.

Every reflection and curation turn is bounded by `TIMEOUT` (900 seconds): a stalled API call or a harness waiting on
input fails that run instead of holding the round, and a round goes on without a reflection that failed.

Reflectors and the curator run on your machine, with their harness's read-only (or edit-only) tools. Set `SANDBOX` in
the recipe to run them in a container instead: see [sandboxes](../reference/runtimes.md#sandboxes).

With `EVALS` set, the round ends by verifying the proposal: each skill with evals runs with the proposal and with the
release, in `SANDBOX`, and is graded (see [verify skills](verification.md)).

## What the reflector sees

Each session is redacted before a reflector reads it: known token shapes (cloud, Git hosting, model APIs, chat), private
keys, JWTs, the values of `password=` and the like, the values of your secret-named environment variables, and home
directories become `[REDACTED:<kind>]` or `~`. What was taken out is listed in the reflection's notes. See
[redaction](reflections.md#redaction) to add your own strings or turn it off.

Applied changes take effect in the next session: a harness reads its skills when a session starts.

## Amend a proposal

While a proposal is open, `.honed/workspace` is checked out on `proposal/<version>`. Ask the agent for a
change; it edits the files there (not the installed ones) and runs `honed evolve amend -m "why"`. The amendment is
checked as a curator's commit is (the journal and `agent.json` stay as they are, new sections get their markers) and
recorded with you as its author.

## Watch a round

A round takes minutes. `honed evolve` prints `Progress: file://…/.honed/cache/progress.html` first, and `--open`
opens it (the evolve skill does both). The page shows the round as it runs: its steps as a graph (find the sessions,
reflect on each, curate), which one is running, each session's reflection as it finishes, and the round's log
(`round.log`: the sessions found, each reflection's ratings, the curator's commits) in a tab. It reloads itself until
the round ends; a copy stays in the round's folder, `.honed/cache/rounds/<round>/`.

## Change the recipe

`evolve.py` and `prompts/reflect.md` and `prompts/curate.md` in the installed evolve skill are plain files: edit them,
and the next round uses them. The recipe is a [flow](https://github.com/micmurawski/honed/tree/main/honed/flow) of
steps, run with `evolution.track(flow, shared)` so it shows on the progress page. Each step is a function decorated
with `@node`: its parameters are read from the round's shared state by name, and the dict it returns is merged back
into it; `return state, "action"` picks the next step. `validate=False` hands over the round's live objects (the
evolution, its sessions, the candidate worktree) as they are.

```python
HARNESS = "claude"  # Whose sessions are read: the harness this project evolves (set at install).
RUNTIME = "claude"  # Runs every reflection and the curation.
WINDOW = timedelta(days=7)
MIN_SESSIONS = 3
BUDGET: float | None = None  # In USD: stop before reflecting when the round is estimated to cost more.
TIMEOUT = 900  # Seconds an agent's turn may take before it counts as stalled and fails.
SANDBOX = None  # Or a container: Docker("honed-agent", env_file=...) from honed.sandbox.
EVALS: Path | None = None  # A folder of <skill>/evals/evals.json: verify the proposal (see verification.md).
RUNS = 1  # Runs of each eval in each configuration.
SCHEMA = Lesson  # What a reflection answers: a pydantic model (the default is honed.evolve.SCHEMA).


@node(validate=False)
def find_sessions(evolution: Evolution):
    """The harness's sessions run in this project in the last WINDOW; enough of them to learn from?"""
    sessions = evolution.sessions(harness=HARNESS, since=WINDOW)
    if len(sessions) < MIN_SESSIONS:
        evolution.nothing(f"{len(sessions)} session(s); {MIN_SESSIONS} needed")
        return None, "too few"
    return {"sessions": sessions}, "enough"

...


find_sessions - "too few" >> too_few
find_sessions - "enough" >> partition
partition - "stop" >> stop
partition - "go" >> source >> reflect >> curate


def propose(evolution: Evolution) -> AgentConfig | None:
    return evolution.track(Flow(start=find_sessions), {"evolution": evolution}).get("proposal")
```

- `find_sessions` takes `evolution.sessions(harness=HARNESS, since=WINDOW)` and needs at least `MIN_SESSIONS`.
- `partition` splits them by what reflections made already cover (in the sessions, by `/reflect`, or by earlier
  rounds), runs the failure rules for the reflector's hints (`FOCUS`, `SELECT`), and estimates the round: it stops
  there for `--estimate` or a round over `BUDGET`, and otherwise sets up the candidate (`evolution.candidate()`).
- `source` records the reflections made already into the candidate (`candidate.add_reflections`), without a model
  call.
- `reflect` is a batch node (`@node(batch=True, items_key="to_reflect", item="handed")`): one
  `Reflector(RUNTIME, timeout=TIMEOUT).handoff(...)` per session left, or per tail of one partly covered, recorded
  with `evolution.record(candidate, reflection)`: in the candidate, and in the session index, so a stopped round
  resumed, or the next round after a discard, takes it instead of reflecting again. A changed reflect prompt asks
  the same question until its `version` is bumped.
- `curate` runs `Curator(RUNTIME, timeout=TIMEOUT).curate(...)` on the candidate and returns it as the proposal.

The steps and the graph are defined once, at module level; `propose` only runs the flow. A step with an argument it
doesn't find in the shared state, and no default for it, fails with its name.

Each node writes to `evolution.log`. `evolution.track(flow, shared, logs={"name": path})` adds more log files as tabs.
A recipe may curate several candidates in parallel (`evolution.candidate("a")`, `evolution.candidate("b")`) and
merge them with `Merger`.

### Choose what it learns from

Two functions in the recipe decide it, and as shipped they return everything they are given:

- `choose_sessions(evolution, sessions)`: which of the sessions found take part in the round. One left out is not
  reflected on, and the reflections made on it already are not used.
- `choose_reflections(evolution, reflections)`: which reflections the curator works from. The ratings of one left out
  still count in the outline the curator sees; leave its session out to avoid that.

```python
def choose_sessions(evolution, sessions):
    return [session for session in sessions if "deploy" in (session.metadata.title or "").lower()]
```

A recipe can also define `loop(rounds)`, which `honed evolve loop --recipe FILE` runs: see
[Benchmarks](benchmarks.md#make-it-yours). Nothing measures the changes of this recipe, so none is confirmed: without a
`loop` that calls `rounds.release(unconfirmed=True)`, the first proposal is left open for you.

### The scales it rates on

The round's report shows each of the recipe's scales with its labels and their meanings, whatever the scale is called.
Name them in `SCALES`:

```python
SCALES = [IMPORTANCE, FAILURE_MODES]
```

Without `SCALES`, they are the scales defined or imported at the recipe's module level, then the others in its
`SCHEMA`. A module-level scale replaces the schema's scale of the same name. When two different module-level scales
have one name and either [decays](../concepts.md#decay), the round stops before it starts and asks you to set `SCALES`.

`SCALES` does not change what the curator is given: pass it the same scales, `curate(..., scales=SCALES)`.

From Python, `honed.evolve.run(project, recipe=..., scales=[...])` uses the scales you give instead of the recipe's.
A recipe given as a function has only those.

### Let ratings decay

A harmful rating counts until its section is edited, however many later sessions use the section without trouble. A
scale can declare that a rating loses weight with those uses instead: it [decays](../concepts.md#decay). Nothing decays
until you turn it on. To do so, add this to `evolve.py`, below its imports:

```python
from honed.resources import CategoricalScale, Decay

USEFULNESS = CategoricalScale(  # The packaged scale, with a rule for harmful ratings.
    "usefulness", USEFULNESS.meanings, values=USEFULNESS.values, description=USEFULNESS.description,
    decay={"harmful": Decay(after=3)},
)
```

The recipe already gives `USEFULNESS` to its curator. A harmful rating is now dropped once three later sessions have
used its section. The curator then sees it neither in its prompt nor in the files it edits, and `RATINGS.md` leaves it
out. The journal keeps every rating, so removing the rule brings the dropped ones back.

A rule takes one of three forms:

| Rule | A rating's weight |
| --- | --- |
| `Decay(after=3)` | 1 until the third use, then 0: the rating is dropped |
| `Decay(half_life=10)` | halved every 10 uses, never quite 0 |
| `Decay(lambda uses: max(0, 1 - uses / 5))` | what your function returns for the number of uses: a finite number, 0 or more |

A categorical scale takes a rule per label, and labels without one never decay. A numeric scale takes one rule for all
its values: `NumericScale("quality", decay=Decay(half_life=10))`.

`signals` names the [signals](../concepts.md#signal) that count as a use: `Decay(after=3, signals={"skill"})` counts
only sessions that loaded the skill, not those that read its file. Without it, every signal counts except `context`,
which only says that a context document was loaded.

**When uses are recorded.** A round whose recipe has a decaying scale records the uses of the project's sessions before
the recipe runs, as one commit on the workspace's `main`. The first such round records the earlier sessions too, back
to the workspace's first commit. `--estimate` and a round without a decaying scale record nothing. A session recorded
once is not examined again when the detectors that find uses change, for example with a new version of honed; only a
session that went on since is. `honed sessions uses .honed/workspace` shows the uses without recording them (see
[which sections sessions use](sessions.md#which-sections-sessions-use)).

**Before you turn it on in a shared workspace:** earlier versions of honed refuse a journal with recorded uses.
Everyone who shares the workspace needs this version first.

The limits of this version:

- Uses are found only in Claude Code sessions, and sessions whose version is unknown are not recorded.
- Only the skill tool, a typed `/<skill>` and whole-file reads count as uses.
- Mergers and the report ignore decay: they still show and count dropped ratings.
- After a round run with `--recipe FILE`, `apply` uses the installed recipe's scales, so `RATINGS.md` may not have the
  decayed counts.
- `rollback` writes `RATINGS.md` without decay.
- Recording uses commits to the workspace's `main` without a release, so `main` can be ahead of its remote and behind it
  at once. A round then stops and says to fast-forward `main`, which git cannot do. Merge the remote's `main` instead,
  with `git merge origin/main` in `.honed/workspace`: the journals are merged line by line.
- A round that stopped before decay was turned on, or an `--estimate` that failed, is resumed without recording uses, so
  its curator can still see ratings that should be dropped. Apart from that round, later rounds record uses as usual.

## Ignored

`honed evolve ignore skill:vendor-*` or `"context:CLAUDE.md#Private notes"` leaves those targets out of the
configuration: they are not adopted, evolved or installed, and their files stay as you wrote them. The evolve skill
is ignored this way from the start. In a context document honed owns top-level sections, so ignore a top-level
section, not a subsection of one.

Patterns are `kind:name[#section]` with `*` wildcards; a pattern names its targets' subsections too, and
`skill:<name>` its skill's files.
