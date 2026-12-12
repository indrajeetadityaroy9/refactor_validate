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

from snapshots import NONE, PYTHON, THRESHOLD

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
LEGACY = {"app.py": "def f(x):\n    return x + 1\n", "legacy.py": 'def g(x):\n    print "hi"\n    return x\n'}


def scope_passes() -> bool:
    """The check `scope` of the module docstring; prints its line."""
    frozen = scope.frozen_functions(SESSION, START)
    after, transformations = refactor.fixpoint(SESSION, {}, frozen, PYTHON, THRESHOLD)
    alone, _ = refactor.fixpoint({"a.py": SESSION["a.py"]}, {"b.py": SESSION["b.py"]}, NONE, PYTHON, THRESHOLD)
    facts = {
        "files": sorted(SESSION),
        "frozen": sorted(frozen),
        "transformations": len(transformations),
        "flagged_before": analyser.flagged(SESSION),
        "flagged_after": analyser.flagged(after),
        "flagged_after_changed_file_alone": analyser.flagged({**SESSION, **alone}),
        "b.py_unchanged": after["b.py"] == SESSION["b.py"],
    }
    ok = (
        facts["frozen"] == [("b.py", "g")]
        and facts["flagged_after"] <= facts["flagged_before"]
        and facts["b.py_unchanged"]
        and refactor.cost(after, THRESHOLD) <= refactor.cost(SESSION, THRESHOLD)
    )
    print("PASS" if ok else "FAIL", "scope", facts)
    return ok


def parses_passes() -> bool:
    """The check `parses` of the module docstring; prints its line."""
    analysed = {f: t for f, t in LEGACY.items() if analyser.parses(t)}
    files = scope.transformable(analysed)
    context = {f: t for f, t in analysed.items() if f not in files}
    state = {"run": "r", "files": files, "frozen": NONE, "python": PYTHON, "context": context}
    row = pipeline.apply(None, state)
    ok = sorted(analysed) == ["app.py", "legacy.py"] and sorted(files) == ["app.py"] and row["run"] == "r"
    print(
        "PASS" if ok else "FAIL",
        "parses",
        {"analysed": sorted(analysed), "files": sorted(files), "before": row["before"]},
    )
    return ok


if __name__ == "__main__":
    # both are run, whatever the first one finds
    results = [scope_passes(), parses_passes()]
    sys.exit(not all(results))
