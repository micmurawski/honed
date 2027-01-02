#!/usr/bin/env bash
# Let a legal agent learn on the job: up to 24 tasks of Harvey's Legal Agent Benchmark, one session each, and a new
# version of its configuration from its own reflections. No score is involved.
#
#   bash examples/legal-bench/learn.sh FOLDER --model MODEL [--tasks N] [--evolve-every N] [--seed N]
#                                      [--seed-config lab-parity|bare] [--timeout SECONDS] [--arm NAME] [--recipe FILE]
#
# FOLDER is the experiment's, outside this repository. The same command continues an experiment that stopped, and shows
# the result of a finished one. Exit status 0 means that learning is finished.
#
# Needs Docker, the image built from the Dockerfile here (HONED_BENCHMARK_IMAGE, default honed-legal), Claude Code
# credentials in HONED_BENCHMARK_ENV (default ~/.config/honed/claude.env), and Python with honed. It makes real model
# calls: a session per task, and a curation after each group of tasks with a reflection. Works with bash 3.2.
set -euo pipefail

. "$(dirname "$0")/needs.sh"

exec python3 -m honed.experiment learn --example "$HERE" "$@"
