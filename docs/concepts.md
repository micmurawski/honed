# Concepts

Every concept in `honed`, kept in step with the code. These describe the domain first and identify
current Python types where useful. A concept can exist without a dedicated class.

## The learning cycle

```mermaid
%%{init: {'flowchart': {'curve': 'basis'}}}%%

flowchart LR
    A0[Agent v1]
    A1[Agent v1]
    AF[Agent v2 final]
    Merger@{ shape: cross-circ, label: "Merger" }
    ReflectorPrompt@{shape: doc}
    CuratorPrompt@{shape: doc}
    ReflectionSchema@{shape: doc} 
    Reflections@{shape: docs}
    S0@{ shape: docs, label: "Sessions" }
    S1@{ shape: docs, label: "Sessions" }
    T@{shape: docs, label: "Trajectories"}
    R@{shape: processes, label: "Reflectors"}
    C@{shape: processes, label: "Curators"}
    AC@{shape: processes, label: "Agent v2 candidates"}
    
    subgraph "Agent execution #1"
      A0 --> S0
    end
    
    subgraph "Agent execution #N"
      A1 --> S1
    end
    
    subgraph "ACE Pipeline"
        subgraph "Relection"
        S1 --> T
        S0 --> T 
        T -. handoff or attach to prompt .-> R
        ReflectionSchema --> R
        ReflectorPrompt --> R
        R --> Reflections
        end
        subgraph "Curation"
        Reflections -.-> C
        CuratorPrompt --> C
        C -.update agent resources.-> AC
        end
    AC --> Merger --> AF
    
    end
    

    
    %% Styling for clarity
    %% style A fill:#f9f,stroke:#333,stroke-width:2px
```

## AgentConfig

### AgentConfig

An **AgentConfig** is the portable, harness-independent definition of everything that
shapes an agent's behavior apart from the model itself: its skills, context
documents, hooks, MCP connections, and other harness resources. It is the unit
the learning cycle improves — reflection assesses it and installation deploys
it.

An AgentConfig is *configuration*, not execution:

- An **Agent** is the running system; an AgentConfig is what gets installed into
  its harness before it runs. The same AgentConfig can be installed into different
  harnesses (Claude Code, Codex, Antigravity, Pi).
- An AgentConfig does not record what an agent actually loaded during a historical
  session. Linking a session to the configuration it ran with requires the
  installed identity (name and version), not the current definition.

```mermaid
classDiagram
    direction LR
    class AgentConfig {
        name
        version
    }
    AgentConfig *-- "0..*" Skill : skills
    AgentConfig *-- "0..*" ContextDocument : context
    AgentConfig *-- "0..*" Hook : hooks
    AgentConfig *-- "0..*" MCP : mcps
    AgentConfig *-- "0..*" AgentResource : resources
    AgentConfig *-- "1" Journal : journal
    Skill *-- "0..*" SkillFile : files
```

### Identity

An AgentConfig is identified by a **name** and an optional **version**. The name is
a single safe filename component, so it can name directories and version markers
on disk. The version is a free-form, single-line label; it carries no ordering
semantics. Installation records both, together with the revision, in the project's
**install record** so an installed configuration can be traced back to the exact
AgentConfig configuration it came from, and stamps the version into the files it writes.

### Installation

**Installation** deploys an AgentConfig into one harness's native project layout:
skills as `SKILL.md` with YAML frontmatter, rules/workflows/commands into their
directories, context documents at the project root, and hooks and MCP servers
merged into the harness's own configuration files. Supported harnesses are
`claude`, `codex`, `antigravity`, `pi`, and `opencode`.

An installation **owns** what it wrote. The **install record**
(`.honed/installed.json`, one per project) lists, per installed AgentConfig, the
context sections it owns and, per harness, its version, revision, files, hooks, and
MCP servers. For honed's own skills it also has a hash of each file, so that
`honed setup` can keep one that was edited. Context documents belong to the agent, not to a harness: several
harnesses read the same `AGENTS.md`, so uninstalling the agent from one harness
keeps its sections while another still has it. Reinstalling replaces exactly what
the agent owns and leaves everything else in the project alone; installing another
agent over a file, entry, or section takes its ownership over. **Uninstalling**
removes what the agent installed for that harness. Importing an installation reads
the harness layout back into an AgentConfig.

- **Rebuilt files** — skills, rules, workflows, commands, and hook scripts are
  written whole. Overwriting a file the AgentConfig does not own is a conflict
  unless forced.
- **Merged context documents** — `AGENTS.md`, `CLAUDE.md`, and the like usually
  hold the project's own instructions. If one already exists, the AgentConfig's
  top-level sections are merged by heading title: a section with the same title
  is replaced in place, a new one is appended, and the rest of the document is
  kept. Sections the AgentConfig no longer has are removed on reinstall. A
  document honed created is owned whole.
- **Merged configuration** — hooks and MCP servers go into the harness's own
  files (`.claude/settings.json`, `.mcp.json`, `.codex/hooks.json`,
  `.codex/config.toml`, ...) next to entries the AgentConfig does not own.
  Resources a harness cannot express (Pi has no hooks or MCP servers) are
  skipped and reported.
- **Hooks per harness** — a hook can be limited to some harnesses (its
  `harnesses`; empty means all), because matchers name a harness's own tools:
  Graphify guards `Bash|Grep` and `Read|Glob` in Claude but checks `Bash` in
  Codex. Hooks found in a harness's files that honed did not install are
  imported limited to that harness, so imports from several harnesses combine
  into one AgentConfig.
- **Owned hooks** — (stored in the agent file `owned_hooks.json`, so they are
  part of the revision and a curator can edit them) a hook in a harness's file belongs to the AgentConfig if a
  previous install recorded it in the marker, or if its command matches one of
  the AgentConfig's `owns_hooks` glob patterns (e.g. `graphify *`). Every install
  first removes all hooks the AgentConfig owns, then adds its current ones, so
  hooks installed by hand or by an older version are replaced rather than
  duplicated, and everyone else's hooks are kept.

### Resource

A **resource** is one independently addressable part of an AgentConfig. Each kind
is keyed by its own identity, which is unique within its collection.

| Resource | Keyed by | Meaning |
| --- | --- | --- |
| `Skill` | name | Reusable instructions, metadata, and supporting files for a capability. |
| Skill file | `<skill>/<path>` | A supporting file bundled with a skill. |
| `ContextDocument` | filename | Always-loaded instructions such as `AGENTS.md` or `CLAUDE.md`. |
| `Hook` | name | An action the harness runs on an event (e.g. `pre_tool_use`), optionally limited to some harnesses. |
| `MCP` | name | A connection to a Model Context Protocol server. |
| `AgentResource` | `<location>/<path>` | A harness-specific file: a rule, workflow, or command. |
| `Extension` | `<harness>/<path>` | A file only one harness understands, installed only into it — e.g. a Pi extension (`.pi/extensions/guard.ts`) adding behaviour Pi has no hooks for. Other harnesses skip it. |

Resources are data. Defining, loading, comparing, or saving an AgentConfig never
executes a hook, script, or MCP server.

### Resource target

A **resource target** is the stable address of a resource, optionally narrowed
to one Markdown section of it: `(kind, name, section?)`. Reflectors cite file
references that resolve to targets, and ratings accumulate on them. A target's ID is derived from its address only,
so editing content or ratings never changes it. Hooks and MCPs are structured, not Markdown, and therefore have no sections.

A target's **lineage ID** is the ID it had when its history began; it stays the
same when the target is renamed or moved (see Journal), so a section can be
tracked — and its changes counted — across renames.

A section is addressed by its **heading path** — the titles of the heading and
its ancestors joined by ` > `, e.g. `Usage > Examples`. Two `Examples`
headings under different parents are therefore separately addressable. A
heading path that occurs twice in one document has no address of its own; its
lines belong to the nearest addressable ancestor.

### Rating

A **rating** is one judgment about a resource target, expressed on a rating
scale — for example "this section was *helpful*" or "this skill scored *0.8*".
Ratings come from assessments (typically a reflection over a session) and are
evidence *about* the configuration, not part of its instructions.

Every rating is traceable. It records:

- the **target** and the **revision** of the AgentConfig it judged, so a rating
  given to old content stays distinguishable from one given to the current
  content;
- any **extra** fields the caller attaches when recording it, e.g. the
  reflector or the session it came from;
- its **metadata** — operator-defined fields explaining the judgment, such as
  an insight or a root-cause analysis. Metadata is never aggregated; it is
  kept for people, curators, and later analysis to read.

### Reflection schema

A **reflection schema** is the operator-defined contract for what a reflection
(see the Reflection section) returns: any shape the operator designs, validated
before anything is recorded. `honed` only needs to find what it rates, so it
looks for two kinds of fields — by their type, never by their name:

| Field | Type | Meaning |
| --- | --- | --- |
| Reference | `Ref` | A file reference to agent lines (see File reference). Wherever it appears — alone, in a list, nested — it must resolve. On its own it only cites. |
| Rating | `Annotated[str, scale]` (or `scale.field()`) | A value on that rating scale, under whatever name the field has (`usefulness`, `tag`, `rating`). |

