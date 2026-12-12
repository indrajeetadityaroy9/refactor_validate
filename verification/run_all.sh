#!/usr/bin/env bash
# The full verification run of the refactoring stages and of the validator:
#
#     verification/run_all.sh <output directory>
#
# Each check writes one JSON line per input to <output directory>/<check>.jsonl (its standard error to <check>.err);
# lib/verdict.py then reads the files and prints {"verdict": "PASS" | "FAIL", "fail": [...], "info": [...]}. The exit
# status is 0 iff the verdict is PASS and the benchmark scope check passes.
#
# Where the run reads and how it is run (environment variables):
#   PY             the Python interpreter, with the package's dependencies installed          (default: python)
#   SNAPSHOT_ROOT  the recorded benchmark sessions the snapshot checks read                    (default below)
#   PROBLEMS       the benchmark problems whose sessions are read                              (default below)
#   CHECKPOINTS    the checkpoints read of each session                                        (default: 1 2 3)
#   JOBS           the processes run at once                                                   (default: 4)
# A snapshot is the program an agent session left at a checkpoint: the directory
# $SNAPSHOT_ROOT/<problem>/$SNAPSHOT_LAYOUT with %t replaced by the checkpoint. It is named <problem>_t<checkpoint>.
# The snapshots are records of benchmark sessions and are not part of the repository: the checks marked [snapshots]
# below need them, and the script stops at once when a snapshot directory is missing. The other checks, and the
# "seeded" input of the marked ones, read the tree alone and can be started one by one (python lib/<check>.py ...
# with PYTHONPATH=src:verification/lib:verification/seeds and the parameters below as arguments).
#
# Checks (lib/<check>.py; its docstring states every condition):
#   check_extraction_accounting   [snapshots] the complexity extraction stage creates at most as many functions as
#                                 the excess complexity it removes, changes nothing but what its transformations
#                                 list, and is idempotent
#   check_validator               "seeded": the hand-written unsound transformations are refused and their sound
#                                 twins accepted; [snapshots] every transformation the stage keeps is accepted and
#                                 no mutant of it is
#   check_syntax_transformations  "seeded" and [snapshots]: the same for the local syntax transformations, with the
#                                 cost, the grammar of the target Python version and idempotence of the three stages
#   check_seeded_programs         the stack depth bound (assumption A3) on recursive programs, generators driven
#                                 before and after, and functions excluded from refactoring left unchanged
#   check_elif_chains             extractions that start at an `elif`: seeded programs, and ELIF_PROGRAMS generated
#                                 programs that must behave the same before and after
#   check_flagged_extraction      [snapshots] the extraction stage for flagged lines (validator, mutants, bounds)
#   check_closure_variables       CLOSURE_SEEDS generated nested functions: extractions that pass an enclosing
#                                 function's variable by value
#   check_benchmark_scope         the program a benchmark session hands to ReVal
# Not part of this run (longer differential tests on generated programs, started by hand; their docstrings state the
# arguments; <bits> and <threshold>... were CONDITION_BITS and GENERATED_THRESHOLDS, <batch> a quarter of <n>):
#   lib/generated_differential.py <seed0> <count> <out.jsonl> <bits> <threshold>... [--mutants] [--late]
#                                 the three stages on a closed statement grammar
#   lib/syntax_differential.py <out dir> <n> <batch> <jobs> <python>...
#                                 the syntax transformations under several interpreters
set -u

# ---- Parameters of the experiment (environment variables; the defaults are the values of the reported results).
# They are written here only: the checks get them as arguments, and the verdict is given the same values. What the
# random program generators draw from is not a parameter of the run: each generator states it in the Parameters
# class beside it (seeds/program_grammar.py, seeds/elif_chains.py, lib/check_closure_variables.py,
# lib/syntax_programs.py).
# check_elif_chains: the generated programs are those of the seeds 0 .. ELIF_PROGRAMS - 1; every one must be reported
ELIF_PROGRAMS=${ELIF_PROGRAMS:-2000}
# check_closure_variables: the seeds are 0 .. CLOSURE_SEEDS - 1. A seed whose text does not compile is no program and
# is skipped; at least CLOSURE_PROGRAMS of the seeds must be programs
CLOSURE_SEEDS=${CLOSURE_SEEDS:-320}
CLOSURE_PROGRAMS=${CLOSURE_PROGRAMS:-300}
# the condition bits of a program of the statement grammar: it is run on every assignment of them
CONDITION_BITS=${CONDITION_BITS:-4}
# the analyser's thresholds at which the generated programs of check_closure_variables are refactored (low, so that
# extractions are selected wherever they can be), and those for the seeded programs of check_seeded_programs
GENERATED_THRESHOLDS=${GENERATED_THRESHOLDS:-2 3}
SEEDED_THRESHOLDS=${SEEDED_THRESHOLDS:-2 4}
# the processes the seeds of a generated check are split over, in equal ranges (a row of its output is one range)
SHARDS=${SHARDS:-8}
export ELIF_PROGRAMS CLOSURE_SEEDS CLOSURE_PROGRAMS CONDITION_BITS GENERATED_THRESHOLDS SEEDED_THRESHOLDS SHARDS
# ---- end of the parameters

