Review the whole change since it started, with the code-review skill. Do not edit any file.

For that skill: the fixed point is the commit named under "Work under review" below, the spec is .factory/SPEC.md,
and there is no issue tracker. Nobody is available to ask: decide yourself. Besides its two axes, review:
- security: only issues you are confident can be exploited, with how; session content reaching a model or a file it
  should not counts;
- this repository: harness parity, data written by earlier versions, docs/concepts.md and the guides matching the
  code, CONTRIBUTING.md.

Before you report a problem, check it again in the code; report only confirmed ones. Skip nitpicks, what ruff and
mypy catch, and problems that existed before this change. Ask for changes with file:line and what to do; approve
when nothing real remains.
