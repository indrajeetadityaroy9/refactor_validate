#!/bin/bash
# Drives the evaluation host (REVAL_HOST=user@address; any host setup.sh has prepared) from the root of the checkout
# on a workstation. ROOT is the configured root (root in src/reval/configs/reval.yaml), the same path on both machines.
# Long jobs run in tmux sessions on the host, so they survive a dropped ssh connection: `tmux attach -t <session>`.
# The host's login shell must export the API key of the model endpoint (endpoint.key_env in reval.yaml).
#   bash src/reval/remote/host.sh sync               mirror src/ and data/splits/ to the host's checkout ROOT/code
#   bash src/reval/remote/host.sh setup [stage...]   sync; setup.sh system; then the stages (default: infra prepare)
#                                                    in tmux session setup, log ROOT/logs/setup.log
#   bash src/reval/remote/host.sh run <run...>       sync; each run of run.sh (primary sensitivity dev commit0 sweevo
#                                                    report) in tmux session run_<run>, log ROOT/logs/run_<run>.log
#   bash src/reval/remote/host.sh pull               copy the host's ROOT/{logs,out,runs} to ROOT/pull/<address>/ here,
#                                                    without the sessions in progress and the kept stages of failed
#                                                    attempts (*.part, *.part.fault<n>), then verify: every file the
#                                                    host listed before the copy is here and every rows.jsonl has the
#                                                    host's checksum; prints the counts, fails otherwise
set -euo pipefail
H=${REVAL_HOST:?set REVAL_HOST to user@address of the evaluation host}
S="ssh -o ControlPath=none -o StrictHostKeyChecking=accept-new"  # every call is a fresh login (current groups)
ROOT=$(sed -n 's/^root: *\([^ #]*\).*/\1/p' src/reval/configs/reval.yaml)  # a leading ~ is expanded where it is used
C=$ROOT/code  # the host's checkout
sync() {
  $S "$H" "mkdir -p $C/data $ROOT/logs"
  rsync -a -e "$S" --delete --exclude __pycache__ src "$H:$C/"  # a mirror: files deleted here are deleted there
  rsync -a -e "$S" --delete data/splits "$H:$C/data/"
}
job() {  # job <session> <command>: in a new tmux session from the host's checkout, logged to ROOT/logs/<session>.log
  local log=$ROOT/logs/$1.log
  $S "$H" "tmux new-session -d -s $1 \"cd $C && { $2; } 2>&1 | tee $log; echo EXIT \\\${PIPESTATUS[0]}; exec bash\""
  echo "tmux session $1 on $H, log $log"
}
case ${1:-} in
sync)
  sync ;;
setup)
  shift; [ $# -gt 0 ] || set -- infra prepare
  sync
  $S "$H" "bash $C/src/reval/remote/setup.sh system"
  cmd=; for s; do cmd+="${cmd:+ && }bash src/reval/remote/setup.sh $s"; done
  job setup "$cmd" ;;
run)
  shift; sync; for r; do job "run_$r" "bash src/reval/remote/run.sh $r"; done ;;
pull)
  D=${ROOT/#\~/$HOME}/pull/${H#*@}; mkdir -p $D  # one directory per host: the runs of two hosts never merge
  skip="\( -name '*.part' -o -name '*.part.fault*' -o -name '.*.tmp' \) -prune"
  list="find out runs $skip -o \( -type f -o -type l \) -print | LC_ALL=C sort"
  sums="find runs $skip -o -name rows.jsonl -exec md5sum {} + | LC_ALL=C sort -k2"
  $S "$H" "cd $ROOT && $list" > $D/.host_files
  rsync -a -e "$S" --exclude '*.part' --exclude '*.part.fault*' --exclude '.*.tmp' \
    "$H:$ROOT/logs" "$H:$ROOT/out" "$H:$ROOT/runs" $D/
  missing=$(comm -23 $D/.host_files <(cd $D && eval "$list") | wc -l)
  $S "$H" "cd $ROOT && $sums" > $D/.host_sums
  (cd $D && eval "$sums") > $D/.local_sums
  echo "pull $H: host files $(wc -l < $D/.host_files), missing here $missing; rows.jsonl $(wc -l < $D/.host_sums)"
  [ "$missing" = 0 ] && cmp $D/.host_sums $D/.local_sums ;;
*)
  sed -n '2,15p' "$0"; exit 2 ;;
esac
