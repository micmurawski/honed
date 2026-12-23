# Plan: rating measures, uses, and ratings that decay with use

"Spec" is `.factory/SPEC.md`. Each task names the spec sections it builds; their details apply, except what the task
says is left to a later one. Every task adds its tests, follows the tests named in the spec's Testing table, calls no
model, and leaves the full suite, ruff, mypy and the strict docs build passing. No task edits the changelog or version.

Many tasks depend on each other only because both change `docs/concepts.md` or the same module.

# Milestones

### Milestone 1: a harmful rating decays in a Claude Code project

Someone who runs `/evolve` on a Claude Code project can write `decay={"harmful": Decay(after=3)}` on a scale in the
recipe. The next round finds which sessions used which sections, records that in the journal, and curates without the
ratings that were dropped. The release's `RATINGS.md` agrees. `honed sessions uses WORKSPACE` shows the uses.

It proves the risky parts of the design: uses found from transcripts, one journal line per session, weights computed
when read, and a curator that cannot see a dropped rating while the branch keeps it. It covers stories 9 and 10 (the
curator), and the main path of 6, 8 and 11.

Its limits, which its guide states: only Claude Code sessions; only the skill tool, a typed `/<skill>`, and whole-file
reads with the reading tool; mergers and the report ignore decay. After a round run with `--recipe FILE`, `apply` uses
the installed recipe's scales, so `RATINGS.md` may lack the decayed counts. `rollback` writes `RATINGS.md` without
decay. A round that stopped before decay was turned on is resumed without recording uses, so its curator can still see
ratings that should be dropped. A use it cannot place is missed, never guessed. Sessions whose version is unknown are
not recorded, so milestone 2 can still record them.

### Milestone 2: every kind of use, in every harness that can evolve

Codex, Pi and OpenCode projects get uses too. Line ranges, shell reads, script runs and context documents are
recognised. Recipe authors add their own detectors. `honed sessions uses` gains `--json` and `--record` and works on
an experiment. It covers the rest of stories 6, 7 and 8.

### Milestone 3: decay everywhere ratings are read

Mergers and procedural curators no longer see dropped ratings, `apply` uses the recipe that made the proposal, rounds
stopped before decay was turned on are handled, and the report shows what decayed. It covers stories 10 (mergers), 11
and 12, and the rest of 8.

### Milestone 4: measures and a connected lineage

Scales have named measures, and the report's Lineage view places versions by their ratings, draws releases made
without a merge, and says why a metric places nothing. It covers stories 1 to 5. It needs nothing from milestones 2
and 3.

## decay-rules

A recipe author declares on a rating scale how a rating's weight falls with the uses of its section. Add the decay rule
and let every scale kind take it, as in the spec's "Decay" design section. A categorical and a label scale take one
rule per label; a numeric scale takes one rule for all values. This task only declares and checks rules: nothing
applies them yet.

A rule has exactly one of three forms, and `signals`. `signals=None` means every signal except `context`. A label
scale normalises the labels of its rules as it does its ratings. Update the "Rating scale" entry of the concepts and
add an entry "Decay" that also defines a dropped rating and a decaying scale.

**Acceptance:**
- `Decay(after=3)` weighs 1.0 at 2 uses and 0.0 at 3; `Decay(half_life=10)` weighs 0.5 at 10 uses; `Decay(f)` weighs `f(uses)`.
- Each of these raises an error that names the problem: no form, several forms, a rate not above 0, a function whose result is negative or not finite (at construction with 0 uses, and on a later call), and a rule for a label a categorical scale does not have.
- A scale with decay has the same JSON Schema as the same scale without it, for all three scale kinds.

**Depends on:** none

**Interfaces:**
- Provides, in `honed.resources.ratings` and exported by `honed.resources`: `Decay(function: Callable[[int], float] | None = None, *, after: int | None = None, half_life: float | None = None, signals: Iterable[str] | None = None)`
- Provides: `Decay.weight(uses: int) -> float` and `Decay.counts(signals: Iterable[str]) -> bool` (whether a use with these signals counts)
- Provides: `decay=` on `CategoricalScale` and `LabelScale` (`Mapping[str, Decay] | None`) and on `NumericScale` (`Decay | None`)
- Provides: `RatingScale.decays: bool` and `RatingScale.decay_of(value: RatingValue) -> Decay | None`

**Milestone:** 1

## recorded-uses

The journal keeps which sections each session used, one line per session, as in the spec's "Data model". Add the line
of kind `used`, its place in the journal next to the whole reflections, and reading and writing it.

A session and its end identify a line: recording that pair again adds nothing. When a session has lines with several
ends, readers take the one with the latest end. Two different lines for one session and end are not an error; readers
take the same one of them whatever the order of the file. Everything that loads, dumps or writes a journal keeps the
lines, including writing a workspace over an existing one. Functions that return entries, or entries and reflections,
keep their return values. Update the "Journal" entry of the concepts.

**Acceptance:**
- A recorded line has exactly the fields `kind` (`"used"`), `session`, `revision`, `ended_at` and `uses`, and is read back equal; recording it twice leaves the file unchanged.
- After a second line with a later `ended_at` for the same session, the session has one current line, the later one; for two different lines with the same end, both orders of the file give the same current line.
- Use lines survive `Journal.load` then `Journal.dump`, and `write_workspace(..., overwrite=True)` over a workspace whose journal has them.

**Depends on:** decay-rules

**Interfaces:**
- Provides, in `honed.resources.journal`: `Used` with `kind: Literal["used"]`, `session: str`, `revision: str | None`, `ended_at: datetime`, `uses: dict[str, list[str]]` (lineage ID to sorted signals)
- Provides: `Journal.uses: list[Used]`, `Journal.record_uses(*lines: Used) -> tuple[Used, ...]` (the ones that were new), `Journal.current_uses() -> dict[str, Used]` (session ID to its current line)
- Provides: `load_journal_lines(text: str, *, name: str = "journal.jsonl") -> tuple[list[Entry], list[Reflected], list[Used]]`; `load_journal` and `load_journal_records` keep their results
- Provides: `dump_journal(entries, reflections=(), uses=())`; `Journal.append` also accepts `Used`

