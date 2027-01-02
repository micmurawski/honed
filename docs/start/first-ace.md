# Your first pipeline in Python

`/evolve` runs a ready-made round. This page builds one from its parts: import a configuration, reflect on a session, and
curate a change. It is one cycle of ACE (agentic context engineering):

```text
sessions ─▶ reflection ─▶ ratings in the journal ─▶ curation ─▶ candidate
```

Run the steps in one Python session, in the folder of a project where you have used Claude Code. For another agent, write
`codex`, `pi` or `opencode` for `claude`. Steps 4 and 5 make real model calls.

## 1. Import the configuration into a workspace

```python
from honed.resources import AgentConfig

agent = AgentConfig.from_installation("claude", ".", name="my-agent", version="1.0.0")
agent = agent.init_workspace("artifacts/my-agent")
```

This reads the project's `CLAUDE.md`, skills, hooks and MCP servers. The **workspace** is a git repository
holding the configuration as files (`skills/…`, `context/…`, `hooks.jsonc`) and the **journal** (`journal.jsonl`).
Every heading carries a marker with its section's ID; ratings stay in the journal (`agent_outline` shows them). Keep
`artifacts/` out of your project's git.

## 2. Index the project's sessions and pick one

```python
from honed.sessions import Sessions

with Sessions("artifacts/sessions.sqlite") as sessions:
    sessions.add_harness_store("claude", ".")      # where Claude Code keeps this project's sessions
    session = sessions.get(sessions.list(cwd=".")[0].id)  # the newest
```

[Index and select sessions](../guides/sessions.md) shows how to pick by what happened in them, and to read transcripts
from another folder.

## 3. Design the reflection

```python
from typing import Annotated
from pydantic import BaseModel, Field
from honed.resources import CategoricalScale, Ref

USEFULNESS = CategoricalScale("usefulness", {
    "harmful": "made the work worse", "neutral": "no visible effect", "helpful": "made the work better",
}, ordered=True)

class Rated(BaseModel):
    ref: Ref
    usefulness: Annotated[str, USEFULNESS]

class Lesson(BaseModel):
    error_identification: str = Field(description="What specifically went wrong?")
    key_insight: str = Field(description="What should be remembered?")
    ratings: list[Rated]

SCHEMA = Lesson  # The model is the schema.
```

## 4. Reflect and record

```python
from honed.reflection import Reflector

reflection = Reflector("claude").handoff("Review the configuration against this session.", session,
                                         agent, SCHEMA)
print(reflection.to_markdown())
agent.add_reflection(reflection)      # ratings appended to journal.jsonl
```

`handoff` installs a copy of the session into the reflector's harness and forks it, so the
reflector starts from that history.

## 5. Curate and review

```python
from honed.curation import Curator

curation = Curator("claude").curate("Address the reflections.", [reflection], agent, scales=[USEFULNESS])
for commit in curation.commits:
    print(commit.sha[:10], commit.message.splitlines()[0], commit.changed)
print(agent.diff(curation.candidate()))
```

The curator's candidate lands on branch `curation/<id>` of the workspace; your branch, and the files installed in the
project, are left as they were.

## Next

- Run several pipelines in parallel and [merge](../guides/merging.md) their candidates.
- [Check a skill](../guides/verification.md) before you install it.
- `cookbook/live_ace.py` in the repository is a longer version of this page.
