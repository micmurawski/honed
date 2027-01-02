# The /evolve recipe: the last week's sessions → take the reflections made on them already → reflect on the rest →
# curate. Edit freely.
"""How a round of `honed evolve` proposes a new version.

`honed evolve` runs `propose(evolution)` and turns what it returns into the proposal. The round is a flow — find the
sessions, partition them by what earlier reflections cover, source those reflections, reflect on the rest, curate —
so `evolution.track` can show it live at .honed/cache/progress.html, with the round's log (`evolution.log`) in a tab.
The prompts are the Markdown files in prompts/ next to this script.

Reflections are made two ways: during a session, by its own agent (the /reflect skill, `mode: in-session`), and here,
by a reflector handed the session (`mode: handoff`). Both are kept in the session index, beside the sessions they
judge (`honed sessions query 'select:reflection'`), so a round reflects only on what no reflection covers yet.
"""

from collections import Counter
from datetime import timedelta
from pathlib import Path

from honed.curation import Curator
from honed.evolve import FAILURE_MODES, SCHEMA, USEFULNESS, Evolution, Partition
from honed.flow import Flow
from honed.flow.decorators import node
from honed.reflection import Prompt, Reflection, ReflectionError, Reflector
from honed.resources import AgentConfig
from honed.sessions import Session, Thread
from honed.sessions.analysis.aeg import focus, session_failures
from honed.verification import Evals, Verifier

PROMPTS = Path(__file__).parent / "prompts"
REFLECT, CURATE = (Prompt.load(PROMPTS / f"{name}.md") for name in ("reflect", "curate"))
HARNESS = "claude"  # Whose sessions are read: the harness this project evolves (set at install).
RUNTIME = "claude"  # Runs every reflection and the curation.
WINDOW = timedelta(days=7)
MIN_SESSIONS = 3
BUDGET: float | None = None  # In USD: stop before reflecting when the round is estimated to cost more (e.g. 2.0).
TIMEOUT = 900  # Seconds an agent's turn may take before it counts as stalled and fails.
# Where reflectors and the curator run: None on this machine, or a container, e.g.
# Docker("honed-agent", env_file="~/.config/honed/claude.env"), from honed.sandbox (see docs/reference/runtimes.md).
SANDBOX = None
# What of a session the reflector is handed: "session" (all of it, subagent threads appended to the main one as if
# the same agent went on) or "root" (only the root thread, the main agent's own run; subagents show as their calls).
REFLECT_ON = "session"
# Failure modes found by rules in each session left to reflect on (premature_done, no_verification, step_repetition,
# …; cheap, no model calls). FOCUS and SELECT use them independently:
# FOCUS: True hands a session's findings to its reflector as hints of where to look; it changes no session's fate.
FOCUS = True
# SELECT: which of the sessions no reflection covers yet (or covers only partly) are reflected on.
#   "all"       every one of them (the default).
#   "findings"  only those where the rules found a failure mode: the reflection budget goes where there is evidence,
#               and the estimate and BUDGET count only those. The rest are left out of this round (not marked: the
#               next round looks at them again); sessions that went well, where a reflection would rate lines
#               helpful, are skipped too, so the curator sees mostly what hurt.
# Sessions already covered are sourced either way: SELECT only decides what is reflected on anew.
SELECT = "all"
# Reflections made already (in the sessions themselves by /reflect, or by earlier rounds, a stopped or discarded one
# included) are taken, not made again, when they ask the same question: the reflect prompt's text or its
# name@version (bump its version to ask anew). A partly covered session is reflected on from where they stop.
TAIL_MIN_EVENTS = 20  # A shorter tail is not worth a reflection: the session counts as covered.
# Verify the proposal: a folder of skill evals, <skill>/evals/evals.json, in the format of
# https://agentskills.io/skill-creation/evaluating-skills. Keep it out of the agent's files, so the curator cannot
# change what judges it. Each eval runs RUNS times with the proposal and with the release, in SANDBOX (required: the
# agent runs commands), and is graded; benchmark.json goes into the round's folder, and a summary is committed to the
# proposal's verifications.jsonl, which the report's Lineage view reads. None skips verification. A relative path is
# taken from the project. A path that is not a folder of evals stops the round before it starts.
EVALS: Path | None = None
RUNS = 1