**Milestone:** 1

## decayed-summaries

Rating summaries apply a scale's decay. For each rating with a rule, the journal answers how many uses its section had
since and what the rating weighs, as in the spec's "Uses since a rating" and "Weight".

A session counts when it is not the judged one, its current line has the rating's section (by lineage ID) with a signal
of the rule, and it ended after the judged session did. The judged session is the one the rating's reflection names,
and its end is in its own use line. Without a line, or a named session, the rating's own time is used. The policy still
chooses ratings and gives each a weight; decay multiplies it, and a rating with weight 0 is left out before
summarising. Weights are never stored. Lines with `revision: null` are not read specially here; `unknown-version` adds
that. Update the "Rating summary" entry of the concepts: decaying is no longer an example of a policy.

**Acceptance:**
- The worked example holds with `Decay(after=3)` on `harmful`: rated in episode 1, no use in 2 to 4, uses in 5, 6 and 7. The rating counts through episode 6; after episode 7 it is dropped and its section has no summary.
- Sessions A, B, C and D ended in that order last week and a reflection made today judges A: the uses in B, C and D count, 3 in all.
- After a section is edited, only ratings given since the edit count, each with its own uses.

**Depends on:** recorded-uses

**Interfaces:**
- Uses: `RatingScale.decays`, `RatingScale.decay_of`, `Decay.weight`, `Decay.counts`, `Journal.current_uses`, `Journal.reflection`
- Provides: `Decayed(uses: int, weight: float)`, a frozen dataclass in `honed.resources.journal`
- Provides: `Journal.decayed(scale: RatingScale) -> dict[str, Decayed]` (ID of each `Rated` entry on a value with a rule)
- Provides: `Journal.dropped(scales: Iterable[RatingScale]) -> set[str]` (IDs of `Rated` entries whose decay weight is 0, whatever the policy)
- `Journal.summaries(scale, policy)` keeps its signature

**Milestone:** 1

## skill-uses

A use finder says which targets a session used and by which signal. Build it with its first detector, `skill`, for
Claude Code, as in the spec's "Uses" design section.

The finder gives each detector an activity, runs them all, expands what they return to the sections inside, and
combines the signals. A `skill` use covers `SKILL.md` and its sections, not the skill's other files. The detector sees
the skill tool and a typed `/<name>`, only when `<name>` is a skill of the configuration. Claude Code records a typed
command as a `<command-name>` element. Reuse the existing skill recognition; `SkillUsage` and `ShellCommand` keep their
results. The default finder holds the detectors built so far. Add the concepts "Use", "Signal" and "Detector".

**Acceptance:**
- A synthetic Claude Code session that calls the skill tool, and one with a `<command-name>` element, each give `SKILL.md` and every section of it the signal `skill`; a typed name that is not a skill gives nothing.
- A custom detector passed in `UseFinder(detectors=[...])` gives its own signal, and a built-in one left out gives none.
- Two detectors with one name, and a detector with a blank name, are errors.

**Depends on:** decayed-summaries

**Interfaces:**
- Provides, in a new module `honed.sessions.uses`, exported by `honed.sessions`: `Use(target: ResourceTarget, lines: tuple[int, int] | None = None)`; the finder raises `ValueError` for a use with `lines` until `read-lines` maps them
- Provides: `Call(event: Event, result: Event | None, cwd: str | None)` with `failed: bool` (true only when the result is recorded as failed)
- Provides: `Activity(events: tuple[Event, ...], calls: tuple[Call, ...], harness: str, project: Path, agent: AgentConfig | None, ids: Mapping[ResourceTarget, str], resolve: Callable[[str, str | None], ResourceTarget | None])`; `resolve(path, cwd)` maps a recorded path to a target
- Provides: `Detector`, a protocol with `name: str` and `find(activity: Activity) -> Iterable[Use]`; `SkillDetector`
- Provides: `UseFinder(detectors: Iterable[Detector] | None = None)` and `UseFinder.find(activity: Activity) -> dict[str | ResourceTarget, set[str]]` (lineage ID, or the target when it has none, to signals)

**Milestone:** 1

## read-uses

The finder sees whole files read with Claude Code's file-reading tool, with the signal `read`. Add the detector and the
function that maps a recorded path to a target, as in the spec's "Paths" and "Failures".

A path is resolved from the working folder recorded for the call. It must lie in the session's project, inside the
harness's skills folder or at one of its context documents. A path with `~`, a variable, a substitution or a glob is
missed. A read with an offset or a limit gives no use yet; `read-lines` adds it. A read is dropped only when its result
is recorded as failed. The default finder gains the detector.

**Acceptance:**
- A relative and an absolute path to one skill's `SKILL.md` give the same use, of the file and every section in it, with the signal `read`.
- The same layout under another project or in the user's home, `$DIR/SKILL.md`, and a read with an offset or a limit give no use.
- A read whose result failed gives no use; one without a recorded status does.

**Depends on:** skill-uses

**Interfaces:**
- Uses: `Activity`, `Call`, `Use`, `UseFinder`
- Provides: `ReadDetector`, name `read`
- Provides, in `honed.sessions.uses`: `installed_target(path: str, cwd: str | None, *, project: Path, harness: str, agent: AgentConfig | None) -> ResourceTarget | None`, which `Activity.resolve` calls

**Milestone:** 1

## session-uses

Find the uses of every indexed Claude Code session of a project, each with the configuration version it used. This is
the one selection that the command and the round share; see "Which sessions" and "Which version" in the spec.

Take sessions run in the project or below it that did not run `honed evolve`, without limits on age, number or
installed release. Subagents' calls inside a session count as its own; the turns of an in-session reflection do not.
The version is the revision of the session's latest reflection when the workspace holds it, else the release that was
current when the session started, or the workspace's first commit before the first release. Sessions that started before
the workspace's first commit are skipped. Sessions without a known version are left out for now, and so are other
harnesses.

