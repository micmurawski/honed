An earlier run of the factory planned this change in milestones and built some of them on this branch: its spec is
.factory/SPEC.md and its plan .factory/plan.md. This run builds milestone(s) {milestones}. Do not edit any other file.

1. Read .factory/plan.md and check, in the code and `git log`, that the milestones before {milestones} are built. If
   one is not, or the plan has no such milestone, finish with blocked and say what is missing.
2. Write .factory/tasks.md with exactly the tasks of milestone(s) {milestones}, copied from .factory/plan.md word for
   word in the same order. Leave out any dependency on a task of an earlier milestone: it is built.
3. If the code has moved on since the plan was written so that a task no longer fits (a name or signature it uses
   has changed), change that task in both files the same way, and say what you changed.

A check compares the two files and writes .factory/MILESTONES.md with an estimate.
