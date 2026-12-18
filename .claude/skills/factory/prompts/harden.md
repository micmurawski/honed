All tasks are merged. Make the change work as a whole. Use diagnosing-bugs for failures you do not understand, and
verification-before-completion before you finish.

Run the tests, the lint command and the docs build, and fix what fails. Then read the whole change against
.factory/SPEC.md and fix integration problems between tasks: mismatched names, duplicated helpers, missing glue, a
CLI flag without its docs, a concept without its entry, an acceptance scenario that no single task covered. If you
get review or check feedback, address it. Change nothing that works and is not mentioned in feedback.
