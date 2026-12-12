"""The results the paper reports for a run of a benchmark: one seed, and the same code for SlopCodeBench, Commit0 and
SWE-EVO.

  python -m reval.evaluate <run dir>... --out <json> --tables <md>

Each run dir holds rows.jsonl: one row per problem and configuration (Loop.row of reval.benchmarks.scb.loop). The
problems and the configurations are those of the rows; each problem must have a row for every configuration, or this
raises. A problem with a row marked "missing" (a cell with no measurable outcome, as its benchmark writes it) is left
out for every configuration and listed under "dropped".

The report (its keys, and the keys of the rows it reads, are a frozen format: "arm" is a configuration, "b" the
snapshot before ReVal, b_t; the committed snapshot is x_t):
  arms         per configuration, the mean over problems of MEASURES over the checkpoints 1..T, where T is the least
               depth any configuration reached on the problem (like for like): erosion and verbosity (SlopCodeBench's
               scores, the mean over checkpoints); hidden_pass (the mean pass rate of the hidden tests over the
               configuration's own depth, scaled to the length of the problem: an unreached checkpoint passes none);
               T1 (uncached input + output tokens), T2 (the tokens at cfg endpoint.price, in $) and seconds, each
               summed;
               seconds_net (seconds without the time the sessions waited to retry model calls, the "backoff" of the
               rows: the share of the wall-clock time that an upstream rate limit caused); and waste (single-use
               functions, trivial wrappers and unused variables per thousand lines, the mean over checkpoints)
  against      per configuration of ReVal, per baseline and per measure, the difference configuration - baseline by
               problem over the depth both reached: its mean and its interval, the differences d0 that the one-sided
               sign-flip test over the problems rejects on neither side at ALPHA (p_value)
  frontier     per configuration, the configurations it is at least as good as on every FRONTIER measure and better
               than on one; and the configurations that no configuration is so against
  preservation for ReVal's configurations, the hidden tests whose outcome differs between b_t and x_t, by name (the
               claim is that there are none)
  size         per configuration, and for b_t of each of ReVal's configurations, the mean over problems of SIZE over
               the checkpoints: lines (SlopCodeBench's record), syntax nodes and branch points (tree), and erosion
               after inlining single-use functions (inlined); and per configuration of ReVal x_t - b_t by problem,
               as under against
  cost         for ReVal's configurations, per checkpoint: the mean seconds of the session, of the refactoring
               ("host_seconds") and of the regression test check ("audit_seconds"), and of the check's wait for a core
               slot. ReVal makes no model call: its tokens are those of its session, by construction.
  requirements what each configuration needs (REQUIREMENTS)
--tables writes the report as Markdown tables (tables).
"""

from __future__ import annotations

import argparse
import functools
import json
import math
from pathlib import Path

import numpy as np
from scb_check.models import HIGH_COMPLEXITY_THRESHOLD
from scipy.optimize import bisect
from scipy.stats import permutation_test
from slop_code.common import SNAPSHOT_DIR_NAME
from slop_code.metrics.languages.python.parser import get_python_parser
from slop_code.metrics.languages.python.symbols import _count_complexity_and_branches, get_symbols
from slop_code.metrics.languages.python.waste import detect_waste

from reval.baselines import BASELINES, REVAL
from reval.config import cfg
from reval.core import analyser

