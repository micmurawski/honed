Write .factory/COMMENT.md: the review comment for the pull request's author, in GitHub Markdown. It is posted as is
after a maintainer approves it. Do not edit other files.

- One or two sentences: what you reviewed and the verdict.
- "Fixed": each finding the factory fixed, one line each, with the file. Name the fix, not the process.
- "For you": the findings with for_author true, and any the fixes did not resolve, each with file:line, the problem,
  and the decision needed. Questions are phrased as questions.
- If .factory/pr.json says can_push is false, the fixes cannot be pushed: add the patch, `git diff <head_sha> --
  . ':!.factory'`, in a collapsed <details> block so the author can apply it.

When .factory/findings.json is empty, say the change looks good and what you checked, in three lines at most. Be
plain and specific; no praise, no headings beyond the two above, nothing about tooling. If you get feedback, change
the comment to address it.
