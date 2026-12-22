Analyse .factory/plan.md against .factory/SPEC.md. .factory/tasks.md is the part this run builds, checked by
the factory already. Do not edit any file.

Ask for changes, quoting the task ids, when:
- a requirement or user story has no task, or a task does something the spec does not ask for;
- a task is too big (more than three acceptance criteria, or two unrelated packages);
- an acceptance criterion cannot be tested without a model call, or contradicts the spec;
- a concept or user-visible change has no task that documents it, or a task edits CHANGELOG.md;
- a dependency is missing (including two tasks changing the same file) or unnecessary;
- interfaces between tasks disagree on names or signatures;
- milestone 1 is not usable on its own (it cannot be run or tested end to end), or a later milestone holds what the
  spec needs for that, or milestone 1 holds robustness or polish that could wait.
Approve when none of these apply. Mention nothing else.