MEASURES = ("erosion", "verbosity", "hidden_pass", "T1", "T2", "seconds", "seconds_net", "waste")
FRONTIER = ("erosion", "T2", "seconds")  # the point of a configuration; lower is better on each
SIZE = ("lines", "nodes", "branches", "inlined_erosion")
ALPHA = 0.05  # each side of the interval: 90%
# The sign-flip test enumerates every sign pattern (2^n) for up to EXACT_N problems, which covers every run of
# SlopCodeBench and Commit0. Above it (SWE-EVO) enumeration does not finish, and the test draws RESAMPLES random sign
# patterns with the fixed seed SEED.
EXACT_N, RESAMPLES, SEED = 20, 99_999, 0
# What each configuration needs, by its definition. hook: observers in the turn loop of the harness
# (reval.baselines.observers; anti_slop is a prompt template, and ReVal runs after the unmodified session). tokens: the
# model tokens that pay for restructuring. checked: whether a restructuring is checked against the code it replaces
# (ReVal: each transformation by the static validator, the commit by the regression test check). bounded: whether the
# number of functions it adds is bounded (ReVal: the functions the complexity extraction creates are at most the
# excess complexity it removes).
REQUIREMENTS = {
    "just_solve": {"hook": "no", "tokens": "none (no restructuring)", "checked": "n/a", "bounded": "n/a"},
    "anti_slop": {"hook": "no", "tokens": "the agent's, every session", "checked": "no", "bounded": "no"},
    "mitl_c": {"hook": "yes", "tokens": "the agent's, every measured turn", "checked": "no", "bounded": "no"},
    "monitor_cleanup": {
        "hook": "yes",
        "tokens": "a monitor call per step and a cleanup agent",
        "checked": "no",
        "bounded": "no",
    },
    "reval": {"hook": "no", "tokens": "none", "checked": "yes", "bounded": "yes"},
}
# ReVal after another baseline: the hook and the tokens of that baseline, the check and the bound of ReVal
REQUIREMENTS |= {
    a: {"hook": REQUIREMENTS[b]["hook"], "tokens": f"none beyond {b}'s", "checked": "yes", "bounded": "yes"}
    for a, b in REVAL.items()
    if a != "reval"
}


def measures(r: dict, T: int, price: dict[str, float]) -> dict[str, float]:
    """The MEASURES of a row over the checkpoints 1..T (module docstring)."""
    recs, tok = r["scb"][:T], r["tokens"][:T]
    return {
        "erosion": np.mean([x["erosion"] for x in recs]),
        "verbosity": np.mean([x["verbosity"] for x in recs]),
        "hidden_pass": np.mean([x["passed_tests"] / x["total_tests"] for x in r["scb"]]) * r["depth"] / r["T_full"],
        "T1": sum(t["uncached"] + t["output"] for t in tok),
        "T2": sum(t[k] * v for t in tok for k, v in price.items()),
        "seconds": sum(r["secs"][:T]),
        "seconds_net": sum(r["secs"][:T]) - sum(r["backoff"][:T]),
        "waste": np.mean(
            [
                1000 * (x["single_use_functions"] + x["trivial_wrappers"] + x["unused_variables"]) / x["loc"]
                for x in recs
            ]
        ),
    }


def p_value(D: np.ndarray, alternative: str) -> float:
    """The p-value of the one-sided sign-flip test of the mean of D: exact (every sign pattern) for up to EXACT_N
    differences, else over RESAMPLES random sign patterns drawn with the seed SEED. The seed makes every call draw the
    same patterns, so the p-value stays a monotone function of a shift of D, which estimate's bisection needs."""
    return float(
        permutation_test(
            (D,),
            np.mean,
            permutation_type="samples",
            alternative=alternative,
            rng=SEED,
            n_resamples=np.inf if len(D) <= EXACT_N else RESAMPLES,
        ).pvalue
    )


def estimate(D: list[float]) -> dict:
    """The mean of the per-problem differences D and its interval: the shifts d0 for which the one-sided sign-flip
    tests of D - d0 reject on neither side at ALPHA. The interval is a point when every difference is equal (the null
    distribution is then degenerate) and None when even the least p-value of the test, that of all signs alike
    (2^-n), exceeds ALPHA."""
    D = np.array(D, dtype=float)
    if 2.0 ** -len(D) > ALPHA:
        ci = None
    elif D.min() == D.max():
        ci = [float(D[0])] * 2
    else:
        span = D.min() - np.ptp(D), D.max() + np.ptp(D)  # beyond every difference, where the p-value is the least
        ci = [
            bisect(lambda d0: p_value(D - d0, "greater") - ALPHA, *span),
            bisect(lambda d0: p_value(D - d0, "less") - ALPHA, *span),
        ]
    return {"n": len(D), "mean": float(D.mean()), "ci": ci}


def frontier(points: dict[str, dict[str, float]]) -> dict:
    """Per configuration, the configurations it is at least as good as on every FRONTIER measure and better than on
    one ("better"), and the configurations that no configuration is so against ("frontier")."""
    at = {a: [v[m] for m in FRONTIER] for a, v in points.items()}
    better = {
        a: [b for b in at if at[a] != at[b] and all(x <= y for x, y in zip(at[a], at[b], strict=True))] for a in at
    }
    return {"better": better, "frontier": [a for a in at if not any(a in v for v in better.values())]}


