# Query language

`honed sessions query` (short: `hnd s q`) finds events, threads, sessions or reflections in the
[session index](../guides/sessions.md) with a Sourcegraph-style query:

```sh
hnd s q 'shell:graphify harness:claude at:root select:thread'
```

A query is a list of **terms**. Bare words match conversation text, `field:value` **filters** narrow the
results, and **modifiers** such as `select:` and `patterntype:` configure the whole query. Pass the query as one
quoted argument, or as several words that are joined with spaces. Quote it when it contains shell characters
such as `( ) * | " $`.

`hnd s q --help` prints a summary with examples. `hnd s q --fields`
lists every field and modifier. If you know Sourcegraph, start with [what differs](#differences-from-sourcegraph).

## Terms and operators

| Write | Means |
| --- | --- |
| `def fun(` | both `def` and `fun(`: `AND` is implied between terms |
| `"def fun("` | the exact phrase |
| `/def\s+\w+\(/` | a regular expression (in the default keyword mode) |
| `a AND b`, `a and b` | both |
| `a OR b`, `a or b` | either one. `AND` binds tighter, so `a b OR c` is `(a AND b) OR c` |
| `NOT a`, `not a` | without `a` |
| `-harness:pi` | negates a filter: it holds for everything the filter does not match, also where the value is missing. A leading `-` on a bare word is text: `--force` searches for `--force` |
| `( … )` | groups terms. A parenthesis that does not pair up is text: `foo(` and `bar)` are searched as written |

To search for `and`, `or` or `not` themselves, quote them: `'"and"'`.

Quote a value that contains spaces, with `"` or `'`: `user:"fix the build"`. Inside quotes, write the quote itself and a
backslash as `\"` and `\\`. There are no wildcards: `graph*` searches for the star. Use `/graph\w*/`, or
`field.startswith:`.

**A word with an unknown field is text**, as in Sourcegraph, so that URLs and `localhost:8000` can be searched. A
mistyped field is therefore not an error: `sessin:abc` searches conversations for `sessin:abc`.

## Pattern types

`patterntype:` decides how bare patterns and text filters match.

| Type | Matching |
| --- | --- |
| `keyword` (default) | Each bare word is a literal substring, and all of them are required. `"quotes"` make an exact phrase and `/…/` a regular expression. |
| `regexp` (or `regex`) | Every pattern is a regular expression. Quotes only group text that contains spaces. |
| `lexical` | Full-text search over the word index, best matches first (BM25). Bare words are whole words, quotes make a phrase of words, and case and punctuation are ignored. |

```sh
hnd s q 'connection refused'                       # both words, anywhere in an event
hnd s q '"connection refused"'                     # the phrase
hnd s q '/timed? ?out/'                            # a regex inside a keyword query
hnd s q 'patterntype:regexp shell:"^git\s+(diff|log)"'
hnd s q 'patterntype:lexical retry timeout'        # ranked by relevance
```

## Filters

Write a filter as `field:value`. Add an operator, `field.OPERATOR:value`, to choose the comparison:

| Operator | Compares |
| --- | --- |
| `contains` | default for text fields; follows the pattern type |
| `is` | the whole value, exactly; default for attribute fields |
| `startswith` | a literal prefix, ignoring leading whitespace |
| `matches` | always a regular expression |

Text filters ignore case unless the query has `case:yes`. Attribute filters such as `tool:` always ignore it.

A text filter also takes a regular expression, `shell:/^git (diff|log)/`. An attribute filter needs `matches` for one:
`tool.matches:^mcp__`.

### Event fields

| Field | Matches |
| --- | --- |
| `content` | conversation text; bare patterns use this field |
| `message` | message text, any role |
| `user`, `assistant` | user or assistant messages |
| `thinking` | reasoning text |
| `call` | tool call arguments (JSON) |
| `result` | tool result output |
| `shell` | the shell command itself, not its JSON, also inside `bash -lc` and Codex `exec` scripts |
| `file` | file tool calls (read, write, edit): all their arguments, so the path and also the text written |
| `kind` | `message`, `tool_call`, `tool_result`, `thinking`, `metadata`, `compaction`, `unknown`. `type:` is the same field |
| `role` | `user`, `assistant`, `tool`, `system`, `developer` |
| `tool` | the tool name as the harness records it |
| `action` | the action, named alike for all harnesses: `shell.exec`, `file.read`, `file.write`, `file.patch` (an edit), `search.text`, `search.web`, `agent.spawn`, `agent.wait`, `agent.message`, `agent.cancel`, or `custom` for any other tool. The first part alone stands for the group: `action:file` |
| `status` | `success` or `failure`. A tool call takes the status of its result |
| `tag` | event tags: `tag:reflection` marks the turns of an in-session reflection |

`tool`, `action` and `status` hold for a call and for its result, so `tool:Bash status:failure` returns both events of
each failed call. Add `kind:tool_call` for one result per call. `shell`, `call` and `file` match only calls.

### Session and thread fields

| Field | Matches |
| --- | --- |
| `harness` | `claude`, `codex`, `opencode`, `pi`, … |
| `source` | a registered source ID |
| `session` | a session ID, native ID or ID prefix |
| `title` | not recorded in the index yet: a query with it is an error |
| `cwd` | the working folder and its subfolders; `~` expands to your home folder |
| `after`, `before` | when the session started: an ISO date or time (`2026-10-01`, in UTC unless it names a zone) or a time ago (`12h`, `3d`, `2w`) |
| `reflected` | `yes` or `no`: whether the session has a reflection |
| `thread` | a thread (run) ID or ID prefix. `run:` is the same field |
| `at` | `root` for the main agent, `child` for a delegated subagent. With `select:session`, `child` finds sessions that were themselves delegated, as Codex records subagents |
| `family` | a thread family: its root and every thread delegated below it, across sessions. Give any session ID, native ID or run ID (or a prefix) in it |

### Reflection and rating fields

| Field | Matches |
| --- | --- |
| `reflection` | a reflection ID or ID prefix |
| `bound` | `yes` or `no`: whether the reflection is joined to its session (`no` means that session is not indexed yet) |
| `prompt` | what the reflection was asked: `reflect`, `reflect@1`, or a hash `p_…` |
| `asked` | the question's fingerprint (prompt and schema), or a prefix of it |
| `schema` | the schema hash `s_…`, or a prefix of it |
| `revision` | the configuration judged: `1.4.0` or `1.4.0@rev_…` |
| `mode` | `in-session`, `handoff` or `attached` |
| `trigger` | why the reflection was made at that point |
| `reflector`, `model` | the harness and the model that reflected |
| `coverage` | `none`, `partial` or `full`: how far reflections on that question reach |
| `rated` | a rating: `helpful`, `harmful` or `neutral` |
| `target` | what a rating cites: `skill:NAME`, `context:FILE` or a file path |
| `failure` | a rated failure mode: `premature_done`, `no_verification`, … |

Reflection and rating filters written side by side apply to the same reflection, and to the same rating of it.
`prompt:reflect@1 revision:1.4.0` is one reflection that has both, and `NOT ( … )` means no reflection has all of
them.

## Modifiers

Modifiers configure the whole query and may appear anywhere at its top level.

| Modifier | Values |
| --- | --- |
| `select` | `event` (default), `thread`, `session`, `reflection`: what each result is |
| `patterntype` | `keyword` (default), `regexp`, `lexical` |
| `case` | `no` (default), `yes` |
| `count` | the maximum number of results, 50 by default. `--limit` overrides it |
| `internal` | `no` (default). With `yes`, text also searches system and developer prompts, metadata, and the turns of in-session reflections |

### What `select` changes

- `select:event`: every event-level term must hold for the **same** event.
- `select:thread` and `select:session`: each event-level term needs **some** event in that thread or session,
  and a negated term needs **none**. For example, `shell:pytest -shell:--lf select:thread` finds threads that
  ran pytest but never ran it with `--lf`. The terms may hold for different events: `shell:pytest status:failure
  select:thread` also finds a thread where pytest passed and another call failed (the command prints a note). To find
  the pytest calls that failed, leave `select:` out.
- `select:reflection`: every reflection is a result, including one whose session is not indexed yet
  (`bound:no`). Such a reflection has no session, so session terms never hold for it.

## Output

The default output is one line per result. `--json` prints one object, `{"results": [{"type": …, "data": {…}}]}`.
Event results also carry `match_ranges`, the spans of their text that the query's patterns matched. Use
`--limit` (at most 1,000) and `--offset` to page through results.

Sessions and threads come newest first, by when the session started. So do events, in the order they were recorded within
a session, except that `patterntype:lexical` puts the best matches first. Reflections come newest first.

**The output does not say when there are more results.** If you get exactly as many as the limit (50 by default),
raise it or read the next page.

Notes go to standard error, so `--json` output stays valid:

- When nothing matches, the command names each filter whose value is nowhere in the index, with the values that are:
  `status:failed is nowhere in the index; it has success, failure`.
- With `select:thread` or `select:session`, it warns when `status:` and a call's filter may hold for different events.

`--json` output can be piped into `hnd s g` to [graph what a query selected](../guides/sessions.md#graphs-of-what-a-query-selected).

## Examples

### Text

```sh
hnd s q 'graphify and pytest'                      # events containing both
hnd s q 'graphify OR pytest count:10'              # either one, at most 10
hnd s q '"connection refused" -harness:pi select:session'
hnd s q 'user:refactor harness:claude cwd:~/GITHUB/honed'
hnd s q 'case:yes TODO'                            # TODO only in capitals
```

### Shell commands and tools

```sh
hnd s q 'shell:graphify at:root select:thread'      # root threads that ran graphify
hnd s q --json 'shell.startswith:pytest status:failure after:7d'
hnd s q 'shell:pytest -shell:--lf select:thread'    # pytest, never with --lf
hnd s q 'file:README.md kind:tool_call'             # file tool calls on a README
hnd s q 'tool:Bash status:failure after:2026-11-01'
```

### Threads and sessions

```sh
hnd s q 'harness:codex select:session'
hnd s q 'after:3d before:1d select:session'         # sessions started between 3 and 1 days ago
hnd s q 'family:abc123 select:thread'               # a thread family across sessions
hnd s q 'family:abc123 action:agent'                # what that family delegated
hnd s q 'session:abc123 at:child select:thread'     # the subagents of one session
```

### Reflections and ratings

```sh
hnd s q 'select:session -reflected:yes'             # sessions never reflected on
hnd s q 'select:session -prompt:reflect'            # not reflected on with the reflect prompt
hnd s q 'harness:claude after:7d select:session NOT (prompt:reflect@1 revision:1.4.0 coverage:full)'
hnd s q 'session:abc123 select:reflection'
hnd s q 'select:reflection mode:in-session rated:harmful target:skill:deploy'
hnd s q 'select:reflection bound:no'                # reflections on sessions not indexed yet
```

### From Python

```python
from honed.sessions import Sessions

with Sessions("sessions.sqlite") as sessions:
    for match in sessions.query("shell.startswith:pytest status:failure"):  # The failed calls themselves.
        print(match.event.run_id, match.session.native_id)
```

From Python there is no default limit: `query` returns every match unless the query has `count:` or you pass `limit=`.
`sessions.count(text)` gives the number of matches without loading them, and ignores `count:`. A result has `session`,
and `event`, `thread` or `reflection` by what was selected; `history` loads its whole session.

A query that cannot be parsed raises `QuerySyntaxError`. Its message marks the position of the problem.

## Differences from Sourcegraph

The language follows [Sourcegraph's](https://sourcegraph.com/docs/code-search/queries). These parts work the same:
`field:value`, `-field:value`, `AND`, `OR`, quotes, `/regex/`, and `patterntype:keyword`. These do not:

| | Sourcegraph | Here |
| --- | --- | --- |
| What is searched | files, commits and repositories | events, threads, sessions and reflections. `repo:`, `rev:`, `lang:` and `context:` are searched for as text |
| `select:` | converts results after matching | sets the unit that has to match; see [What `select` changes](#what-select-changes) |
| `NOT ( … )` | an error | negates the whole group |
| `patterntype:regexp` | words must follow each other on one line | words may stand anywhere in the event, in any order |
| `patterntype:structural` | off by default | not available. `lexical` is ours |
| `file:` | a regular expression on the path | text in a file call's arguments |
| `type:` | `diff`, `commit`, … | the same as `kind:` |
| `after:`, `before:` | commit dates | when the session started |
| `count:` | 10,000 by default, or `count:all` | 50 by default on the command line. `count:all` is an error |
| `timeout:` | 20 seconds by default | searched for as text; a query has no time limit |
| Predicates, `repo:has.file(…)` | available | not available: filters cannot yet be tied to one event of a thread |
| `field.operator:value` | not available | `contains`, `is`, `startswith`, `matches` |

## Graph queries

`hnd s g q DIR… 'QUERY'` searches [graph artifacts](../guides/sessions.md#querying-graph-artifacts) with the same
`AND`, `OR`, `NOT`, `-field:` and quotes, but with its own fields. The guide explains how to make an artifact and what
nodes, walks and annotations are. `hnd s g q --fields` prints this list.

Two things differ from session queries. A leading `-` also negates a bare word: `-DEBUG`. And a regular expression needs
a field: `label:/^TEST/` works, a bare `/^TEST/` is searched for as written.

| Field | Matches |
| --- | --- |
| `graph` | the graph's kind: `aeg`, `weighted`, `workgraph`, `decision-trace` |
| `artifact` | the artifact folder's name |
| `label`, `kind`, `text` | a node's label, kind or text. Bare words (`content`) match its label or text |
| `reaches` | `reaches:"A ~> B"`: a node matching A leads to one matching B |
| `edge` | `edge:"A -> B"`: an edge between two nodes |
| `relation` | an edge's label |
| `path` | `path:"A -> B ->> C"`: states in order, `->` next and `->>` later. Also `*`, <code>A&#124;B</code>, `!A`, `PREFIX*`, `^`, `$` |
| `loop` | `loop:"A B"`: a repeated cycle, at least twice or as often as `iterations>=N` says |
| `outcome` | how a walk ended: `completed`, `abandoned`, `user_aborted`, `error`, `branch_abandoned`; `failed` is any but `completed` |
| `case` | a walk's ID or ID prefix. Write it `case.startswith:ID`: a plain `case:` is always the modifier, so `case:ID` is ignored without an error |
| `session`, `thread`, `harness`, `cwd`, `after`, `before` | as in session queries, for the walk's session |
| `title` | the walk's session title; empty, as titles are not recorded yet |
| `finding`, `critical`, `signal` | a failure mode, a critical step's category, or a WorkGraph signal |
| `source`, `confidence` | who found a finding (`rules`, `judge`), and how sure it is (`high`, `medium`, `low`) |
| `event` | an event ID or ID prefix |

Numbers are compared with `>`, `>=`, `<`, `<=`, `=` and `!=`, without a colon: `count>20`, `edge.probability<0.1`,
`walk.steps>=40`. Session queries have no number comparisons.

| Modifier | Values |
| --- | --- |
| `select` | `node` (default), `graph`, `edge`, `walk`, `occurrence`, `annotation`, `session`, `thread`, `event` |
| `count` | the maximum number of results, 50 by default |
| `case` | `no` (default), `yes` |

A kind in front of a field looks only in graphs of that kind: `aeg.finding:premature_done`.