**Acceptance:**
- A session that started between the releases 1.0.1 and 1.0.2 gets the revision and the sections of 1.0.1 while 1.0.2 is installed; one whose latest reflection judged a revision the workspace holds gets that revision.
- A subagent's read counts as its session's; a session that ran `honed evolve`, the turns of an in-session reflection, and a session that started before the workspace existed give nothing.
- A session with no uses is returned with empty `uses`.

**Depends on:** read-uses

**Interfaces:**
- Uses: `UseFinder.find`, `Activity`, `installed_target`
- Provides, in `honed.sessions.uses`: `SessionUses(session: str, harness: str, started_at: str | None, ended_at: str | None, revision: str | None, uses: dict[str, list[str]])`, a frozen dataclass; `uses` maps lineage ID to sorted signals
- Provides: `USE_HARNESSES: tuple[str, ...] = ("claude",)`
- Provides: `find_uses(sessions: Sessions, project: Path, workspace: Path, *, harnesses: Sequence[str] = USE_HARNESSES, finder: UseFinder | None = None) -> list[SessionUses]`, oldest first; it reads the index as it is and does not sync
- Provides, in `honed.resources.git`: `workspace_releases(workspace: Path) -> list[tuple[datetime, str]]` and `release_at`, moved from `honed.evolve.round`, which still exports `releases` and `release_at` with their results unchanged

**Milestone:** 1

## uses-command

A person sees which sections their sessions use with `honed sessions uses WORKSPACE [--project DIR]`, alias `u`. It
shows and never writes.

It prints each session with its start, version and used targets with their signals, then each target with its number of
sessions, at the target's current address. Without `--project` the project is the one the workspace belongs to. It reads
the index as the other `sessions` commands do and does not sync. `--json` and `--record` come later. Update the sessions
guide and the CLI reference, and say there that only Claude Code sessions are examined so far.

**Acceptance:**
- On a workspace with indexed sessions it prints both lists, a renamed section appears at its current address, and the workspace's files and commits are unchanged.
- A workspace that belongs to no project, without `--project`, fails with an error that says to name one.
- With no indexed session for the project it says to run `honed sessions sync`; `honed s u` runs the same command.

**Depends on:** session-uses

**Interfaces:**
- Uses: `find_uses`, `SessionUses`, `Journal.lineages`
- Provides: the command `uses` in the `sessions` group, with the function `project_of(workspace: Path) -> Path | None` in `honed.sessions.uses`

**Milestone:** 1

## curator-files

A curator's clone shows no dropped rating in any file, while the resulting branch keeps the complete journal. Build the
readable view of the spec's "What curators and mergers see" for `Curator.curate`, whose `scales` say what decays.

The clone's `journal.jsonl` lacks dropped ratings, whole reflections that contain one, and all use lines, also when no
scale decays. With a decaying scale the clone has no `RATINGS.md`. No commit contains the view. An agent's edit to
either file is undone to the view, never to the complete journal, and is reported as today. After the run the branch
has the complete journal plus what the run recorded, and its `RATINGS.md` as it was. Update the entries "Version
control" and "Curator" of the concepts.

**Acceptance:**
- With a dropped rating, a scripted curator finds the rating in no file of its working tree, and the resulting branch's journal holds the rating, its reflection and the use lines.
- When the scripted curator edits `journal.jsonl` or creates `RATINGS.md` and commits, the edit is discarded and reported, the file is as in the view again, and no commit of the branch lacks a journal line that its base has.
- Without a decaying scale or use lines, the files in the clone and the commits are what they are today.

**Depends on:** skill-uses

**Interfaces:**
- Uses: `Journal.dropped`, `Journal.uses`, `RatingScale.decays`
- Provides: `Journal.readable(scales: Iterable[RatingScale] = ()) -> Journal`, the journal without what the view leaves out
- Provides: `CurationTools(clone, author, *, email=..., frozen_allowed=False, view: Mapping[str, str | None] | None = None)`; `view` gives the text of each viewed file, or `None` for one that must be absent
- Provides, in `honed.curation.curator`: `readable_files(journal: Journal, scales: Sequence[RatingScale]) -> dict[str, str | None]`, the `view` for a clone, empty when nothing differs

**Milestone:** 1

## curator-prompt

A curator's prompt shows no dropped rating, and no note that one was dropped. Apply the spec's "Reflections in the
prompt" to the reflections and items that every curator is given.

A rating is hidden when it is dropped on every section it landed on; when it still counts on some, only those sections
are shown. Hiding removes the rating's value, and the whole object when it holds no other rating. The remaining ratings
keep their item IDs. A reflection that had ratings and has none left is not shown; one that never had any is. The ratings
list already uses decayed summaries, so a reduced weight is shown as it counts. `Kept` entries are recorded only for
sections whose ratings were shown. Update the entries "Curation prompt" and "Recording a curation" of the concepts, and
the curation guide.

**Acceptance:**
- A reflection with a dropped and a live rating appears with its analysis and the live rating under its original item ID; one whose ratings are all dropped does not appear; the prompt has no trace of a dropped rating's value or reference.
- A rating with weight 0.5 is counted as 0.5 in the ratings list, without a note, and a curation that changes nothing records `Kept` only for sections whose ratings were shown.
- Without a decaying scale the prompt is byte for byte what it is today.

**Depends on:** curator-files

**Interfaces:**
- Uses: `Journal.dropped`
- Provides, in `honed.curation.curator`: `shown(reflections: Sequence[Reflection], items: Sequence[_Item], journal: Journal, scales: Sequence[RatingScale]) -> tuple[list[Reflection], list[_Item]]`; `CurationContext.reflections` and `CurationContext.items` hold its result

**Milestone:** 1

## recipe-scales

A round knows every scale its recipe rates on, whatever it is called, as in the spec's "Recipe contract".

The scales are the recipe's `SCALES`. Without it, they are the scales at the recipe's module level, then those in its
`SCHEMA`; a module-level scale wins over one of the same name in the schema. Scales given to `honed.evolve.run` win
over both. A recipe given as a function has only the ones given. The round's report uses these scales instead of looking
for two fixed names. Load the recipe before anything of the round is recorded, so later tasks can ask whether a scale
decays. Update "/evolve" in the concepts and "Change the recipe" in the evolve guide.

