"""The program a benchmark session hands to ReVal: check_benchmark_scope.py (no argument).

scope   (reval.core.scope.frozen_functions) A session changes one of two files that hold the same block of code. A
        syntax transformation of the changed file lowers the cost of that file alone and raises the flagged lines of the
        program. With the whole analysed program handed over and the functions of the unchanged file excluded from
        refactoring, the fixed point must not raise the program's flagged lines, must leave the unchanged file's text
        alone, and must not raise the program's cost.
parses  (reval.core.scope.transformable) A file the analyser reads but the interpreter does not parse (Python 2's
        print statement) is no part of the program handed over: ReVal is applied to the rest.
Prints PASS or FAIL with the numbers for each; exit status 0 iff both pass."""

import sys

from reval.core import analyser, pipeline, refactor, scope

BODY = """    for item in items:
        if item > 0:
            out.append(item * 2)
            out.append(item + 1)
        else:
            out.append(-item)
            out.append(item - 1)
"""
START = {"a.py": "def f(items, out):\n    return None\n", "b.py": "def g(items, out):\n" + BODY}
SESSION = {"a.py": "def f(items, out):\n" + BODY + "    return None\n", "b.py": START["b.py"]}
PYTHON = (3, 12)

files, frozen = SESSION, scope.frozen_functions(SESSION, START)
after, transformations = refactor.fixpoint(files, {}, frozen, PYTHON)
alone, _ = refactor.fixpoint({"a.py": SESSION["a.py"]}, {"b.py": SESSION["b.py"]}, frozenset(), PYTHON)
facts = {
    "files": sorted(files),
    "frozen": sorted(frozen),
    "transformations": len(transformations),
    "flagged_before": analyser.flagged(SESSION),
    "flagged_after": analyser.flagged(after),
    "flagged_after_changed_file_alone": analyser.flagged({**SESSION, **alone}),
    "b.py_unchanged": after["b.py"] == SESSION["b.py"],
}
scope_ok = (
    facts["files"] == ["a.py", "b.py"]
    and facts["frozen"] == [("b.py", "g")]
    and facts["flagged_after"] <= facts["flagged_before"]
    and facts["b.py_unchanged"]
    and refactor.cost(after) <= refactor.cost(files)
)
print("PASS" if scope_ok else "FAIL", "scope", facts)

LEGACY = {"app.py": "def f(x):\n    return x + 1\n", "legacy.py": 'def g(x):\n    print "hi"\n    return x\n'}
analysed = {f: t for f, t in LEGACY.items() if analyser.parses(t)}
files = scope.transformable(analysed)
row = pipeline.apply(
    None,
    {
        "run": "r",
        "files": files,
        "frozen": frozenset(),
        "python": PYTHON,
        "context": {f: t for f, t in analysed.items() if f not in files},
    },
)
parses_ok = sorted(analysed) == ["app.py", "legacy.py"] and sorted(files) == ["app.py"] and row["run"] == "r"
print(
    "PASS" if parses_ok else "FAIL",
    "parses",
    {"analysed": sorted(analysed), "files": sorted(files), "before": row["before"]},
)
sys.exit(not (scope_ok and parses_ok))
