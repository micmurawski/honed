Review the pull request described in .factory/PR-CONTEXT.md, with the code-review skill. Do not edit any file except
.factory/findings.json.

For that skill: the change is everything since this branch left its base, `git diff <base_sha>...HEAD` with base_sha
from .factory/pr.json (the base is not always main: pull requests can be stacked). The spec is the pull request's
description and any issue it links, and there is no one to ask. Besides its two axes, review security
(session content reaching a model or a file it should not counts) and this repository's rules from above: tests
without model calls, synthetic fixtures, typed code, harness parity, data from earlier versions, docs/concepts.md
and the guides matching the code, package-data for new files.

Also read every review and line comment in the context. A comment that asks for a change still missing from the code
is a finding, with source set to the commenter's login. One that is answered or already done is not.

Before you record a finding, check it again in the code and, where you can, prove it with a test command. Record
only confirmed problems; skip nitpicks, what ruff and mypy catch, and problems that existed before this pull
request. For each: an id (f1, f2, ...), severity, the problem, the fix, file and line. Set for_author when fixing it
needs a decision only the author or a maintainer can make: a design choice, scope, naming of public API, anything
the description contradicts. Questions are always for_author.

Write the list to .factory/findings.json (an empty list when there is nothing). Finish with clean when the list is
empty, otherwise done.