**Acceptance:**
- A recipe with `SCALES` gives exactly those; one without gives its module-level scales and the schema's others, with a decaying module-level `usefulness` in place of the schema's.
- Two different module-level scales with one name are an error that says to set `SCALES` when either decays, and are accepted as today when neither does.
- A round whose recipe has a scale not called `USEFULNESS` writes a report that has that scale's labels and meanings.

**Depends on:** curator-prompt, session-uses

**Interfaces:**
- Uses: `RatingScale.decays`, `ReflectionSchema.scales`
- Provides, in `honed.evolve.round`: `recipe_scales(module: ModuleType) -> list[RatingScale]`
- `honed.evolve.run(project, *, recipe=None, scales=(), estimate_only=False)` keeps its signature

**Milestone:** 1

## round-uses

A round with a decaying scale records which sections the project's sessions used before it curates, as in the spec's
"Recording". It indexes the project's sessions, records those not recorded yet, and commits the lines to the workspace's
`main` after committing drift and before the recipe runs. The candidates branch from that commit. The round's log says
how many sessions it recorded.

Whether to resume a stopped round is decided before recording: as today, when the stored base is the current commit. The
stored base is the commit after recording, and a resumed round records nothing. A session without a recorded end is not
recorded. In a project whose harness has no use detection yet, nothing is recorded and the log says so.
`round-after-decay` handles rounds stopped before decay was turned on. Update "/evolve" in the concepts.

**Acceptance:**
- The first round after a recipe gets a decaying scale commits one use line for each earlier Claude Code session with a known version; the candidate's journal has them, and they are still on `main` after `discard` and after a round without a proposal.
- With the packaged recipe, and with `--estimate` and a decaying scale, the journal has no use line and `main` has no new commit.
- A round with a decaying scale that stopped is resumed with the same round ID and candidates, and records nothing more.

**Depends on:** session-uses, recipe-scales

**Interfaces:**
- Uses: `find_uses`, `recipe_scales`, `RatingScale.decays`, `Journal.record_uses`, `Journal.append`, `commit_journal`
- Provides, in `honed.evolve.round`: `record_uses(sessions: Sessions, project: Path, workspace: Path, harness: str, *, finder: UseFinder | None = None) -> int`, the number of sessions recorded; it appends to the journal and commits on the current branch, or makes no commit when nothing is new

**Milestone:** 1

## decayed-ratings-file

The release's `RATINGS.md` leaves dropped ratings out, without a note. `AgentConfig.release` gains `scales=`: a given
scale that decays is used as given, and every other scale is inferred from the ratings as today.

`honed evolve apply` passes the scales of the project's installed recipe. When that recipe is missing or does not load,
it releases as today. A round run with another recipe file is handled by `proposal-recipe`. Update "Versioning" in the
concepts.

**Acceptance:**
- `release(include_scales=True, scales=[scale])` with a decaying scale writes the decayed counts, and leaves out a section whose ratings are all dropped.
- Without `scales`, or with scales that do not decay, `RATINGS.md` is byte for byte what it is today.
- After a round with the installed recipe and a decaying scale, `apply` writes a `RATINGS.md` with the decayed counts; with an installed recipe that does not load, it releases as today.

**Depends on:** round-uses

**Interfaces:**
- Uses: `recipe_scales`, `load_recipe`, `Journal.summaries`
- Provides: `AgentConfig.release(..., scales: Sequence[RatingScale] = ())`

**Milestone:** 1

## decay-guide

Someone who runs `/evolve` can turn decay on by following the guide, and knows its limits. Prove the whole path with one
test: a Claude Code project, its installed recipe given a decaying scale, synthetic sessions and scripted runtimes.

The evolve guide shows a recipe with a decaying scale and explains the three forms, `signals`, when uses are recorded,
and that recorded sessions are not examined again when detectors change. It says that earlier versions of honed refuse a
journal with use lines, so everyone who shares the workspace needs this version first. The reflections guide links to it.

The guide also lists this version's limits:

- Uses are found only in Claude Code sessions, and sessions whose version is unknown are not recorded.
- Only the skill tool, a typed `/<skill>` and whole-file reads count as uses.
- Mergers and the report ignore decay.
- After a round run with `--recipe FILE`, `apply` uses the installed recipe's scales, so `RATINGS.md` may not have the
  decayed counts.
- `rollback` writes `RATINGS.md` without decay.
- A round that stopped before decay was turned on is resumed without recording uses, so its curator can still see
  ratings that should be dropped. Apart from that round, later rounds record uses as usual.

**Acceptance:**
- In one test, `honed evolve` then `honed evolve apply` run on a project whose recipe is the guide's, with a harmful rating followed by three sessions that use its section: the curator's prompt and clone lack the rating, the released journal holds it, and `RATINGS.md` does not count it.
- The same test with two such sessions shows the rating to the curator and counts it in `RATINGS.md`.
- The strict docs build passes, and a test loads the guide's recipe scale and finds that it decays.

**Depends on:** uses-command, decayed-ratings-file

**Interfaces:**
- Uses: `Decay`, the commands `honed evolve` and `honed evolve apply`

**Milestone:** 1

## read-lines

A ranged read counts only for the sections in its lines. Map the harness's `offset` and `limit` to lines, and lines to
targets, as in the spec's "Lines".

The lines in a transcript are those of the installed file. So a range is mapped on the version's file as the installer
writes it, with the `version` line in a skill's frontmatter and the stamp line, then carried to the agent files. It
covers the innermost targets the lines overlap, as reference resolution does. Check whether Claude Code counts the first
line as 0 or 1. A range in a context document merged into the project's own is missed; a read of the whole document
counts. Update the limits in the evolve guide.

**Acceptance:**
- A ranged Claude Code read of a `SKILL.md` that got an added `version` line gives exactly the sections in those lines, and a range spanning two sections gives both.
- A range in a merged context document gives no use; a whole read of it does.

**Depends on:** none

**Interfaces:**
- Uses: `Use.lines`, `Activity`, `ReadDetector`, `AgentFiles.resolve`
- Provides, in `honed.resources.harness`: `installed_lines(agent: AgentConfig, harness: str, target: ResourceTarget, lines: tuple[int, int]) -> tuple[ResourceTarget, ...]`, empty when they cannot be placed; `UseFinder.find` calls it for a `Use` with `lines`