PY=${PY:-python}
SNAPSHOT_ROOT=${SNAPSHOT_ROOT:-$HOME/reval-eval/runs/dev}
SNAPSHOT_LAYOUT=${SNAPSHOT_LAYOUT:-s0/just_solve/checkpoint_%t/snapshot}
PROBLEMS=${PROBLEMS:-circuit_eval code_search dag_execution dynamic_config_service_api eve_industry eve_jump_planner}
CHECKPOINTS=${CHECKPOINTS:-1 2 3}
JOBS=${JOBS:-4}

[ $# -eq 1 ] || { echo "usage: $0 <output directory>" >&2; exit 2; }
V=$(cd "$(dirname "$0")" && pwd); R=$(dirname "$V"); L=$V/lib
mkdir -p "$1"; O=$(cd "$1" && pwd)
# the hash seed is fixed so that two runs are the same processes; the generated checks were seen to print the same
# lines under another value
cd "$R"; export PYTHONPATH="$R/src:$L:$V/seeds" PYTHONHASHSEED=0

# one line per snapshot: <name> <directory>
SNAPSHOTS=$(for p in $PROBLEMS; do for t in $CHECKPOINTS; do
  echo "${p}_t$t $SNAPSHOT_ROOT/$p/${SNAPSHOT_LAYOUT//%t/$t}"; done; done)
COUNT=$(echo "$SNAPSHOTS" | wc -l)
echo "$SNAPSHOTS" | while read -r name dir; do
  [ -d "$dir" ] || { echo "snapshot $name: no directory $dir (set SNAPSHOT_ROOT)" >&2; exit 2; }; done || exit 2

run() {  # run <check> <processes>: one process of lib/<check>.py per line of standard input, its words the arguments
  xargs -P "$2" -L 1 "$PY" "$L/$1.py" > "$O/$1.jsonl" 2> "$O/$1.err"
}
shards() {  # shards <seeds>: one line "<first seed> <count>" per process, the seeds 0 .. <seeds> - 1 in SHARDS ranges
  local n=$1 step=$(( ($1 + SHARDS - 1) / SHARDS )) s
  for ((s = 0; s < n; s += step)); do echo "$s $(( s + step <= n ? step : n - s ))"; done
}
HALF=$(( JOBS > 1 ? JOBS / 2 : 1 ))

echo "$SNAPSHOTS" | run check_extraction_accounting "$HALF" &
{ echo seeded; echo "$SNAPSHOTS"; } | run check_validator "$HALF"
wait
{ echo seeded; echo "$SNAPSHOTS"; } | run check_syntax_transformations "$JOBS" &
# shellcheck disable=SC2086  # the thresholds are separate arguments
"$PY" "$L/check_seeded_programs.py" $SEEDED_THRESHOLDS \
  > "$O/check_seeded_programs.jsonl" 2> "$O/check_seeded_programs.err"
{ echo seeded; shards "$ELIF_PROGRAMS"; } | run check_elif_chains "$JOBS"
wait
echo "$SNAPSHOTS" | run check_flagged_extraction "$JOBS"
shards "$CLOSURE_SEEDS" | sed "s/\$/ $CONDITION_BITS $GENERATED_THRESHOLDS/" | run check_closure_variables "$JOBS"

status=0
"$PY" "$L/verdict.py" "$O" "$COUNT" "$ELIF_PROGRAMS" "$CLOSURE_PROGRAMS" || status=1
"$PY" "$L/check_benchmark_scope.py" || status=1
exit $status
