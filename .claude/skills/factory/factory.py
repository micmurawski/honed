"""honed's software factory: from an interview to a reviewed branch with a pull request description.

    fac check .claude/skills/factory/factory.py:factory
    fac run .claude/skills/factory/factory.py:factory --id <slug> --budget 30      # the interview asks what to build
    fac run .claude/skills/factory/factory.py:release --id release-<version> --budget 5 --input version=0.5.0
    .claude/skills/factory/pr.sh <number> [budget]      # review, improve and finish a GitHub pull request

Started from mickro-factory's SDLC starter (`fac new`) and fitted to this repository; README.md says what changed.
"""

from __future__ import annotations

import asyncio
import json
import os
import shlex
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path
from typing import Literal

from mickro_factory import (
    Check,
    Claude,
    Flow,
    Human,
    JsonFile,
    Merge,
    Pass,
    Prompts,
    PromptTemplate,
    Reply,
    Scripted,
    Step,
    Task,
    TaskFile,
    Turn,
    each,
)
from pydantic import BaseModel

HERE = Path(__file__).resolve().parent


def _checkout() -> Path:
    """The main checkout, also when the recipe is run from one of its worktrees: that is where .venv lives."""
    common = subprocess.run(
        ["git", "-C", str(HERE), "rev-parse", "--path-format=absolute", "--git-common-dir"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return Path(common).parent


# Your environment ------------------------------------------------------------------------
# Agents and checks work in worktrees under ~/.mickro-factory, which have no .venv of their own, so every command
# names the main checkout's virtualenv (`pip install -e '.[dev,docs]'`). `python -m` puts the worktree first on
# sys.path, so the worktree's honed is tested, not the editable install's. HONED_BIN overrides the folder.
BIN = Path(os.environ.get("HONED_BIN", _checkout() / ".venv" / "bin"))
BASE = "main"  # the branch a change is compared with, for the checks that look at the diff

PY, RUFF, MYPY = (shlex.quote(str(BIN / name)) for name in ("python", "ruff", "mypy"))
TESTS = f"{PY} -m pytest -q -x"  # the whole suite, ~2 minutes; scripted runtimes, no model calls
FULL_TESTS = f"(git submodule update --init --quiet tests/fastapi || true) && {PY} -m pytest -q"  # + Graphify fixtures
LINT = f"{RUFF} check honed && {MYPY}"  # what ./lint.sh runs
DOCS = f"{PY} -m mkdocs build --strict -q -d site"  # site/ is ignored; no $(...), which agents may not run
COMMANDS = [f"Bash({PY} -m pytest*)", f"Bash({RUFF} *)", f"Bash({MYPY}*)", f"Bash({PY} -m mkdocs *)"]
# Builders may read public sources, such as a benchmark at a pinned commit: fetching, never pushing or posting.
FETCH = [
    "Bash(git fetch *)",
    "Bash(git clone *)",
    "Bash(git ls-remote *)",
    "WebFetch(domain:github.com)",
    "WebFetch(domain:raw.githubusercontent.com)",
]

# Publishing is a one-way door (PyPI files are immutable), so a person does it; docs/development/releases.md.
Publish = Pass("publish", "after the release commit is on main: git tag -a v<version>, push it, gh release create")
Dogfood = Pass("dogfood", "pipx install honed==<version> in a scratch project and run examples/quickstart/run.sh")

# The `pr` flow pushes review fixes as one commit on the pull request's branch, with this trailer.
# A plan comes in milestones, and a run builds the ones FACTORY_MILESTONES names: "1" (the default), "1-2" or "2".
# Later milestones are built by the `milestone` flow, on the branch an earlier run left.
MILESTONES_SETTING = os.environ.get("FACTORY_MILESTONES", "1")

TRAILER = "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
CI_TIMEOUT = 45 * 60  # seconds to wait for the pull request's checks after a push
# ------------------------------------------------------------------------------------------

prompts = Prompts("prompts")
PLUGIN = HERE / "plugin"
READS = ["Read", "Grep", "Glob", "Bash(git diff *)", "Bash(git log *)", "Bash(git show *)", "Bash(git status *)"]
HOUSE = PromptTemplate(prompts.house).fill(tests=TESTS, lint=LINT, docs=DOCS)


def brief(prompt: str) -> str:
    """Every agent gets the house rules first: what honed is, its commands, and what this checkout lacks."""
    return f"{HOUSE}\n\n## Your job\n\n{prompt}"


def claude(*skills: str, runs: list[str] = READS) -> Claude:
    """Claude Code with this recipe's skills. Reviewers only read; builders also run COMMANDS."""
    return Claude(plugins=[PLUGIN], skills=[f"sdlc:{skill}" for skill in skills], allowed_tools=["Skill", *runs])


class SliceTask(Task):
    interfaces: tuple[str, ...] = ()  # what a task provides and uses, so tasks built at once fit
    milestone: int = 1  # milestone 1 is a usable walking skeleton; each later one only adds to it


def parse_milestones(setting: str) -> frozenset[int]:
    """`"2"`, `"1-3"` or `"1,2"` as milestone numbers; a ValueError says what is wrong."""
    chosen: set[int] = set()
    for part in setting.replace(" ", "").split(","):
        first, _, last = part.partition("-")
        try:
            low, high = int(first), int(last or first)
        except ValueError:
            raise ValueError(f"FACTORY_MILESTONES={setting!r}: use a number, a range such as 1-2, or a list") from None
        if low < 1 or high < low:
            raise ValueError(f"FACTORY_MILESTONES={setting!r}: milestones are numbered from 1, low to high")
        chosen.update(range(low, high + 1))
    return frozenset(chosen)


MILESTONES = parse_milestones(MILESTONES_SETTING)


# Checks written in Python ----------------------------------------------------------------


def _changed(workspace: Path, since: str = BASE) -> list[Path]:
    """Files added or modified since this work left `since`, a branch or commit."""
    git = ["git", "-C", str(workspace)]
    base = subprocess.run([*git, "merge-base", "HEAD", since], capture_output=True, text=True, check=False)
    if base.returncode:
        return []
    names = subprocess.run(
        [*git, "diff", "--name-only", "--diff-filter=AM", base.stdout.strip()],
        capture_output=True,
        text=True,
        check=False,
    ).stdout.split()
    # .factory/ holds the factory's notes, such as a pull request's text, not the change.
    return [workspace / n for n in names if (workspace / n).is_file() and not n.startswith(".factory/")]


def _private_markers() -> list[str]:
    """This machine's home folder and git email: neither belongs in a fixture. Fixtures use /Users/alice."""
    email = subprocess.run(["git", "config", "user.email"], capture_output=True, text=True, check=False).stdout.strip()
    return [marker for marker in (str(Path.home()) + "/", email) if marker]


def private_data(check, since: str = BASE) -> list[str]:
    """CONTRIBUTING: session transcripts can hold private data; use small synthetic fixtures, never real ones."""
    problems = []
    markers = _private_markers()
    for path in _changed(check.workspace, since):
        name = path.relative_to(check.workspace).as_posix()
        if path.suffix in {".jsonl", ".sqlite", ".db"} and path.stat().st_size > 64 * 1024:
            problems.append(
                f"{name} is {path.stat().st_size // 1024} KiB: is it a real transcript? Write a small "
                "synthetic fixture instead, as tests/sessions does."
            )
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        found = [marker for marker in markers if marker in text]
        if found:
            problems.append(
                f"{name} contains this machine's {' and '.join(found)}: use a placeholder such as "
                "/Users/alice or someone@example.com."
            )
    return problems


def packaged(check) -> list[str]:
    """Non-Python files are listed by hand in pyproject's package-data, so a new prompt or asset can miss the wheel."""
    workspace = check.workspace
    shutil.rmtree(workspace / "build", ignore_errors=True)  # gitignored; stale files there would end up in the wheel
    with tempfile.TemporaryDirectory() as out:
        built = subprocess.run(
            [str(BIN / "python"), "-m", "pip", "wheel", ".", "--no-deps", "-q", "-w", out],
            cwd=workspace,
            capture_output=True,
            text=True,
            check=False,
        )
        if built.returncode:
            return [f"Building the wheel failed:\n{built.stderr[-4000:]}"]
        with zipfile.ZipFile(next(Path(out).glob("*.whl"))) as wheel:
            shipped = set(wheel.namelist())
    source = sorted(
        path.relative_to(workspace).as_posix()
        for path in (workspace / "honed").rglob("*")
        if path.is_file() and "__pycache__" not in path.parts
    )
    return [
        f"{name} is not in the wheel: add it to [tool.setuptools.package-data] in pyproject.toml"
        for name in source
        if name not in shipped
    ]


def _milestone(task: dict) -> int:
    """A task's milestone: a parsed task list keeps it as text, and a task without one is in milestone 1."""
    return int(task.get("milestone") or 1)


def selected(plan: list[dict], chosen: frozenset[int]) -> list[dict]:
    """The tasks of the chosen milestones, in the plan's order. A milestone before them was built by an earlier run,
    so dependencies on its tasks are dropped."""
    built = {task["id"] for task in plan if _milestone(task) < min(chosen)}
    return [
        {**task, "depends_on": [d for d in task.get("depends_on", []) if d not in built]}
        for task in plan
        if _milestone(task) in chosen
    ]


def plan_problems(plan: list[dict], tasks: list[dict], chosen: frozenset[int]) -> list[str]:
    """What is wrong with a plan's milestones, and with the task list that builds the chosen ones."""
    milestone = {task["id"]: _milestone(task) for task in plan}
    numbers = sorted(set(milestone.values()))
    problems = []
    if numbers != list(range(1, len(numbers) + 1)):
        problems.append(f".factory/plan.md: milestones must be numbered 1, 2, 3 without gaps, not {numbers}")
    for task in plan:
        for need in task.get("depends_on", []):
            if milestone.get(need, 0) > milestone[task["id"]]:
                problems.append(
                    f"{task['id']} (milestone {milestone[task['id']]}) depends on {need} (milestone "
                    f"{milestone[need]}): a milestone may use only its own and earlier ones"
                )
    if missing := sorted(chosen - set(numbers)):
        problems.append(f"FACTORY_MILESTONES asks for milestone {missing}, which the plan does not have")
    elif chosen != set(range(min(chosen), max(chosen) + 1)):
        problems.append(f"FACTORY_MILESTONES={MILESTONES_SETTING!r} skips a milestone")
    want = selected(plan, chosen)
    if [task["id"] for task in tasks] != [task["id"] for task in want]:
        problems.append(
            "copy .factory/tasks.md from .factory/plan.md: it must hold exactly the tasks of milestone(s) "
            f"{MILESTONES_SETTING}, in the plan's order ({', '.join(t['id'] for t in want) or 'none'})"
        )
    else:
        for have, need in zip(tasks, want, strict=True):
            if _milestone(have) != _milestone(need):
                problems.append(f"{have['id']}: **Milestone:** differs between .factory/tasks.md and plan.md")
            for field in sorted((set(have) | set(need)) - {"milestone"}):
                if have.get(field) != need.get(field):
                    problems.append(f"{have['id']}: **{field}** differs between .factory/tasks.md and plan.md")
    return problems


def _build_costs(home: Path) -> list[float]:
    """Cost per task of the builds this machine finished with the honed factory, from their status files."""
    costs = []
    for status in sorted(home.glob("runs/*/status.json")):
        try:
            data = json.loads(status.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if data.get("flow") not in {"honed-sdlc", "honed-milestone"}:
            continue
        for agent in data.get("agents", []):
            if agent.get("name") == "tasks" and agent.get("state") == "finished" and agent.get("tasks"):
                costs.append(float(agent.get("cost") or 0) / len(agent["tasks"]))
    return costs


def estimate(plan: list[dict], chosen: frozenset[int], home: Path) -> str:
    """A rough estimate per milestone, from the median cost per task of earlier builds; none without them."""
    costs = sorted(_build_costs(home))
    per_task = costs[len(costs) // 2] if costs else None
    lines = ["# Milestones", ""]
    for number in sorted({_milestone(task) for task in plan}):
        count = sum(1 for task in plan if _milestone(task) == number)
        cost = f", about ${count * per_task:,.0f} to build" if per_task is not None else ""
        mark = " (built by this run)" if number in chosen else ""
        lines.append(f"- Milestone {number}: {count} task{'s' * (count != 1)}{cost}{mark}")
    lines.append("")
    if per_task is None:
        lines.append("No finished build on this machine to estimate from: watch the first tasks' cost with `fac top`.")
    else:
        lines.append(
            f"From the median of {len(costs)} earlier build(s), ${per_task:,.2f} per task, hardening and review "
            "not included. A task's cost varies a lot with its size, so read this as an order of magnitude."
        )
    return "\n".join(lines) + "\n"


def milestone_plan(check) -> list[str]:
    """The plan's milestones fit together, .factory/tasks.md builds exactly the chosen ones, and an estimate is
    written to .factory/MILESTONES.md for the person who approves the plan."""
    plan, tasks = check.artifacts["plan"], check.artifacts["tasks"]
    problems = plan_problems(plan, tasks, MILESTONES)
    if not problems:
        home = Path(os.environ.get("FACTORY_HOME", Path.home() / ".mickro-factory"))
        (check.workspace / ".factory" / "MILESTONES.md").write_text(estimate(plan, MILESTONES, home), encoding="utf-8")
    return problems


def _nested_repositories(cwd: Path) -> list[str]:
    """Untracked folders that are git repositories of their own, such as a source a builder cloned to read.
    `git add -A` would record them as embedded repositories (a gitlink nobody can check out), so they stay out.
    Submodules are tracked and keep whatever commit HEAD records."""
    listed = _run(cwd, "git", "ls-files", "--others", "--exclude-standard", "--directory", "-z")
    return [path.rstrip("/") for path in listed.split("\0") if path.endswith("/") and (cwd / path / ".git").exists()]


def open_pull_request(turn: Turn) -> Reply:
    """After approve-pr: commit what the last steps left, without .factory/ and nested repositories, on a branch
    named after the run, push it and open the pull request against BASE with .factory/PR.md as its body."""
    cwd = turn.cwd
    body_file = cwd / ".factory" / "PR.md"
    if not body_file.exists():
        return Reply("blocked", summary="There is no .factory/PR.md to open the pull request with.")
    run_branch = _run(cwd, "git", "branch", "--show-current")
    branch = os.environ.get("FACTORY_PR_BRANCH") or run_branch.removeprefix("factory/").removesuffix("/main")
    branch = branch.replace("/", "-") or "factory-change"
    nested = _nested_repositories(cwd)
    with tempfile.TemporaryDirectory() as scratch:
        index = {**os.environ, "GIT_INDEX_FILE": str(Path(scratch) / "index")}

        def git(*args: str) -> str:
            return subprocess.run(
                ["git", *args], cwd=cwd, env=index, capture_output=True, text=True, check=True
            ).stdout.strip()

        git("read-tree", "HEAD")
        git("add", "-A", "--", ".", *(f":(exclude){path}" for path in nested))
        git("rm", "-r", "-q", "--cached", "--ignore-unmatch", ".factory")
        tree = git("write-tree")
        message = f"Drop factory documents and commit the pull request's last changes\n\n{TRAILER}\n"
        commit = git("commit-tree", tree, "-p", "HEAD", "-m", message)
    spec = cwd / ".factory" / "SPEC.md"
    heading = next((line for line in spec.read_text(encoding="utf-8").splitlines() if line.startswith("# ")), "")
    title = os.environ.get("FACTORY_PR_TITLE") or heading.removeprefix("# ").removeprefix("Spec: ").strip()
    body = (
        body_file.read_text(encoding="utf-8").rstrip()
        + "\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)\n"
    )
    _run(cwd, "git", "push", "--force-with-lease", "origin", f"{commit}:refs/heads/{branch}")
    existing = _run(cwd, "gh", "pr", "list", "--head", branch, "--state", "open", "--json", "url", "-q", ".[0].url")
    if existing:
        url = existing
        _run(cwd, "gh", "pr", "edit", url, "--body", body)
    else:
        url = _run(
            cwd, "gh", "pr", "create", "--base", BASE, "--head", branch, "--title", title or branch, "--body", body
        )
    left_out = f" Left out nested repositories: {', '.join(nested)}." if nested else ""
    return Reply("done", summary=f"Pushed {commit[:10]} to {branch} and opened {url}.{left_out}")


Tests = Check("tests", TESTS)
FullTests = Check("full-tests", FULL_TESTS)
Lint = Check("lint", LINT)
Docs = Check("docs", DOCS)
Private = Check("private-data", private_data)
Milestones = Check("milestones", milestone_plan, inputs=["plan", "tasks"])
Packaged = Check("packaged", packaged)

# The steps -------------------------------------------------------------------------------
reader = claude()
BUILDS = READS + COMMANDS + FETCH
builder = claude("tdd", "codebase-design", "diagnosing-bugs", "verification-before-completion", runs=BUILDS)
fixer = claude("diagnosing-bugs", "verification-before-completion", runs=BUILDS)

# The factory's own documents live in .factory/ on the run's branch; the skill drops them before a pull request.
Interview = Step(
    "interview",
    claude("grilling", runs=[*READS, "Bash(gh issue view *)"]),  # you may point it at an issue instead of describing
    brief(prompts.interview),
    outputs={"requirements": ".factory/REQUIREMENTS.md"},
    interactive=True,
)
Spec = Step("spec", reader, brief(prompts.spec), inputs=["requirements"], outputs={"spec": ".factory/SPEC.md"})
SpecReview = Step("spec-review", reader, brief(prompts.spec_review), inputs=["requirements", "spec"])
PLANNED = {"plan": TaskFile(".factory/plan.md", SliceTask), "tasks": TaskFile(".factory/tasks.md", SliceTask)}
Plan = Step(
    "plan",
    reader,
    brief(PromptTemplate(prompts.plan).fill(milestones=MILESTONES_SETTING)),
    inputs=["spec"],
    outputs=PLANNED,
)
PlanReview = Step("plan-review", reader, brief(prompts.plan_review), inputs=["spec", "plan", "tasks"])
Carry = Step(  # the next milestone of a plan an earlier run made, on the branch it left
    "carry",
    reader,
    brief(PromptTemplate(prompts.carry).fill(milestones=MILESTONES_SETTING)),
    outputs={"spec": ".factory/SPEC.md", **PLANNED},
)
Code = Step("code", builder, brief(prompts.code), inputs=["task", "spec"])
TaskReview = Step("task-review", reader, brief(prompts.task_review), inputs=["task", "spec"])
Harden = Step("harden", fixer, brief(prompts.harden), inputs=["spec"])
BranchReview = Step(
    "branch-review", claude("code-review", runs=READS + COMMANDS), brief(prompts.branch_review), inputs=["spec"]
)
PullRequest = Step(
    "pull-request",
    claude("pr", runs=BUILDS),
    brief(prompts.pull_request),
    inputs=["spec"],
    outputs={"pr": ".factory/PR.md"},
)
ReleasePrep = Step(
    "release-prep",
    claude("verification-before-completion", runs=[*READS, *COMMANDS, "Bash(git tag -l*)"]),
    brief(prompts.release),
    inputs=["version"],
    outputs={"release": ".factory/RELEASE.md"},
)

# The line --------------------------------------------------------------------------------
Specified = (Spec * SpecReview).limit(3) * Human("approve-spec", "Answer the spec's open questions, then approve.")
APPROVE_PLAN = (
    "Is this the right split into tasks and milestones? .factory/MILESTONES.md has an estimate. This run builds "
    f"milestone(s) {MILESTONES_SETTING}; FACTORY_MILESTONES chooses others."
)
Planned = (Plan * Milestones * PlanReview).limit(3) * Human("approve-plan", APPROVE_PLAN)
Built = each(
    (Code * Tests * Lint * Private * TaskReview).limit(5) * Merge(verify=f"{TESTS} && {LINT}"),
    over="tasks",
    concurrency=2,  # each round runs the ~2 minute suite; more at once mostly waits on the CPU
    model=SliceTask,
)
Hardened = (Harden * FullTests * Lint * Docs * Packaged * Private * BranchReview).limit(3)
OpenPR = Step("open-pr", Scripted(open_pull_request), "Push the branch and open the pull request.")
Proposed = (
    PullRequest
    * Human("approve-pr", f"Read .factory/PR.md and the diff. Approve, and the run opens the PR against {BASE}.")
    >> OpenPR
)

factory = Flow(
    Interview >> Specified >> Planned >> Built >> Hardened >> Proposed,
    Built - "incomplete" >> Human("help", "Some tasks did not finish. See why, then fix them or stop."),
    name="honed-sdlc",
)

# The next milestone of a plan: start it in a worktree of the branch an earlier run left (factory/<id>/main, with its
# .factory/), with FACTORY_MILESTONES naming the milestone to build.
milestone = Flow(
    (Carry * Milestones).limit(3) * Human("approve-plan", APPROVE_PLAN) >> Built >> Hardened >> Proposed,
    Built - "incomplete" >> Human("help", "Some tasks did not finish. See why, then fix them or stop."),
    name="honed-milestone",
)

release = Flow(
    (ReleasePrep * FullTests * Lint * Docs * Packaged).limit(3)
    * Human("approve-release", "Read .factory/RELEASE.md and the diff: version, changelog, checks.")
    >> Publish
    >> Dogfood,
    name="honed-release",
)


# The pull request line -------------------------------------------------------------------
# Review a GitHub pull request, fix what can be fixed without its author, push the fixes as one commit after you
# approve, keep fixing until its CI is green, and post the review as a comment. Merging stays with a person.
# Start it with pr.sh, which checks the pull request's head out first: a run starts from its workspace's HEAD.


class PullRequestInfo(BaseModel):
    number: int
    url: str
    title: str
    base_ref: str  # the branch it merges into: not always main, as pull requests can be stacked
    base_sha: str  # what the review and the private-data check compare with
    head_ref: str  # the branch fixes are pushed to
    head_sha: str  # the commit reviewed; the first push must sit on top of it
    push_to: str  # a remote name, or the head repository's URL for a fork
    can_push: (
        bool  # False: a fork that doesn't allow maintainer edits, or no write access; the patch goes in the comment
    )


class Finding(BaseModel):
    id: str
    severity: Literal["must-fix", "should-fix", "question"]
    problem: str
    fix: str = ""
    file: str = ""
    line: int | None = None
    source: str = "factory"  # or the login of the reviewer whose comment on the pull request it comes from
    for_author: bool = False  # needs the author's decision, so the factory leaves it


def _run(cwd: Path, *command: str, check: bool = True) -> str:
    done = subprocess.run(command, cwd=cwd, capture_output=True, text=True, check=False)
    if check and done.returncode:
        raise RuntimeError(f"`{' '.join(command)}` failed: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout.strip()


def _gh_json(cwd: Path, *command: str) -> object:
    return json.loads(_run(cwd, "gh", *command) or "null")


def _push_target(cwd: Path, owner: str, name: str) -> str:
    """The remote that points at the head repository, else its URL (gh's credential helper signs in)."""
    for line in _run(cwd, "git", "remote", "-v").splitlines():
        remote, url, kind = line.split()
        if kind == "(push)" and url.removesuffix(".git").lower().endswith(f"{owner}/{name}".lower()):
            return remote
    return f"https://github.com/{owner}/{name}.git"


def fetch_pull_request(turn: Turn) -> Reply:
    """Write the pull request's facts to .factory/pr.json and its conversation to .factory/PR-CONTEXT.md."""
    cwd, number = turn.cwd, str(turn.inputs["pr"])
    fields = (
        "number,url,title,body,state,author,baseRefName,baseRefOid,headRefName,headRefOid,headRepository,"
        "headRepositoryOwner,isCrossRepository,maintainerCanModify,comments,reviews,files"
    )
    pr = _gh_json(cwd, "pr", "view", number, "--json", fields)
    assert isinstance(pr, dict)
    if pr["state"] != "OPEN":
        return Reply("blocked", summary=f"#{number} is {pr['state'].lower()}, not open.")
    head = _run(cwd, "git", "rev-parse", "HEAD")
    if _run(cwd, "git", "cat-file", "-t", pr["baseRefOid"], check=False) != "commit":
        return Reply(
            "blocked",
            summary=f"The base {pr['baseRefName']} at {pr['baseRefOid'][:10]} is not fetched. "
            "Start it with pr.sh, which fetches it.",
        )
    if head != pr["headRefOid"]:
        return Reply(
            "blocked",
            summary=f"The run started at {head[:10]}, but #{number}'s head is "
            f"{pr['headRefOid'][:10]}. Start it with pr.sh, which checks the head out first.",
        )
    owner, name = pr["headRepositoryOwner"]["login"], pr["headRepository"]["name"]
    repo = _gh_json(cwd, "repo", "view", "--json", "nameWithOwner,viewerPermission")
    assert isinstance(repo, dict)
    writes = repo["viewerPermission"] in {"ADMIN", "MAINTAIN", "WRITE"}
    info = PullRequestInfo(
        number=pr["number"],
        url=pr["url"],
        title=pr["title"],
        base_ref=pr["baseRefName"],
        base_sha=pr["baseRefOid"],
        head_ref=pr["headRefName"],
        head_sha=pr["headRefOid"],
        push_to=_push_target(cwd, owner, name),
        can_push=writes and (not pr["isCrossRepository"] or pr["maintainerCanModify"]),
    )
    inline = _gh_json(cwd, "api", "--paginate", f"repos/{repo['nameWithOwner']}/pulls/{number}/comments")
    lines = [
        f"# #{pr['number']} {pr['title']}",
        "",
        f"{pr['url']} by @{pr['author']['login']}, from {pr['headRefName']} into {pr['baseRefName']}.",
        "",
        "## Description",
        "",
        pr["body"] or "(none)",
        "",
        "## Changed files",
        "",
        *[f"- {f['path']} (+{f['additions']} -{f['deletions']})" for f in pr["files"]],
        "",
        "## Reviews",
        "",
        *[f"- @{r['author']['login']} {r['state'].lower()}: {r['body'] or '(no text)'}" for r in pr["reviews"]],
        "",
        "## Comments on lines",
        "",
        *[
            f"- @{c['user']['login']} on {c['path']}:{c.get('line') or c.get('original_line')}: {c['body']}"
            for c in inline or []
        ],
        "",
        "## Conversation",
        "",
        *[f"- @{c['author']['login']}: {c['body']}" for c in pr["comments"]],
    ]
    folder = cwd / ".factory"
    folder.mkdir(exist_ok=True)
    (folder / "PR-CONTEXT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (folder / "pr.json").write_text(info.model_dump_json(indent=2) + "\n", encoding="utf-8")
    can = "can" if info.can_push else "cannot"
    return Reply("done", summary=f"#{number} at {head[:10]}; the factory {can} push to {info.head_ref}.")


def pr_private_data(check) -> list[str]:
    """private_data, for everything the pull request changes on top of its own base."""
    return private_data(check, PullRequestInfo.model_validate(check.artifacts["pr_meta"]).base_sha)


def push_fixes(turn: Turn) -> Reply:
    """Push the work, without .factory/, as one commit on top of what the pull request's branch holds."""
    cwd, info = turn.cwd, PullRequestInfo.model_validate(turn.inputs["pr_meta"])
    if not info.can_push:
        return Reply("done", summary="Cannot push to this pull request; the comment carries the patch.")
    pushed = cwd / ".factory" / "pushed"
    parent = pushed.read_text().strip() if pushed.exists() else info.head_sha
    remote = _run(cwd, "git", "ls-remote", info.push_to, f"refs/heads/{info.head_ref}").split()
    if not remote or remote[0] != parent:
        return Reply(
            "blocked",
            summary=f"{info.head_ref} moved on GitHub while the factory worked (expected "
            f"{parent[:10]}). Nothing was pushed; start again from the new head.",
        )
    with tempfile.TemporaryDirectory() as scratch:
        index = {**os.environ, "GIT_INDEX_FILE": str(Path(scratch) / "index")}

        def git(*args: str) -> str:
            return subprocess.run(
                ["git", *args], cwd=cwd, env=index, capture_output=True, text=True, check=True
            ).stdout.strip()

        git("read-tree", "HEAD")
        git("add", "-A")
        git("rm", "-r", "-q", "--cached", "--ignore-unmatch", ".factory")
        tree = git("write-tree")
        if tree == git("rev-parse", f"{parent}^{{tree}}"):
            return Reply("done", summary="Nothing to push: the pull request already holds this work.")
        message = f"Address review findings on #{info.number}\n\nFrom honed's factory (pr flow).\n\n{TRAILER}\n"
        commit = git("commit-tree", tree, "-p", parent, "-m", message)
    _run(cwd, "git", "push", info.push_to, f"{commit}:refs/heads/{info.head_ref}")
    pushed.write_text(commit + "\n")
    return Reply("done", summary=f"Pushed {commit[:10]} to {info.head_ref}.")


async def ci_green(check) -> list[str]:
    """Wait for the pull request's checks on its newest head; their failures go back as feedback."""
    info = PullRequestInfo.model_validate(check.artifacts["pr_meta"])
    pushed = check.workspace / ".factory" / "pushed"
    expected = pushed.read_text().strip() if pushed.exists() and info.can_push else info.head_sha

    async def gh(*args: str) -> tuple[int, str]:
        process = await asyncio.create_subprocess_exec(
            "gh", *args, cwd=check.workspace, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT
        )
        out, _ = await process.communicate()
        return process.returncode or 0, out.decode(errors="replace")

    try:
        async with asyncio.timeout(CI_TIMEOUT):
            while (await gh("pr", "view", str(info.number), "--json", "headRefOid", "-q", ".headRefOid"))[
                1
            ].strip() != expected:
                await asyncio.sleep(10)
            await asyncio.sleep(20)  # let GitHub register the checks of the new head
            code, output = await gh("pr", "checks", str(info.number), "--watch", "--fail-fast", "--interval", "30")
    except TimeoutError:
        return [f"The checks of #{info.number} did not finish within {CI_TIMEOUT // 60} minutes."]
    if code == 0 or "no checks reported" in output:
        return []
    return [
        (
            f"CI failed on {expected[:10]}. `gh pr checks {info.number}` printed:\n{output[-4000:]}\n"
            "Read the failing jobs' logs with `gh run view <run-id> --log-failed`."
        )
    ]


def post_comment(turn: Turn) -> Reply:
    """Post the approved review comment, with what the factory pushed."""
    cwd, info = turn.cwd, PullRequestInfo.model_validate(turn.inputs["pr_meta"])
    pushed = cwd / ".factory" / "pushed"
    body = (cwd / ".factory" / "COMMENT.md").read_text(encoding="utf-8").rstrip()
    if pushed.exists():
        body += f"\n\nFixes pushed as {pushed.read_text().strip()}; CI passed on it."
    body += "\n\n<sub>Reviewed by honed's factory and approved by a maintainer before posting.</sub>\n"
    _run(cwd, "gh", "pr", "comment", str(info.number), "--body", body)
    return Reply("done", summary=f"Commented on {info.url}.")


PR_READS = [*READS, "Bash(gh pr view *)", "Bash(gh pr diff *)"]
CI_READS = [*READS, *COMMANDS, "Bash(gh pr checks *)", "Bash(gh run view *)"]

Context = Step(
    "pr-context",
    Scripted(fetch_pull_request),
    "Collect the pull request's facts and conversation.",
    inputs=["pr"],
    outputs={"pr_meta": JsonFile(".factory/pr.json", PullRequestInfo), "context": ".factory/PR-CONTEXT.md"},
)
PrReview = Step(
    "pr-review",
    claude("code-review", runs=[*PR_READS, *COMMANDS]),
    brief(prompts.pr_review),
    inputs=["context", "pr_meta"],
    outputs={"findings": JsonFile(".factory/findings.json", list[Finding])},
    routes=["clean"],
)
Improve = Step("improve", builder, brief(prompts.improve), inputs=["context", "findings"])
VerifyFixes = Step("verify-fixes", claude(runs=PR_READS), brief(prompts.verify_fixes), inputs=["context", "findings"])
Summary = Step(
    "summary",
    claude(runs=PR_READS),
    brief(prompts.summary),
    inputs=["context", "pr_meta"],  # and .factory/findings.json, which pr-review writes on both of its routes
    outputs={"comment": ".factory/COMMENT.md"},
)
Push = Step("push", Scripted(push_fixes), "Push the fixes to the pull request.", inputs=["pr_meta"])
CiFix = Step(
    "ci-fix",
    claude("diagnosing-bugs", "verification-before-completion", runs=CI_READS),
    brief(prompts.ci_fix),
    inputs=["context", "pr_meta"],
)
Ci = Check("ci", ci_green, inputs=["pr_meta"], timeout=CI_TIMEOUT)
PrPrivate = Check("private-data", pr_private_data, inputs=["pr_meta"])
Comment = Step("comment", Scripted(post_comment), "Post the review comment.", inputs=["pr_meta", "comment"])

Improved = (Improve * Tests * Lint * Docs * Packaged * PrPrivate * VerifyFixes).limit(3)
Approved = Summary * Human(
    "approve-push",
    "Read .factory/COMMENT.md and `git diff <head_sha>` (see .factory/pr.json). Approve to push "
    "the fixes and keep CI green; the comment is posted when it is.",
)
Finished = ((CiFix >> Push) * Ci).limit(3)

pr = Flow(
    Context >> PrReview >> Improved >> Approved >> Finished >> Comment,
    PrReview - "clean" >> Approved,
    Finished - "exhausted"
    >> Human("ci-help", "CI still fails after 3 rounds. Approve to post the comment anyway.")
    >> Comment,
    name="honed-pr",
)