def differing(r: dict) -> list[list]:
    """For a row of one of ReVal's configurations: the hidden tests whose outcome differs between b_t and x_t, each
    [problem, t, checkpoint of the test, name, outcome in b_t, outcome in x_t] (None: the test is not in that
    evaluation)."""
    out = []
    for k in range(r["depth"]):
        b, x = (
            {tuple(n): o for o in ("passed", "failed") for n in side[k][o]} for side in (r["b"]["tests"], r["tests"])
        )
        out += [
            [r["problem"], k + 1, *n, b.get(n), x.get(n)] for n in sorted(b.keys() | x.keys()) if b.get(n) != x.get(n)
        ]
    return out


def tree(files: dict[str, str]) -> tuple[int, int]:
    """(syntax nodes, branch points) of a program, over the parse SlopCodeBench's metrics make of each file: its
    named nodes, and SlopCodeBench's own branch count (_count_complexity_and_branches: its decision nodes without
    boolean operators and conditional expressions) of the whole file, so that a branch counts once wherever it is
    written."""
    nodes = branches = 0
    for text in files.values():
        root = get_python_parser().parse(text.encode("utf-8")).root_node
        branches += _count_complexity_and_branches(root)[1]
        stack = [root]
        while stack:
            n = stack.pop()
            nodes += n.is_named
            stack += n.children
    return nodes, branches


def inlined(snap: Path, files: dict[str, str]) -> float:
    """Erosion as if every function that SlopCodeBench's waste detection finds called from exactly one place were
    written inside its caller (as in chapados2026metrics, Table B5): the decisions of its complexity and its lines
    (without its def line) join the innermost analyser function that holds the call, transitively. Erosion is the
    analyser's: the share of the mass (complexity times the root of the lines) that the functions above its
    complexity threshold hold."""
    fns = {(u.path, u.start): (u.c, u.s, u.end) for u in analyser.functions(files)}
    parent = {}
    for f in files:
        for u in detect_waste(snap / f, get_symbols(snap / f)).single_use_functions:
            holding = (
                [k for k, (_, _, e) in fns.items() if k[0] == f and k[1] <= u.called_from_line <= e and k[1] != u.line]
                if u.called_from_line
                else []
            )
            if (f, u.line) in fns and holding:
                parent[f, u.line] = max(holding, key=lambda k: k[1])  # the innermost: the one that starts last

    def root(k: tuple[str, int]) -> tuple[str, int]:
        """The function that k ends up written in; in a cycle of single-use calls, the first function of the cycle."""
        seen = [k]
        while k in parent and parent[k] not in seen:
            k = parent[k]
            seen.append(k)
        return min(seen[seen.index(parent[k]) :]) if k in parent else k

    merged = {k: [c, s] for k, (c, s, _) in fns.items() if root(k) == k}
    for k, (c, s, _) in fns.items():
        if (r := root(k)) != k:
            merged[r][0] += c - 1
            merged[r][1] += s - 1
    mass = [c * math.sqrt(s) for c, s in merged.values()]
    high = sum(c * math.sqrt(s) for c, s in merged.values() if c > HIGH_COMPLEXITY_THRESHOLD)
    return high / sum(mass) if sum(mass) else 0.0


@functools.cache
def shape(c: Path) -> dict[str, float]:
    """The syntax nodes and branch points (tree) and the erosion after inlining (inlined) of a checkpoint dir."""
    snap = (c / SNAPSHOT_DIR_NAME).resolve()
    files = analyser.program(snap)
    nodes, branches = tree(files)
    return {"nodes": nodes, "branches": branches, "inlined_erosion": inlined(snap, files)}


def size(r: dict) -> dict[str, float]:
    """SIZE of a row (or of the "b" of a row of one of ReVal's configurations): the mean over its checkpoints."""
    cells = [{"lines": x["loc"]} | shape(Path(c)) for x, c in zip(r["scb"], r["dirs"], strict=True)]
    return {m: float(np.mean([x[m] for x in cells])) for m in SIZE}