**A rating always comes with a ref; a ref can stand alone; neither is
required.** An object holding a rating must hold exactly one required `Ref` —
the lines the rating is about — which is checked when the schema is built.
Everything else is the operator's: analysis, insights, root causes, several
scales on one object, optional ratings.

```python
class Tagged(BaseModel):
    ref: Ref
    tag: Annotated[str, tag]

class Lesson(BaseModel):
    reasoning: str = Field(description="Your chain of thought…")
    error_identification: str = Field(description="What specifically went wrong?")
    root_cause_analysis: str = Field(description="Why did this error occur?")
    correct_approach: str = Field(description="What should the model have done instead?")
    key_insight: str = Field(description="What should be remembered to avoid this error?")
    ratings: list[Tagged]
```

`Lesson` itself is the schema: everything that takes one wraps it in a `ReflectionSchema`.

Every object holding a rating yields one **item** per rating field: its ref,
value, scale, its location in the output (a JSON pointer such as
`/ratings/2`), and the object's other fields. Each item becomes one Rated
journal entry per target its ref resolves to. `honed` adds what the reflection
itself cannot be trusted to supply — the resolved target and the revision it
judged — plus any extra fields the caller passes. Entries keep the original
`ref` and share the item's ID (`<reflection id>#<location>`), so the entries of
one judgment can be recognised as such (for example by a rating policy). The
rest of the output — here the reasoning and the key insight — is stored once,
with the reflection, not copied onto every entry. Output that fails validation,
or a ref that does not resolve in the judged revision, is reported back to the
reflector by location (`/ratings/1/ref: …`) rather than recorded.

`ReflectionSchema(scale, Metadata)` is shorthand for a list of
`{ref, rating, …Metadata fields}` items:

```json
[
  {
    "ref": "skills/retry/SKILL.md#L12-L30",
    "rating": "harmful",
    "insight": "The retry rule made the agent loop on a permanent error."
  }
]
```

### File reference

A **file reference** points at lines of the agent files a reflector reads:

| Form | Meaning |
| --- | --- |
| `path#Lx` | One line, e.g. `skills/retry/SKILL.md#L42`. |
| `path#Lx-Ly` | A line range, inclusive, e.g. `skills/retry/SKILL.md#L12-L30`. |

Line numbers start at 1, matching what editors and `cat -n` show.

`path` is relative to the root of the agent files, so two skills' `SKILL.md`
files are never confused. Line numbers refer to the rating-free agent files of
the judged revision, so they are stable for that revision.

**Reference resolution** maps a file reference to the resource targets that
receive the rating: every innermost target the range overlaps — a Markdown
section, or the whole resource for lines outside any section (such as a hook,
an MCP, or a preamble before the first heading). A range within one section
resolves to that section; a range spanning two sections resolves to both. A
reference to a missing file, or beyond the end of a file, does not resolve.

### Rating scale

A **rating scale** defines which values a rating may take and how many ratings
combine into one summary. `honed` does not fix a scale; a user chooses or
defines one, and several scales can be used on the same AgentConfig side by side.

| Kind | Values | Summary | Example |
| --- | --- | --- | --- |
| Categorical | A fixed set of labels, optionally ordered | Count per label | `harmful < neutral < helpful` |
| Label | Any short string; the set is not declared up front | Count per label | `outdated`, `too-verbose`, `duplicates:skill-x` |
| Numeric | Numbers, optionally bounded | Count, sum, min, max (mean derived) | `0.0 – 1.0` quality score |

A scale is identified by name, so ratings and summaries from different scales
never mix. A label scale works like tags: values are open-ended, but each one
is still counted, so "three reflections called this section `outdated`" is a
summary like any other. A label scale may normalise values (e.g. lowercase,
trimmed) so that the same label is not counted under two spellings.

A scale may also declare how its ratings decay (see Decay). Reflectors never see
that: a scale's JSON Schema is the same with and without it.

### Decay

**Decay** is a rule, declared on a rating scale, that gives a rating's weight
from the number of uses of its section since. A categorical or label scale takes
one rule per label, and labels without a rule never decay; a numeric scale takes
one rule for all its values. `honed` declares none by itself.

```python
CategoricalScale("usefulness", ["harmful", "neutral", "helpful"], ordered=True,
                 decay={"harmful": Decay(after=3), "helpful": Decay(half_life=10, signals={"skill", "read"})})
NumericScale("quality", decay=Decay(lambda uses: 1 / (1 + uses)))
```

| Rule | Weight after a number of uses |
| --- | --- |
| `Decay(after=N)` | 1 below N uses, 0 from N on |
| `Decay(half_life=H)` | 0.5 ** (uses / H) |
| `Decay(function)` | what the function returns for the number of uses: finite, 0 or more |

A use has signals, the names of what saw it, such as `read`. `signals` names
those a rule counts; without it, every signal counts except `context`, which only
says that a context document was loaded.

A **dropped rating** is one whose decay weight is 0. A **decaying scale** is a
scale with at least one decay rule. A scale only declares its rules, and does not
count uses itself.

### Hierarchy

Sections nest by heading level, so a resource holds its sections and a section
holds its **subsections** — everything whose heading path continues its own
(`Retry > Examples` lies under `Retry`). Ratings stay on the lines a reviewer
cited; nothing is copied up or down. Queries can look at a section alone or with
everything under it: a section's change log and diff can include its subsections,
and a rating policy can **roll ratings up**, so a section's summary also counts
its subsections' ratings (each judgment once, even if it covered several of
them). Ratings never flow down: a judgment of a section's own lines says nothing
about its subsections.

### Rating summary

A **rating summary** is the aggregate of all ratings on one target for one
scale, derived from the journal; it is never edited directly. Summaries are *mergeable*: combining the summaries of two disjoint sets
of ratings equals summarising their union. This is why numeric scales keep
count and sum rather than a mean, and it lets summaries from separate runs or
candidate AgentConfigs be combined. A target with no ratings has no summary,
which differs from a summary of zero counts.

The journal keeps every rating; which of them a summary counts is decided by a
**rating policy** chosen by the operator of a pipeline, not by the AgentConfig.
Examples: count all ratings, or drop ratings given before the target's last
modification. Policies only read the journal, so switching policy never loses
history.

The policy gives each rating it counts a weight, and the scale's decay
multiplies it. The number of **uses since a rating** comes from the recorded
uses: a session counts when it used the rating's section, by a signal of the
rule, and ended after the session the rating's reflection judged. When that
session's end is not recorded, the rating's own time stands in. A dropped rating
is left out, so a section whose counted ratings are all dropped has no summary.
Weights are computed when read and never stored: `journal.decayed(scale)` gives
each rating's uses and weight, and `journal.dropped(scales)` the dropped ratings,
whatever the policy.

A scale also defines how a summary renders next to a target (for example the
heading suffix `(harmful: 1, neutral: 0, helpful: 3)`). Rendering is a
**rating view**, with two forms:

- **Annotated files** — the agent files with each rated section's heading
  suffixed by its summary. A code file (`.sh`, `.py`, `.ts`, …) is rated as a
  whole, so its summary is a comment in the file's own syntax at the end of its
  first line (the second, after a shebang). Only those lines change, so file
  references stay valid.
- **Outline** — every resource and section with its file reference and
  summary, including whole resources such as hooks, which have no heading.

A view is never parsed back: the rating-free AgentConfig is what reflectors read,
revisions hash, and comparisons use.

### Journal

The **journal** is an AgentConfig's append-only history. It is part of the
AgentConfig but not of its configuration: it travels with the AgentConfig, yet it
does not change its revision. Each entry is about one resource target and
records the revision it applies to, when it happened, and any **extra** fields
the caller attaches (for example who or what caused it). Each entry is one of:

| Entry | Records |
| --- | --- |
| Added | A target came into existence (a resource or a new Markdown section). |
| Modified | A target's content changed between two revisions (before/after text and hashes). |
| Moved | A target's address changed (a renamed section or resource); its history carries over. |
| Removed | A target ceased to exist. |
| Rated | A validated reflection item: target, rating, reference, and metadata (see Reflection schema). |

Next to the entries, the journal keeps **whole reflections** (`journal.reflections`, lines of kind `reflected`):
what each reflector answered, on which revision, from which session. They have no target, so they are not entries;
`add_reflection` keeps one with its Rated entries.

It also keeps **recorded uses** (`journal.uses`, lines of kind `used`): one line per session, with the session's ID,
the revision it used (`null` when unknown), when it ended, and the lineage IDs of the targets it used, each with the
signals that showed it. These are not entries either: they have no target and no ID. A session and its end identify a
line, so recording that pair again (`journal.record_uses`) adds nothing. A session that went on after it was recorded
gets another line, and readers take the one with the latest end (`journal.current_uses`). Merging two clones can leave
two different lines for one session and end; readers then take the same one of them whatever their order in the file.

Current state is derived from the journal: which targets exist and since when,
how often each has changed, and every rating summary. Because target IDs come
from addresses, a section keeps its history across edits; a rename gets a new
address, and the Moved entry links the old ID to the new one.

### Frozen and ignored

Patterns over target addresses (`kind:name[#section]`, with `*` wildcards; a pattern names its targets' subsections
too, and `skill:<name>` its files), kept in `agent.json`. Neither is configuration, so neither changes the revision.

