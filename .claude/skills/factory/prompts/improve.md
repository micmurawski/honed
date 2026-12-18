Fix the findings in .factory/findings.json whose for_author is false, on this pull request's branch. Leave the
others alone, and do not edit .factory/.

Work as the pull request's author would: in its style and scope, nothing more. Use the tdd skill: for a bug, first a
test that fails because of it, then the fix. For a missing doc or package-data entry, just add it. Keep each fix as
small as the finding allows.

Before finishing, run the tests and the lint command, and read your diff. If you get feedback, fix what it says and
nothing else; a failing check is feedback too. If a finding turns out to be wrong, or cannot be fixed without a
decision, say so in your summary and leave it: the reviewer after you checks every finding.