def choose_sessions(evolution: Evolution, sessions: list[Session]) -> list[Session]:
    """Which of the sessions found this round learns from. Yours to change: those of one kind of work, the longest, a
    sample, …; here, all of them. One left out has no part in the round: it is not reflected on, and reflections made
    on it already are not used. ``session.metadata`` has its ``title``, ``started_at`` and ``harness``."""
    return sessions


def choose_reflections(evolution: Evolution, reflections: list[Reflection]) -> list[Reflection]:
    """Which reflections the curator works from. Yours to change; here, all of them. Each has its ratings
    (``for item in reflection``: ``item.rating``, ``item.scale``), its ``mode`` and its session
    (``reflection.evidence["session"]``). The ratings of one left out still count in the outline the curator sees:
    leave its session out to avoid that."""
    return reflections


def evals_files(evolution: Evolution) -> list[Path]:
    """The evals.json files under EVALS (none when it is None). Raises ValueError when EVALS is set but is not a
    folder, or holds no <skill>/evals/evals.json: a mistyped path would otherwise skip verification unnoticed."""
    if EVALS is None:
        return []
    folder = Path(EVALS).expanduser()
    if not folder.is_absolute():
        folder = Path(evolution.project) / folder
    if not folder.is_dir():
        raise ValueError(f"EVALS: {folder} is not a folder")
    found = sorted(folder.glob("*/evals/evals.json"))
    if not found:
        raise ValueError(f"EVALS: no <skill>/evals/evals.json in {folder}")
    return found


def history(session):
    """What of ``session`` the reflector is handed (REFLECT_ON). A session with one thread, or without a single root
    thread (a Codex subagent's, whose parent is another session), is handed whole."""
    if REFLECT_ON == "root" and len(session.threads) > 1 and len(session.root_threads) == 1:
        return session.root_thread
    return session


# Each step of the round is a node: a function whose parameters are read from the round's shared state by name, and
# whose returned dict is merged back into it ("return state, action" picks the next step). validate=False passes the
# round's live objects (the evolution, sessions, the candidate worktree) as they are.


@node(validate=False, metadata={"harness": HARNESS, "window": f"{WINDOW.days} days", "min": MIN_SESSIONS})
def find_sessions(evolution: Evolution):
    """The harness's sessions run in this project in the last WINDOW; enough of them to learn from?"""
    evals_files(evolution)  # A wrong EVALS stops the round now, not after reflection and curation are paid for.
    sessions = evolution.sessions(harness=HARNESS, since=WINDOW)  # Never one that ran /evolve.
    evolution.log.info(f"{len(sessions)} {HARNESS} session(s) in the last {WINDOW.days} days")
    for session in sessions:
        evolution.log.info(f"  {session.id}  {session.metadata.started_at}  {session.metadata.title or ''}")
    if len(sessions) < MIN_SESSIONS:
        evolution.nothing(f"{len(sessions)} session(s) in the last {WINDOW.days} days; {MIN_SESSIONS} needed")
        return None, "too few"
    chosen = choose_sessions(evolution, list(sessions))
    if not chosen:
        evolution.nothing(f"none of the {len(sessions)} session(s) was chosen")
        return None, "too few"
    if len(chosen) != len(sessions):
        evolution.log.info(f"chosen: {', '.join(session.id for session in chosen)}")
    return {"sessions": chosen}, "enough"


@node(validate=False)
def too_few():
    """Nothing to propose yet."""


@node(validate=False)
def stop():
    """Estimated only, or over the budget: nothing reflected on."""


