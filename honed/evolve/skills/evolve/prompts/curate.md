---
id: curate
version: 3
---
Improve this project's agent configuration in response to these reflections on sessions run in the project. Earlier
reflections, also those that led to no change, are in `journal.jsonl`: count them too.

1. Tabulate before you judge: every missing, wrong, unsupported or undeveloped part of the work, every tool failure,
   every false or missing piece of guidance and every skipped check, however minor. Group the entries that one change
   would remove, keep a symptom together with its cure, and count the distinct sessions in each group.
2. Decide on every group seen in two or more sessions. Use each route that fits:
   a. The configuration says something untrue: correct that line.
   b. A command failed, or code could do or check the step (a deliverable missing or in the wrong place, a check
      skipped before finishing): a hook or a script that checks it is followed every time, and an instruction only
      sometimes. Repair or add one, a hook as an entry of `hooks.jsonc`, and let it report failure.
   c. The cure lies outside the configuration: name the exact error, the sessions and the change needed in your summary.
      Add a workaround only if a session showed that it works.
   d. It needs judgement: write one instruction, or a short skill if only some tasks need it.
   "Environmental" and "the agent recovered" are not reasons to do nothing.
3. Hold a group seen in one session, unless it shows that a line is false, or a failure that repeats identically and
   comes with a fix that worked.
4. Write rules, not cases: when it applies, what to do, and how to tell that it was done. No names, figures or
   circumstances from the sessions. If a rule would help only tasks like the one it came from, hold it.
5. Praise is not evidence that a line works, and a line with no complaint needs no change. Follow up harmful ratings.
6. Make at most four edits, each with one purpose; none is a fine answer. Prefer correcting, merging or deleting a line
   to adding one. Do not tailor shared instructions to one harness. Mark a command that no session showed working as
   untested.

Put the most useful change for the quality of the finished work first. In your summary give the table, the groups you
held and why, what has to change outside the configuration, and for each edit what in the finished work it could
improve, or "process only".