**Milestone:** 2

## unknown-version

A session whose version is unknown is recorded for the whole files it used. Such a session has no start time, no
reflection on a revision the workspace holds, and no experiment's record.

It is kept, not skipped, with `revision: null`. Its line lists whole files only, found by their paths and the journal's
lineages. Readers count such a use for every section that the journal places in that file. Line ranges give nothing. A
session without a recorded end is shown but not recorded. Update the "Journal" entry of the concepts.

**Acceptance:**
- A session without a start time that read a whole `SKILL.md` gives a line with `revision: null` and only the file's lineage ID, and its use counts for the ratings of every section in the file.
- For the same session a ranged read gives no use.
- A use line with a known revision that lists only a file's ID does not count for the file's sections.

**Depends on:** read-lines

**Interfaces:**
- Uses: `find_uses`, `SessionUses`, `Journal.decayed`
- `SessionUses.revision` may now be `None`

**Milestone:** 2

## shell-read-uses

The finder sees files read in a shell, with the signal `shell-read`: `cat`, `head`, `tail`, `less` and `sed -n A,Bp`.
Extend the existing shell recognition; do not write a second parser, and keep the results of `SkillUsage` and
`ShellCommand`.

`head` without a count reads 10 lines, `tail` counts from the end of the version's file, and `less` reads the file. A
form whose lines cannot be worked out, such as `head -c`, is missed. A failed compound command counts as failed. The
default finder gains the detector.

**Acceptance:**
- `sed -n 144,158p` on a skill's file gives only the sections in those lines; `cat` and `less` give the whole file; `head`, `head -n 20` and `tail -n 5` give the sections in their lines.
- `cat $DIR/SKILL.md`, `cat ~/x`, a glob, `head -c 100` and a failed command give nothing.

**Depends on:** unknown-version

**Interfaces:**
- Uses: `Use.lines`, `Activity.calls`, `Activity.resolve`
- Provides: `ShellReadDetector`, name `shell-read`

**Milestone:** 2

## grep-uses

The finder counts the lines that `grep -n` printed as read, with the signal `shell-read`. It uses the line numbers in the
result, with a file name before them when there are several files. `grep` without `-n` is missed, and so are the harness's
own search tools.

**Acceptance:**
- `grep -n` on one file, and on two files, gives only the sections that hold printed lines.
- `grep` without `-n`, a `grep -n` that printed nothing, and Claude Code's `Grep` tool give nothing.

**Depends on:** shell-read-uses

**Interfaces:**
- Uses: `ShellReadDetector`, `Call.result`

**Milestone:** 2

## run-uses

The finder sees shell commands that run a file of a skill, with the signal `run`. The use is of that file, whatever the
command's status. The default finder gains the detector.

**Acceptance:**
- `bash .claude/skills/<name>/scripts/check.sh` gives that file the signal `run` when it succeeded and when it failed.
- A script outside the skills folder, and one named through a variable, give nothing.

**Depends on:** grep-uses

**Interfaces:**
- Provides: `RunDetector`, name `run`

**Milestone:** 2

## context-uses

Every session uses the context documents its harness reads, with the signal `context`. Those are the harness's
`context_files` that the configuration has, with all their sections. The default finder now holds all five detectors.
Update the limits in the evolve guide.

**Acceptance:**
- A Claude Code session gives `CLAUDE.md` and its sections the signal `context`, and never `AGENTS.md`.
- With `Decay(after=1)`, a later session that only had `CLAUDE.md` in context drops none of its ratings, and does with `signals={"context"}`.

**Depends on:** run-uses

**Interfaces:**
- Provides: `ContextDetector`, name `context`

**Milestone:** 2

## codex-uses

Uses are found in Codex sessions: its tool names and arguments, its commands wrapped in `functions.exec`, its skills
folder and `AGENTS.md`. The unknown status of a wrapped command counts as not failed. A subagent's session, which Codex
stores separately, is folded into the session that started it, and the end is the latest of them.

**Acceptance:**
- A synthetic Codex transcript read through its adapter and the index, which reads a skill directly and in a wrapped command, gives the expected uses.
- A separately stored subagent session gives no line of its own; its uses and its later end are in its parent's.
- A round with a decaying scale in a Codex project records its sessions.

**Depends on:** context-uses

**Interfaces:**
- `USE_HARNESSES` becomes `("claude", "codex")`; `find_uses` folds sessions by `parent_session_id`

**Milestone:** 2

## pi-opencode-uses

Uses are found in Pi and OpenCode sessions, with each one's tool names, arguments, skills folder and context document.
Check for each whether a ranged read counts its first line as 0 or 1.

`honed sessions uses` examines the harnesses that the configuration is installed for in the project, and all four when
the install record names none. The runtime reference gains what each harness supports, and says that Antigravity is left
out because it cannot evolve. Remove the harness limit from the evolve and sessions guides.

**Acceptance:**
- For Pi and for OpenCode, a synthetic transcript read through its adapter and the index, with a whole read and a ranged read of a skill, gives the expected uses.
- The command examines only the installed harness when the install record names one, and all four when it names none.

**Depends on:** codex-uses

**Interfaces:**
- `USE_HARNESSES` becomes `("claude", "codex", "pi", "opencode")`
- Uses: `installed_agents`

**Milestone:** 2

## recipe-finder

A recipe author adds, replaces or removes detectors with the recipe's `USE_FINDER`, used instead of the default finder.
`honed.evolve.run` gains `use_finder=` for a recipe given as a function. `honed sessions uses` uses the installed
recipe's finder when the workspace is the project's own, and the built-in detectors otherwise. The evolve guide shows a
custom detector.

**Acceptance:**
- A round whose recipe adds a detector and removes `run` records the custom signal and never `run`.
- The command shows the custom signal on the project's own workspace, and not on another workspace given with `--project`.

**Depends on:** pi-opencode-uses

