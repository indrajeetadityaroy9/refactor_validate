"""Reruns a hidden test whose outcome differs between the snapshot before ReVal (b_t) and the one after (x_t): is the
difference caused by ReVal or by the test itself?

  python -m reval.benchmarks.scb.volatile <run dir> <n> --out <json>

For every row of <run dir>/rows.jsonl that belongs to one of ReVal's configurations and every checkpoint with such a
test (reval.evaluate.differing), b_t and x_t are each evaluated n more times as SlopCodeBench's runner evaluates a
checkpoint (runs.evaluate on a copy without its evaluation, runs.local_state), all at once. The output gives per test
its passes on b_t and on x_t out of n. A test that neither passes every time nor fails every time on b_t is volatile
on the session's own snapshot: its difference is no evidence about ReVal."""

from __future__ import annotations

import argparse
import collections
import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from reval import baselines
from reval.benchmarks.scb import loop, runs
from reval.evaluate import differing


def passes(p: str, t: int, c: Path, n: int, scratch: Path) -> collections.Counter[tuple]:
    """Per hidden test (checkpoint of the test, name): its passes over n fresh evaluations of checkpoint dir c."""

    def once(i: int) -> list[list]:
        d = scratch / f"{c.parent.parent.name}.{c.parent.name}.{c.name}.{i}"
        runs.local_state(c, d, {})
        runs.evaluate(p, t, d)
        return loop.tests(d)["passed"]

    with ThreadPoolExecutor(n) as pool:
        return collections.Counter(tuple(k) for ok in pool.map(once, range(n)) for k in ok)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(
        prog="reval.benchmarks.scb.volatile",
        description="Rerun the hidden tests whose outcome differs between the snapshots before and after ReVal.",
    )
    ap.add_argument("run", type=Path, help="the directory of a scored run (rows.jsonl)")
    ap.add_argument("n", type=int, help="evaluations of each snapshot")
    ap.add_argument("--out", type=Path, required=True, help="the JSON file to write")
    a = ap.parse_args()
    rows = [r for r in map(json.loads, (a.run / "rows.jsonl").read_text().splitlines()) if r["arm"] in baselines.REVAL]
    out = []
    with tempfile.TemporaryDirectory(dir=a.run) as td:
        for r in rows:
            # a row of differing: [problem, t, checkpoint of the test, name, outcome in b_t, outcome in x_t]
            differ = [(t, checkpoint, test) for _, t, checkpoint, test, _, _ in differing(r)]
            for t in sorted({t for t, _, _ in differ}):
                b, x = (
                    passes(r["problem"], t, Path(side[t - 1]), a.n, Path(td)) for side in (r["b"]["dirs"], r["dirs"])
                )
                out += [
                    {
                        "problem": r["problem"],
                        "arm": r["arm"],
                        "t": t,
                        "checkpoint": checkpoint,
                        "test": test,
                        "b": b[checkpoint, test],
                        "x": x[checkpoint, test],
                        "n": a.n,
                    }
                    for at, checkpoint, test in differ
                    if at == t
                ]
    a.out.write_text(json.dumps(out, indent=1))
    for o in out:
        print(
            f"{o['problem']} {o['arm']} t{o['t']} checkpoint {o['checkpoint']} {o['test']}: "
            f"b {o['b']}/{o['n']}, x {o['x']}/{o['n']}"
        )
