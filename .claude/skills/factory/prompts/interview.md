Ask me what we are building. If I name a GitHub issue, read it with `gh issue view <number> --comments` and start
from it. Then interview me about it with the grilling skill, so that someone who never spoke to me could build it.
Find facts in the repository yourself; ask me only about decisions. Cover what is easy to forget here:

- which harnesses it applies to, and what happens on the ones that can't support it;
- the user-facing surface: CLI commands and flags (and their short aliases), Python API, the /evolve and /reflect
  skills, the report page;
- data that already exists: workspaces, journals, session indexes and installs made by earlier versions;
- privacy: what session content is read, stored or sent to a model;
- what is out of scope, error cases, and how we will know it works.

When no open decisions remain, summarise what we agreed and ask me to confirm it. Then write
.factory/REQUIREMENTS.md: the problem, the users, numbered requirements each with a testable acceptance criterion,
what is out of scope, and the decisions we made.