**Interfaces:**
- Uses: `record_uses(..., finder=)`, `find_uses(..., finder=)`
- Provides: `honed.evolve.run(..., use_finder: UseFinder | None = None)`

**Milestone:** 2

## uses-json

`honed sessions uses --json` prints the same as one JSON object, for scripts. Update the CLI reference.

**Acceptance:**
- The object has `project`; `sessions`, each with `session`, `harness`, `started_at`, `ended_at`, `revision` and `uses` (`id`, `target`, `signals`); and `sections`, each with `id`, `target` and `sessions`.
- The workspace is unchanged.

**Depends on:** recipe-finder

**Interfaces:**
- Uses: `find_uses`, `SessionUses`

**Milestone:** 2

## uses-record

`honed sessions uses --record` also writes the uses to the journal, for pipelines without `/evolve`. It commits the new
lines to the workspace's current branch. It takes the project's evolve lock, and is refused while a proposal is open or
with uncommitted edits. Update the CLI reference and the sessions guide, which repeats that earlier versions of honed
refuse such a journal.

**Acceptance:**
- Run twice, the second run leaves the journal file and the commits unchanged; a session that went on in between gets one more line and counts once.
- It fails, changing nothing, while a proposal is open, with uncommitted edits, and while another `honed evolve` holds the lock.

**Depends on:** uses-json

**Interfaces:**
- Uses: `record_uses` in `honed.evolve.round`

**Milestone:** 2

## experiment-uses

`honed sessions uses` works on an experiment's workspace. It reads the experiment's own index unless `--index` is given,
takes the sessions from the episodes' own project folders, and each episode's version from the experiment's steps when no
reflection gives it. Experiments never record uses by themselves.

**Acceptance:**
- On a scripted experiment with two versions, the command shows each episode's session with the version the experiment recorded for it.
- With `--index` it reads that index; after a learning run the workspace's journal has no use line.

**Depends on:** uses-record

**Interfaces:**
- Uses: `Experiment.index`, `Experiment.steps`, `Experiment.episodes`
- Provides: `find_uses(..., versions: Mapping[str, str] | None = None)`, session ID to revision, asked after the reflections

**Milestone:** 2

## merger-files

A merger's clone shows no dropped rating in any file. `Merger.merge` gains `scales=()`, used only to leave out dropped
ratings, and gives its clone the same readable view as a curator's. The merged journal also carries the use lines that
only a candidate has. `scales` is no longer stored on the entries. Update the entries "Merger" and "Recording a merge" of
the concepts.

**Acceptance:**
- With a dropped rating, a scripted merger finds it in no file of its working tree, an edit to `journal.jsonl` is undone to the view, and the merged branch's journal holds the rating.
- A use line that only one candidate has is in the merged journal.
- Without a decaying scale or use lines, the files are what they are today.

**Depends on:** none

**Interfaces:**
- Uses: `readable_files`, `CurationTools(view=)`, `Journal.uses`
- Provides: `BaseMerger.merge(prompt, candidates, *, into=None, scales: RatingScale | Sequence[RatingScale] = (), **extra)`

**Milestone:** 3

## merger-prompt

The ratings a merger is shown with each proposal leave out the dropped ones, in the prompt and in the context that a
procedural merger gets. The benchmark recipe passes its merger the same scales as its curators, and the merging guide
shows `scales=` in both calls. Update "Proposals" in the concepts.

**Acceptance:**
- A dropped rating is in neither the merger's prompt nor its context's proposals, and the merged branch's journal holds it.
- In a scripted round of the benchmark recipe with several winning candidates, the merger gets the same scales as the curators.
- Without a decaying scale the prompt is byte for byte what it is today.

**Depends on:** merger-files

**Interfaces:**
- Uses: `Journal.dropped`, `BaseMerger.merge(scales=)`

**Milestone:** 3

## procedural-view

A procedural curator or merger is given no dropped rating through its context's agent, and `prune_harmful` counts each
rating with its weight.

**Acceptance:**
- With a dropped rating, the journal of the agent in a procedural curator's context does not hold it, and the resulting branch's journal does.
- `prune_harmful(min_harmful=2)` keeps a section with two harmful ratings of weight 0.5, and deletes one with two of weight 1.

**Depends on:** merger-prompt

**Interfaces:**
- Uses: `Journal.readable`, `Journal.decayed`, `CurationContext`, `MergeContext`

**Milestone:** 3

## decay-policies

Decay works with every rating policy, and with sessions and sections that change later. Prove the remaining cases of the
spec's "Uses since a rating" and "Weight", and repair what does not hold.

**Acceptance:**
- With `including_subsections(since_last_modification)` each rolled-up rating keeps the uses of its own section, and a policy that weighs 0.5 with a decay weight of 0.5 counts 0.25.
- When the judged session is resumed and recorded with a later end, sessions that ended before that end no longer count.
- A section renamed after its uses were recorded keeps them.

**Depends on:** procedural-view

**Interfaces:**
- Uses: `Journal.summaries`, `Journal.decayed`

**Milestone:** 3

## round-after-decay

A round that stopped before its uses were recorded is not resumed once a scale decays. The state kept for a stopped
round says whether uses were recorded for it; a round whose recording found nothing new counts as recorded, and a state
without the field does not. Such a round is replaced by a new one that records uses first and reuses the stopped round's
reflections.

When `main` has commits its remote lacks and has also fallen behind, the error says to merge `origin/main`.

Remove the limit on rounds stopped before decay was turned on from the evolve guide.

**Acceptance:**
- After a round without decay stopped, and after an `--estimate` run that raised an error, a run with a decaying scale starts a new round and records uses before any curator runs, also when there was nothing new to commit.
- A stopped round is resumed as today when no scale decays, also from a state written by an earlier honed.
- With `main` both ahead of and behind its remote, the error names `origin/main` and says to merge it.

**Depends on:** decay-policies

**Interfaces:**
- Provides: the field `uses: bool` in the round's state

**Milestone:** 3

## proposal-recipe

`honed evolve apply` uses the scales of the recipe that made the proposal, also when the round ran with
`--recipe FILE`. When a round opens a proposal it keeps the proposal's version, the recipe's path and whether its scales
decay, in the project's local cache. `discard` removes the record. Without a record the installed recipe is used. Remove
the limit on `apply` after `--recipe FILE` from the evolve guide.

