#!/bin/bash
# One run on the prepared evaluation host (setup.sh), from the checkout that holds this script (`host.sh run <run...>`
# starts each run in a tmux session of its own). Runs share the one host-wide pool of core slots
# (reval.benchmarks.containers.slot), and the shell must hold the API key of the model endpoint in the environment
# variable that endpoint.key_env in reval.yaml names. ROOT is the configured root (root in
# src/reval/configs/reval.yaml); the directory of a run is ROOT/runs/<run>, and it holds the run's protocol.json before
# the run starts.
#   run.sh <run>     a SlopCodeBench run (RUNS of reval.benchmarks.scb.loop: primary, sensitivity, dev), then its
#                    rows.jsonl. Invoked again, it skips the completed sessions and stops at a session whose last
#                    attempt failed; RETRY=1 run.sh <run> attempts those again (reval.benchmarks.scb.loop.cell)
#   run.sh commit0   Commit0 lite (reval.benchmarks.commit0), graded by `commit0 evaluate`
#   run.sh sweevo    the transitions of SWE-EVO (reval.benchmarks.sweevo), graded by its evaluator. For each of the
#                    two: the sessions of the baselines (resumed as a SlopCodeBench run), ReVal applied to each of
#                    them, rows.jsonl, then the report and tables of reval.evaluate,
#                    ROOT/out/<run>_{report.json,tables.md}
#   run.sh report    reval.evaluate over the primary run and, once it has been run, the sensitivity run:
#                    ROOT/out/scb_{report.json,tables.md}
# Any failure fails the run.
set -euo pipefail
cd "$(dirname "$0")/../../.."
ROOT=$(sed -n 's/^root: *\([^ #]*\).*/\1/p' src/reval/configs/reval.yaml); ROOT=${ROOT/#\~/$HOME}
# This shell and its subprocesses are never chosen by the host's OOM killer (oom_score_adj -1000, the kernel's "never
# select"): the programs the agents write run in containers (children of dockerd, oom_score_adj 0) without a memory
# limit (SlopCodeBench's environment sets none) and have used tens of GiB.
sudo -n choom -n -1000 -p $$ > /dev/null
export PYTHONPATH=$PWD/src PATH=$ROOT/bin:$PATH  # PATH: SlopCodeBench's metric driver runs scb-check through uvx
PY=$ROOT/scb/venv312/bin/python  # cfg scb.python
R=$ROOT/runs

run() {
  $PY -m reval.benchmarks.scb.loop "$1" --out $R/$1 ${RETRY:+--retry}
  $PY -m reval.benchmarks.scb.loop "$1" --out $R/$1 --score
}
library() {  # the adapter runs under the driver's Python and calls the benchmark's own environment
  $PY -m reval.benchmarks.$1 run --out $R/$1 ${RETRY:+--retry}
  $PY -m reval.benchmarks.$1 apply --out $R/$1
  $PY -m reval.benchmarks.$1 score --out $R/$1
  mkdir -p $ROOT/out
  $PY -m reval.evaluate $R/$1 --out $ROOT/out/$1_report.json --tables $ROOT/out/$1_tables.md
}
report() {
  mkdir -p $ROOT/out
  $PY -m reval.evaluate $R/primary $(test -f $R/sensitivity/rows.jsonl && echo $R/sensitivity) \
    --out $ROOT/out/scb_report.json --tables $ROOT/out/scb_tables.md
}

case $1 in
primary|sensitivity|dev) run "$1" ;;
commit0|sweevo) library "$1" ;;
report) report ;;
esac
echo "done $* $(date -u +%FT%TZ)"
