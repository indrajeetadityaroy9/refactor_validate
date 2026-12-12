"""Differential test of the local syntax transformations: syntax_differential.py <out dir> <n> <python>...
Not part of run_all.sh.

Per rule (syntax_programs.FAMILIES), seeds 0, 1, ... until n programs were changed by a transformation of that rule:
the generated program before, and after every transformation the validator accepts is applied, until none is left
(syntax.candidates, validator.check; the cost is not asked, so every accepted transformation is run, whether
refactor.fixpoint would keep it or not). Both are run under each interpreter given, each in a process of its own; they
differ when the exit status, the standard output or the last line of the standard error does (the uncaught exception;
the lines above it hold source positions). Prints one JSON line per rule (programs generated, programs changed by the
rule, transformations applied by rule, refusals by reason, differing programs), then the verdict (PASS iff none
differs). The differing programs are written to <out dir>."""

import collections
import json
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import syntax_programs

from reval.core import refactor, syntax, validator

WORKERS, LIMIT = 6, 60  # processes at once; seconds one program may run


HEAD = syntax_programs.PRELUDE.count("\n")  # the lines of the prelude every program starts with: none is transformed


def transformed(text):
    """(the program after, the rules of the transformations applied, the reasons of those refused): passes over the
    program's own lines, each applying every accepted transformation that shares no line with one it applied, until
    a pass applies none."""
    rules, refused = [], set()
    while True:
        kept, cur = [], text
        for r in syntax.candidates("prog.py", text):
            if r.lines[0] <= HEAD or any(k.lines[0] <= r.lines[1] and r.lines[0] <= k.lines[1] for k in kept):
                continue
            y = syntax.apply(text, [r, *kept])
            m = refactor.Transformation("notation", r.path, r.unit, r.lines, rule=r.rule)
            refusal = validator.check({"prog.py": cur}, {"prog.py": y}, m, {})
            if refusal is None:
                kept, cur = [*kept, r], y
            else:
                refused.add(f"{r.rule}: {refusal}")
        if not kept:
            return text, rules, sorted(refused)
        text, rules = cur, rules + [r.rule for r in kept]


def ran(python, path):
    p = subprocess.run([python, "-I", str(path)], capture_output=True, text=True, timeout=LIMIT)
    return [p.returncode, p.stdout, p.stderr.strip().split("\n")[-1]]


def one(job):
    family, seed, pythons = job
    b = syntax_programs.program(family, seed)
    x, rules, refused = transformed(b)
    differ = []
    if x != b:
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "b.py").write_text(b)
            (Path(d) / "x.py").write_text(x)
            for py in pythons:
                rb, rx = ran(py, Path(d) / "b.py"), ran(py, Path(d) / "x.py")
                if rb != rx:
                    differ.append(py)
    return family, seed, rules, refused, differ, (b, x) if differ else None, family in rules


if __name__ == "__main__":
    out, n, pythons = Path(sys.argv[1]), int(sys.argv[2]), sys.argv[3:]
    out.mkdir(parents=True, exist_ok=True)
    bad = 0
    with ProcessPoolExecutor(WORKERS) as pool:
        for family in syntax_programs.FAMILIES:
            rules, refused, differ, changed, seeds = collections.Counter(), collections.Counter(), [], 0, 0
            while changed < n:
                jobs = [(family, s, pythons) for s in range(seeds, seeds + n // 4)]
                seeds += len(jobs)
                for _, seed, rs, rf, df, texts, ch in pool.map(one, jobs, chunksize=20):
                    rules.update(rs)
                    refused.update(rf)
                    changed += ch
                    if df:
                        differ.append([seed, df])
                        (out / f"{family}_{seed}_before.py").write_text(texts[0])
                        (out / f"{family}_{seed}_after.py").write_text(texts[1])
            bad += len(differ)
            print(
                json.dumps(
                    {
                        "rule": family,
                        "programs": seeds,
                        "changed": changed,
                        "transformations": rules,
                        "refused": refused,
                        "differ": differ,
                        "pythons": pythons,
                    }
                ),
                flush=True,
            )
    print(json.dumps({"verdict": "FAIL" if bad else "PASS", "differing": bad}))
    sys.exit(bool(bad))
