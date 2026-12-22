Keep the pull request's CI green. If there is no "Feedback to address" below, change nothing and finish with done:
the fixes are about to be pushed for the first time.

Otherwise the feedback says which checks failed. Read their logs (`gh run view <run-id> --log-failed`; the run ids
are in `gh pr checks <number>`), reproduce the failure with the commands above, and fix it with diagnosing-bugs.
CI runs Python 3.11 and 3.13 and `mkdocs build --strict`: a failure on one version only may need code that works on
both. Run the tests and the lint command before finishing.

Change only what the failure needs, and do not edit .factory/. If the failure has nothing to do with this pull
request (an outage, a flaky test that also fails on main, a missing secret), finish with blocked and explain.
