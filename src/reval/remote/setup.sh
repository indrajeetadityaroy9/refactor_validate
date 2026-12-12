#!/bin/bash
# Prepares a fresh evaluation host. Run on the host, from the checkout that holds this script (`host.sh setup`). ROOT is
# the configured root (root in src/reval/configs/reval.yaml); everything is installed under it.
#   setup.sh system    apt packages, docker group (before the tmux server starts, so that its shells reach docker)
#   setup.sh infra     tools, checkouts at their pinned commits, environments, and a record of the hardware and
#                      software, ROOT/out/hw_env.txt
#   setup.sh endpoint  request one chat completion at the model endpoint (endpoint in reval.yaml)
#   setup.sh prepare   the harness (python -m reval.harness.base mini), lizard for mitl_c
#                      (python -m reval.baselines.metrics_in_the_loop), the docker network of the library benchmarks
#                      (python -m reval.benchmarks.library), then the preparation of Commit0 and SWE-EVO in parallel
# The evaluation needs an OpenAI-compatible model endpoint (endpoint in reval.yaml, with what it must provide). Its
# API key is read from the environment variable that section names; export it in the shell that runs a stage or a run.
# Each stage prints its wall-clock time; parallel jobs log to ROOT/logs/setup_<job>.log. Any failure stops the stage.
set -euo pipefail
C=$(cd "$(dirname "$0")/../../.." && pwd); R=$C/src/reval/remote
# The paths below are needed before any Python can read reval.yaml; they repeat its scb.root, ext, uv and scb.python.
ROOT=$(sed -n 's/^root: *\([^ #]*\).*/\1/p' $C/src/reval/configs/reval.yaml); ROOT=${ROOT/#\~/$HOME}
SCB=$ROOT/scb; X=$ROOT/ext; L=$ROOT/logs; UV=$ROOT/bin/uv
PY=3.12.16  # the CPython of every driver
DRIVER=$SCB/venv312/bin/python  # the Python of this package's entry points
export PATH=$ROOT/bin:$PATH  # SlopCodeBench's metric driver runs scb-check through uvx

timed() {  # timed <name> <command...>: run it, print its wall time
  local t=$SECONDS; echo "[$(date -u +%FT%TZ)] $1 start"
  "${@:2}"
  echo "[$(date -u +%FT%TZ)] $1 done $((SECONDS - t)) s"
}
parallel() {  # parallel <job...>: each job function in the background (log $L/setup_<job>.log); fails if any failed
  local j pids=()
  for j; do timed "$j" "$j" > "$L/setup_$j.log" 2>&1 & pids+=($!); done
  for j in "${pids[@]}"; do wait "$j"; done
  for j; do tail -n 1 "$L/setup_$j.log"; done
}
clone() { git clone -q "$1" "$2"; git -C "$2" checkout -q "$3"; }  # clone <url> <dir> <commit>
driver() { (cd $C && PYTHONPATH=src "$@"); }  # driver <python> <args...>: an entry point of this package
cfg() { driver $DRIVER -c "from reval.config import cfg; print(cfg()$1)"; }  # cfg "['endpoint']['model']"

# ---------- system ----------
system() {
  sudo apt-get update -q
  sudo apt-get install -y -q jq tmux
  sudo usermod -aG docker "$USER"
}

# ---------- infra ----------
tools() {
  mkdir -p $ROOT/{out,runs,bin} $X
  # the uv release that installed the study's CPython build, into ROOT/bin
  curl -LsSf https://astral.sh/uv/0.13.13/install.sh | env UV_INSTALL_DIR=$ROOT/bin UV_NO_MODIFY_PATH=1 sh
  $UV python install $PY
}
scb() {
  # SlopCodeBench and its problems (reval.yaml scb), with its locked environment venv312
  clone https://github.com/SprocketLab/slop-code-bench.git $SCB/repo de70a479acce7b565d2d0c772f48d7c881c15510
  clone https://github.com/gabeorlanski/scb-problems.git $SCB/problems 9cd9ca3a51c3d3e2a99d2488a25baf73a2204451
  (cd $SCB/repo && UV_PROJECT_ENVIRONMENT=$SCB/venv312 $UV sync -q --frozen --python $PY)
  # scb-check at the version SlopCodeBench's metric driver pins, its dependencies resolved as of the date of the
  # pinned SlopCodeBench commit: in an environment of its own (what SlopCodeBench's driver runs) and, for
  # reval.core.analyser, which calls it in process, the same package in the driver environment with the tree-sitter
  # grammar and ast-grep's Python binding at the versions of that environment
  local v a
  v=$(sed -n 's/^SCB_CHECK_VERSION = "\(.*\)"$/\1/p' $SCB/repo/src/slop_code/metrics/checkpoint/driver.py)
  a=$SCB/scb-check-$v
  $UV venv -q --python $PY $a
  $UV pip install -q --python $a/bin/python "scb-check==$v" \
    --exclude-newer "$(git -C $SCB/repo show -s --format=%cI HEAD)"
  local ver='import sys, importlib.metadata as m; print(m.version(sys.argv[1]))'
  $UV pip install -q --python $DRIVER --no-deps "scb-check==$v" \
    "tree-sitter-python==$($a/bin/python -c "$ver" tree-sitter-python)" \
    "ast-grep-py==$($a/bin/python -c "$ver" ast-grep-cli)"
}
commit0() {
  # the locked environment of Commit0 (the commit0 CLI and the package that reval.benchmarks.commit0 calls)
  clone https://github.com/commit-0/commit0.git $X/commit0/repo 1123db33219ee1bfcc735304cb4308663e329aeb
  (cd $X/commit0/repo && UV_PROJECT_ENVIRONMENT=$X/commit0/venv $UV sync -q --frozen --extra agent --python $PY)
}
sweevo() {
  # the SWE-bench package of the SWE-EVO fork (its evaluator, and what reval.benchmarks.sweevo calls) at the versions
  # of the study's environment (pins/sweevo.txt)
  clone https://github.com/SWE-EVO/SWE-EVO $X/sweevo 9b83d5af943ba7a17567336f5b18239f73960219
  $UV venv -q --python $PY $X/sweevo/.venv
  $UV pip install -q --python $X/sweevo/.venv/bin/python -e $X/sweevo/SWE-bench -r $R/pins/sweevo.txt
}
codeslop() {
  # the packages of monitor_cleanup's service (reval.baselines.monitor_cleanup.SITE) at the study's versions
  # (pins/cleanup.txt)
  clone https://github.com/shubhamrgandhi/codeslop-colm-wab-2026 $X/codeslop d4fe2dc3aff77e9543e65fd9a00bbc0abcc8388f
  $UV pip install -q --python $PY --target $X/cleanup/site-3.12 $X/codeslop/mini-swe-agent -r $R/pins/cleanup.txt
}
endpoint() {  # one chat completion of the model at the endpoint, with the key from the variable endpoint.key_env names
  local key; key=$(cfg "['endpoint']['key_env']")
  curl -sSf "$(cfg "['endpoint']['base_url']")/chat/completions" \
    -H "Authorization: Bearer ${!key}" \
    -H 'Content-Type: application/json' \
    -d "{\"model\":\"$(cfg "['endpoint']['model']")\",\"messages\":[{\"role\":\"user\",\"content\":\"Say OK.\"}]}" |
    jq -e '.choices[0].message.content'
}
record() {  # the hardware and software of the host
  {
    echo "# recorded $(date -u +%FT%TZ)"
    docker --version
    lscpu
    free -g; df -h ~; uname -a
  } > $ROOT/out/hw_env.txt
}

# ---------- prepare ----------
prepare_local() {
  driver $DRIVER -m reval.harness.base mini
  driver $DRIVER -m reval.baselines.metrics_in_the_loop
  driver $DRIVER -m reval.benchmarks.library
}
prepare_commit0() { driver $DRIVER -m reval.benchmarks.commit0 prepare; }
prepare_sweevo() { driver $DRIVER -m reval.benchmarks.sweevo prepare; }

mkdir -p $L
case ${1:-} in
system)
  timed system system ;;
infra)
  timed tools tools
  timed downloads parallel scb commit0 sweevo codeslop
  timed endpoint endpoint
  timed record record ;;
endpoint)
  timed endpoint endpoint ;;
prepare)
  timed prepare_local prepare_local
  timed prepare parallel prepare_commit0 prepare_sweevo ;;
*)
  awk 'NR > 1 && !/^#/ {exit} NR > 1 {print}' "$0"; exit 2 ;;
esac
