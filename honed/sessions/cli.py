"""``sessions`` commands: register transcript sources, synchronize, find, and render sessions."""

from __future__ import annotations

import functools
import json
import os
import sys
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import click

from honed.harnesses import HARNESSES, Harness
from honed.utils import AliasedGroup

from .analysis.export import export_workgraphs
from .analysis.representation import CATALOG, METHODS, GraphRepresentation, create_representation
from .analysis.weighted_patterns import WeightedPatternView, export_weighted_pattern_view
from .events import UnsupportedConversion
from .export import FORMATS
from .install import INSTALLABLE, InstalledSession
from .session import EventSequence, Session
from .sessions import DEFAULT_INDEX, Sessions, default_index
from .threads import expand_threads

if TYPE_CHECKING:
    from honed.resources import AgentConfig


def _errors(command: Callable[..., None]) -> Callable[..., None]:
    """Report expected failures (unknown references, bad input, unreadable files) as CLI errors."""

    @functools.wraps(command)
    def wrapper(*args: Any, **kwargs: Any) -> None:
        try:
            return command(*args, **kwargs)
        except (ValueError, LookupError, OSError) as exc:
            raise click.ClickException(str(exc).strip("'")) from exc

    return wrapper


def _one_line(text: str | None, width: int) -> str:
    text = " ".join((text or "").split())
    return text if len(text) <= width else text[: width - 1] + "…"


@click.group(name="sessions", cls=AliasedGroup, aliases=["s"])
@click.option(
    "--index", type=click.Path(path_type=Path), default=default_index, show_default="$HONED_INDEX, else "
    f"{DEFAULT_INDEX}", help="Session index file: where sessions and their reflections are kept."
)
@click.pass_context
def sessions(ctx: click.Context, index: Path) -> None:
    """Collect agent transcripts into a session index, then find and render sessions."""
    ctx.obj = index


