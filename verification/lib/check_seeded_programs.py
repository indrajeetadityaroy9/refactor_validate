"""Three properties of the refactoring stages on seeded programs: check_seeded_programs.py <threshold>...

  stack depth  (seeds/recursion.py; assumption A3) Per recursive program and threshold given, with d the longest
               chain of extracted functions calling one another after refactor.fixpoint: the deepest recursion the
               program completes after is at least floor(deepest before / (1 + d)), both found by running it.
  generators   (seeds/generators.py) Per generator and threshold given: the program after refactor.fixpoint and the
               original give the same yielded values, StopIteration values, exceptions and log under every drive
               (next, send, throw, close).
  frozen       (seeds/frozen_functions.py) A function excluded from refactoring keeps its text, although the same
               program with nothing excluded has it changed.
Prints one JSON line per case, then {"verdict", "fail"}."""

import ast
import builtins
import json
import subprocess
import sys
import tempfile
import types
from pathlib import Path

import frozen_functions
import generators
import recursion
from snapshots import NONE, PYTHON, Files, call_depth

from reval.core import refactor
from reval.core.refactor import Transformation

PROBE = """
import sys, importlib.util
spec = importlib.util.spec_from_file_location("prog", sys.argv[1]); m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
t = {}
for _ in range(int(sys.argv[2])):
    t = {"kids": [t]}
try:
    m.run(t); print("ok")
except RecursionError:
    print("deep")
"""


def fixpoint(files: Files, threshold: int, frozen: frozenset[tuple[str, str]]) -> tuple[Files, list[Transformation]]:
    """refactor.fixpoint of a whole program (no other file) under threshold."""
    return refactor.fixpoint(files, {}, frozen, PYTHON, threshold)


def deepest(src: str) -> int:
    """The largest depth N of a chain of nodes on which run(tree) completes under the interpreter's recursion limit
    (binary search; every level of the chain is at least one frame, so N is below the limit)."""
    with tempfile.TemporaryDirectory() as d:
        program = Path(d) / "prog.py"
        program.write_text(src)

        def completes(n: int) -> bool:
            run = subprocess.run([sys.executable, "-c", PROBE, program, str(n)], capture_output=True, text=True)
            return run.stdout.strip() == "ok"

        lo, hi = 1, sys.getrecursionlimit()
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if completes(mid):
                lo = mid
            else:
                hi = mid - 1
        return lo


def stack_depth(thresholds: list[int]) -> list[str]:
    """Prints one row per recursive program and threshold; returns the failures."""
    fail = []
    for name, program in recursion.PROGRAMS.items():
        src = recursion.unbounded(program)
        n_before = deepest(src)
        for threshold in thresholds:
            after, kept = fixpoint({"prog.py": src}, threshold, NONE)
            d = call_depth(after, kept)
            n_after = deepest(after["prog.py"]) if kept else None
            row = {
                "recursion": name,
                "threshold": threshold,
                "transformations": len(kept),
                "call_depth": d,
                "depth_before": n_before,
                "depth_after": n_after,
                "ratio": round(n_after / n_before, 3) if n_after else None,
                "bound": n_before // (1 + d),
            }
            print(json.dumps(row), flush=True)
            if n_after is not None and n_after < n_before // (1 + d):
                fail.append(
                    f"stack depth bound broken: {name} at threshold {threshold}: depth after {n_after} < "
                    f"floor(depth before {n_before} / (1 + call depth {d}))"
                )
    return fail


def drive(src: str, script: list[generators.Step]) -> list[list[str]]:
    """What the generator gen(log, generators.N) of src does under the steps of script: per step its value, its
    StopIteration value or its exception, and the log. An exception is an outcome of the step, whatever its class."""
    m = types.ModuleType("g")
    exec(compile(src, "prog.py", "exec"), m.__dict__)
    log, res = [], []
    g = m.gen(log, generators.N)
    for step in script:
        try:
            if step.op == "next":
                v = next(g)
            elif step.op == "send":
                v = g.send(step.argument)
            elif step.op == "throw":
                v = g.throw(getattr(builtins, step.argument))
            else:
                v = g.close()
            res.append(["v", repr(v)])
        except StopIteration as e:
            res.append(["stop", repr(e.value)])
        except BaseException as e:
            res.append(["exc", type(e).__name__, str(e)])
        res.append(["log", repr(log)])
    return res


def driven_generators(thresholds: list[int]) -> list[str]:
    """Prints one row per generator and threshold; returns the failures."""
    fail = []
    for name, src in generators.GENERATORS.items():
        for threshold in thresholds:
            after, kept = fixpoint({"prog.py": src}, threshold, NONE)
            differing = [
                k for k, d in enumerate(generators.DRIVES) if kept and drive(src, d) != drive(after["prog.py"], d)
            ]
            row = {
                "generator": name,
                "threshold": threshold,
                "transformations": [[m.kind, m.unit, list(m.lines), m.helper] for m in kept],
                "yield_from": "yield from" in after["prog.py"],
                "differing_drives": differing,
            }
            print(json.dumps(row), flush=True)
            if differing:
                fail.append(
                    f"generator {name} at threshold {threshold}: drives {differing} differ; "
                    f"transformations {row['transformations']}"
                )
    return fail


def segment(text: str, qualname: str) -> str | None:
    """The source of the def at the dotted qualified name in text (None: no such def, as after a move of it)."""
    body = ast.parse(text).body
    for part in qualname.split("."):
        named = [
            s for s in body if isinstance(s, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and s.name == part
        ]
        if not named:
            return None
        d = named[0]
        body = d.body
    return ast.get_source_segment(text, d, padded=True)


def frozen() -> list[str]:
    """Prints one row per program of frozen_functions; returns the failures."""
    fail = []
    for name, program in frozen_functions.PROGRAMS.items():
        src, threshold = program.source, program.threshold
        free = fixpoint({"main.py": src}, threshold, NONE)[0]["main.py"]
        excluded = frozenset(("main.py", q) for q in program.frozen)
        after, kept = fixpoint({"main.py": src}, threshold, excluded)
        changed = [q for q in program.frozen if segment(after["main.py"], q) != segment(src, q)]
        discriminates = any(segment(free, q) != segment(src, q) for q in program.frozen)
        row = {
            "frozen": name,
            "threshold": threshold,
            "transformations": len(kept),
            "changed": changed,
            "changed_when_not_frozen": discriminates,
        }
        print(json.dumps(row), flush=True)
        if changed or not discriminates:
            fail.append(
                f"frozen {name} at threshold {threshold}: changed {changed}; changed when not frozen: {discriminates}"
            )
    return fail


if __name__ == "__main__":
    thresholds = [int(a) for a in sys.argv[1:]]
    fail = stack_depth(thresholds) + driven_generators(thresholds) + frozen()
    print(json.dumps({"verdict": "FAIL" if fail else "PASS", "fail": fail}))
