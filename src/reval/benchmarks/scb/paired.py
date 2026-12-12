"""ReVal applied once to each recorded session of the baselines: the two snapshots differ by ReVal alone.

  python -m reval.benchmarks.scb.paired <run> --out <run dir> --workers <n>

For every checkpoint t of every baseline's trajectory of the run (reval.baselines.BASELINES), ReVal is applied
(reval.core.pipeline.apply) to that checkpoint's own snapshot b = c_t, and the committed snapshot x is evaluated as
SlopCodeBench's runner evaluates a checkpoint. The applications are never chained: the baseline's next session
started from c_t, not from x. No session is run, so the variation between sessions cancels: what a row holds of b
and of x differs by ReVal alone. ReVal's configurations in a run (Loop.with_reval) measure the other thing, the
trajectory in which every session starts from x.

<run dir>/paired.jsonl has one row per (problem, baseline, t): the record of the application (pipeline.apply: the
cost before and after, the transformations, d, the regression test check, the seconds), the analyser's erosion and
verbosity of b and of x (analyser.scores), and the hidden tests of each by outcome (loop.tests). Layout:
<run dir>/<problem>/s<seed>/<baseline>/paired/t<t>/c<sha1>. Running it again resumes."""

from __future__ import annotations

import argparse
import threading
from pathlib import Path

from reval import baselines
from reval.benchmarks.scb import loop, runs
from reval.config import append, last, test_sets
from reval.core import analyser, pipeline


def apply(out: Path, p: str, seed: int, baseline: str, t: int) -> dict:
    """Applies ReVal to checkpoint t of the baseline's trajectory and evaluates what it commits; returns the row."""
    c = out / p / f"s{seed}" / baseline / f"checkpoint_{t}"
    iface = loop.Checkpoint(p, t, c.parent / "paired" / f"t{t}")
    b = iface.state(c)
    r = pipeline.apply(iface, b)
    x = Path(r["run"])
    if not runs.finished(x):
        runs.evaluate(p, t, x)
    E = {k: analyser.scores(analyser.program(runs.snapshot(d))) for k, d in (("b", c), ("x", x))}
    return {
        "problem": p,
        "arm": baseline,
        "t": t,
        **r,
        "b": str(c),
        "scores": {k: dict(zip(("erosion", "verbosity"), v, strict=True)) for k, v in E.items()},
        "tests": {"b": loop.tests(c), "x": loop.tests(x)},
    }


if __name__ == "__main__":
    ap = argparse.ArgumentParser(
        prog="reval.benchmarks.scb.paired",
        description="Apply ReVal once to every recorded "
        "session of the baselines of a run; rows in <run dir>/paired.jsonl.",
    )
    ap.add_argument("run", choices=loop.RUNS, help="the registered run")
    ap.add_argument("--out", type=Path, required=True, help="the directory of the run")
    ap.add_argument("--workers", type=int, required=True, help="applications run at once")
    a = ap.parse_args()
    problems, harness, (seed,), _, cap = loop.RUNS[a.run]
    problems = test_sets()[problems] if isinstance(problems, str) else list(problems)
    L = loop.Loop(a.out, harness, cap)
    done = last(a.out / "paired.jsonl", lambda r: (r["problem"], r["arm"], r["t"]))
    cells = [
        (p, baseline, t)
        for p in problems
        for baseline in baselines.BASELINES
        for t in range(1, L.T(p) + 1)
        if (p, baseline, t) not in done
    ]
    writer = threading.Lock()  # paired.jsonl has one writer at a time

    def one(k: tuple[str, str, int]) -> None:
        row = apply(a.out, k[0], seed, k[1], k[2])
        with writer:
            append(a.out / "paired.jsonl", row)

    loop.run_all(one, cells, a.workers)