@sessions.command("sync", aliases=["sy"])
@click.argument("paths", nargs=-1, type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--harness", type=click.Choice(HARNESSES), help="With PATHS: skip detection and use this harness.")
@click.option("--format", "source_format", type=click.Choice(["native", "dataclaw"]), default="native",
              show_default=True, help="With PATHS: native transcripts, or collector batches.")  # fmt: skip
@click.option("--source-id", multiple=True, help="With one PATH: its stable ID (default: harness, format and root). "
              "Without PATHS: sync only these sources.")  # fmt: skip
@click.pass_obj
@_errors
def sync_command(index: Path, paths: tuple[Path, ...], harness: Harness | None,
                 source_format: Literal["native", "dataclaw"], source_id: tuple[str, ...]) -> None:  # fmt: skip
    """Read new and changed transcripts into the index; PATHS are registered as sources first.

    \b
    Without PATHS every registered source is read (or those --source-id names). The report lists every registered
    source, then what was read.
    \b
      honed sessions sync ~/.claude/projects ~/.codex/sessions     # register (once) and read
      honed sessions sync                                          # read what changed since
      honed sessions sync batches/2026-11 --format dataclaw --source-id lab
    """
    if paths and len(source_id) > 1:
        raise click.UsageError("--source-id names one source when PATHS are given")
    if paths and len(paths) > 1 and source_id:
        raise click.UsageError("--source-id applies to a single path")
    with Sessions(index) as store:
        chosen = list(source_id) or None
        if paths:
            chosen = [store.add(path, harness=harness, format=source_format, source_id=source_id[0] if source_id
                                else None, sync=False).id for path in paths]  # fmt: skip
        report = store.sync(source_ids=chosen)
        sources = [{"id": s.id, "harness": s.harness, "format": s.format, "root": str(s.root)}
                   for s in store.sources()]  # fmt: skip
    click.echo(json.dumps({"sources": sources, **report.model_dump(mode="json")}, ensure_ascii=False, indent=2))


@sessions.command("trajectories", aliases=["t"])
@click.argument("session", required=False)
@click.pass_obj
@_errors
def trajectories_command(index: Path, session: str | None) -> None:
    """List the trajectories of SESSION (any ID, native ID, run ID or unique prefix; default: latest)."""
    with Sessions(index) as store:
        selected = store.get(session)
        split = selected.trajectories
        click.echo(
            f"{selected.metadata.native_id}: {len(split)} trajectories, "
            f"{len(split.unassigned_events)} unassigned events"
        )
        for number, trajectory in enumerate(split):
            click.echo(
                f"{number:>3}  {trajectory.boundary:<15} {len(trajectory.events):>5} events  "
                f"{_one_line(trajectory.prompt_text, 70)}"
            )


@sessions.command(
    "query", aliases=["q"], context_settings={"ignore_unknown_options": True, "help_option_names": ["--help"]}
)
@click.argument("words", nargs=-1)
@click.option("--limit", type=click.IntRange(1, 1000), help="Maximum results; overrides count: (default 50).")
@click.option("--offset", type=click.IntRange(min=0), default=0)
@click.option("--json", "as_json", is_flag=True, help='One JSON object: {"results": [{"type": ..., "data": {...}}]}.')
@click.option("--fields", "show_fields", is_flag=True, help="List the fields and modifiers, then exit.")
@click.pass_obj
@_errors
def query_command(
    index: Path, words: tuple[str, ...], limit: int | None, offset: int, as_json: bool, show_fields: bool
) -> None:
    """Find events, threads or sessions with a Sourcegraph-style query.

    A query is a list of terms. Bare words match conversation text; `field:value` filters narrow the results;
    modifiers such as `select:` and `patterntype:` configure the whole query. The query can be one quoted argument
    or several words (they are joined with spaces); quote it when it contains shell characters like ( ) * | " $.

    \b
    Terms and operators
      def fun(               both `def` and `fun(` (AND is implied between terms)
      "def fun("             the exact phrase; also how to search for `and`, `or`, `not` themselves
      /def\\s+\\w+\\(/          a regular expression (in keyword mode)
      a AND b, a and b       both
      a OR b, a or b         either; AND binds tighter: `a b OR c` is `(a AND b) OR c`
      NOT a, not a           without a
      -harness:pi            negates a filter (a leading `-` on a bare word is text: `--force`)
      ( ... )                groups; a parenthesis that does not pair up is text: `foo(`, `bar)`

    \b
    Pattern types (patterntype:)
      keyword   default: literal substrings, all required; "quotes" for a phrase, /…/ for a regex
      regexp    every pattern is a regular expression (also `regex`)
      lexical   full-text search by whole words, ranked by relevance; ignores case and punctuation

    \b
    Filters (field:value; field.contains|is|startswith|matches:value picks the comparison)
      content, message, user, assistant, thinking, call, result   text of those events
      shell        the shell command itself (not its JSON), also inside `bash -lc` and Codex exec
      file         file tool calls (read, write, edit)
      kind, role, tool, action, status       event attributes; a call has its result's status
      harness, source, session, cwd          the session; session: takes an ID prefix or native ID
      thread, at:root|child                  the thread (run): main agent or a subagent
      after:, before:                        session start: 2026-10-01, 12h, 3d, 2w
      tag                                    event tags: tag:reflection (a reflection's own turns)
      reflected:yes|no                       the session has a reflection
      prompt, asked, schema, revision, mode, trigger, reflector, model, coverage:none|partial|full
                                             a reflection: prompt:reflect, prompt:reflect@1, prompt:p_4be1
      rated, target, failure                 a rating of it: rated:harmful target:skill:deploy
    Reflection and rating filters side by side hold for the same reflection (and one rating of it).
    Text filters ignore case unless `case:yes`; `--fields` lists them all. A word with an unknown field is text, so a
    mistyped field is searched for and is not an error.

    \b
    Modifiers
      select:event|thread|session|reflection   what to return (default event)
      count:N                       how many (default 50; --limit overrides)
      case:yes                      match case
      internal:yes                  text also searches system prompts, metadata and reflections' own turns

    With select:event every term must hold for the same event. With select:thread or select:session each term
    needs some event in that thread or session, and a negated term needs none.

    \b
    Examples (`hnd s q` is short for `honed sessions query`)
      # Root threads that ran graphify in a shell
      honed sessions query shell:graphify at:root select:thread
      hnd s q shell:graphify at:root select:thread
    \b
      # Failed pytest runs in the last week, as JSON
      honed sessions query --json 'shell.startswith:pytest status:failure after:7d'
    \b
      # Commands that start with git diff or git log
      honed sessions query 'patterntype:regexp shell:"^git\\s+(diff|log)"'
    \b
      # Sessions that mention a phrase, outside the Pi harness
      honed sessions query '"connection refused" -harness:pi select:session'
    \b
      # Events containing both terms, or either one
      honed sessions query 'graphify and pytest'
      honed sessions query 'graphify OR pytest count:10'
    \b
      # Threads that ran pytest but never with --lf
      honed sessions query 'shell:pytest -shell:--lf select:thread'
    \b
      # A thread family (its root and every subagent below it, across sessions), and what it delegated
      honed sessions query 'family:abc123 select:thread'
      honed sessions query 'family:abc123 action:agent'
    \b
      # Full-text search, best matches first
      honed sessions query 'patterntype:lexical retry timeout'
    \b
      # What the user asked in Claude sessions under a folder
      honed sessions query 'user:refactor harness:claude cwd:~/GITHUB/honed'
    \b
      # Sessions never reflected on, or not with the reflect prompt (any version)
      honed sessions query 'select:session -reflected:yes'
      honed sessions query 'select:session -prompt:reflect'
    \b
      # Claude sessions of the last week not fully covered by reflect@1 on release 1.4.0
      honed sessions query 'harness:claude after:7d select:session NOT (prompt:reflect@1 revision:1.4.0 coverage:full)'
    \b
      # Every reflection on a session; in-session ones that rated the deploy skill harmful
      honed sessions query 'session:abc123 select:reflection'
      honed sessions query 'select:reflection mode:in-session rated:harmful target:skill:deploy'
    """
    from .query import describe_fields, execute, split_conditions, unknown_values

    if show_fields:
        click.echo(describe_fields())
        return
    text = " ".join(words)
    if not text.strip():
        raise click.UsageError("give a query, or --fields to list what it can use")
    with Sessions(index) as store:
        matches = execute(store.index, text, limit=limit, offset=offset, default_limit=50)
        if not matches:
            empty = store.index.connection.execute("SELECT 1 FROM sessions LIMIT 1").fetchone() is None
            if empty:
                click.echo(f"No sessions are indexed in {store.path}; run `honed sessions sync PATH`.", err=True)
            else:
                click.echo("\n".join(["No matches.", *unknown_values(store.index, text)]), err=True)
    if matches and (note := split_conditions(text)):
        click.echo(f"Note: {note}.", err=True)
    if as_json:
        click.echo(json.dumps({"results": [match.to_dict() for match in matches]}, ensure_ascii=False))
        return
    for match in matches:
        session = match.session
        if match.reflection is not None:
            found = match.reflection
            prompt = found["prompt_name"] or found["prompt_hash"] or "-"
            prompt += f"@{found['prompt_version']}" if found["prompt_name"] and found["prompt_version"] else ""
            ratings = len((found["data"] or {}).get("items") or [])
            bound = session.id[:12] if session is not None else "(unbound)"
            click.echo(f"{found['id'][:22]:<22}  {bound:<12}  {prompt:<12} {found['mode']:<10} "
                       f"{found['revision'][:24]:<24} {ratings:>3} rating(s)")
            continue
        assert session is not None  # Only a reflection may have no session.
        if match.event is not None:
            event = match.event
            label = event.tool_name or event.role or ""
            # Show the text around the first match, as a search engine's snippet does.
            start = max(0, match.match_ranges[0][0] - 20) if match.match_ranges else 0
            snippet = ("…" if start else "") + _one_line(event.text[start:], 69 if start else 70)
            click.echo(f"{event.id[:12]}  {session.id[:12]}  {event.kind:<11} {label:<10} {snippet}")
        elif match.thread is not None:
            thread = match.thread
            at = "child" if thread.parent_run_id else "root"
            click.echo(
                f"{thread.id[:12]}  {session.id[:12]}  {session.harness:<11} {at:<5} "
                f"{thread.event_count:>5} events  {_one_line(session.title or session.cwd, 50)}"
            )
        else:
            click.echo(
                f"{session.id[:12]}  {session.harness:<11} {(session.started_at or '')[:19]:<19}  "
                f"{session.event_count:>5} events  {_one_line(session.title or session.cwd, 60)}"
            )


@sessions.command("show", aliases=["sh"])
@click.argument("event_id")
@click.option("--context", type=click.IntRange(0, 1000), default=3, show_default=True)
@click.pass_obj
@_errors
def show_command(index: Path, event_id: str, context: int) -> None:
    """Show an event with surrounding events from its run (JSON lines)."""
    with Sessions(index) as store:
        try:
            events = store.index.get_context(event_id, context, context)
        except KeyError as exc:
            raise click.ClickException(f"Unknown event: {event_id}") from exc
        for event in events:
            click.echo(event.model_dump_json())


@sessions.command("uses", aliases=["u"])
@click.argument("workspace", type=click.Path(exists=True, file_okay=False, path_type=Path))
@click.option("--project", type=click.Path(exists=True, file_okay=False, path_type=Path),
              help="The project whose sessions to examine (default: the one WORKSPACE belongs to).")
@click.pass_obj
@_errors
def uses_command(index: Path, workspace: Path, project: Path | None) -> None:
    """Show which sections of WORKSPACE's configuration the project's sessions used, and by which signals.

    \b
    Lists each session with its start, the version it ran with and the targets it used, then each target with its
    number of sessions. Targets are shown at their current address. Nothing is written, and the index is read as it
    is: run `honed sessions sync` first. Only Claude Code sessions are examined so far.
    \b
      honed sessions uses .honed/workspace
      honed sessions uses ../agents/reviewer --project .
    """
    from honed.resources.git import GitError
    from honed.resources.workspace import read_workspace

    from .query import any_of, quoted
    from .uses import USE_HARNESSES, find_uses, project_of

    root = project or project_of(workspace)
    if root is None:
        raise click.ClickException(f"{workspace} belongs to no project: name one with --project")
    root = root.resolve()
    addresses = _addresses(read_workspace(workspace))
    with Sessions(index) as store:
        try:
            found = find_uses(store, root, workspace)
        except GitError as exc:
            raise click.ClickException(str(exc)) from exc
        if not found:
            indexed = store.query(f"select:session cwd:{quoted(str(root))} {any_of('harness', USE_HARNESSES)}", limit=1)
            click.echo(f"No Claude Code session run in {root} can be examined: each is older than the workspace, ran "
                       "`honed evolve`, or used an unknown version." if indexed else
                       f"No Claude Code session run in {root} is indexed in {store.path}; run `honed sessions sync`.",
                       err=True)  # fmt: skip
            return
    counts: Counter[str] = Counter()
    for item in found:
        click.echo(f"{item.session[:12]}  {(item.started_at or '')[:19]:<19}  {(item.revision or '')[:24]}")
        used = sorted((addresses.get(identifier, identifier), signals) for identifier, signals in item.uses.items())
        for address, signals in used:
            click.echo(f"  {address}  {', '.join(signals)}")
        if not used:
            click.echo("  no uses")
        click.echo()
        counts.update(address for address, _ in used)
    click.echo("Sessions per target")
    for address, count in sorted(counts.items(), key=lambda entry: (-entry[1], entry[0])):
        click.echo(f"{count:>5}  {address}")


def _addresses(agent: AgentConfig) -> dict[str, str]:
    """The current address of every target ``agent`` has or had, by lineage ID; the last one of a removed target."""
    from honed.resources.workspace import lineage_ids

    lineages = agent.journal.lineages()
    return {**{lineage.id: f"{lineage.target} (removed)" for lineage in lineages if lineage.removed},
            **{identifier: str(target) for target, identifier in lineage_ids(agent).items()},
            **{lineage.id: str(lineage.target) for lineage in lineages if not lineage.removed}}


@sessions.command("render", aliases=["r"])
@click.argument("session", required=False)
@click.option("--trajectory", type=click.IntRange(min=0), help="Zero-based trajectory number (see `trajectories`).")
@click.option("--through", is_flag=True, help="Render the session up to and including the selected trajectory.")
@click.option(
    "--format",
    "output_format",
    type=click.Choice(["markdown", *FORMATS, "agy"]),
    default="markdown",
    show_default=True,
    help="agy is short for antigravity.",
)
@click.option("--header/--no-header", default=True, help="Markdown: prefix a session summary.")
@click.option(
    "--best-effort",
    is_flag=True,
    help="Harness formats: keep events the format cannot represent as labelled text; list them on stderr.",
)
@click.pass_obj
@_errors
def render_command(
    index: Path,
    session: str | None,
    trajectory: int | None,
    through: bool,
    output_format: str,
    header: bool,
    best_effort: bool,
) -> None:
    """Render SESSION (any ID, native ID, run ID or unique prefix; default: latest)."""
    if through and trajectory is None:
        raise click.UsageError("--through requires --trajectory")
    with Sessions(index) as store:
        selected = store.get(session)
        meta = selected.metadata
        trajectories = selected.trajectories
        scope = "whole session"
        rendered: EventSequence = selected
        if trajectory is not None:
            if trajectory >= len(trajectories):
                count = len(trajectories)
                raise click.ClickException(f"Session has {count} trajectories; use 0..{count - 1}")
            scope = f"trajectory {trajectory} of {len(trajectories)}" + (" with prefix" if through else "")
            chosen = trajectories[trajectory]
            rendered = selected.through(chosen) if through else chosen
        if output_format != "markdown":
            try:
                exported = rendered.export(output_format, strict=not best_effort)
            except UnsupportedConversion as exc:
                raise click.ClickException(f"{exc}\nUse --best-effort to keep such events as labelled text.") from exc
            click.echo(exported.text, nl=False)
            if best_effort:
                for note in exported.transformations:
                    click.echo(f"note: {note}", err=True)
            return
        if header:
            click.echo(
                f"# Session {meta.native_id}\n\n"
                f"- Harness: {meta.harness}\n- Indexed ID: {meta.id}\n"
                f"- Started: {meta.started_at or 'unknown'}\n- Directory: {meta.cwd or 'unknown'}\n"
                f"- Showing: {scope} ({len(trajectories)} trajectories in session)\n"
            )
        click.echo(rendered.to_markdown(), nl=False)


def _results(store: Sessions, text: str) -> list[dict[str, Any]]:
    """Query results as ``query --json`` gives them: from its JSON, or from IDs (session or run), one per line."""
    text = text.strip()
    if text.startswith("{"):
        try:
            return list(json.loads(text)["results"])
        except (ValueError, KeyError, TypeError) as exc:
            raise click.UsageError("stdin is neither `honed sessions query --json` output nor IDs, one per line") \
                from exc  # fmt: skip
    return [{"type": "session", "data": {"id": store.resolve(line.strip())}} for line in text.splitlines()
            if line.strip()]  # fmt: skip


def _histories(store: Sessions, results: list[dict[str, Any]], *, roots: bool) -> list[Any]:
    """The sessions and threads the results name, in order and once each. An event stands for its thread, a
    reflection for its session; with ``roots``, a session stands for its root threads."""
    keys: list[tuple[str, str | None]] = []
    lifted = 0
    for item in results:
        data = item.get("data", {})
        kind = item.get("type")
        if kind == "thread":
            keys.append((data["session_id"], data["id"]))
        elif kind == "event":
            keys.append((data["session_id"], data["run_id"]))
            lifted += 1
        elif kind == "reflection":
            keys.append((data["session_id"], None))
        else:
            keys.append((data["id"], None))
    keys = list(dict.fromkeys(keys))
    if lifted:
        threads = sum(thread is not None for _, thread in keys)
        click.echo(f"{lifted} event match(es) stand for the {threads} thread(s) they belong to", err=True)
    histories: list[Any] = []
    sessions: dict[str, Any] = {}
    for session_id, thread_id in keys:
        session = sessions.setdefault(session_id, store.get(session_id))
        if thread_id is not None:
            histories.append(session.thread(thread_id))
        else:
            histories.append(session)
    return expand_threads(histories) if roots else histories


def _piped(store: Sessions, kind: str, *, roots: bool = False, command: str = "g",
           verb: str = "graphing") -> list[Any]:  # fmt: skip
    """The sessions and threads piped in on stdin."""
    if sys.stdin.isatty():
        raise click.UsageError("pipe the sessions in: honed s q --json 'select:session count:50' | "
                               f"honed s {command} {kind}")  # fmt: skip
    histories = _histories(store, _results(store, sys.stdin.read()), roots=roots)
    if not histories:
        raise click.ClickException("No sessions selected: the query matched nothing")
    click.echo(f"{verb} {len(histories)} {'thread(s)' if roots else 'session(s)/thread(s)'} ({kind})…", err=True)
    return histories


def _output(formats: tuple[str, ...], *, png: bool) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """The options every kind shares: what to print, where to export, and (for Mermaid-drawn kinds) PNGs."""

    def decorate(command: Callable[..., Any]) -> Callable[..., Any]:
        if png:
            drawn = click.option("--png", is_flag=True, help="With --export: also render PNGs (Mermaid CLI, `mmdc`).")
            command = drawn(command)
        command = click.option("--export", "export_dir", type=click.Path(file_okay=False, path_type=Path),
                               help="Write report files to this folder instead of printing; add -o to print as well."
                               )(command)  # fmt: skip
        return click.option("-o", "--output", "output_format", type=click.Choice(formats),
                            help="Print in this format (default markdown, unless --export is given).")(command)

    return decorate


@sessions.group("graph", aliases=["g", "graphs"])
def graph_group() -> None:
    """Graph the sessions a query selected: pipe `honed sessions query --json` output (or IDs) in.

    \b
    Kinds:
      workgraph       one graph per session or thread: its events, tool calls and signals
      decision-trace  one graph per session or thread: the decisions and what they were based on
      weighted        one view across all: counted activity sequences and their support
      aeg             one view across all: the Abstract Execution Graph (states, loops, outcomes, failure
                      modes, critical steps, archetypes, drift)

    \b
    The query decides what is graphed: `select:session` graphs whole sessions (aeg: their root threads),
    `select:thread` those threads (`at:root` for main threads only), and an event match the thread it occurred
    in. `honed sessions query` returns 50 results unless the query says `count:N`.

    \b
      honed s q --json 'harness:claude after:30d select:session count:200' | honed s g aeg
      honed s q --json 'shell.startswith:pytest status:failure' | honed s g aeg --export artifacts/aeg
      honed s q --json 'harness:codex select:thread' | honed s g weighted --pattern-length 3 -o json
      honed s q --json 'session:abc123 select:session' | honed s g workgraph -o mermaid
      honed s q --json 'harness:claude after:7d select:session' | honed s g decision-trace --export out
      echo 0f3c2a91 | honed s g workgraph
    """


def _per_session(kind: str) -> click.Command:
    @graph_group.command(kind, aliases=[{"workgraph": "wg", "decision-trace": "dt"}[kind]])
    @_output(("markdown", "json", "mermaid"), png=True)
    @click.pass_obj
    @_errors
    def command(index: Path, output_format: str | None, export_dir: Path | None, png: bool) -> None:
        with Sessions(index) as store:
            _session_graphs(_piped(store, kind), kind, output_format, export_dir, png=png, index=store.path)

    command.help = {
        "workgraph": "One WorkGraph per piped session or thread: its events, tool calls and signals.",
        "decision-trace": "One DecisionTrace per piped session or thread: the decisions and what they were based on.",
    }[kind] + "\n\n`-o mermaid` prints one graph, so it needs a single result; `--export` writes them all."
    return command


_per_session("workgraph")
_per_session("decision-trace")


@graph_group.command("weighted", aliases=["w"])
@_output(("markdown", "json", "mermaid"), png=True)
@click.option("--pattern-length", "pattern_lengths", type=click.IntRange(min=2), multiple=True, default=(2,),
              show_default=True, help="Sequence length to count; repeat for several.")
@click.option("--case-scope", type=click.Choice(["session", "trajectory"]), default="session", show_default=True,
              help="Count support by whole session or by trajectory (sessions only; threads are their own case).")
@click.option("--top", type=click.IntRange(min=1), default=100, show_default=True, help="Patterns to print.")
@click.pass_obj
@_errors
def weighted_command(index: Path, output_format: str | None, export_dir: Path | None, png: bool,
                     pattern_lengths: tuple[int, ...], case_scope: Literal["session", "trajectory"],
                     top: int) -> None:  # fmt: skip
    """Counted activity sequences across the piped sessions or threads, with their case support."""
    with Sessions(index) as store:
        _weighted(_piped(store, "weighted"), output_format, export_dir, png=png, pattern_lengths=pattern_lengths,
                  case_scope=case_scope, top=top, index=store.path)  # fmt: skip


@graph_group.command("aeg", aliases=["a"])
@_output(("markdown", "json", "mermaid", "sankey"), png=False)
@click.option("--abstraction", default="phase+outcome", show_default=True,
              help="phase, phase+outcome, label, or tail:K (the last K phase+outcome states).")
@click.option("--compare", default="auto", show_default=True,
              help="Abstraction to re-check patterns under (auto: phase, or phase+outcome for phase; none: skip).")
@click.option("--llm", is_flag=True, help="Label free text and name archetypes with a model (`claude -p`), cached.")
@click.option("--judge", type=click.IntRange(min=1), metavar="N", help="Have a model judge N windows around "
              "critical steps (cached; estimate printed first; model: HONED_JUDGE_MODEL).")  # fmt: skip
@click.option("--revisions", "revisions_project", type=click.Path(file_okay=False, path_type=Path),
              help="Split drift by the release of this project's evolved configuration.")
@click.option("--gold", type=click.Path(dir_okay=False, exists=True, path_type=Path),
              help="Score rules and judge against a hand-labelled gold_set.csv (from an --export).")
@click.option("--min-support", type=click.FloatRange(0, 1), default=0.03, show_default=True,
              help="Minimum share of cases for frequent subsequences.")
@click.pass_obj
@_errors
def aeg_command(index: Path, output_format: str | None, export_dir: Path | None, abstraction: str, compare: str,
                llm: bool, judge: int | None, revisions_project: Path | None,
                gold: Path | None, min_support: float) -> None:  # fmt: skip
    """The Abstract Execution Graph of the piped sessions' root threads (or of the piped threads).

    Labels every step (EXPLORE, EDIT, TEST:fail, USER_TURN:CORRECTION, …), collapses repeats, and mines the
    sequences: variants, loops and when they stop, failure and success indicators, failure modes and critical
    steps, intervention points, cost hotspots, files and models in failure loops, archetypes, and drift.
    `--export` adds tables, an event log for process-mining tools, findings, a gold set to label, and index.html.

    \b
      honed s q --json 'harness:claude select:session count:300' | honed s g aeg --judge 20 --export artifacts/aeg
      honed s q --json 'harness:claude select:session' | honed s g aeg --revisions . --gold aeg/gold_set.csv
    """
    with Sessions(index) as store:
        _aeg(store, _piped(store, "aeg", roots=True), output_format, export_dir, abstraction=abstraction,
             compare=compare, llm=llm, min_support=min_support, judge=judge,
             revisions_project=revisions_project, gold=gold)  # fmt: skip


@graph_group.command(
    "query", aliases=["q"], context_settings={"ignore_unknown_options": True, "help_option_names": ["--help"]}
)
@click.argument("words", nargs=-1)
@click.option("--limit", type=click.IntRange(min=1), help="Maximum results; overrides count: (default 50).")
@click.option("--json", "as_json", is_flag=True, help='One JSON object: {"results": [{"type": ..., "data": {...}}]}.')
@click.option("--info", is_flag=True, help="Describe the artifacts (kinds, graphs, inputs, staleness), then exit.")
@click.option("--fields", "show_fields", is_flag=True, help="List the fields and modifiers, then exit.")
@click.pass_obj
@_errors
def graph_query_command(index: Path, words: tuple[str, ...], limit: int | None, as_json: bool, info: bool,
                        show_fields: bool) -> None:  # fmt: skip
    """Query graph artifacts: the directories `honed sessions graph <kind> --export DIR` wrote.

    Leading arguments that are directories are the artifacts (a parent finds every artifact below it); the rest is
    the query, with the syntax of `honed sessions query`: `field:value` terms, AND/OR/NOT/-, parentheses, and
    `select:` (graph, node, edge, walk, occurrence, annotation, session, thread, event; default node).

    \b
    A term holds when some related element of its level satisfies it: a node's walks, a walk's nodes, a session's
    walks, an event's occurrences. Prefix a field with a kind to look only there: aeg.label:DEBUG.

    \b
      # States of the AEG, and the walks through a pattern
      honed s g q artifacts/claude 'graph:aeg label.startswith:TEST select:node'
      honed s g q artifacts/claude 'path:"EDIT -> TEST:fail ->> DONE" outcome:failed select:walk'
      honed s g q artifacts/claude 'loop:"TEST:fail DEBUG" iterations>=3 select:walk'
    \b
      # Rare transitions, findings, and sessions with a WorkGraph signal
      honed s g q artifacts/claude 'edge.probability<0.05 edge.count>=3 select:edge'
      honed s g q artifacts/claude 'finding:premature_done select:annotation'
      honed s g q artifacts/claude 'workgraph.signal:StubbornToolLoop select:session'
    \b
      # Across kinds, joined on shared events; and back into a graph
      honed s g q artifacts/claude 'aeg.label:DEBUG workgraph.signal:Stubborn select:event'
      honed s g q --json artifacts/claude 'critical:guardrail select:thread' | honed s g decision-trace
    """
    from .analysis import graphquery, graphstore
    from .query import QuerySyntaxError

    if show_fields:
        click.echo(graphquery.describe_fields())
        return
    targets: list[Path] = []
    rest = list(words)
    while rest and Path(rest[0]).expanduser().is_dir():
        targets.append(Path(rest.pop(0)))
    if not targets:
        raise click.UsageError("give the artifact directory first: honed s g q DIR 'QUERY'")
    folders = graphstore.discover(targets)
    if not folders:
        raise click.ClickException(f"No graph artifacts in {', '.join(map(str, targets))}; export one with "
                                   "`honed s g <kind> --export DIR`")  # fmt: skip
    for folder in folders:
        for note in graphstore.stale(folder, index):
            click.echo(f"warning: {folder.name}: {note}; export it again to refresh", err=True)
    if info:
        for folder in folders:
            manifest = graphstore.read_manifest(folder)
            click.echo(f"{folder}")
            for kind, entry in sorted(manifest.get("exports", {}).items()):
                inputs = entry["input"]
                click.echo(f"  {kind:<15} {entry['graphs']:>5} graph(s)  {len(inputs['sessions']):>5} session(s)  "
                           f"built {entry['built_at']}  {json.dumps(entry['parameters'])}")  # fmt: skip
        return
    text = " ".join(rest)
    if not text.strip():
        raise click.UsageError("give a query after the directories, or --info / --fields")
    try:
        parsed = graphquery.parse(text)
    except QuerySyntaxError as error:
        raise click.UsageError(str(error)) from error
    for hint in graphquery.check_labels(folders, parsed):
        click.echo(f"hint: {hint}", err=True)
    matches = graphquery.execute(folders, parsed, limit=limit)
    if not matches:
        click.echo("No matches.", err=True)
    if as_json:
        click.echo(json.dumps({"results": [match.to_dict() for match in matches]}, ensure_ascii=False, default=str))
        return
    for match in matches:
        click.echo(_graph_line(match.type, match.data))


def _graph_line(unit: str, data: dict[str, Any]) -> str:
    where = f"{data.get('artifact', '')}/{data.get('graph', '')}"
    if unit == "graph":
        return (f"{data['artifact']}/{data['id']:<30} {data['kind']:<15} {data['nodes']:>5} nodes {data['edges']:>5} "
                f"edges {data['walks']:>5} walks  {_one_line(data['title'], 40)}")  # fmt: skip
    if unit == "node":
        props = data["props"]
        numbers = " ".join(f"{k}={props[k]}" for k in ("visits", "cases", "occurrences", "avg_repeat")
                           if isinstance(props.get(k), int | float))  # fmt: skip
        return f"{where:<28} {_one_line(data['label'], 34):<34} {data['occurrences']:>5}×  {numbers}  " + \
            _one_line(data["text"], 50)  # fmt: skip
    if unit == "edge":
        props = data["props"]
        numbers = " ".join(f"{k}={props[k]}" for k in ("count", "probability", "cases", "occurrences", "success_rate")
                           if isinstance(props.get(k), int | float))  # fmt: skip
        return f"{where:<28} {_one_line(data['label'], 60):<60} {numbers}"
    if unit == "walk":
        steps = data["steps"]
        marked = [f"[{label}]" if i in data["match"] else label for i, label in enumerate(steps)]
        return (f"{data['id'][:24]:<24} {(data['session_id'] or '')[:12]:<12} {(data['outcome'] or '-'):<16} "
                f"{len(steps):>4} steps  {_one_line(' → '.join(marked), 110)}")  # fmt: skip
    if unit == "occurrence":
        return (f"{where:<28} {_one_line(data['label'], 34):<34} {(data['walk'] or '-')[:24]:<24} "
                f"#{data['step']}  {(data['at'] or '')[:19]}  {len(data['event_ids'])} event(s)")  # fmt: skip
    if unit == "annotation":
        return (f"{data['kind']:<9} {data['label']:<24} {(data['walk'] or '-')[:24]:<24} #{data['step']}  "
                f"{_one_line(data['text'], 90)}")  # fmt: skip
    if unit == "session":
        return (f"{data['id'][:12]}  {(data['harness'] or ''):<11} {(data['started_at'] or '')[:19]:<19}  "
                f"{data['walks']:>3} walk(s)  {_one_line(data['title'] or data['cwd'], 60)}")  # fmt: skip
    if unit == "thread":
        return f"{data['id'][:12]}  {(data['session_id'] or '')[:12]}  {data['walks']:>3} walk(s)"
    return f"{data['id'][:12]}  {(data['session_id'] or '')[:12]}  {(data['run_id'] or '')[:12]}"


def _wrote(summary: str, output: Path, output_format: str | None) -> None:
    # With a printed format, stdout carries only that format; the report's location goes to stderr.
    err = output_format is not None
    click.echo(summary, err=err)
    click.echo(f"Wrote report files to {output}; open {output / 'index.html'}", err=err)
    click.echo(f"Query the graphs: honed sessions graph query {output} '…'", err=err)


def _session_graphs(histories: list[Any], method: str, output_format: str | None, export_dir: Path | None, *,
                    png: bool, index: Path | None = None) -> None:  # fmt: skip
    from .analysis import graphstore
    from .analysis.session_graphs import session_graph

    if png and export_dir is None:
        raise click.UsageError("--png needs --export DIR")
    if output_format == "mermaid" and len(histories) != 1:
        raise click.UsageError(f"-o mermaid prints one graph; the query selected {len(histories)} (use --export)")
    graphs = [(history, session_graph(history, method)) for history in histories]
    if export_dir is not None:
        try:
            records = export_workgraphs(None, export_dir / method, histories=histories,
                                        graphs=[graph for _, graph in graphs], png=png, representation=method)
        except RuntimeError as exc:
            raise click.ClickException(str(exc)) from exc
        graphstore.save(export_dir, method, [graphstore.from_session_graph(method, h, g) for h, g in graphs],
                        histories=histories, parameters={}, index=index)  # fmt: skip
        _wrote(f"Wrote {len(records)} {method} graph(s).", export_dir.expanduser().resolve(), output_format)
        if output_format is None:
            return
    if output_format == "json":
        click.echo(json.dumps({"graphs": [{
            "session_id": getattr(history, "session_id", None) or history.id,
            "thread_id": None if isinstance(history, Session) else history.id,
            "title": graph.metadata.title, "graph": graph.to_dict()} for history, graph in graphs]},
            ensure_ascii=False, indent=2, default=str))  # fmt: skip
    elif output_format == "mermaid":
        click.echo(graphs[0][1].to_mermaid())
    else:
        for history, graph in graphs:
            title = graph.metadata.title or history.metadata.native_id or history.id
            click.echo(f"# {title}\n\n{graph.to_markdown()}\n")


def _weighted(histories: list[Any], output_format: str | None, export_dir: Path | None, *, png: bool,
              pattern_lengths: tuple[int, ...], case_scope: Literal["session", "trajectory"],
              top: int, index: Path | None = None) -> None:  # fmt: skip
    if png and export_dir is None:
        raise click.UsageError("--png needs --export DIR")
    view = WeightedPatternView.from_histories(histories, case_scope=case_scope, pattern_lengths=pattern_lengths)
    summary = (f"Aggregated {view.case_count} {view.case_scope} case(s) into {len(view.pattern_counts)} pattern(s) "
               f"of lengths {view.pattern_lengths}.")  # fmt: skip
    if export_dir is not None:
        from .analysis import graphstore

        try:
            export_weighted_pattern_view(view, export_dir / "weighted", png=png)
        except RuntimeError as exc:
            raise click.ClickException(str(exc)) from exc
        graphstore.save(export_dir, "weighted", graphstore.from_weighted(view, histories), histories=histories,
                        parameters={"pattern_lengths": list(pattern_lengths), "case_scope": view.case_scope},
                        index=index)  # fmt: skip
        _wrote(summary, export_dir.expanduser().resolve(), output_format)
        if output_format is None:
            return
    if output_format == "json":
        data = view.to_dict()
        data["patterns"] = view.query("patterns", top=top).rows
        click.echo(json.dumps(data, ensure_ascii=False, indent=2))
    elif output_format == "mermaid":
        click.echo(view.to_mermaid(limit=top))
    else:
        click.echo(view.to_markdown(limit=top))


def _aeg(store: Sessions, threads: list[Any], output_format: str | None, export_dir: Path | None, *,
         abstraction: str, compare: str, llm: bool, min_support: float, judge: int | None,
         revisions_project: Path | None, gold: Path | None) -> None:  # fmt: skip
    from .analysis.aeg import ExecutionGraphView, export_execution_graph
    from .analysis.aeg.judge import FailureJudge
    from .analysis.aeg.labels import LLMLabeler

    labeler = LLMLabeler(cache=store.path.with_suffix(".aeg-labels.json")) if llm else None
    failure_judge = None
    if judge is not None:
        model = os.environ.get("HONED_JUDGE_MODEL") or os.environ.get("THEARC_JUDGE_MODEL") or "claude-sonnet-5-5"

        def announce(cost: dict[str, int]) -> None:
            click.echo(f"judging {cost['windows']} window(s) with {model}: about {cost['total_tokens']:,} tokens "
                       f"({cost['cached']} cached, free)", err=True)  # fmt: skip

        failure_judge = FailureJudge(cache=store.path.with_suffix(".aeg-judge.json"), model=model,
                                     on_estimate=announce)  # fmt: skip
    revision_of = None
    if revisions_project is not None:
        from honed.evolve.round import release_at, releases

        try:
            timeline = releases(revisions_project)
        except Exception as error:  # Not an evolved project, or no git: say so.
            raise click.ClickException(f"--revisions {revisions_project}: no releases found ({error})") from error
        revision_of = lambda case: release_at(timeline, case.started_at)
    view = ExecutionGraphView.build(
        threads,
        abstraction=abstraction,
        compare=None if compare == "none" else compare,
        labeler=labeler,
        name_clusters=llm,
        min_support=min_support,
        judge=failure_judge,
        judge_limit=judge or 0,
        revision_of=revision_of,
        gold=gold,
    )
    summary = view.summary()
    line = (f"{summary['cases']} case(s) from {summary['sessions']} session(s): {summary['states']} states, "
            f"{summary['edges']} transitions; outcomes {summary['outcomes']}.")  # fmt: skip
    if export_dir is not None:
        from .analysis import graphstore

        export_execution_graph(view, export_dir / "aeg")
        graphstore.save(export_dir, "aeg", graphstore.from_aeg(view), histories=threads,
                        parameters={"abstraction": abstraction, "compare": compare, "llm": llm, "judge": judge,
                                    "min_support": min_support}, index=store.path)  # fmt: skip
        _wrote(line, export_dir.expanduser().resolve(), output_format)
        if output_format is None:
            return
    if output_format == "json":
        click.echo(json.dumps(view.to_dict(), ensure_ascii=False, indent=2, default=str))
    elif output_format == "mermaid":
        click.echo(view.to_mermaid())
    elif output_format == "sankey":
        click.echo(view.to_sankey())
    else:
        click.echo(view.to_markdown())


@sessions.command("represent", aliases=["rp"])
@click.argument("method", type=click.Choice(METHODS))
@click.argument("question", required=False)
@click.argument("parameters", nargs=-1, metavar="[NAME=VALUE]...")
@click.option("--outcomes", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="JSON object from session ID to true (passed) or false (failed).")
@click.option("--tasks", type=click.Path(exists=True, dir_okay=False, path_type=Path),
              help="JSON object from session ID to task name, so only like is compared with like.")
@click.option("--runs", type=click.Path(exists=True, file_okay=False, path_type=Path),
              help="Take outcomes and tasks from the graded benchmark runs below this folder instead.")
@click.option("--text", type=click.Choice(["actions", "messages", "all", "thinking", "skills"]),
              help="global_cot: which text to group (default actions).")
@click.option("--llm", is_flag=True, help="global_cot: also merge groups that mean the same, asked of a model "
              "(`claude -p`), which is sent redacted steps.")
@click.option("--encoder", type=click.Path(exists=True, dir_okay=False, path_type=Path), multiple=True,
              help="divergent_paths: a trained encoder; repeat to average several.")
@click.option("--abstraction", help="AEG state labels (phase, phase+outcome, label or tail:K).")
@click.option("--pattern-length", "pattern_lengths", multiple=True, type=click.IntRange(min=2),
              help="weighted: count sequences of this length. Repeat for several lengths (default 2).")
@click.option("--case-scope", type=click.Choice(["session", "trajectory", "thread"]),
              help="weighted: count sessions (default), trajectories or threads. Thread selections use threads.")
@click.option("--html", type=click.Path(dir_okay=False, path_type=Path), help="Write the method's picture as a page.")
@click.option("--png", type=click.Path(dir_okay=False, path_type=Path), help="Write the method's picture as a PNG.")
@click.option("--json", "as_json", is_flag=True, help="Print the answer as JSON.")
@click.pass_obj
@_errors
def represent_command(index: Path, method: str, question: str | None, parameters: tuple[str, ...],
                      outcomes: Path | None, tasks: Path | None, runs: Path | None, text: str | None, llm: bool,
                      encoder: tuple[Path, ...], abstraction: str | None, pattern_lengths: tuple[int, ...],
                      case_scope: str | None, html: Path | None, png: Path | None, as_json: bool) -> None:  # fmt: skip
    """Ask what the piped sessions have in common, and what goes with passing and failing.

    \b
    Methods, and what each is best for:
      aeg              execution branches, transitions, loops and recorded failure signals
      weighted         recurring activity sequences, counted by occurrence and by case
      workgraph        individual events, tool results and signals in each session or thread
      decision-trace   tool actions paired with their results and supporting event IDs
      global_cot       what is popular: steps with similar text, and the stretches many sessions share
      divergent_paths  whether a session will fail, when it turned, and which others went like it
      deviance         why sessions fail: exact actions that separate failures from passes

    Without QUESTION or a picture, lists the method's questions. Graph methods can describe one session.
    Comparing graded outcomes with the three step methods needs --outcomes or --runs with at least
    4 passes and 4 failures. Sessions of different harnesses can be piped in together.

    \b
      honed s represent deviance
      honed s q --json 'harness:codex select:session' | honed s represent aeg transitions state=TEST:fail
      honed s q --json 'select:session' | honed s represent weighted patterns --pattern-length 3
      honed s q --json 'select:session' | honed s represent workgraph events kind=tool_result
      honed s q --json 'select:session' | honed s represent decision-trace actions status=failure
      honed s q --json 'after:30d select:session count:200' | honed s represent global_cot popular_steps top=20
      honed s q --json 'select:session count:200' | honed s represent deviance explain_failure --outcomes passed.json
      honed s q --json 'select:session count:200' | honed s represent deviance --runs out/dev --html why.html
    """
    if runs is not None and (outcomes or tasks):
        raise click.UsageError("--runs already gives the outcomes and tasks")
    flags = {"text": text, "llm": llm, "encoder": encoder, "abstraction": abstraction,
             "pattern-length": pattern_lengths, "case-scope": case_scope}
    for owner, entry in CATALOG.items():
        if owner != method and any(flags[flag] for flag in entry.flags):
            names = " and ".join(f"--{flag}" for flag in entry.flags)
            raise click.UsageError(f"{names} {'are' if len(entry.flags) > 1 else 'is'} for {owner}")
    cls = CATALOG[method].load()
    if (outcomes or tasks or runs) and issubclass(cls, GraphRepresentation):
        raise click.UsageError(f"{method} describes recorded activity and cannot use --outcomes, --tasks or --runs")
    options: dict[str, Any] = {}
    if pattern_lengths:
        options["pattern_lengths"] = pattern_lengths
    if case_scope:
        options["case_scope"] = case_scope
    if abstraction is not None:
        options["abstraction"] = abstraction
    if text:
        options["text"] = text
    if encoder:
        options["encoder"] = list(encoder)
    if question is None and html is None and png is None:
        for spec in sorted(cls.query_specs(**options), key=lambda q: not q.best):
            given = " ".join(f"{name}=…" if p["required"] else f"[{name}=…]" for name, p in spec.params.items())
            click.echo(f"{spec.name + ' ' + given:<34} {spec.question}{'  (best here)' if spec.best else ''}")
            for name, param in spec.params.items():
                values = param.get("enum") or param.get("examples")
                if values:
                    examples = "  ".join(f"{name}={value}" for value in values)
                    click.echo(click.wrap_text(examples, initial_indent="    ", subsequent_indent="    "))
        return
    if llm:
        from .analysis.aeg.labels import LLMLabeler
        from .analysis.representations.global_cot import llm_judge

        options["judge"] = llm_judge(LLMLabeler().complete)
    with Sessions(index) as store:
        histories = _piped(store, method, command="represent", verb="comparing")
        try:
            representation = create_representation(histories, method, **_labels(outcomes, tasks, runs), **options)
            click.echo(representation.selection_summary(len(histories)), err=True)
            if question is not None:
                answer = representation.query(question, **_parameters(parameters))
                click.echo(json.dumps(answer.to_dict(), ensure_ascii=False, indent=2) if as_json else str(answer))
            if html is not None or png is not None:
                figure = representation.plot()
                if html is not None:
                    figure.html(html)
                if png is not None:
                    figure.png(png)
                for path in filter(None, (html, png)):
                    click.echo(f"Wrote {path}", err=True)
        except (TypeError, ImportError) as error:  # A parameter the question does not take; an extra not installed.
            raise click.ClickException(str(error)) from error


def _labels(outcomes: Path | None, tasks: Path | None, runs: Path | None) -> dict[str, Any]:
    from .analysis.representations.labels import graded_runs, read_labels

    if runs is not None:  # Often more runs than the query selected, so a label without a session is no mistake.
        passed, evals = graded_runs(runs)
        return {"outcomes": lambda case: passed.get(case.id), "tasks": lambda case: evals.get(case.id)}
    return {"outcomes": read_labels(outcomes, bool) if outcomes else None,
            "tasks": read_labels(tasks, str) if tasks else None}


def _parameters(pairs: tuple[str, ...]) -> dict[str, Any]:
    found: dict[str, Any] = {}
    for pair in pairs:
        name, sign, value = pair.partition("=")
        if not sign:
            raise click.UsageError(f"{pair!r}: write a parameter as NAME=VALUE")
        found[name] = value
    return found


@sessions.command("check", aliases=["c"])
@click.argument("rules", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option("--show", type=click.Choice(["broken", "unknown"]), help="Also list each time a rule was broken, or "
              "why it cannot be told.")
@click.option("--rule", "only", multiple=True, help="Check only this rule; repeat for several.")
@click.option("--limit", type=click.IntRange(min=1), default=20, show_default=True,
              help="--show: at most this many per rule.")
@click.option("--json", "as_json", is_flag=True, help="Print the results as JSON.")
@click.pass_obj
@_errors
def check_command(index: Path, rules: Path, show: str | None, only: tuple[str, ...], limit: int,
                  as_json: bool) -> None:  # fmt: skip
    """Check the piped sessions against RULES, a file with one rule per line (JSON).

    \b
    Counts the sessions in which each rule was
      followed   every time it applied
      broken     at least once
      unknown    what was recorded does not tell
      n/a        it never applied
    No model is asked. `honed sessions show EVENT` shows the events --show lists: read some before you trust a rule.

    \b
      {"id": "never-force-push", "when": "shell.matches:/^git push.*(--force|-f)\\b/"}
      {"id": "test-after-edit", "when": "action:edit", "need": "action:test status:success", "order": "after"}

    \b
      honed s q --json 'after:30d select:session count:200' | honed s check rules.jsonl
      honed s q --json 'after:30d select:session count:200' | honed s check rules.jsonl --show broken
    """
    from .rules import check_rules, load_rules

    chosen = load_rules(rules)
    if missing := sorted(set(only) - {rule.id for rule in chosen}):
        raise click.UsageError(f"{rules} has no rule {missing[0]!r}; it has {', '.join(rule.id for rule in chosen)}")
    chosen = [rule for rule in chosen if not only or rule.id in only]
    with Sessions(index) as store:
        results = check_rules(_piped(store, f"{len(chosen)} rule(s)", command="check", verb="checking"), chosen)
    if as_json:
        click.echo(json.dumps([result.to_dict() for result in results], ensure_ascii=False, indent=2))
        return
    width = max(len("rule"), *(len(rule.id) for rule in chosen))
    click.echo(f"{'rule':<{width}}  followed  broken  unknown   n/a")
    for result in results:
        counts = result.to_dict()["sessions"]
        click.echo(f"{result.rule.id:<{width}}  {counts['followed']:>8}  {counts['broken']:>6}  {counts['unknown']:>7}"
                   f"  {counts['not applicable']:>4}")
    for result in results if show else []:
        found = [(check, moment) for check in result.checks for moment in check.moments if moment.verdict == show]
        if found:
            click.echo(f"\n{result.rule.id}: {show} {len(found)} time(s)"
                       + (f", the first {limit}" if len(found) > limit else ""))
        for check, moment in found[:limit]:
            click.echo(f"  {check.native_id[:12]}  {moment.event_id}  {_one_line(moment.act, 90)}"
                       + (f"\n      {moment.why}" if moment.why else ""))


@sessions.command("install", aliases=["i"])
@click.argument("references", nargs=-1)
@click.option("--to", "target", required=True, type=click.Choice(INSTALLABLE),
              help="Harness that should be able to resume the session.")  # fmt: skip
@click.option("--trajectory", type=click.IntRange(min=0), help="Only this trajectory (single session).")
@click.option("--through", is_flag=True, help="The session up to and including --trajectory.")
@click.option("--home", type=click.Path(file_okay=False, path_type=Path),
              help="Harness home to install into (default: the harness's own, e.g. ~/.codex).")  # fmt: skip
@click.option("--overwrite", is_flag=True, help="Replace a session already installed under the same ID.")
@click.option("--keep-id", is_flag=True, help="Use the source session's ID instead of a copy ID.")
@click.option("--best-effort", is_flag=True, help="Keep events the target cannot represent as labelled text.")
@click.pass_obj
@_errors
def install_command(index: Path, references: tuple[str, ...], target: str, trajectory: int | None, through: bool,
                    home: Path | None, overwrite: bool, keep_id: bool, best_effort: bool) -> None:  # fmt: skip
    """Install sessions or threads where TARGET finds them, as copies it can resume or fork.

    REFERENCES are session IDs, native IDs, run IDs or unique prefixes. Without them, pipe the results of
    `honed sessions query --json` (or IDs, one per line) in: sessions install whole, threads as themselves.

    \b
      honed sessions install 0f3c2a91 --to codex
      honed sessions install 0f3c2a91 --to claude --trajectory 2 --through
      honed sessions query --json 'harness:claude after:7d select:session' | honed sessions install --to codex
    """
    if through and trajectory is None:
        raise click.UsageError("--through requires --trajectory")
    options: dict[str, Any] = {"home": home, "overwrite": overwrite, "strict": not best_effort, "keep_id": keep_id}
    with Sessions(index) as store:
        if references:
            histories: list[Any] = [store.get(reference) for reference in references]
        elif sys.stdin.isatty():
            raise click.UsageError("give session references, or pipe `honed sessions query --json` results in")
        else:
            histories = _histories(store, _results(store, sys.stdin.read()), roots=False)
            if not histories:
                raise click.ClickException("No sessions selected: the query matched nothing")
        if trajectory is not None:
            if len(histories) != 1 or not isinstance(histories[0], Session):
                raise click.UsageError("--trajectory and --through select from a single session")
            session = histories[0]
            if trajectory >= len(session.trajectories):
                count = len(session.trajectories)
                raise click.ClickException(f"Session has {count} trajectories; use 0..{count - 1}")
            chosen = session.trajectories[trajectory]
            histories = [session.through(chosen) if through else chosen]
            records = [session.metadata]
        else:
            records = [history.metadata for history in histories]
        results = [(record, _try(functools.partial(history.install, target, **options)))
                   for record, history in zip(records, histories, strict=True)]  # fmt: skip
    failed = 0
    for record, outcome in results:
        if isinstance(outcome, Exception):
            failed += 1
            hint = " (use --best-effort)" if isinstance(outcome, UnsupportedConversion) else ""
            click.echo(f"error: {record.native_id}: {outcome}{hint}", err=True)
            continue
        state = "installed" if outcome.imported else "written; import it with the command below"
        click.echo(f"{record.native_id} -> {target} {outcome.session_id} {state}")
        click.echo(f"  {outcome.path}\n  {outcome.command}")
        for note in outcome.transformations if best_effort else ():
            click.echo(f"note: {note}", err=True)
    if failed:
        raise click.ClickException(f"{failed} of {len(results)} session(s) not installed")


def _try(install: Callable[[], InstalledSession]) -> InstalledSession | Exception:
    try:
        return install()
    except (ValueError, OSError) as exc:
        return exc
