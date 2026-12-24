#!/usr/bin/env bash
# Test what a legal agent learned: the first and the last version of its configuration each run the same held-out tasks
# of Harvey's Legal Agent Benchmark once, without learning. The runs are not graded here.
#
#   bash examples/legal-bench/test.sh FOLDER [--sample N] [--parallel N]
#
# FOLDER is the experiment's, whose learning is finished (learn.sh). The same command continues a test that stopped, and
# makes only the missing runs. Exit status 0 means that every run of the set asked for is finished.
#
# Needs what learn.sh needs, with the same image. It makes real model calls: two sessions per task, 200 for the whole
# test, with the experiment's model and time limit. Works with bash 3.2.
set -euo pipefail

. "$(dirname "$0")/needs.sh"

exec python3 -m honed.experiment test --example "$HERE" "$@"