**Acceptance:**
- After a round with `--recipe FILE` whose scale decays, and after an amendment, `apply` writes a `RATINGS.md` with the decayed counts.
- `discard` removes the record, and a proposal without one is applied with the installed recipe's scales.

**Depends on:** round-after-decay

**Interfaces:**
- Uses: `AgentConfig.release(scales=)`, `recipe_scales`
- Provides: `.honed/cache/proposal.json` with `version`, `recipe` (a path, or `null` for a function) and `decays`

**Milestone:** 3

## recipe-gone

`apply` never releases undecayed ratings by mistake when the proposal's recipe cannot be loaded. When its scales did not
decay, it releases as today. When they did, it stops before changing anything and names the file to restore. For a recipe
given as a function, `honed.evolve.apply` gains `scales=` and asks for it when the scales decayed. `rollback` uses the
installed recipe's scales, or releases as today when that recipe does not load. In the evolve guide, say what `apply`
does when the recipe is gone, and remove the limit on `rollback`.

**Acceptance:**
- With a decaying recipe file deleted, `apply` fails naming the file and leaves branches, files and installation unchanged; with one that did not decay, it releases.
- For a function recipe whose scales decay, `apply()` fails and asks for `scales=`, and `apply(scales=...)` writes the decayed counts.
- `rollback` writes decayed counts with the installed recipe, and works when that recipe does not load.

**Depends on:** proposal-recipe

**Interfaces:**
- Provides: `honed.evolve.apply(project=".", *, push=None, scales: Sequence[RatingScale] = ())`

**Milestone:** 3

## decay-dataset

The evolution dataset gives each rating on a value with a decay rule its `weight` and `uses`, computed from the use
lines of every branch it reads. It also says whether to show the "undecayed" note: uses are recorded and no scales were
given. Counts stay full.

**Acceptance:**
- With a decaying scale, a rating has the weight and uses the journal gives it, a dropped one weight 0, and the counts per revision are those without decay.
- The note is on without scales and with recorded uses, and off with scales or without recorded uses.

**Depends on:** recipe-gone

**Interfaces:**
- Uses: `Journal.decayed`, `load_journal_lines`
- Provides, in the dataset: `weight: float` and `uses: int` on such ratings; top-level `undecayed: bool`

**Milestone:** 3

## report-decay

The report shows what decayed. The Ratings view and a section's history draw a decayed rating faded, with its weight and
number of uses as text. A dropped one says that it no longer counts. Charts and counts stay full. The page shows the
"undecayed" note when the dataset asks for it. Update "Evolution report" in the concepts and the report guide.

**Acceptance:**
- In the Node test, a rating with weight 0.5 and one with weight 0 are faded with their weight and uses, the second says that it no longer counts, and one without a rule is drawn as today.
- The note appears exactly when `undecayed` is true.

**Depends on:** decay-dataset

**Interfaces:**
- Uses: the dataset's `weight`, `uses` and `undecayed`

**Milestone:** 3

## report-recipe

`honed report WORKSPACE --recipe FILE` uses a recipe's scales. It loads the recipe, which runs its Python code. Update
the CLI reference and the report guide, and remove the milestone-1 limits on mergers and the report from the evolve
guide.

**Acceptance:**
- With `--recipe` naming a recipe with a decaying scale, the report's ratings have weights and there is no note; without it, on a workspace with recorded uses, they have none and the note is there.
- A file that is no recipe fails with an error that names it.

**Depends on:** report-decay

**Interfaces:**
- Uses: `load_recipe`, `recipe_scales`, `write_report(scales=)`

**Milestone:** 3

## scale-measures

A rating scale names the numbers that can be computed from its summaries, as in the spec's "Measures" design section.
Add the measure and the built-in ones: a count per label, `net` for a categorical scale with label positions, and `mean`
and `count` for a numeric scale. A count of a label below zero is better when lower; every other is better when higher.
Add the concept "Measure" and update "Rating scale".

**Acceptance:**
- Harmful × 1, neutral × 2 and helpful × 3 on the values −1, 0, +1 give `net` 2 and the counts 1, 2 and 3; an unordered categorical scale and a label scale have counts only.
- A numeric scale without ratings gives `None` for `mean`.
- `higher_is_better` is false for the count of `harmful`, and true for `net` and the count of `helpful`.

**Depends on:** none

**Interfaces:**
- Provides, exported by `honed.resources`: `Measure(label: str, value: Callable[[Summary], float | None], higher_is_better: bool = True)`
- Provides: `RatingScale.measures(labels: Iterable[str] = ()) -> dict[str, Measure]`

**Milestone:** 4

## custom-measures

A recipe author gives a scale their own measures with `measures=`, on every scale kind. One with a built-in's name
replaces it. A measure that raises, or returns something that is neither a finite number nor `None`, gives no value and a
warning that names the scale and the measure. The reflections guide shows `share` as the example; it returns `None` when
nothing was counted.

**Acceptance:**
- `share` appears next to the built-in measures, and a custom `net` replaces the built-in one.
- One that returns −3 gives −3, and one that returns `None` gives no value; one that raises or returns infinity gives no value and the warning.
- The scale's JSON Schema is unchanged.

**Depends on:** scale-measures

**Interfaces:**
- Provides: `measures: Mapping[str, Measure] | None = None` on the three scales
- Provides: `RatingScale.measured(summary: Summary, labels: Iterable[str] = ()) -> dict[str, float | None]`, which applies the rule for failing measures

**Milestone:** 4

## inferred-values

Scales inferred from ratings alone have fixed values, matched without regard to case: `harmful`, `bad`, `negative` and
`wrong` are −1; `neutral`, `mixed` and `unclear` are 0; `helpful`, `good` and `positive` are +1. Only inferred scales may
have labels that share a value. With a label outside the list the scale is unordered, as today. This holds for the report
without scales too. The dataset test that expects `harmful` at 0.0 is updated to the new value.

