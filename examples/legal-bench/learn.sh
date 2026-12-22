#!/usr/bin/env bash
# Let a legal agent learn on the job: up to 24 tasks of Harvey's Legal Agent Benchmark, one session each, and a new
# version of its configuration from its own reflections. No score is involved.
#
#   bash examples/legal-bench/learn.sh FOLDER --model MODEL [--tasks N] [--evolve-every N] [--seed N]
#                                      [--seed-config lab-parity|bare] [--timeout SECONDS] [--arm NAME]
#
# FOLDER is the experiment's, outside this repository. The same command continues an experiment that stopped, and shows
# the result of a finished one. Exit status 0 means that learning is finished.
#
# Needs Docker, the image built from the Dockerfile here (HONED_BENCHMARK_IMAGE, default honed-legal), Claude Code
# credentials in HONED_BENCHMARK_ENV (default ~/.config/honed/claude.env), and Python with honed. It makes real model
# calls: a session per task, and a curation after each group of tasks with a reflection. Works with bash 3.2.
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
REPO="$(cd "$HERE/../.." && pwd)"
export HONED_BENCHMARK_IMAGE="${HONED_BENCHMARK_IMAGE:-honed-legal}"
export HONED_BENCHMARK_ENV="${HONED_BENCHMARK_ENV:-$HOME/.config/honed/claude.env}"

missing=""
need() { missing="$missing  - $1
"; }

if ! command -v docker >/dev/null; then
  need "Docker: the docker command is not on the PATH"
elif ! docker image inspect "$HONED_BENCHMARK_IMAGE" >/dev/null 2>&1; then
  need "the image $HONED_BENCHMARK_IMAGE (with Docker running): docker build -t $HONED_BENCHMARK_IMAGE $HERE"
fi
[ -f "$HONED_BENCHMARK_ENV" ] ||
  need "the credentials file $HONED_BENCHMARK_ENV: a line CLAUDE_CODE_OAUTH_TOKEN=... from \`claude setup-token\`"
python3 -c 'import honed.experiment.__main__' >/dev/null 2>&1 ||
  need "Python 3.11 or later with honed, as python3: python3 -m pip install -e $REPO"

if [ -n "$missing" ]; then
  printf 'Missing:\n%s' "$missing" >&2
  exit 1
fi

exec python3 -m honed.experiment learn --example "$HERE" "$@"
