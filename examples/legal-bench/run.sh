#!/usr/bin/env bash
# Evolve a legal agent's configuration against Harvey's Legal Agent Benchmark, then report on its held-out test split.
#
#   examples/legal-bench/run.sh [FOLDER] [ROUNDS]      # default: a new temporary folder, 3 rounds
#
# Needs git, Docker, and the image built from the Dockerfile here (HONED_BENCHMARK_IMAGE, default honed-legal), with
# Claude Code credentials in HONED_BENCHMARK_ENV (default ~/.config/honed/claude.env, e.g. CLAUDE_CODE_OAUTH_TOKEN=...
# from `claude setup-token`). It makes many real model calls: each round runs 24 dev cases 3 times, grades each run
# criterion by criterion (about 60 criteria a case), and the test split is 100 cases. Try ROUNDS=1 first, and
# HONED_BENCHMARK_SAMPLE=2 (rounds on 2 dev cases), to learn what a round costs. The models are in benchmarks/lab's
# benchmark.json.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
PROJECT="${1:-$(mktemp -d)/legal-agent}"
ROUNDS="${2:-3}"
export HONED_BENCHMARK_IMAGE="${HONED_BENCHMARK_IMAGE:-honed-legal}"
export HONED_BENCHMARK_ENV="${HONED_BENCHMARK_ENV:-$HOME/.config/honed/claude.env}"

docker image inspect "$HONED_BENCHMARK_IMAGE" >/dev/null 2>&1 || {
  echo "Build the sandbox first: docker build -t $HONED_BENCHMARK_IMAGE $HERE" >&2; exit 1; }
[ -f "$HONED_BENCHMARK_ENV" ] || { echo "No credentials for the sandbox in $HONED_BENCHMARK_ENV" >&2; exit 1; }
command -v honed >/dev/null || { echo "Install honed first: python3 -m pip install -e $REPO" >&2; exit 1; }

# 1. The project: the configuration to evolve (CLAUDE.md), the benchmark kept beside it (benchmarks/lab: the pinned
#    source and the split, no task data), and the recipe (benchmarks/evolve.py). `honed setup` versions the configuration.
# A project that is there already keeps its files: your changes to them, and what earlier rounds released.
mkdir -p "$PROJECT"
[ -d "$PROJECT/benchmarks" ] || cp -R "$HERE/project/." "$PROJECT"
echo "Project: $PROJECT"
honed setup "$PROJECT" --harness claude --local
cd "$PROJECT"
git add -A
git diff --cached --quiet || git commit -qm "The legal agent's benchmark and recipe"

# 2. The benchmark: fetch the pinned tasks into the cache, and check the split against them.
honed benchmark check benchmarks/lab

# 3. Rounds: each proposes a change only if it beats the release on dev; apply it, and the next round builds on it.
for round in $(seq 1 "$ROUNDS"); do
  echo "Round $round"
  version="$(honed evolve --recipe benchmarks/evolve.py --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"] or "")')"
  if [ -n "$version" ]; then
    honed evolve apply
  else
    echo "  no proposal this round (see .honed/cache/rounds/*/round.log)"
  fi
done

# 4. Report: the held-out test split, once, on the release. It is recorded; running it again needs --again.
honed benchmark test benchmarks/lab
echo "See every candidate by its dev score in the report's Lineage tab."
