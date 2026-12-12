"""Differential test of the local syntax transformations:
syntax_differential.py <out dir> <n> <batch> <jobs> <python>... Not part of run_all.sh.

Per rule (syntax_programs.FAMILIES), seeds 0, 1, ..., taken <batch> at a time, until n programs were changed by a
transformation of that rule: the generated program before (syntax_programs.program under its Parameters), and after
every transformation the validator accepts is applied, until none is left (syntax.candidates, validator.check; the
cost is not asked, so every accepted transformation is run, whether refactor.fixpoint would keep it or not). Both are
run under each interpreter given, each in a process of its own, <jobs> programs at once; they differ when the exit
status, the standard output or the last line of the standard error does (the uncaught exception; the lines above it
hold source positions). Prints one JSON line per rule (programs generated, programs changed by the rule,
transformations applied by rule, refusals by reason, differing programs), then the verdict (PASS iff none differs).
The differing programs are written to <out dir>. The programs generated of a rule are a multiple of <batch>: it is
part of what the counts depend on."""

import collections
import dataclasses
import json
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import syntax_programs

from reval.core import refactor, syntax, validator

HEAD = syntax_programs.PRELUDE.count("\n")  # the lines of the prelude every program starts with: none is transformed


@dataclasses.dataclass(frozen=True, slots=True)
class Job:
    family: str
    seed: int
    pythons: tuple[str, ...]


@dataclasses.dataclass(frozen=True, slots=True)
class Outcome:
    seed: int
    rules: list[str]  # the rules of the transformations applied
    refused: list[str]  # the reasons of those refused
    differ: list[str]  # the interpreters under which the program before and after differ
    before: str
    after: str


@dataclasses.dataclass(frozen=True, slots=True)
class Run:
    status: int
    output: str
    error: str  # the last line of the standard error


def transformed(text: str) -> tuple[str, list[str], list[str]]:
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


def ran(python: str, path: Path) -> Run:
    """What the program at path does under the interpreter python."""
    p = subprocess.run([python, "-I", str(path)], capture_output=True, text=True)
    return Run(p.returncode, p.stdout, p.stderr.strip().split("\n")[-1])


def one(job: Job) -> Outcome:
    """One generated program before and after its accepted transformations, run under every interpreter."""
    before = syntax_programs.program(job.family, job.seed, syntax_programs.Parameters())
    after, rules, refused = transformed(before)
    differ = []
    if after != before:
        with tempfile.TemporaryDirectory() as d:
            b, x = Path(d) / "b.py", Path(d) / "x.py"
            b.write_text(before)
            x.write_text(after)
            differ = [python for python in job.pythons if ran(python, b) != ran(python, x)]
    return Outcome(job.seed, rules, refused, differ, before, after)


def main(out: Path, n: int, batch: int, jobs: int, pythons: tuple[str, ...]) -> None:
    """The test of the module docstring; prints one row per rule and the verdict."""
    out.mkdir(parents=True, exist_ok=True)
    bad = 0
    with ProcessPoolExecutor(jobs) as pool:
        for family in syntax_programs.FAMILIES:
            rules, refused, differ, changed, seeds = collections.Counter(), collections.Counter(), [], 0, 0
            while changed < n:
                todo = [Job(family, seed, pythons) for seed in range(seeds, seeds + batch)]
                seeds += batch
                for outcome in pool.map(one, todo):
                    rules.update(outcome.rules)
                    refused.update(outcome.refused)
                    changed += family in outcome.rules
                    if outcome.differ:
                        differ.append([outcome.seed, outcome.differ])
                        (out / f"{family}_{outcome.seed}_before.py").write_text(outcome.before)
                        (out / f"{family}_{outcome.seed}_after.py").write_text(outcome.after)
            bad += len(differ)
            row = {
                "rule": family,
                "programs": seeds,
                "changed": changed,
                "transformations": rules,
                "refused": refused,
                "differ": differ,
                "pythons": pythons,
            }
            print(json.dumps(row), flush=True)
    print(json.dumps({"verdict": "FAIL" if bad else "PASS", "differing": bad}))
    sys.exit(bool(bad))


if __name__ == "__main__":
    main(Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]), tuple(sys.argv[5:]))
