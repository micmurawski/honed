Review the change for this task. Do not edit any file.

Do not trust the summary: read the diff and the tests yourself.
1. Spec compliance: is every acceptance criterion met and tested? Is anything missing, anything added that the task
   did not ask for, or anything misunderstood?
2. Interfaces: does the code provide and use them exactly as the task lists them?
3. This repository: tests that call no model, synthetic fixtures, docs/concepts.md and the guides updated where the
   task says, every harness that should change changed, data from earlier versions still read.
4. Quality: correctness, error handling, clear names, no duplication, tests that would fail if the behaviour broke.

Ignore style that ruff and mypy check, and problems that existed before this change. Ask for changes only for real
problems, each with file:line and what to do.
