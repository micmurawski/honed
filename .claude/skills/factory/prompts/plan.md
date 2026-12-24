Split the spec into tasks for engineers who each see only their own task and the spec. Write them all to
.factory/plan.md, grouped into milestones, then copy the tasks of the milestone(s) this run builds into
.factory/tasks.md.

Rules for milestones:
- Milestone 1 is a walking skeleton: the smallest end-to-end version that someone can use and that proves the
  design, with its tests and the documentation it needs. Robustness, edge cases, migrations and polish come later,
  unless the spec makes them part of the core.
- Each later milestone only adds: it may depend on tasks of its own and earlier milestones, never of later ones.
- If the spec marks parts for later, put them in later milestones. A small spec can be one milestone.
- Before the first task, write a short section per milestone: what someone can do once it is built, and which spec
  stories it covers. Give each task its **Milestone:** number.
- This run builds milestone(s) {milestones}. .factory/tasks.md holds exactly their tasks, copied from
  .factory/plan.md word for word in the same order. Leave out any dependency on a task of an earlier milestone: an
  earlier run built it. A check compares the two files and writes .factory/MILESTONES.md with an estimate.

Rules for tasks:
- Vertical slices: each task delivers a narrow but complete path, from the CLI or Python API down to storage, and
  can be verified on its own. Refactoring that later tasks need comes first.
- Small: one task fits one focused session. Split a task that has more than three acceptance criteria, "and" in its
  goal, or that touches two unrelated packages.
- Documentation goes with the behaviour: the task that changes a concept updates docs/concepts.md, and the task that
  changes what users see updates its guide and docs/reference/cli.md. No task edits CHANGELOG.md or the version: the
  pull request step does.
- Testable: every acceptance criterion is a behaviour a test can prove without a model call. Copy exact values from
  the spec, such as names, flags and formats. Avoid vague words.
- Interfaces: list what the task provides to others and uses from others, with exact names and signatures, so tasks
  built at the same time fit together.
- Dependencies are real: a task depends on another only if it cannot be done without it. Two tasks that would change
  the same file (docs/concepts.md, honed/cli.py, pyproject.toml are common) depend on each other, so they do not
  conflict.
- Order: risky and foundational work first. For wide changes, expand, then migrate in batches, then contract.
- No code and no file paths in goals, except signatures under Interfaces.

Before you finish, check that every requirement in the spec is covered by a task of some milestone, that names agree
across tasks, and that nothing is left to decide. If the spec still has open questions that change the plan, finish
with blocked and list them.