@node(validate=False, metadata={"prompt": REFLECT.label, "budget": BUDGET})
def partition(evolution: Evolution, sessions: list):
    """The sessions by what reflections made already cover: covered, partly covered, not reflected on."""
    parts = evolution.partition([history(s) for s in sessions], REFLECT, SCHEMA, tail_min=TAIL_MIN_EVENTS)
    to_reflect = [part.history for part in (*parts.unreflected, *parts.partial)]
    evolution.log.info(f"{parts} (by {REFLECT.label})")
    for label, covered in (("covered", parts.covered), ("partly covered", parts.partial)):
        for part in covered:
            made = ", ".join(sorted(f"{n} {mode}" for mode, n in Counter(r.mode for r in part.reflections).items()))
            tail = f"; {part.tail} event(s) after them" if part.tail else ""
            evolution.log.info(f"  {part.session.id}: {label} by {len(part.reflections)} reflection(s) ({made}){tail}")
    hints = {}
    if FOCUS or SELECT == "findings":  # Rules, no model calls: only where a reflector will look.
        found = session_failures(to_reflect)
        hints = {sid: focus(*found[sid]) for sid in found if found[sid][0]}  # Only with findings.
        for sid, (findings, _) in found.items():
            if findings:
                evolution.log.info(f"  {sid}: {', '.join(sorted({f.mode for f in findings}))}")
        if SELECT == "findings":
            to_reflect = [h for h in to_reflect if found.get(h.session_id, ([], None))[0]]
            evolution.log.info(f"{len(to_reflect)} session(s) with failure findings to reflect on")
    # Size, earlier costs, and what is reused: of what each reflector will be handed.
    estimate = evolution.estimate(to_reflect, RUNTIME, reused=len(parts.covered))
    if evolution.estimate_only:
        evolution.nothing(f"estimate only: {estimate}; {parts}")
        return None, "stop"
    if BUDGET is not None and estimate.cost is not None and estimate.cost > BUDGET:
        evolution.nothing(f"estimated at ${estimate.cost:.2f}, over the budget of ${BUDGET:.2f}")
        return None, "stop"
    return {
        "partition": parts,
        "to_reflect": to_reflect,
        "tails": {part.session.id: part for part in parts.partial},
        "focus": hints if FOCUS else {},
        "candidate": evolution.candidate(),  # A worktree of the installed release.
    }, "go"


@node(validate=False)
def source(evolution: Evolution, candidate: AgentConfig, partition: Partition):
    """The reflections made already on covered and partly covered sessions, into the candidate: no model call."""
    refused = candidate.add_reflections(partition.sourced)
    for identifier, why in refused.items():  # E.g. a citation the files do not have: the rest still count.
        evolution.log.warning(f"{identifier}: not sourced ({why})")
    modes = Counter(reflection.mode for reflection in partition.sourced if reflection.id not in refused)
    evolution.log.info(f"sourced {sum(modes.values())} reflection(s) made already "
                       f"({', '.join(f'{n} {mode}' for mode, n in sorted(modes.items())) or 'none'})")


@node(batch=True, items_key="to_reflect", item="handed", results_key="reflected", validate=False,
      metadata={"runtime": RUNTIME, "prompt": "prompts/reflect.md"})
def reflect(handed: Session | Thread, evolution: Evolution, candidate: AgentConfig, focus: dict, tails: dict):
    """Each session no reflection covers yet (or the tail of one partly covered), reviewed against the installed
    configuration: which lines helped, which hurt."""
    sid = handed.session_id
    tail = tails.get(sid)
    part = f" (root thread {handed.id[:12]}, without its subagents)" if REFLECT_ON == "root" and handed.id != sid \
        else ""
    hints = [hint for hint in (focus.get(sid), _tail_focus(tail)) if hint]
    evolution.log.info(f"{sid}{part}: reflecting with {RUNTIME}"
                       + (f" on its last {tail.tail} event(s)" if tail else "") + "…")
    try:
        reflection = Reflector(RUNTIME, timeout=TIMEOUT, sandbox=SANDBOX).handoff(
            REFLECT, handed, candidate, SCHEMA, provenance=provenance(evolution, handed.session),
            focus="\n\n".join(hints) or None, judged_from=tail.tail_from if tail else None)
    except ReflectionError as error:  # One failed reflection costs its session, not the round.
        evolution.log.warning(f"{sid}: no reflection ({error}); going on without it")
        return
    evolution.record(candidate, reflection)  # In the index too: later rounds find it, whatever this one proposes.
    rated = Counter(item.rating for item in reflection)
    evolution.log.info(f"{sid}: {len(reflection)} rating(s) "
                       f"({', '.join(f'{value} {label}' for label, value in rated.items()) or 'none'})")
    evolution.spend(reflection.reflector.get("usage"), "the reflection")  # A loop's cap counts it.