def report(rows: dict[tuple[str, str], dict], problems: list[str], names: list[str]) -> dict:
    """The report of the module docstring over problems (each with a row per configuration of names). What it says
    of ReVal it says of each of ReVal's configurations among names, with their checkpoints pooled under preservation
    and cost; when none is among the rows, those parts (against, preservation, x_t - b_t, cost) are absent or
    empty."""
    price = cfg()["endpoint"]["price"]
    mean = lambda per_problem: {m: float(np.mean([x[m] for x in per_problem])) for m in per_problem[0]}
    like = lambda p: min(rows[p, a]["depth"] for a in names)
    per_configuration = {a: mean([measures(rows[p, a], like(p), price) for p in problems]) for a in names}
    ours = [a for a in names if a in REVAL]

    def pair(p: str, a: str, c: str) -> dict[str, float]:
        T = min(rows[p, a]["depth"], rows[p, c]["depth"])
        x, y = measures(rows[p, a], T, price), measures(rows[p, c], T, price)
        return {m: x[m] - y[m] for m in MEASURES}

    against = {
        a: {c: {m: estimate([pair(p, a, c)[m] for p in problems]) for m in MEASURES} for c in names if c not in REVAL}
        for a in ours
    }
    r = {
        "problems": problems,
        "arms": per_configuration,
        "against": against,
        "frontier": frontier(per_configuration),
        "size": {"arms": {a: mean([size(rows[p, a]) for p in problems]) for a in names}},
        "requirements": {a: REQUIREMENTS[a] for a in names},
    }
    if not ours:  # none of ReVal's configurations has rows: the report of the baselines alone
        return r
    ours_rows = {a: [rows[p, a] for p in problems] for a in ours}
    pooled = [r_ for a in ours for r_ in ours_rows[a]]
    steps = [w["spent"] for r_ in pooled for w in r_["work"]]
    r["size"]["x-b"] = {}
    for a in ours:  # per configuration, as under against: a problem is one observation of one configuration's test
        x, b = [size(r_) for r_ in ours_rows[a]], [size(r_["b"]) for r_ in ours_rows[a]]
        r["size"]["arms"][f"b_t of {a}"] = mean(b)
        r["size"]["x-b"][a] = {m: estimate([u[m] - v[m] for u, v in zip(x, b, strict=True)]) for m in SIZE}
    return r | {
        "preservation": {
            "cells": len(steps),
            "tests": sum(len(v) for r_ in pooled for t in r_["tests"] for v in t.values()),
            "differing": [d for r_ in pooled for d in differing(r_)],
        },
        "cost": {
            "checkpoints": len(steps),
            **{f"{i}_seconds": float(np.mean([s["secs"][i] for s in steps])) for i in steps[0]["secs"]},
            "wait_seconds": float(np.mean([s["wait"] for s in steps])),
        },
    }


def evaluate(runs: list[Path]) -> dict:
    """The report of the rows of the runs, with the problems left out for a missing cell under "dropped"."""
    lines = [r for d in runs for r in map(json.loads, (d / "rows.jsonl").read_text().splitlines())]
    rows = {(r["problem"], r["arm"]): r for r in lines}
    problems = sorted({p for p, _ in rows})
    names = [a for a in (*BASELINES, *REVAL) if any(name == a for _, name in rows)]
    if len(rows) != len(lines) or len(rows) != len(problems) * len(names):
        raise RuntimeError(f"not one row per problem and configuration: {sorted(rows)}")
    dropped = sorted({p for (p, _), r in rows.items() if r.get("missing")})
    return report(rows, [p for p in problems if p not in dropped], names) | {"dropped": dropped}


def show(v: object) -> str:
    """A table cell: a number at four significant digits (rounded first at 1e-9, below the tolerance of the
    interval's bisection, so that an end at zero prints as 0), an interval as [lo, hi], nothing as a dash."""
    if isinstance(v, list):
        return "[" + ", ".join(map(show, v)) + "]"
    return "—" if v is None else f"{round(v, 9) + 0.0:.4g}" if isinstance(v, float) else str(v)


def table(head: list[str], body: list[list]) -> str:
    """A Markdown table."""
    line = lambda cells: "| " + " | ".join(map(show, cells)) + " |\n"
    return line(head) + line(["---"] * len(head)) + "".join(map(line, body)) + "\n"


