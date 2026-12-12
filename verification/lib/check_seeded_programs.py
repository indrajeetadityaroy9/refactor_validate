"""Three properties of the refactoring stages on seeded programs: check_seeded_programs.py (no argument).

  stack depth  (seeds/recursion.py; assumption A3) Per recursive program and threshold in (2, 4), with d the longest
               chain of extracted functions calling one another after refactor.fixpoint: the deepest recursion the
               program completes after is at least floor(deepest before / (1 + d)), both found by running it.
  generators   (seeds/generators.py) Per generator and threshold in (2, 4): the program after refactor.fixpoint and the
               original give the same yielded values, StopIteration values, exceptions and log under every drive
               (next, send, throw, close).
  frozen       (seeds/frozen_functions.py) A function excluded from refactoring keeps its text, although the same
               program with nothing excluded has it changed.
Prints one JSON line per case, then {"verdict", "fail"}."""

import ast
import json
import subprocess
import sys
import tempfile
import types

import frozen_functions
import generators
import recursion
from snapshots import call_depth

from reval.core import analyser, refactor

fail = []
PYTHON = sys.version_info[:2]


def fixpoint(files, threshold, frozen=frozenset()):
    analyser.THRESHOLD = threshold
    refactor._program.cache_clear()
    return refactor.fixpoint(files, {}, frozen, PYTHON)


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


def deepest(src):
    """The largest depth N of a chain of nodes on which run(tree) completes under the default recursion limit (binary
    search)."""
    with tempfile.TemporaryDirectory() as d:
        open(f"{d}/prog.py", "w").write(src)
        ok = lambda n: (
            subprocess.run(
                [sys.executable, "-c", PROBE, f"{d}/prog.py", str(n)], capture_output=True, text=True
            ).stdout.strip()
            == "ok"
        )
        lo, hi = 1, 4096
        while lo < hi:
            mid = (lo + hi + 1) // 2
            lo, hi = (mid, hi) if ok(mid) else (lo, mid - 1)
        return lo


for name, src in recursion.PROGRAMS.items():
    src = src.replace("depth > 3", "depth > 1000000")  # the recursion is then bounded by the stack alone
    for threshold in (2, 4):
        after, kept = fixpoint({"prog.py": src}, threshold)
        d = call_depth(after, kept)
        n_before, n_after = deepest(src), deepest(after["prog.py"]) if kept else None
        print(
            json.dumps(
                {
                    "recursion": name,
                    "threshold": threshold,
                    "transformations": len(kept),
                    "call_depth": d,
                    "depth_before": n_before,
                    "depth_after": n_after,
                    "ratio": round(n_after / n_before, 3) if n_after else None,
                    "bound": n_before // (1 + d),
                }
            ),
            flush=True,
        )
        if n_after is not None and n_after < n_before // (1 + d):
            fail.append(
                f"stack depth bound broken: {name} at threshold {threshold}: depth after {n_after} < "
                f"floor(depth before {n_before} / (1 + call depth {d}))"
            )


def drive(src, script):
    """What the generator gen(log, 9) of src does under the steps of script: per step its value, its StopIteration
    value or its exception, and the log."""
    m = types.ModuleType("g")
    exec(compile(src, "prog.py", "exec"), m.__dict__)
    log, res = [], []
    g = m.gen(log, 9)
    for op in script:
        try:
            if op[0] == "next":
                v = next(g)
            elif op[0] == "send":
                v = g.send(op[1])
            elif op[0] == "throw":
                v = g.throw(getattr(__builtins__, op[1], None) or __builtins__[op[1]])
            else:
                v = g.close()
            res.append(["v", repr(v)])
        except StopIteration as e:
            res.append(["stop", repr(e.value)])
        except BaseException as e:
            res.append(["exc", type(e).__name__, str(e)])
        res.append(["log", repr(log)])
    return res


for name, src in generators.GENERATORS.items():
    for threshold in (2, 4):
        after, kept = fixpoint({"prog.py": src}, threshold)
        differing = [k for k, d in enumerate(generators.DRIVES) if kept and drive(src, d) != drive(after["prog.py"], d)]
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


def segment(text, qualname):
    """The source of the def at the dotted qualified name in text (None: no such def)."""
    body = ast.parse(text).body
    for part in qualname.split("."):
        d = next(
            (
                s
                for s in body
                if isinstance(s, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and s.name == part
            ),
            None,
        )
        if d is None:
            return None
        body = d.body
    return ast.get_source_segment(text, d, padded=True)


for name, (src, qualnames, threshold) in frozen_functions.PROGRAMS.items():
    free = fixpoint({"main.py": src}, threshold)[0]["main.py"]
    after, kept = fixpoint({"main.py": src}, threshold, frozenset(("main.py", q) for q in qualnames))
    changed = [q for q in qualnames if segment(after["main.py"], q) != segment(src, q)]
    discriminates = any(segment(free, q) != segment(src, q) for q in qualnames)
    print(
        json.dumps(
            {
                "frozen": name,
                "threshold": threshold,
                "transformations": len(kept),
                "changed": changed,
                "changed_when_not_frozen": discriminates,
            }
        ),
        flush=True,
    )
    if changed or not discriminates:
        fail.append(
            f"frozen {name} at threshold {threshold}: changed {changed}; changed when not frozen: {discriminates}"
        )
print(json.dumps({"verdict": "FAIL" if fail else "PASS", "fail": fail}))
