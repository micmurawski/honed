Write .factory/SPEC.md from the requirements, for the engineers who will plan and build it.

Sections:
- Problem and solution, in a few paragraphs.
- User stories, numbered, each with Given/When/Then acceptance scenarios.
- Design decisions: modules and their responsibilities, interfaces between them, data model, CLI and Python API
  contracts, and the alternatives you rejected with one line on why. Describe behaviour and boundaries, not file
  paths or code.
- Concepts: the entries of docs/concepts.md this adds or changes, in one line each.
- Harnesses: which ones change, and why any that could support this does not.
- Compatibility: what happens to workspaces, journals, indexes and installs made by earlier versions.
- Testing: which boundaries are tested, with scripted runtimes where an agent would run, and the existing tests to
  follow.
- Out of scope.
- Open questions: only decisions that the requirements leave open and only a person can make.

Read the repository and docs/concepts.md first, so the design fits the code and the words that exist. Use the words
the requirements use. If you receive review feedback, change the spec to resolve it.