@node(validate=False, metadata={"runtime": RUNTIME, "prompt": "prompts/curate.md"})
def curate(evolution: Evolution, candidate: AgentConfig):
    """The configuration changed where the reflections show it hurt, and kept where they show it helped."""
    if not evolution.curated(candidate):
        made = candidate.reflections(SCHEMA)
        reflections = choose_reflections(evolution, made)
        if not reflections:
            evolution.nothing("no reflection was chosen to curate from" if made else "no reflection succeeded")
            return None
        modes = Counter(reflection.mode for reflection in reflections)
        evolution.log.info(f"curating with {RUNTIME} from {len(reflections)} reflection(s) "
                           f"({', '.join(f'{n} {mode}' for mode, n in sorted(modes.items()))})…")
        curation = Curator(RUNTIME, timeout=TIMEOUT, sandbox=SANDBOX).curate(
            CURATE.text, reflections, candidate, scales=[USEFULNESS, FAILURE_MODES])
        for commit in curation.commits:
            evolution.log.info(f"  {commit.sha[:10]} {commit.message.splitlines()[0]}")
        evolution.log.info(f"curator: {curation.summary}")
        evolution.spend(curation.curator.get("usage"), "the curation")
    return {"proposal": candidate.reload()}


@node(validate=False, metadata={"runtime": RUNTIME})
def verify(evolution: Evolution, proposal: AgentConfig | None = None):
    """Each skill with evals, run with the proposal and with the release, graded and compared."""
    if proposal is None or EVALS is None:
        return
    if SANDBOX is None:  # The agent under test runs commands: never on this machine from a recipe.
        evolution.log.warning("not verified: verification runs the agent with every tool, so it needs SANDBOX")
        return
    for path in evals_files(evolution):
        evals = Evals.load(path)
        if evals.skill_name not in proposal.skills:
            continue
        into = evolution.folder / "verify" / evals.skill_name
        if (into / "benchmark.json").is_file():
            continue  # Verified before the round stopped.
        evolution.log.info(f"verifying {evals.skill_name}: {len(evals.evals)} eval(s) × {RUNS} run(s)…")
        try:
            benchmark = Verifier(RUNTIME, timeout=TIMEOUT, sandbox=SANDBOX).verify(
                proposal, evals, baseline=evolution.release, runs=RUNS, into=into)
        except ReflectionError as exc:
            evolution.log.warning(f"{evals.skill_name} not verified: {exc}")
            continue
        delta = benchmark.delta
        evolution.log.info(f"  {evals.skill_name}: pass rate {delta['pass_rate']:+.0%} against the release, "
                           f"{delta['time_seconds']:+.0f}s, {delta['tokens']:+.0f} tokens ({into / 'benchmark.json'})")
        if missing := sum(benchmark.no_result.values()):
            evolution.log.warning(f"  {evals.skill_name}: {missing} run(s) have no result and are not in these rates")


def provenance(evolution, session):
    """What the reflector should know about how ``session`` ran: which configuration was installed for it."""
    release = evolution.release
    return (f"The session ran in this project with {release.name} {release.version} installed for "
            f"{session.metadata.harness}: the files you are given, which the harness loaded when the session started.")


def _tail_focus(tail):
    """What a reflector on a partly covered session should judge: what came after the reflections made already."""
    if tail is None:
        return None
    return (f"Earlier reflections already judged this session up to its last {tail.tail} event(s). Judge only what "
            "happened in those last events; earlier ones are context.")


# The round: which step follows which, by the action a step returns.
find_sessions - "too few" >> too_few
find_sessions - "enough" >> partition
partition - "stop" >> stop
partition - "go" >> source >> reflect >> curate >> verify


def propose(evolution: Evolution) -> AgentConfig | None:
    return evolution.track(Flow(start=find_sessions), {"evolution": evolution}).get("proposal")
