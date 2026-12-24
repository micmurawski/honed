Prepare the change for a pull request.

Write .factory/PR.md with the sections of .github/pull_request_template.md: "What and why" (one change: what it does
and the problem it solves, with the pr skill's summary sketch), and "Checks" with each box ticked only when it is
true. Add the pr skill's Evidence (run the tests, lint and docs commands now and show what they print) and Merge
Danger sections after them.

Add the change to CHANGELOG.md under a "## Unreleased" heading at the top (create it if missing), in its Added,
Changed or Fixed subsections, written like the entries below it: whole sentences, commands and flags in backticks,
lines up to 120 characters. Do not change the version. Update README.md only where its quickstart or tables are now
wrong.