**Acceptance:**
- With only `harmful` and `helpful` ratings `net` is helpful − harmful, and stays the same when a `neutral` one is added.
- Ratings with both `harmful` and `bad` load and render, both at −1, in the dataset and in `RATINGS.md`.
- A declared scale with `values` that do not rise with the labels is refused as today.

**Depends on:** custom-measures

**Interfaces:**
- `scales_from_ratings(ratings)` keeps its signature; the dataset uses the same inference

**Milestone:** 4

## measures-dataset

The evolution dataset gives each scale its measures and each revision its rating counts and measure values. They cover
every rating given to the same content, whatever the version label. A reflection item counts once per scale, however many
sections it cites. Decay is not applied. Values are computed in Python. The dataset test that expects no measures is
updated.

**Acceptance:**
- On a workspace with two rated releases, each revision has the expected `counts` and `measures`, and a candidate has the same values as the release with its content.
- An item that cites two sections counts once.
- A scale with decay gives the same values as one without.

**Depends on:** inferred-values

**Interfaces:**
- Uses: `RatingScale.measures`, `RatingScale.measured`
- Provides, in the dataset: `scales[].measures`, a list of `name`, `label` and `higher_is_better`; `revisions[].ratings`, scale to `{"counts": {...}, "measures": {name: value or null}}`

**Milestone:** 4

## release-sources

The evolution graph knows which candidate a release was made from when it has no merge. The source is the closest
candidate or merge that the release contains and the release before it does not. A candidate that changed nothing is never
a source, and neither is an older merge. A released candidate no longer counts as never merged, also in the Evolution
graph view. A release from neither, such as a rollback, is as today. Update "Evolution graph" in the concepts.

**Acceptance:**
- For versions 1.0.0, 1.0.1 and 1.0.2 made from candidates, each later release names its candidate and that candidate its release, and the graph view does not call it never merged.
- A discarded candidate, one that changed nothing, and a rollback have no such link.
- A workspace whose releases come from merges gives the same graph as today.

**Depends on:** measures-dataset

**Interfaces:**
- Provides, in the dataset's graph: `releases[].candidate` (branch or `null`) and `candidates[].release` (`{"branch", "version", "commit"}` or `null`)

**Milestone:** 4

## connected-lineage

The Lineage view draws consecutive versions as one connected line. A candidate and the release made from it are two
joined nodes, and the next round starts from the release's node. A round's base with the same content as the release, as
after recording uses, is the release's node. A base after a hand edit is a node of its own, joined to the release. Update
"Evolution report" in the concepts and the report guide.

**Acceptance:**
- A scripted experiment, and a default `/evolve` workspace, with versions 1.0.0, 1.0.1 and 1.0.2 draw all three, connected in order; a discarded candidate shows as never merged.
- With use lines committed to `main` between two rounds the line is still connected, and a hand edit between them adds one node joined to the release.
- A workspace whose releases come from merges is drawn as before.

**Depends on:** release-sources

**Interfaces:**
- Uses: `releases[].candidate`, `candidates[].release`
- Provides, in the dataset's graph: `runs[].base_release`, the branch of the release whose content the base has or was edited from, or `null`, and `runs[].base_edited: bool`

**Milestone:** 4

## rating-metric

The Lineage view places nodes by a measure of their ratings. The metric **rating** comes after the verification metrics.
It has a measure picker, and a scale picker when there are several scales, and starts at `net` where the scale has it. The
axis and the best line follow the measure's direction. Nodes without a value go to a band named "not rated", and the
checkbox that hides them follows the chosen metric. Update the report guide.

**Acceptance:**
- In the Node test, two rated releases stand at their `net`, a candidate with a release's content at the same value, and an unrated one in the band "not rated".
- For a measure that is better when lower, the lowest value is on top and on the best line.
- The scale picker appears only with several scales, and hiding nodes without a value hides the unrated ones.

**Depends on:** connected-lineage

**Interfaces:**
- Uses: `scales[].measures`, `revisions[].ratings`
- Provides, in the page: each metric has `label`, `needs` (what it needs, as text), `band` and a value function that returns a number or `null`

**Milestone:** 4

## curation-tokens

The Lineage view places nodes by the tokens of the curations or merges that made them, fewer on top. The dataset gives
each candidate and merge the IDs of what made it, found by the entries recorded on its branch, not by revision. A node's
tokens are the sum, each run counted once. A release has the tokens of what it was made from. The band is named
"no tokens recorded". Update the report guide.

**Acceptance:**
- A node made by a curation of several commits stands at that curation's tokens, once, and its release at the same value.
- A node whose curation reported no tokens is in the band "no tokens recorded".

**Depends on:** rating-metric

**Interfaces:**
- Provides, in the dataset's graph: `made_by`, a list of curation or merge IDs, on each candidate and merge; they match `usage[].id`

**Milestone:** 4

## metric-states

The Lineage view says why a metric places nothing. A metric without a value for any node is disabled, with what it needs
as its title. When the chosen metric places no shown node, a message replaces the plot and says what it needs. The view
opens on the first metric that has values, verification metrics first. A missing field, and tokens or seconds of 0, are no
value. The page test that places nodes by runs of 0 tokens gets a run with real tokens and keeps its assertions. Update
the report guide.

**Acceptance:**
- With ratings and no verifications the rating metric is chosen and the verification metrics are disabled, with what they need as their title.
- With neither, the message replaces the plot and says what the metric needs.
- A verification with 0 tokens and 0 seconds places no node by tokens or time.

**Depends on:** curation-tokens

**Interfaces:**
- Uses: each metric's `needs`, `band` and value function in the page

**Milestone:** 4

## design-status

The design document says what was built. Mark "Design: rating measures and decay" as built and correct it where the
requirements differ, as listed in the requirements' "Changes from the design". Check the concepts against the spec's
"Concepts" table and complete any entry an earlier task missed.

**Acceptance:**
- The document's status says that it is built, and it no longer describes `decaying(...)`, a `Used` entry per target, or a built-in `share` as the design.
- `docs/concepts.md` has every entry of the spec's "Concepts" table, and the strict docs build passes.

**Depends on:** metric-states

**Milestone:** 4