def tables(r: dict) -> str:
    """The report as Markdown tables."""
    level = f"{1 - 2 * ALPHA:.0%}"
    better, keep, cost = r["frontier"]["better"], r.get("preservation"), r.get("cost")
    return "".join(
        [
            f"# {len(r['problems'])} problems"
            + (f" ({', '.join(r['dropped'])} left out: a missing cell)\n\n" if r["dropped"] else "\n\n"),
            "## Main table\n\nPer configuration, the mean over problems, over the checkpoints every configuration reached: "
            "T1 uncached input "
            "+ output tokens, T2 priced tokens ($) and seconds, each summed; seconds_net: seconds less the sessions' "
            "logged waits to retry model calls; waste per thousand lines.\n\n",
            table(["configuration", *MEASURES], [[a, *(v[m] for m in MEASURES)] for a, v in r["arms"].items()]),
            *(
                f"## {a} against each baseline\n\n{a} - baseline by problem: the mean and its {level} interval (sign-flip "
                "test over the problems).\n\n"
                + table(
                    ["baseline", *MEASURES],
                    [[c, *(f"{show(v[m]['mean'])} {show(v[m]['ci'])}" for m in MEASURES)] for c, v in per.items()],
                )
                for a, per in r["against"].items()
            ),
            "## Frontier\n\nPer configuration its point and, per column, whether the configuration of the row is at least "
            "as good as that of the column on all three measures and better on one.\n\n",
            table(
                ["configuration", *FRONTIER, *better],
                [
                    [a, *(r["arms"][a][m] for m in FRONTIER), *("better" if b in v else None for b in better)]
                    for a, v in better.items()
                ],
            ),
            f"On the frontier (no configuration is so against it): {', '.join(r['frontier']['frontier'])}\n\n",
            *(
                [
                    f"## Behaviour preservation\n\nReVal, the snapshot before (b_t) against the snapshot after (x_t): "
                    f"{keep['cells']} checkpoints, {keep['tests']} hidden tests, {len(keep['differing'])} with a different "
                    "outcome\n\n",
                    table(["problem", "t", "checkpoint of the test", "test", "in b_t", "in x_t"], keep["differing"])
                    if keep["differing"]
                    else "",
                ]
                if keep
                else []
            ),
            "## Size and branches\n\nPer configuration, the mean over problems of the mean over checkpoints; erosion after "
            "inlining single-use functions."
            + (
                f" Last rows: per configuration of ReVal its x_t - b_t by problem, the mean and its {level} interval."
                if keep
                else ""
            )
            + "\n\n",
            table(
                ["configuration", *SIZE],
                [[a, *(v[m] for m in SIZE)] for a, v in r["size"]["arms"].items()]
                + [
                    [f"x_t - b_t of {a}", *(f"{show(v['mean'])} {show(v['ci'])}" for v in per.values())]
                    for a, per in r["size"].get("x-b", {}).items()
                ],
            ),
            *(
                [
                    f"## The cost of ReVal\n\nOver {cost['checkpoints']} checkpoints: mean seconds per checkpoint (host: the "
                    "refactoring; audit: the regression test check).\n\n",
                    table(list(cost)[1:], [list(cost.values())[1:]]),
                ]
                if cost
                else []
            ),
            "## Requirements per configuration\n\n",
            table(
                [
                    "configuration",
                    "hook in the harness",
                    "model tokens to restructure",
                    "restructuring checked against the code it replaces",
                    "bound on functions added",
                ],
                [[a, *x.values()] for a, x in r["requirements"].items()],
            ),
        ]
    )


if __name__ == "__main__":
    ap = argparse.ArgumentParser(prog="reval.evaluate", description="The report of one or more scored runs.")
    ap.add_argument("runs", type=Path, nargs="+", help="directories of scored runs (each holds rows.jsonl)")
    ap.add_argument("--out", type=Path, required=True, help="the report, JSON")
    ap.add_argument("--tables", type=Path, required=True, help="the report as Markdown tables")
    x = ap.parse_args()
    rep = evaluate(x.runs)
    x.out.write_text(json.dumps(rep, indent=1))
    x.tables.write_text(tables(rep))
