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
