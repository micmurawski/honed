#!/usr/bin/env bash
# Review, improve and finish a GitHub pull request with the factory's `pr` flow.
# Usage: .claude/skills/factory/pr.sh <number> [budget-usd]      (PR_REMOTE=upstream when the base repo isn't origin)
#
# A run starts from its workspace's HEAD, so this checks the pull request's head out in its own worktree,
# .claude/worktrees/pr-<number>, checks the recipe, and runs it there. Your checkout is never touched. Nothing is
# pushed or posted before you approve the fixes and the comment in the approve-push window.
set -euo pipefail

number="${1:?usage: pr.sh <number> [budget-usd]}"
budget="${2:-15}"
remote="${PR_REMOTE:-origin}"
here="$(cd "$(dirname "$0")" && pwd)"
recipe="$here/factory.py"
root="$(dirname "$(git -C "$here" rev-parse --path-format=absolute --git-common-dir)")"
tree="$root/.claude/worktrees/pr-$number"

command -v gh >/dev/null || { echo "Install the GitHub CLI (gh) and run gh auth login." >&2; exit 1; }
command -v fac >/dev/null || { echo "Install mickro-factory 0.3.1 or later: pipx install mickro-factory" >&2; exit 1; }
version="$(fac --version | awk '{print $2}')"
[[ "$(printf '%s\n0.3.1\n' "$version" | sort -V | head -1)" == "0.3.1" ]] ||
    { echo "fac $version is too old; the recipe needs 0.3.1 or later: pipx install --force mickro-factory" >&2; exit 1; }

base="$(gh pr view "$number" --json baseRefName -q .baseRefName)"  # not always main: pull requests can be stacked
git -C "$root" fetch --quiet "$remote" "$base"
git -C "$root" fetch --quiet "$remote" "pull/$number/head"
head="$(git -C "$root" rev-parse FETCH_HEAD)"
if [[ -d "$tree" ]]; then
    [[ -z "$(git -C "$tree" status --porcelain)" ]] || { echo "$tree has uncommitted changes; clean it first." >&2; exit 1; }
    git -C "$tree" checkout --quiet --detach "$head"
else
    git -C "$root" worktree add --quiet --detach "$tree" "$head"
fi
echo "#$number at ${head:0:10} in $tree"

id="pr-$number-${head:0:7}"  # a new head is a new run; the same head resumes with `fac resume`
fac check "$recipe:pr" --input pr="$number" >/dev/null
exec fac run "$recipe:pr" --workspace "$tree" --id "$id" --budget "$budget" --input pr="$number"