- **Frozen** (`AgentConfig.frozen`): part of the configuration, versioned and installed with it, that evolution
  leaves as it is: a reflection may not rate it, a curator's or merger's edits to it are undone. A person may still
  change it.
- **Ignored** (`AgentConfig.ignore`): left out of the configuration. Importing an installation leaves it out
  (`from_installation(…, ignore=)`), installing neither writes nor deletes it, and `agent.ignore_targets(patterns)`
  removes it from a workspace as a recorded change.

### Drift

Edits made to an installation since honed installed it, by hand or by another tool. `agent.sync_installation(
project, harnesses)` imports each harness's copy and commits what differs to the workspace, with its author, so the
next install keeps it.

### Version control

An AgentConfig's workspace is tracked with git. Git and the journal complement
each other:

- **Git** stores the full content of every revision and answers *what the
  files looked like*.
- **The journal** answers *what happened to each target, who did it, and on
  what evidence* — at the level of skills and sections rather than lines.

`agent.init_workspace(path, branch="main", reason="…")` requires a versioned
AgentConfig (so every journal entry's revision reads `version@rev_…`), creates the
workspace, seeds an empty journal with Added entries, and makes the initial git commit.
It returns the workspace's AgentConfig without changing the original object.
If the workspace already exists, its identity and configuration must match;
the returned agent carries its saved journal. Reopening a committed workspace
does not commit pending edits. `agent.to_workspace(path)` only writes files.
An agent read from or initialized in a workspace remembers it (`agent.workspace`)
and the lineage IDs its markers gave (`agent.identities`); `add_reflection`,
`release`, and `to_worktree` act on that repository after checking that nobody
edited its files since the agent was read.

Changes reach the journal through commits. Whoever edits the workspace — a
curator agent, a person, a process — commits each change with **its reason as
the commit message**, ideally one change per commit. **Recording commits** then
walks the commits the journal has not seen yet (first parents only) and compares
each with its parent: every changed target gets its own entry carrying the
commit message as its `reason`, the commit hash, and the target's text before
and after. A commit touching two sections yields two entries with the same
reason; a new heading yields Added (its ID is derived from its address, so
nothing is generated or stored). Uncommitted edits are not recorded. When a
move cannot be determined reliably — typically a section renamed and edited in
the same commit — it is recorded as Removed plus Added, so renames belong in
their own commit.

A section's **change log** is its change entries across moves: what changed,
when, in which commit, and why.

The source of truth for the journal is a git branch. What each step of the
learning cycle may see, and when its entries are committed:

| Step | Sees the journal | Commits to the journal |
| --- | --- | --- |
| Reflection | No — ratings must not be biased by earlier ratings | Rated entries, once reflection finishes |
| Curation | Yes — history and ratings guide changes | Added / Modified / Moved / Removed entries, with the changed content |
| Merging | Yes | Every candidate's Rated entries, plus Added / Modified / Moved / Removed entries for the merger's own commits |

A curator reads the journal **without dropped ratings**, the whole reflections
that contain one, and the recorded uses. This readable view exists only in the
files of its clone, never in a commit: the resulting branch has the complete
journal.

Several **candidates** can be developed in parallel, each by its own pipeline
(reflections, then curation) on a branch from the same base. The **merger**
combines them into one (see Merging).

### Representations

The same AgentConfig has several representations. Conversions between them must be
lossless for configuration content.

| Representation | Purpose |
| --- | --- |
| Model | The in-memory Python object (`AgentConfig`). |
| Workspace | A canonical, editable, git-tracked directory: the agent files **with markers** (`hooks`, `mcp` and `owned_hooks` as `.jsonc`), an `agent.json` manifest (name, version), and `journal.jsonl` with one entry per line (union-merged by git); harness-independent. |
| Installation | The harness-native layout (e.g. `.claude/`, `.codex/`) produced by `install()` and read back by `AgentConfig.from_installation()`. |
| Agent files | The configuration as files, in the same layout as the workspace but **without markers**: `skills/<name>/SKILL.md`, `context/…`, `rules/…`, `hooks.json`, `mcp.json`, `owned_hooks.json`. What a reflector reads and cites, what installation writes from, and what the revision hashes. |
| Revision | `version@rev_…` — the AgentConfig's version (when it has one) and a content hash of the agent files only (no name, journal, ratings, or markers), pinning which configuration a journal entry refers to. Without a version it is just `rev_…`. |
| Evolution report | One HTML file (`honed report`) showing a workspace's history across branches: the evolution graph, each section's versions across a run, every change with its reason, ratings per section and revision, and the files at any revision. Built from the evolution dataset (`resources.evolution`). |
| Evolution graph | The report's view of a workspace's history as the agent's evolution: each change commit a node, candidates as branches from their base, merges joined to the candidates they drew on (from the journal — dashed where git has no edge), releases as tags; bookkeeping commits hidden. Not a plain git commit graph. |

### Session representations

What one method found across a batch of sessions: not to be confused with the representations of an AgentConfig above.

| Concept | What it is |
| --- | --- |
| **Step** (`sessions.analysis.representations.Step`) | One thing the agent did or said, in words every harness shares: `shell`, `read`, `edit`, a loaded skill. Built from normalized events, with each tool call joined to its answer, redacted, and with paths relative to the project. |
| **Step case** (`StepCase`) | One session's main thread (or one thread) as steps, with the labels the caller gave it: its **outcome** (passed, failed or not known) and its **task**. honed never guesses an outcome from a transcript. |
| **Analysis** (`sessions.analysis.Analysis`) | A named method that lists its typed questions with `queries()` and returns an `Answer` from `query()`. |
| **Session representation** (`Representation`) | An analysis built by `create_representation` from sessions or threads. Each method selects the evidence it needs and provides a plot. |
| **Graph representation** (`GraphRepresentation`) | Builds a graph or a collection of graphs from one or more sessions or threads. All four graph methods use recorded evidence and retain source event IDs. |
| **Abstract Execution Graph** (`aeg`) | An execution graph representation that retains every branch, including abandoned paths. Its inferred endings describe the recording. Only an external grade can establish task success. |
| **Weighted patterns** (`weighted`) | Counts adjacent activities within a run and reports both occurrences and the distinct cases containing each sequence. |
| **WorkGraph** (`workgraph`) | One graph per selected session or thread, with separate call, progress and result events and behavioral signals. |
| **Tool progress** (`tool_progress`) | Intermediate output and follow-up calls for a running Codex command. Each record keeps its own source ID. The command's status stays unknown until an exit is recorded. |
| **DecisionTrace** (`decision-trace`) | One graph per selected session or thread that pairs each tool call with its recorded result when available. |
| **Step representation** (`StepRepresentation`) | `global_cot`, `divergent_paths` and `deviance` compare the final branch as steps. They can use external grades and check their predictions with `reliability`. |

### Markers

The workspace shows each target's **lineage ID** on the line that starts it, so
people and curators see which section is which where they edit:

```text
## Limits <!-- res_fd94… -->    section heading
echo hi  # res_0eeb…            code file, first line
  "guard": {  // res_8c1f…      hooks.jsonc / mcp.jsonc entry
```

Reading a workspace strips markers, so the AgentConfig, its revision, its
installations, and every reflector's workspace are free of IDs, and a marker
never changes a line number. **Ratings are not in the files**: they are derived
from the journal and shown by the **outline view** (`agent_outline(agent, scales,
ids=True)`) — in a curator's prompt, and as `RATINGS.md` in a release.

While a workspace is edited, the ID in a marker is what says **which section is
which**: a heading that keeps its marker under a new title is a certain move
(even if its text changed too), a heading without a marker is new, and a marker
that disappears means its section was removed. A marker copied onto a second
heading is an error. A whole Markdown resource has no marker line; its ID and
ratings appear in the outline view. When a curator or merger commits a new
section, `commit_change` writes its marker first (`mark_new_targets`), so the
section's first commit already carries its ID and a later rename is a move.

## Sessions

What an agent did, as recorded by its harness. Sessions are the evidence that
reflection judges an AgentConfig by. They are read from the harness's own
transcripts and never modified.

```mermaid
classDiagram
    direction LR
    Source "1" --> "0..*" Session : records
    Session "1" *-- "1..*" Run : runs
    Run "1" *-- "0..*" Event : events
    Session "1" ..> "0..*" Trajectory : split into
    Trajectory ..> "1..*" Event : prompt + response
    SessionIndex ..> Source : synchronizes
    SessionIndex ..> Session : queries
```

### Source

A configured directory of native transcripts from one harness (`claude`,
`codex`, `antigravity`, `pi`, `opencode`), in its native format or an export
format such as `dataclaw`. A source has a stable ID; everything read from it is
scoped to that ID. Sources are only read.

### Event

One normalized record of agent activity: a message, a tool call, a tool result,
or a metadata record. An event keeps its normalized fields (kind, role, text,
tool, status, …), the raw native record, and a **source reference** — file,
byte offset, and line — so it can always be traced back to the transcript.

### Session

One recorded conversation with an agent, as the harness stored it: its
identity, metadata (title, working directory, start and end), and its events in
recorded order. A session can contain several runs, including delegated work.

A session's ID is its **native ID** — the one its harness assigned and the
transcript carries — so it is the same in every index and stays the same when
log folders move or are renamed; its runs and events derive their IDs from it.
The same session found in a second source is a copy: it is indexed once, from
the source that first had it, and the sync reports the other.

### Run

An execution context within a session: the main agent, or a sub-agent it
delegated to. A run may name a parent run, which forms the delegation tree.

### Trajectory

The activity triggered by one user prompt: the **prompt** (one or more content
blocks of one user message) and the **response** — every event that follows
until the next prompt, a recorded completion or interruption, or the end of the
stream. A session is a sequence of trajectories:

```text
S  = (t0, t1, ..., tk)
ti = (prompt_i, e_i0, e_i1, ..., e_iN)
```

A trajectory records its **boundary**: why it ended (`completed`,
`interrupted`, `next_prompt`, `end_of_stream`, or `stream_boundary`). Only
`completed` and `interrupted` come from the harness; the others say where the
recording stops, not whether the work succeeded. Splitting a session into
trajectories is lossless: events before the first prompt, or outside any
response, are kept as **unassigned events**. A trajectory's ID is the ID of its
first prompt event.

### Session index

The local, queryable copy of sessions (SQLite). **Synchronizing** a source reads
its transcripts incrementally and records their sessions, runs, and events; the
transcripts themselves are never changed. The index answers listing, full-text
search, filtering, and context queries, and it resolves any event back to its
source record.

The index is also where sessions are **kept**: when a transcript disappears
from its source, its indexed events are marked unavailable but stay searchable.
It is therefore a store as well as an index, and `honed` uses one name for it —
session index — rather than two.

### Session view

A session up to and including one trajectory: everything the agent had seen
when that trajectory ended. It must end at a recorded trajectory boundary.

### Export

A session, trajectory, or session view written in a harness's own transcript
format — `claude`, `codex`, `pi`, `opencode`, or `antigravity` — or as canonical
`honed` JSONL. Prompts, replies, thinking, tool calls with their results and
status, system messages, and compaction summaries use the target's native form
where it has one. An export is **strict** by default: anything the target
cannot represent faithfully (thinking without the signature Claude requires,
Codex's encrypted reasoning, …) is refused. A **best-effort** export keeps such
events as clearly labelled text and lists each one, by event ID, in the
export's transformations.

### Session installation

An export written where a harness looks for sessions, so the harness can resume or
fork it — for example a Claude trajectory installed into Codex so a Codex
reflector can fork it. An installed session is a **copy** with its own ID,
derived from the selected events and the target harness: installing the same
selection again finds the earlier copy, which is replaced only on request. In
Codex, each trajectory becomes one turn, so a fork can stop at any trajectory.
Codex, Claude, and Pi load installed files directly; OpenCode needs an import
command; Antigravity cannot load transcripts at all.

### Harness

The agent environment that records sessions and runs an AgentConfig: `claude`,
`codex`, `antigravity`, `pi`, or `opencode`. Sessions can be read from all of
them; installation supports `claude`, `codex`, `antigravity`, and `pi`. A
harness's **layout** is where installed configuration goes in a project.

### Use

A **use** says that a session used a resource target of the configuration it ran
with. It is read from the recorded activity, without a model. A use of a target
is a use of every section inside it. A use of a skill covers its `SKILL.md`, not
the skill's other files. What cannot be worked out from the recording is missed,
never guessed.

### Signal

What showed a use, by name. One target can have several signals in one session.
The built-in signals, found in Claude Code sessions:

| Signal | Sees | Counts as a use of |
| --- | --- | --- |
| `skill` | The harness's skill tool, unless the call failed, or a user typing `/<name>`, when `<name>` is a skill of the configuration | The skill's `SKILL.md` and every section in it |
| `read` | A whole file read with the harness's file-reading tool, unless the call failed. A read with an offset or a limit is missed | The file and every section in it |

A recorded path is resolved from the working folder of its call. It counts only
in the session's project, inside the harness's skills folder or at a context
document the harness reads. The same layout in another project or in the user's
home is not this configuration. A path with `~`, a variable, a substitution or a
glob is missed.

### Detector

What finds the uses of one signal; its name is the signal. A detector is given a
session's **activity** and returns the uses it saw. The activity holds the
events, the tool calls with their results, the harness, the project folder and
the configuration used, if known. A detector reads no files and calls no model.
A **use finder** runs a list of detectors, extends each use to the sections
inside, and combines the signals. The list can leave out built-in detectors and
hold custom ones, but every name in it must be different and not blank.

### Uses of a project's sessions

The uses of a project are found in its indexed Claude Code sessions: those run
in the project or below it that did not run `honed evolve`. A subagent's calls
count as its session's; the turns of an in-session reflection do not. Each
session is matched with the configuration version it used, whatever is
installed now:

1. the revision its latest reflection judged, when the workspace holds it;
2. else the release that was current when the session started, or the
   workspace's first commit before the first release. In a clone of the
   workspace, its `origin`'s releases count too.

A session that started before the workspace's first commit is skipped, and so
is one whose version is unknown. A session that used nothing is kept, with no
uses.

### In code

| Concept | `honed` |
| --- | --- |
| Entry point: add sources, synchronize, list, resolve, get, search | `sessions.Sessions` |
| Session | `sessions.Session` (immutable; events read from a pinned index snapshot) |
| Trajectory, and a session split into them | `sessions.Trajectory`, `sessions.TrajectorySplit` |
| Session view | `sessions.SessionView` (`session.through(trajectory)`) |
| Session index | `sessions.SessionIndex` |
| Records the index stores | `sessions.SessionMetadata`, `Run`, `Event`, `SourceConfig`, `IndexHit` |
| Behavioral patterns | `sessions.scanner` |
| Use; detector; what a detector is given | `sessions.Use`; `sessions.Detector`, `SkillDetector`, `ReadDetector`; `sessions.Activity`, `Call` |
| Uses of a project's sessions | `sessions.find_uses`, `sessions.SessionUses`, `honed s uses`; `sessions.uses.project_of(workspace)` |
| Recorded path → target | `sessions.uses.installed_target(path, cwd, project=…, harness=…, agent=…)` |
| Use finder | `sessions.UseFinder(detectors=…).find(activity)` → lineage ID or target → signals |
| Export to a harness format | `session.export(format)`, `sessions.export_events` (`sessions.export`) |
| Session installation | `session.install(harness)`, `Sessions.install_all`, `honed s install` |
| Harness names; installation layout | `harnesses.Harness`; `resources.HarnessLayout` |
| Command line | `python -m honed sessions …` (`sessions.cli`) |
| Reflection | `reflection.Reflector(harness).reflect(…)` / `.handoff(…)` → `Reflection`; `agent.add_reflection(reflection)` |
| Submit tool | `reflection.Submission(files, schema).serve()` → `ToolEndpoint` |

## Reflection

Judging an AgentConfig's configuration against evidence of how an agent behaved —
like a code review of the agent's files, where the evidence is what the agent did.

```text
output = Reflector(reflection prompt + evidence, configuration, reflection schema)
```

### Reflection

One reflector run that judges one **evaluated configuration** — a single
revision of an AgentConfig, presented as its rating-free agent files — against
**evidence**. Its result is the reflector's **output**, shaped by the reflection
schema, and the **ratings** found in it — each a file reference to the judged
lines and a value on a scale. A reflection only judges; it never changes the
configuration (that is curation). `reflection.to_markdown()` renders the output
as a document: fields as sections, flat lists such as ratings as tables.

The reflector never sees the journal or any rating, so earlier judgments cannot
bias it.

### Reflector

The agent that performs a reflection: a harness, a model, and its settings.
*Reflector* is a role, not a different kind of agent. It reads the evaluated
agent's rating-free files from a workspace of its own with its harness's read-only
tools, cites them by path and line, and hands in its reflection with the submit tool
(see Validation loop) — the one tool honed adds. Codex, Claude, and Pi can
reflect on attached or handed-off evidence. Antigravity cannot reflect yet: it
reads MCP servers only from the user's own configuration, so the submit tool
cannot be connected for one run.

### Sandbox

Where a reflector, curator or merger's harness runs: on this machine (`Host`,
the default), or in a throwaway container (`Docker`), one per turn. In a
container the harness sees its workspace (read-only unless it edits), a home of
its own where its sessions live, and the files honed hands it, at the same paths
as outside; it reaches honed's tools at `host.docker.internal`. Pass
`sandbox=` to `Reflector`, `Curator` or `Merger` (`honed.sandbox`).

### Reflection prompt

The instructions that turn the reflector into a reviewer. They ask it to read the
evidence, inspect the AgentConfig's workspace files, and answer in the shape of the
reflection schema — its analysis fields (for example a root cause or a key
insight) and its ratings, each a `Ref` to lines and a value on a scale.

### Evidence

What the reflector judges the configuration by: a session, or something derived
from it — a trajectory, a session up to a trajectory, a single event, a citation,
or other material the pipeline selects. Evidence reaches the reflector in one of
two ways:

- **Attached** — included in the reflection prompt (for example events or
  citations rendered as text). Any harness can reflect this way.
- **Handed off** — a session, trajectory, or session view is exported to the
  reflector's harness, installed as a copy, and forked: the reflector starts from
  that history and receives the reflection prompt as the next turn. The inherited
  history *is* the evidence.

```text
handoff:  S_R = fork(redact(install(export(S through t, reflector harness)))) + (prompt, reflector's turn)
```

**Redaction** takes secrets and personal paths out of the evidence before the reflector reads it (attached text, or
the installed copy, record by record); what it took out is counted in the reflection's `evidence["redacted"]`.

> **TODO — evidence citations.** Whether a rating should also cite the evidence
> behind it, and in what form — event IDs, a log excerpt, or something else — is
> not decided yet. Until it is, evidence is whatever the prompt attaches or the
> handoff carries, and reflections record only what the schema defines.

### Validation loop

The reflector hands in its reflection through one tool, `submit_reflection`, an
MCP server that honed runs for the length of the reflection and connects to that
run only. The tool's input is the reflection schema. A call validates the whole
reflection — every field, every rating a value of its scale — and, once that
passes, checks that every `Ref` resolves to lines of the agent files. If anything
is wrong the call **fails with the reasons, by location** (`/ratings/1/ref: …`)
and nothing is accepted; the reflector fixes them and submits the complete
reflection again, in its own agentic loop, within a single turn. The last
accepted reflection is the result; a reflector that ends its turn without an
accepted call fails the reflection.

### Committing a reflection

A finished reflection holds its output exactly as the schema declares it, plus
what it judged (revision, time, reflector, evidence); it stores no entries.
`agent.add_reflection(reflection)` commits it to the agent's journal: the agent must be the
judged revision, and each item becomes one Rated entry per target its reference
resolves to (see Reflection schema), stamped with the reflection's ID and the
reflector's harness and model. Entry IDs derive from the reflection, the item's
location, scale, and target, so adding the same reflection again — or a saved
one, `Reflection.load(path, schema)` — records nothing new.

For an agent with a workspace it also **appends** the new entries to its
`journal.jsonl` without reading the file; committing to git stays separate. The journal file is
only ever touched through `Journal.load(path)`, `Journal.append(path, entries)`
and `journal.dump(path)`: reading collapses repeated lines (a replayed append, a
union merge) and skips an unfinished last line, and `dump` rewrites the file at
once. `AgentConfig.from_workspace(path, journal=False)` reads the configuration
only, for appending to a journal of any size.

### Modes and identity

A reflection records **how it was made** (`mode`): `handoff` (a reflector forked a copy of the session),
`in-session` (the session's own agent, through the reflect skill, as a turn of the live session — its history read
from the harness's prompt cache), or `attached` (evidence in the prompt). It records **what it was asked**: the
prompt's `name@version` (from the prompt file's frontmatter, `id:` and `version:`) and `hash` (of the prompt's body,
whitespace-normalized; frontmatter and install stamps are not part of it), the schema's hash, and `asked`, the
fingerprint of both. Two reflections with the same `asked` answered the same question. It also records the
**segment** it judged (`evidence["from_event"]` to `["to_event"]`) and its digest.

### Reflections in the session index

Every reflection is kept in the session index — the same one sessions are indexed in, `$HONED_INDEX` or
`~/.honed/learning.sqlite` — as `Reflection.to_dict()` (`Sessions.add_reflection`). The index is where reflections
live, not a cache of them: they cost model calls, so deleting the index loses them
(`honed sessions query --json 'select:reflection'` exports them). The `reflected` lines of evolution workspaces'
journals — what a team shares — are read as a source too (`Sessions.add_reflections(project)`); a reflection stored
in the index wins over a journal's copy.

An [experiment](#experiment) has an index of its own, filled from each learning run's: when a session has finished,
honed copies it and its reflections there. Inside the run a reflection records only the hash of the content it
judged. If that is the content of the version the run had installed, the copy records the version's full revision
(`version@rev_…`). A reflection on other content, because the agent edited its configuration during the task, is kept
too, marked as such, and never curated from: its citations are of other lines. Importing a session twice adds nothing.

The index joins reflections to the sessions they judge: by the session their evidence
names, or — for an in-session reflection — by its **marker** (`honed-reflect:…`, printed into the transcript by
`honed reflect begin`). Syncing tags the in-session reflection's own turns (`event_tags`, `reflection:<id>`), which
are then left out of the session's events, digests and evidence, and works out its segment: after the previous
in-session reflection of the session (or its start) up to its own turns. **Coverage** is, per session, question and
revision, how far its reflections reach: `full`, or `partial` with the number of events after them (`tail`).

Query them with `honed sessions query`: `reflected:`, `prompt:` (`reflect`, `reflect@1`, `p_…`), `asked:`,
`schema:`, `revision:`, `mode:`, `trigger:`, `reflector:`, `model:`, `coverage:`, and on their ratings `rated:`,
`target:`, `failure:`; `select:reflection` returns reflections. Reflection and rating terms side by side hold for
the same reflection (and one rating of it): `NOT (prompt:reflect@1 revision:1.4.0 coverage:full)` is "no reflection
that is all three".

## Curation

Changing an AgentConfig's configuration in response to what reflections found —
like acting on a code review. One curation is one curator run on a workspace,
starting from a **base commit** `B`: the curator edits the files directly and
commits each change with its reason; the commits after `B` are the candidate,
and recording them extends the journal. Curation only changes configuration —
evaluating, versioning, installing, and merging candidates are separate steps.

```text
candidate = Curator(curation prompt + reflections, workspace at B)
journal  += entries recorded from the commits after B   (Kept entries if there are none)
```

### Curator

The agent that curates: a harness, a model, and its settings — a role, like the
reflector. Unlike the reflector it **edits**: every resource of the AgentConfig
(skills and their files, context documents, rules, workflows, commands, hooks,
MCP servers, extensions, owned hooks), but not `journal.jsonl`, which it may
only read, nor the agent's identity (`agent.json`), which versioning owns. It
works in its own clone of the workspace at `B`, whose markers give every section's
lineage ID; its prompt lists each section's ratings so far by that ID, so it can
weigh them against the text it decides to keep, rewrite, or delete. It edits files but runs no commands; it commits and finishes
through honed's tools (see Curation tools). Codex, Claude, and Pi can curate.

The files of its clone are a **readable view**. `journal.jsonl` lacks the
ratings dropped on the curation's scales, the whole reflections that contain
one, and all recorded uses. A rating whose metadata holds a dropped one's object
is shown without that object. When a scale decays there is no `RATINGS.md` either,
because the last release's may show a rating dropped since. `verifications.jsonl`
lacks the runs on a held-out split, also for a merger. An edit to a file of
the view is discarded and the view restored. The candidate branch keeps the
complete journal and its `RATINGS.md`.

### Curation prompt

The instructions that turn the curator into an editor. They carry the
**reflections** to act on — each one's output as Markdown, then its ratings with
the lineage IDs and current addresses of the sections they landed on — and ask
for minimal, justified edits, with **one commit per change** (a single section or
resource) and **the reason as the commit message**, stated in terms of the
ratings it answers (`reflection_…#/ratings/2`). The reflections must be in the
journal (`agent.add_reflection`) so their ratings can be followed to where their
sections are now.

A rating dropped on every section it landed on is **not shown**, and nothing says
that one was dropped. Its value is taken out of the output, and its whole object
with it when that holds no other rating. A rating that still counts on some of
its sections is shown with only those. The other ratings keep their item IDs. A
reflection whose ratings are all dropped is left out; one that never had any is
shown. A reduced weight shows only in the list of ratings so far, as it counts.
Procedural curators are given the same reflections and items.

After the configuration come the newest 20 **rejections** (`CurationContext.rejections`), when there are any.

### Rejection

A change that was tried and refused: by a benchmark round, because it did not
score better or quotes a case, or by a person who discarded the proposal. It is
one line of the workspace's `rejections.jsonl`, with the change's targets and
reasons, the version it was made from, the verdict, and the scores when a score
decided. Like `verifications.jsonl` it is beside the configuration, not part of
it: recording one does not change the revision. A round's refusals are committed
when it ends, on its proposal if it has one, so `main` still only moves forward.
A curator may read the file, not edit it. Its prompt shows each refused
configuration once, with its last verdict, and leaves out the one in use.

| Concept | Python |
| --- | --- |
| Refusing | `evolution.reject(candidate, reason, score=…)` in a recipe; `evolve.discard(project, reason)` |
| Reading | `honed.resources.rejections.read_rejections(root)`; `rejections_outline(records)` is what a curator is shown |

### Curation tools

The two tools honed connects to the curator's run, as for the reflector's
submit tool:

- **`commit_change(message)`** commits everything edited since the last commit
  as one change and replies with the targets it changed — noting when there are
  several. It refuses an empty message, a workspace that no longer reads back
  (for example a copied marker), and edits to `journal.jsonl` or `agent.json`,
  which it discards.
- **`finish(summary)`** ends the curation; it refuses while edits are
  uncommitted. With nothing committed, the summary is the reason recorded on the
  Kept entries. A curator that never finishes fails the curation.

### Candidate

The workspace at the curator's last commit: a new revision of the same AgentConfig
(same name and version until the pipeline versions it), equal to the base if
nothing changed. It lands in the workspace as branch `curation/<id>` — the
curator's commits plus one commit recording them in the journal — and the
current branch is left as it was, unless the agent is a **worktree**
(`agent.to_worktree(path)`): then the worktree moves forward to the curated
result, so a pipeline's worktree *is* its candidate. Parallel candidates are
combined by merging (see Merging).

### Recording a curation

The commits after `B` are recorded as described under Version control — each
changed target gets an Added, Modified, Moved, or Removed entry with its commit's
message as the reason, and the lineage IDs of **every target that commit
touched** (`touched`), so commits that bundled several changes stand out and a
target's changes can be counted by ID. Knowing `B` is what identifies the
curation's commits.
A curation that changes nothing is recorded too, as a **Kept** entry for each
target its reflections' ratings landed on, with the curator's reason, so "the
curator looked and kept it" differs from "nobody looked". A target whose ratings
were all dropped, and so not shown, gets none. Every entry carries
the curation's ID and the curator's harness and model.

### In code

| Concept | Python |
| --- | --- |
| Curation | `curation.Curator(harness).curate(prompt, reflections, workspace, scales=…)` → `Curation` (`branch`, `commits`, `entries`, `summary`, `candidate()`) |
| Kept | `journal.Kept`; `journal.kept()` |

## Merging

Combining candidates curated in parallel into one. Each pipeline gets its own
worktree of the workspace, branched from the same **base** `B`
(`agent.to_worktree(path)`), runs reflections and curation on it, and so ends in
a candidate; the merger takes them all and produces the **merged candidate**,
checked out in a worktree of its own. Versioning and installing it are separate
steps.

```text
B ─ pipeline 1 (reflections | curation) → candidate 1 ┐
B ─ pipeline 2 (reflections | curation) → candidate 2 ┼→ merger → merged candidate
B ─ pipeline n …                         → candidate n ┘
```

### Merger

The agent that merges — a role, like the reflector and the curator. It decides
the **final shape of every section any candidate changed**, with its best
judgement: a change may be taken as it is, combined with another candidate's,
rewritten, or left out, and the base kept. Like the curator it works in a clone
of the workspace at `B`, edits files directly, and commits through
`commit_change` — **one commit per section, the reason as the message**, naming
the candidates and commits it drew on — and ends with `finish`. honed finds `B`
from the candidates' branches; candidates of different workspaces, or whose
branches do not all meet at one commit (one started from another's result), are
refused.

### Proposals

What the merger decides on, gathered by honed before it starts: every section
changed by at least one candidate, grouped by **lineage ID** — so a section one
candidate renamed still lines up with the others' versions of it — each with:

- its text at `B`;
- every candidate's version of it, with the commit messages (the reasons) that
  produced it;
- the ratings those changes answer.

The merger works through the proposals section by section. A section only one
candidate touched is still the merger's decision; it simply has one proposal.

### Recording a merge

The merged journal is the base journal, plus **every candidate's reflection
entries** (Rated — what all the pipelines learned), plus change entries for the
**merger's own commits** (Added / Modified / Moved / Removed, with its reasons).
The curators' change entries stay on their candidate branches, which are never deleted:
a candidate's branch is its full record, and the merged journal stays short. What a merge
took, combined, or left out is told by the merger's commit messages, not by separate
entries; the [evolution report](guides/report.md) reads each candidate's own ratings and
changes from its branch.

### Versioning

The step after merging: the merged candidate becomes the agent's next **version**.
`agent.release()` bumps the version (patch by default: `0.9.68` → `0.9.69`, or
`part="minor"` / `"major"`, or an explicit `version=`), commits that change to
`agent.json` alone as "Release <name> <version>", and points a new branch
`release/<version>` at the commit. The configuration's content and its markers
are unchanged, so no journal entries are added; the revision changes with the
version. With `include_scales=True`, the release also writes `RATINGS.md`: every
section with its lineage ID and its ratings (of its current text) on every scale
the journal's ratings use. A scale that decays is passed in `scales=`: its ratings
then count with their decayed weight, and dropped ones are left out, without a note.
Every other scale is inferred from the ratings. `honed evolve apply` passes the
scales of the project's installed recipe, or none when that recipe is missing or does
not load. `RATINGS.md` is a view, not configuration: reading the workspace
ignores it, so it changes no revision. With
`push="origin"`, the release branch is pushed to that remote; nothing is ever
pushed otherwise. The branch the agent is on is not otherwise moved: whether a
release becomes `main` or is installed is the pipeline's decision.

### In code

| Concept | Python |
| --- | --- |
| Candidate worktree | `agent.to_worktree(path, branch=…)` → an agent bound to a new worktree on its own branch |
| Merging | `curation.Merger(harness).merge(prompt, [candidate, …], into=…)` → `Merge` (`agent`, `branch`, `base`, `commits`, `entries`, `proposals`, `summary`) |
| Versioning | `agent.release(version=None, part="patch", branch=None, include_scales=False, scales=(), push=None)` → the agent at its new version; `resources.bump_version` |

## Verification

Checking that a candidate's skill does better than before, by running it
([evaluating skills](https://agentskills.io/skill-creation/evaluating-skills); see `docs/guides/verification.md`).

### Verifier

The role that runs a skill's **evals** — test prompts, their input files, and
**assertions** about the result — with the candidate (`with_skill`) and with a
baseline (`old_skill`, or `without_skill`), several **runs** each. Each run
installs one configuration into a fresh project and lets the agent work as its
user would (`Runtime.task`: the project's settings, every tool), in a
**sandbox**, since it runs commands. Unlike the reflector and the curator, it
changes nothing: what it makes is a **benchmark**.

Its runs are **task runs**: one case, one configuration, the agent once, and what
it left (the project, the final answer, the usage, the time, and the setup record
when given). The Verifier grades each one. A task run can also be made without
grading. An ungraded run is not a failed one: it has no pass rate, and what needs
a grading, such as a benchmark's summary, refuses it.

### Grading

Code checks a run's assertions first. An assertion whose deliverable is missing fails. A **script** passes when the
shell command exits with 0. A **contains** or **pattern** assertion is matched against the deliverables. A **grader**
judges the rest and gives each assertion, passed or failed, its **evidence**:

- The agentic grader reads the run's project read-only and hands in through `submit_grading`, which refuses a grading
  that is incomplete or unsupported.
- The procedural grader reads the deliverables as text, and asks a model one cached call per criterion.

### Benchmark

Per configuration, the mean and standard deviation of the pass rate, time and
tokens, and the **delta** between them; plus the assertions to look at again:
ones that pass in every run of both configurations (they do not tell the skill
apart), fail in every run, or pass only sometimes (flaky). Its summary is
committed to the candidate's `verifications.jsonl`, a **verification record**
that names the revision verified and the sandbox it ran in; the report's
**Lineage** places every candidate by it.

### Setup record

What a run was made with. Every learning and test run of an experiment records one. Its **key** is a hash of the
fields that make another setup:

- the configuration's content, without the version label;
- the harness and its version, the model, the reasoning effort and the time limit;
- the text around the task's instructions, the benchmark's source, the split's fingerprint and the runs per task;
- the image and the [run protocol](#run-protocol).

honed's version and the experiment's name are recorded too, but are not part of the key.

Two values stand for a missing one. `null` says that the field does not apply, or is left to a default that another
field pins; it equals only `null`. `"unknown"` says that the field applies, but honed cannot tell its value.

The harness's version is the one it reports inside the sandbox; a scripted or custom runtime's is `"unknown"` unless it
reports one. The image is its local ID: `null` on this machine, `"unknown"` for a sandbox that cannot tell. Without a
model the model is `"unknown"`, and without an effort the effort is `null`.

The task text, the source and the split come from the evals' **provenance**. A [suite](#benchmark-suite) sets it: the
source is `<git>@<commit>`, or a hash of the whole benchmark for one committed with the project, and the fingerprint is
always the whole split's, also when only some of its cases are selected. Other evals, such as a skill's, are known by a
hash of their cases and files, and have no task text and no split.

**Comparing** two records gives the fields that differ, apart from those allowed to (by default the configuration);
none means that the runs are comparable. A field that is `"unknown"` in either record equals nothing, so it is named
as unknown. A run without a record is not comparable: "no setup recorded".

### Run protocol

The number that says how honed prepares and runs a task. It is raised by hand when honed changes that, so runs made
before and after the change have different setups.

### In code

| Concept | Python |
| --- | --- |
| Evals | `verification.Evals.load(path)` → `Evals` (`skill_name`, `evals`: `Eval` with `prompt`, `expected_output`, `files`, `assertions`, `folders`, `variables`, `unsupported`) |
| Verifying | `verification.Verifier(harness, sandbox=…).verify(candidate, evals, into=…, baseline=None, runs=1)` → `Benchmark` (`runs`, `summary(configuration)`, `delta`, `assertions()`) |
| A run | `Runtime.task(project, prompt, env=None)` → `TaskRun` (`answer`, `usage`, `seconds`) |
| Task run | `verification.run_task(evals, case, agent, runtime, into, setup=None)` → `Run` without a grading (`graded`, `setup`, `error`); reading its `grading` raises `Ungraded`, and a usage limit raises `LimitReached` |
| Replay | `verification.replay(benchmark, evals, fix, grader, into=…)` → `Benchmark` of the runs after `fix` against the originals, graded again without running the agent |
| Recording | `verification.record_verification(agent, verification_record(benchmark, …))` → a line of the workspace's `verifications.jsonl`, committed; `Verifier.verify` does it for a workspace's candidate |
| Provenance | `Evals.provenance` → `verification.Provenance` (`task_text`, `source`, `split`); `Evals.with_provenance(provenance)` → the same evals with another |
| Setup record | `verification.setup_record(agent, evals, runtime, runs=…, experiment=None)` → `verification.SetupRecord` (`key`, `to_dict()`, `from_dict(data)`), from `Runtime.version()`, `Sandbox.image_id()` and the evals' provenance; `verification.compare_setups(first, second, allow=("configuration",))` → the fields that differ |
| Run protocol | `verification.RUN_PROTOCOL` |

### Benchmark suite

A benchmark kept in the project's repository (see `docs/guides/benchmarks.md`):
`benchmark.json` pins its **source** (a git repository at one commit, fetched
into a cache, or a committed folder) and its **format**; `split.json` lists
the case ids of each **split**. The loop learns from **dev**; **held-out**
splits (test) are only reported on, once per release, and a **leakage** scan
refuses a configuration that quotes their cases. A **score** is the pooled
rate less a price on tokens (and the all-pass rate, if weighed), and a candidate is promoted only when it beats
the release by a margin.

A **loop** (`honed evolve loop`) runs scored rounds without a person between
them. What it releases and when it stops is the recipe's `loop(rounds)`. As
shipped, that releases only a **confirmed** winner: one that beat the release on dev
and also scores above it on **fresh** cases, drawn from outside every split and
used for one decision only. Their verification is recorded as held out, with the
ids of its cases, so a later draw leaves them out. It stops after a number of
rounds in a row that release nothing. The spending cap, and that an unconfirmed
change is released only when the recipe says so, are honed's own.

Which runs are reflected on, and which reflections are curated from, are the
recipe's to choose too (`choose_runs`, `choose_reflections`).

A recipe is a whole script, or one that names its **base**
(`BASE = "benchmark"`, or another script's path) and defines only what differs.
It runs inside its base; a public name the base lacks, and a step of its graph,
are refused.

A benchmark's **setup** (`benchmark.json`) is what two scores must share to be
compared: the harness, both models, the way of grading, the image and the time
limit. Dev and held-out runs both read it. Runs are kept, and reused, under the
hash of the configuration's content and of the setup record with the grader.

Each call that runs a round adds a line to `.honed/cache/rounds.jsonl`: the
hashes of the recipe's files, honed's version, the outcome and what was spent.

The `lab` format uses LAB's own text: a task's prompt is the system prompt of
LAB's harness (`lab_core/harness/system_prompt.md` in the source), word for
word, then the task's instructions. The text is not part of the configuration.
The project holds `documents/` and an empty `output/`, and the agent finds
their paths in `WORKSPACE_DIR` (the project), `DOCUMENTS_DIR` and `OUTPUT_DIR`.
A source without `lab_core` does not load. A task with a `docs_dir` loads, but
is refused by name when it is selected to run, because honed does not copy the
documents there.

| Concept | Python |
| --- | --- |
| Suite | `benchmark.Suite.load(folder)` → `evals("dev")`, `held_out("test", agent=…)`, `leaks(agent, split)`, `check()` |
| Split | `benchmark.build(cases, by=…, test=…, harder=…, balance=…)` → ids; `benchmark.Split` is `split.json` |
| Score | `benchmark.score(summary, weights)`; `benchmark.decide(candidate, incumbent, weights)` → `Decision` |
| A round | `honed/evolve/recipes/benchmark.py`, run with `honed evolve --recipe` |
| Fresh cases | `suite.fresh(count, agent=…, seed=…)`; `suite.fresh_labels(evals)` records them as used; `suite.unused(agent)` |
| A recipe with a base | `honed.evolve.strategy.load_recipe(path)` |
| Setup of a benchmark | `suite.manifest.setup` → `RunSetup` (`verifier()`, `sandbox()`); `benchmark.prepare(agent, evals, verifier, runs=…)` → `Prepared` (`name` of the runs folder, `setup`) |
| A loop | `evolve.loop(project, recipe=…, rounds=…, budget=… or budget_tokens=…, patience=3)` → `Looped`; the recipe's `loop(rounds)` is given `evolve.Rounds` (iterate; `release()`, `refuse(reason)`), else `evolve.default_loop`; a recipe calls `evolution.spend(usage, what)` and `evolution.confirm(why)` |

### Experiment

Learning and testing of one configuration, in one **experiment folder**. The configuration learns on the tasks of a
[suite](#benchmark-suite)'s dev split, in an order shuffled by the experiment's seed, and is tested on its test
split. Grading is not part of it.

The **settings** are written to `experiment.json` at the first start: the model, the seed, the number of tasks, how
often it evolves, the starting configuration, the image's ID, the time limit, the harness's version, the benchmark's
commit, the splits' fingerprints, the experiment's name (by default the folder's) and honed's version. They do not
change afterwards. An option left out later keeps its stored value. One given with another value is refused and
named, and so is another image, harness version or benchmark. honed's version is only recorded.

An experiment runs its tasks in a sandbox with an image. A runtime whose image or harness version is `"unknown"` is
refused, because its runs could not be compared. So is a harness other than Claude Code, for which the example, its
image and its in-session reflection are made.

One command at a time works on an experiment folder: it holds the folder's lock (`.lock`), and a second one is
refused. A folder inside honed's own repository is refused too, so the benchmark's texts cannot be committed there by
accident.

The folder also holds the project, the runs, the finished steps (`steps.jsonl`), and a session index of its own.
honed uses that index while it works on the experiment, never the user's.

A **learning run** is a [task run](#verifier) in which the agent can reflect. Its project is a new git repository with
the installed version and the reflect skill, and without the evolution workspace, whose journal holds earlier
ratings. The prompt is the task's alone: nothing asks for a reflection. Reflections go to a session index of the
run's own (`HONED_INDEX`), kept in the run's folder. One that was begun and not accepted when the session ends is a
**failed reflection**, also when another one was accepted.

A **group** is the learning runs between two evolutions. Its evolution is a round of `/evolve` on the experiment's
project. It curates from the group's reflections on the installed version, with the packaged curate prompt and one more
instruction: never write a matter's facts, names, figures or wording into the configuration. The change is checked for
text of the test split, then released and installed at once. The group's **outcome** is recorded in
`evolution/group-NN.json` before anything is proposed:

- `candidate`: the version proposed.
- `no change`: the curator's reason, or that there was no reflection to curate from. Then no curator is called.
- `thrown away`: which file quotes which test task. The change stays on its candidate branch and is never released.

A **test run** is a [task run](#verifier) of the first or the last version on a task of the test split, without the
reflect skill. Both versions run each task once, next to each other. A **sample** is the first tasks of the split in an
order shuffled by the experiment's seed, so a larger sample contains a smaller one, and every line printed about it
says that it is a sample. The test is refused before learning is finished, and when the last version has the content
of the first: then nothing was learned. Test runs are kept in `tests/<eval name>/<first|last>/` and listed in
`tests/runs.jsonl`, not in the workspace's `verifications.jsonl`, whose records hold scores.

A finished session is a **test result**, and so is a run that reached its time limit: what it left can be graded. A run
that failed in another way is no result. It is tried again twice; then the test stops and names the task and the
version. A usage, rate or credit limit stops the test at once. Runs already under way finish and are kept. The same
command continues and makes only the missing runs.

Each call asks for a set of tasks: a sample, or else the whole split. It keeps every finished run, so a larger sample
or the whole split after a sample makes only the runs still missing. It prints the number of new runs before it makes
any. When every run of the set exists, it says so and makes none. When a keyed field of the finished runs'
[setup record](#setup-record) differs from the present setup, such as the last version's content or the run protocol,
the call is refused and names the field, so one test never mixes two setups.

| Concept | Python |
| --- | --- |
| Learning run | `experiment.session.run_session(experiment, episode, task, runtime)` → `Session` (`run`, `folder`, `failed`: the markers of failed reflections) |
| Import into the experiment's index | `experiment.session.import_session(experiment, session, used)` → `EpisodeReflection`s (`id`, `trigger`, `revision`, `judged`: `"this"` version or `"other"` content); `experiment.session.curatable(experiment, ids)` → the `Reflection`s among them that judged the installed version |
| A group's evolution | `experiment.evolution.evolve_group(experiment, group, reflections, curator)` → `Outcome` (`kind`, `version`, `reason`, `leaks`); `experiment.evolution.read_outcome(experiment, group)` → the recorded one, or `None` |
| Test runs | `experiment.testing.run_tests(folder, example=…, sample=None, parallel=4)` → `Tested` (`tasks`, `sample`, `made`); `experiment.testing.test_runs(experiment)` → the finished `TestRun`s (`task`, `version`: `"first"` or `"last"`, `folder`, `run`) |
| Experiment | `experiment.settings.open_experiment(folder, example=…, runtime=…, given={}, create=False)` → a context manager giving an `Experiment` (`settings`, `suite`, `project`, `index`, `learning`, `tests`, `steps()`, `finish_step(step)`, `episodes()`) |
| Starting configuration | `experiment.project.starting_configuration(name, suite, example)` → `AgentConfig` |
| First version, installed version | `Experiment.first()`, `Experiment.release()` → `AgentConfig`; after learning, the installed version is the last one |
| Runtime check | `experiment.settings.check_runtime(runtime)`, which raises `ExperimentError` |
| Order of tasks | `experiment.settings.drawn_order(suite, split, seed)` → ids |

### Episode

One task of an [experiment](#experiment)'s learning: a new session that works on it with the installed version, its
import into the experiment's index, and, when its group is complete, the group's evolution. A group is complete after
`evolve_every` episodes (by default 1), or after the last one. The next episode uses the version the evolution
released.

An experiment's own script can choose what a group's evolution curates from: `choose_episodes(episodes, group)` returns
some of the episodes finished so far, or none to wait for a later group, and
`choose_reflections(evolution, reflections)` picks among their reflections, as
in a recipe. The other functions of a recipe are not used, and learning names
them. Only those on the installed version can be curated from. The experiment
keeps a copy of the script and refuses another one, and each evolution's step
records the episodes chosen.

An episode records its task, the version it used, how its session ended, its reflections with their triggers, and the
version made, or why there is none: no reflection, the curator's reason, what a change that was thrown away quotes, or
that its group evolves after a later episode.

A session that failed, reached its time limit or a usage limit, or left a failed reflection is not an episode.
Learning stops there and names the episode and, for a failed reflection, its marker. The same command continues: the
run is **set aside** (its folder `episode-NN` is renamed `episode-NN.aside-K`), and a new session starts the task from
the beginning with the same version. A run that was set aside is kept but never counted, and its reflections are not
imported.

An evolution that failed or reached a usage limit stops learning too, and names the group. The same command runs it
again from the reflections already kept, without a new session. What a stop left in the evolution workspace decides
what comes first:

- **A proposal is open:** learning stops and gives the commands that release it (`honed evolve apply`) or drop it
  (`honed evolve discard`). They work when its release was half made, too. The next call records the version you applied, or that the proposal was
  discarded, and does not curate the group again.
- **No proposal is open, but there are uncommitted changes:** learning stops and gives the `git` commands that remove
  them. The next call goes on from there. It curates the group again only if
  its proposal was neither released nor discarded.
- **The release is made, but not installed:** learning installs it and goes on.

An evolution that is recorded never runs again.

No score is involved: learning grades nothing and needs no judges' keys. After the last episode the configuration is
**frozen**: learning again says that it is finished, gives the counts, and changes nothing.

honed's **own measure** counts the reflections' ratings on the `usefulness` scale: how many are `helpful`, how many
`harmful`, and the difference. Each judgment counts once, however many sections it cites. An episode counts all its
session's reflections; one without a reflection shows `none`, not 0. A version counts every reflection that judged
it, so not those on content the agent had edited during the session; a version no reflection judged is not listed. The
measure is not the benchmark's score.

| Concept | Python |
| --- | --- |
| honed's own measure | `experiment.measure.measure(experiment)` → `Measure` (`episodes`: number, helpful, harmful; `versions`: helpful, harmful by version); `str(…)` gives both tables |
| Learning | `experiment.learn.learn(folder, example=…, model=…, recipe=…)` → `Learned` (`finished`, `episodes`, `versions`: those made, without the first version) |
| Episode | `Experiment.episodes()` → `Episode`s (`number`, `task`, `used`, `result`, `reflections`, `made`, `reason`) |

### Starting configuration

What an [experiment](#experiment) starts from, by name (the setting `seed_config`):

- `lab-parity` (the default): the configuration of the example's project (its `CLAUDE.md`), with the `docx`, `pptx`
  and `xlsx` skills of Harvey's Legal Agent Benchmark (LAB). The skills are read from the benchmark's fetched source
  when the experiment is set up. They are not part of honed's repository.
- `bare`: the configuration of the example's project alone.

At the first start it is checked for text of the test split. If it quotes a test task, the start stops, names the file
and the passage, and writes nothing. Otherwise honed makes the experiment's project: a git repository with the
configuration in an evolution workspace at version 1.0.0, installed for Claude Code without the evolve skill. If that
is stopped, the same command makes the project again.

### First and last version

The **first version** is the configuration before anything is learned: the starting configuration, 1.0.0. The **last
version** is the one installed after the last learning task. The test compares the two.

## Roles

The reflector, curator, merger and grader are **roles**, and each comes in two **kinds** (see
`docs/guides/roles.md`):

- **Agentic:** an agent in a harness, working with its own tools, in a sandbox if given.
- **Procedural:** honed's code, which calls a **model** directly, one request at a time, only where judgement is
  needed, or not at all.

Both kinds hand in the same records, through the same checks, and each record names the kind that made it.

| Concept | Python |
| --- | --- |
| A role | `roles.Role` (`kind`, `describe()`); `BaseReflector`, `BaseCurator`, `BaseMerger`, `verification.BaseGrader` |
| Agentic | `Reflector`, `Curator`, `Merger` (also `Agentic…`), `verification.AgenticGrader(runtime)` |
| Procedural | `reflection.ProceduralReflector(model)`, `curation.ProceduralCurator(procedure)` (`prune_harmful`, `.with_model`), `curation.ProceduralMerger(policy)` (`.with_model`), `verification.ProceduralGrader(model)` |
| A model | `models.AnthropicModel(id, effort=…)`, `models.ScriptedModel(function)`: `complete(prompt, system=, context=, schema=)` → `Completion` (`text`, `usage`) |

## /evolve

Evolving a project's configuration for one harness from that harness's sessions run in it (see
`docs/guides/evolve-skill.md`).

- **Evolve skill**: the skill `honed skills install self-evolve --harness H` installs into H's skills folder:
  `SKILL.md`, the **recipe** `evolve.py` (`propose(evolution)`; `HARNESS` and `RUNTIME` set at install), and its
  prompts in `prompts/`. It is not part of the AgentConfig, which ignores it (`skill:evolve`); it is recorded as agent
  `honed-evolve` and never evolved.
- **Recipe's scales**: the rating scales a round knows, and its report draws. They are the recipe's `SCALES`; without
  it, the scales at the recipe's module level, then the others of its `SCHEMA`. A module-level scale wins over the
  schema's of the same name. Two different module-level scales with one name are an error when either decays. The
  `scales` given to `honed.evolve.run` win over the recipe's; a recipe given as a function has only those.
- **Workspace submodule**: the AgentConfig's workspace is a repository of its own, a git submodule of the project at
  `.honed/workspace` (`main`, `candidate/…`, `merge/…`, `release/…`, `proposal/…`), so each project commit pins the
  workspace commit its installed files came from. A project evolves one harness. (A workspace kept inside another
  repository instead uses a **branch prefix**, git config `honed.<agent>.prefix`, before every branch honed makes.)
- **Runtime**: the harness that runs a round's reflections and curation, and its verification when the recipe has
  `EVALS`.
- **Round**: drift, then the recipe, then a **proposal**: a new version on `proposal/<version>`, not
  installed until it is **applied**. An **amendment** is a person's commit to an open proposal. An
  [experiment](#experiment) applies its round's proposal at once, without a person.
- **Recording uses**: when one of its scales decays, a round indexes the project's sessions after committing drift and
  records the [uses](#journal) of those not recorded yet, as one commit on the workspace's `main`
  (`honed.evolve.round.record_uses`). The candidates branch from that commit, so a discarded proposal does not lose the
  uses. A session without a known version or a recorded end is not recorded. A stopped round that is resumed records
  nothing more; the next round records the sessions since. An estimate, and a round without a decaying scale, record
  nothing. Uses are found only in Claude Code's sessions so far: in a project of another harness the round's log says
  that none are recorded.
- **Sourced reflection**: a reflection made already (in the session by `/reflect`, or by an earlier round, a stopped
  or discarded one included) that a round takes instead of paying again: same revision, and the same question (the
  same prompt text and schema, `evidence["asked"]`, or the same prompt `name@version` and schema).
  One made since the release but before a **hand edit** is **carried**: its citations follow their lines, what it said
  of the sections the edit changed is left out, and `evidence["carried"]` says so. One whose every rated section
  changed is not taken. The session index
  keeps every one of them; `evolution.partition` (`Sessions.partition`) says which sessions they cover, wholly or up
  to a tail of later events.
- **Estimate**: what a round will cost, worked out before it reflects: its sessions' size in tokens of evidence,
  priced by what earlier reflections and curations in the workspace cost (`evolution.estimate`). A **budget** in the
  recipe stops a round estimated over it.
- **Evolution**: what the recipe is given: the round (its release, folder and log), the project's sessions
  (`evolution.sessions(since=…)`) and what reflections cover of them (`evolution.partition`), and candidates of the
  release (`evolution.candidate()`), a stopped round's if it made them.

