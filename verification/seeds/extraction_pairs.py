"""Seeded pairs for the validator (lib/mutants.py decides them): PAIRS = [Pair], `before` a program and `after` the
same after the Extract Function refactoring of `lines` of `function` as the function `extracted`, written by hand.
Each unsound `after` prints other text than `before` and the validator must refuse it; its twin, without the hazard,
prints the same and must be accepted, so the refusal is the hazard's. The first pairs are written out with the line
numbers of their fragments: a delegation of a fragment that catches at its yield, a delegation under a handler and
under a `finally` of its caller, an extraction under a function that reads its caller's frame, of a function that
reads its own locals, of a fragment that passes a stacklevel, and in a program that enumerates its module's namespace
(accepted under assumption A4). The others are put together from shared texts by the functions below, their fragment
given by its first line."""

import dataclasses


@dataclasses.dataclass(frozen=True, slots=True)
class Pair:
    name: str
    before: str
    after: str
    function: str  # the qualified name of the function the fragment is extracted from
    lines: tuple[int, int]  # the first and the last line of the fragment in `before`
    extracted: str  # the name of the extracted function
    refused: bool  # before and after print different text, and the validator must refuse the pair


PAIRS = [
    Pair(
        "delegation of a fragment that catches at its yield",
        'def gen(it, log):\n    for i in it:\n        try:\n            yield i\n        except GeneratorExit:\n            log.append("caught")\n        log.append(i)\n    return "done"\n\n\ndef main():\n    log = []\n    g = gen([1, 2], log)\n    out = []\n    try:\n        out.append(next(g))\n        g.close()\n        out += list(g)\n    except RuntimeError as e:\n        out.append(str(e))\n    print(out, log)\n\n\nmain()\n',
        'def _gen_1(i, log):\n    try:\n        yield i\n    except GeneratorExit:\n        log.append("caught")\n    log.append(i)\n\n\ndef gen(it, log):\n    for i in it:\n        yield from _gen_1(i, log)\n    return "done"\n\n\ndef main():\n    log = []\n    g = gen([1, 2], log)\n    out = []\n    try:\n        out.append(next(g))\n        g.close()\n        out += list(g)\n    except RuntimeError as e:\n        out.append(str(e))\n    print(out, log)\n\n\nmain()\n',
        "gen",
        (3, 7),
        "_gen_1",
        True,
    ),
    Pair(
        "delegation of a fragment that does not",
        'def gen(it, log):\n    for i in it:\n        yield i\n        log.append(i)\n    return "done"\n\n\ndef main():\n    log = []\n    g = gen([1, 2], log)\n    out = []\n    try:\n        out.append(next(g))\n        g.close()\n        out += list(g)\n    except RuntimeError as e:\n        out.append(str(e))\n    print(out, log)\n\n\nmain()\n',
        'def _gen_1(i, log):\n    yield i\n    log.append(i)\n\n\ndef gen(it, log):\n    for i in it:\n        yield from _gen_1(i, log)\n    return "done"\n\n\ndef main():\n    log = []\n    g = gen([1, 2], log)\n    out = []\n    try:\n        out.append(next(g))\n        g.close()\n        out += list(g)\n    except RuntimeError as e:\n        out.append(str(e))\n    print(out, log)\n\n\nmain()\n',
        "gen",
        (3, 4),
        "_gen_1",
        False,
    ),
    Pair(
        "delegation under a handler of its caller",
        'def gen(it, log):\n    try:\n        v = next(it)\n        yield v\n    except StopIteration:\n        log.append("empty")\n    return "done"\n\n\ndef main():\n    log = []\n    g = gen(iter([]), log)\n    out = []\n    try:\n        out.append(next(g))\n        g.close()\n        out += list(g)\n    except RuntimeError as e:\n        out.append(str(e))\n    print(out, log)\n\n\nmain()\n',
        'def _gen_1(it):\n    v = next(it)\n    yield v\n\n\ndef gen(it, log):\n    try:\n        yield from _gen_1(it)\n    except StopIteration:\n        log.append("empty")\n    return "done"\n\n\ndef main():\n    log = []\n    g = gen(iter([]), log)\n    out = []\n    try:\n        out.append(next(g))\n        g.close()\n        out += list(g)\n    except RuntimeError as e:\n        out.append(str(e))\n    print(out, log)\n\n\nmain()\n',
        "gen",
        (3, 4),
        "_gen_1",
        True,
    ),
    Pair(
        "delegation under a finally of its caller",
        "import sys\n\n\ndef gen(it, log):\n    try:\n        v = next(it)\n        yield v\n    finally:\n        log.append(type(sys.exc_info()[1]).__name__)\n\n\ndef main():\n    log = []\n    g = gen(iter([]), log)\n    out = []\n    try:\n        out.append(next(g))\n        g.close()\n        out += list(g)\n    except RuntimeError as e:\n        out.append(str(e))\n    print(out, log)\n\n\nmain()\n",
        "import sys\n\n\ndef _gen_1(it):\n    v = next(it)\n    yield v\n\n\ndef gen(it, log):\n    try:\n        yield from _gen_1(it)\n    finally:\n        log.append(type(sys.exc_info()[1]).__name__)\n\n\ndef main():\n    log = []\n    g = gen(iter([]), log)\n    out = []\n    try:\n        out.append(next(g))\n        g.close()\n        out += list(g)\n    except RuntimeError as e:\n        out.append(str(e))\n    print(out, log)\n\n\nmain()\n",
        "gen",
        (6, 7),
        "_gen_1",
        True,
    ),
    Pair(
        "delegation under neither",
        'def gen(it, log):\n    v = next(it)\n    yield v\n    log.append("after")\n    return "done"\n\n\ndef main():\n    log = []\n    g = gen(iter([]), log)\n    out = []\n    try:\n        out.append(next(g))\n        g.close()\n        out += list(g)\n    except RuntimeError as e:\n        out.append(str(e))\n    print(out, log)\n\n\nmain()\n',
        'def _gen_1(it):\n    v = next(it)\n    yield v\n\n\ndef gen(it, log):\n    yield from _gen_1(it)\n    log.append("after")\n    return "done"\n\n\ndef main():\n    log = []\n    g = gen(iter([]), log)\n    out = []\n    try:\n        out.append(next(g))\n        g.close()\n        out += list(g)\n    except RuntimeError as e:\n        out.append(str(e))\n    print(out, log)\n\n\nmain()\n',
        "gen",
        (2, 3),
        "_gen_1",
        False,
    ),
    Pair(
        "extraction under a function that reads its caller's frame",
        "import sys\n\n\ndef who():\n    return sys._getframe(1).f_code.co_name\n\n\ndef unit(n):\n    out = []\n    for i in range(n):\n        if i % 2:\n            out.append(who())\n        else:\n            out.append(i)\n    return out\n\n\nprint(unit(3))\n",
        "import sys\n\n\ndef who():\n    return sys._getframe(1).f_code.co_name\n\n\ndef _unit_1(i, out):\n    if i % 2:\n        out.append(who())\n    else:\n        out.append(i)\n\n\ndef unit(n):\n    out = []\n    for i in range(n):\n        _unit_1(i, out)\n    return out\n\n\nprint(unit(3))\n",
        "unit",
        (11, 14),
        "_unit_1",
        True,
    ),
    Pair(
        "extraction in a program that counts its module's public names (assumption A4)",
        'def unit(n):\n    out = []\n    for i in range(n):\n        if i % 2:\n            out.append(len([name for name in globals() if not name.startswith("_")]))\n        else:\n            out.append(i)\n    return out\n\n\nprint(unit(3))\n',
        'def _unit_1(i, out):\n    if i % 2:\n        out.append(len([name for name in globals() if not name.startswith("_")]))\n    else:\n        out.append(i)\n\n\ndef unit(n):\n    out = []\n    for i in range(n):\n        _unit_1(i, out)\n    return out\n\n\nprint(unit(3))\n',
        "unit",
        (4, 7),
        "_unit_1",
        False,
    ),
    Pair(
        "extraction of a function that reads its own locals",
        "def unit(n):\n    out = []\n    for i in range(n):\n        if i % 2:\n            out.append(sorted(locals()))\n        else:\n            out.append(i)\n    return out\n\n\nprint(unit(3))\n",
        "def _unit_1(i, out):\n    if i % 2:\n        out.append(sorted(locals()))\n    else:\n        out.append(i)\n\n\ndef unit(n):\n    out = []\n    for i in range(n):\n        _unit_1(i, out)\n    return out\n\n\nprint(unit(3))\n",
        "unit",
        (4, 7),
        "_unit_1",
        True,
    ),
    Pair(
        "extraction beside a function that reads its own locals",
        "def other():\n    v = 1\n    return sorted(locals())\n\n\ndef unit(n):\n    out = []\n    for i in range(n):\n        if i % 2:\n            out.append(other())\n        else:\n            out.append(i)\n    return out\n\n\nprint(unit(3))\n",
        "def other():\n    v = 1\n    return sorted(locals())\n\n\ndef _unit_1(i, out):\n    if i % 2:\n        out.append(other())\n    else:\n        out.append(i)\n\n\ndef unit(n):\n    out = []\n    for i in range(n):\n        _unit_1(i, out)\n    return out\n\n\nprint(unit(3))\n",
        "unit",
        (9, 12),
        "_unit_1",
        False,
    ),
    Pair(
        "extraction of a fragment that names its caller's frame (stacklevel)",
        'import warnings\n\n\ndef unit(n):\n    out = []\n    for i in range(n):\n        if i % 2:\n            warnings.warn("odd", stacklevel=2)\n        else:\n            out.append(i)\n    return out\n\n\nwith warnings.catch_warnings(record=True) as seen:\n    warnings.simplefilter("always")\n    exec(compile("unit(3)", "other.py", "exec"))\nprint([w.filename.rsplit("/", 1)[-1] for w in seen])\n',
        'import warnings\n\n\ndef _unit_1(i, out):\n    if i % 2:\n        warnings.warn("odd", stacklevel=2)\n    else:\n        out.append(i)\n\n\ndef unit(n):\n    out = []\n    for i in range(n):\n        _unit_1(i, out)\n    return out\n\n\nwith warnings.catch_warnings(record=True) as seen:\n    warnings.simplefilter("always")\n    exec(compile("unit(3)", "other.py", "exec"))\nprint([w.filename.rsplit("/", 1)[-1] for w in seen])\n',
        "unit",
        (7, 10),
        "_unit_1",
        True,
    ),
    Pair(
        "extraction of a fragment that calls a function naming its own caller's frame",
        'import warnings\n\n\ndef note():\n    warnings.warn("odd", stacklevel=2)\n\n\ndef unit(n):\n    out = []\n    for i in range(n):\n        if i % 2:\n            note()\n        else:\n            out.append(i)\n    return out\n\n\nwith warnings.catch_warnings(record=True) as seen:\n    warnings.simplefilter("always")\n    exec(compile("unit(3)", "other.py", "exec"))\nprint([w.filename.rsplit("/", 1)[-1] for w in seen])\n',
        'import warnings\n\n\ndef note():\n    warnings.warn("odd", stacklevel=2)\n\n\ndef _unit_1(i, out):\n    if i % 2:\n        note()\n    else:\n        out.append(i)\n\n\ndef unit(n):\n    out = []\n    for i in range(n):\n        _unit_1(i, out)\n    return out\n\n\nwith warnings.catch_warnings(record=True) as seen:\n    warnings.simplefilter("always")\n    exec(compile("unit(3)", "other.py", "exec"))\nprint([w.filename.rsplit("/", 1)[-1] for w in seen])\n',
        "unit",
        (11, 14),
        "_unit_1",
        False,
    ),
]


def pair(name: str, x: str, y: str, function: str, first: str, n: int, extracted: str, refused: bool) -> None:
    """Adds the pair; the fragment is the n lines of x from the line `first`."""
    k = x.split("\n").index(first) + 1
    PAIRS.append(Pair(name, x, y, function, (k, k + n - 1), extracted, refused))


# ---------- a delegation where the generator is, or may be made, a coroutine (CO_ITERABLE_COROUTINE) ----------

DRIVE = """

def run(g):
    try:
        while True:
            g.send(None)
    except StopIteration as e:
        return e.value
    except TypeError:
        return "TypeError"


print(run(legacy(1)), run(legacy(3)), run(legacy(0)))
"""
AWAITED = "async def tick():\n    return 7\n"
PLAIN = "def tick():\n    return 7\n    yield\n"
DELEGATES = "    if n > 0:\n        n += yield from tick()\n"
YIELDS = "    if n > 0:\n        n += (yield n) or 5\n"


def legacy(name: str, tick: str, head: str, deco: str, post: str, fragment: str, refused: bool) -> None:
    head = "import types\n\n\n" + head + tick + "\n\n"
    top = deco + "def legacy(n):\n    if n > 1:\n        n -= 1\n"
    x = head + top + fragment + "    return n\n" + post + DRIVE
    y = (
        head
        + "def _legacy_1(n):\n"
        + fragment
        + "    return n\n\n\n"
        + top
        + "    n = yield from _legacy_1(n)\n"
        + "    return n\n"
        + post
        + DRIVE
    )
    pair(name, x, y, "legacy", "    if n > 0:", 2, "_legacy_1", refused)


legacy(
    "delegation in a generator a decorator makes a coroutine", AWAITED, "", "@types.coroutine\n", "", DELEGATES, True
)
legacy(
    "delegation in a generator decorated through data",
    AWAITED,
    'deco = getattr(types, "corou" + "tine")\n\n\n',
    "@deco\n",
    "",
    DELEGATES,
    True,
)
legacy("delegation in an undecorated generator", PLAIN, "", "", "", DELEGATES, False)
legacy(
    "delegation of a fragment that delegates, its generator made a coroutine by a call",
    AWAITED,
    "",
    "",
    "\n\nlegacy = types.coroutine(legacy)\n",
    DELEGATES,
    True,
)
legacy(
    "delegation of a fragment that yields, its generator made a coroutine by a call",
    AWAITED,
    "",
    "",
    "\n\nlegacy = types.coroutine(legacy)\n",
    YIELDS,
    False,
)

# ---------- a `del` of a name the fragment binds: a use of it ----------

LOOP = """

for t in %s:
    log = []
    try:
        print(work(t, log), log)
    except Exception as e:
        print(type(e).__name__, e)
"""
SCRATCH = """    if total > 3:
        scratch = [total] * 2
        log.append(len(scratch))
    elif total < 0:
        scratch = []
    else:
        scratch = None
"""
AFTER = "    del scratch\n    return total\n" + LOOP % "(5, -1, 0)"
X = "def work(total, log):\n" + SCRATCH + AFTER
pair(
    "extraction of a fragment binding a name only deleted after it, not returned",
    X,
    "def _work_1(total, log):\n" + SCRATCH + "\n\ndef work(total, log):\n    _work_1(total, log)\n" + AFTER,
    "work",
    "    if total > 3:",
    7,
    "_work_1",
    True,
)
pair(
    "extraction of a fragment binding a name deleted after it, returned",
    X,
    "def _work_1(total, log):\n" + SCRATCH + "    return scratch\n\n\ndef work(total, log):\n"
    "    scratch = _work_1(total, log)\n" + AFTER,
    "work",
    "    if total > 3:",
    7,
    "_work_1",
    False,
)
CHECK = "def check(v):\n    if v > 8:\n        raise ValueError(v)\n    return v\n\n\n"
BUF = "    if total > 3:\n        buf = [total]\n        total = check(total)\n    else:\n        buf = []\n"
INNER = "".join("    " + line + "\n" for line in BUF.splitlines())
for name, final, refused in (
    ("extraction of a fragment binding a name deleted in a finally around it", "del buf", True),
    ("extraction of a fragment under a finally that names nothing it binds", "log.append(0)", False),
):
    tail = f"    finally:\n        {final}\n    return total\n" + LOOP % "(5, 9, 0)"
    pair(
        name,
        CHECK + "def work(total, log):\n    try:\n        log.append(total)\n" + INNER + tail,
        CHECK + "def _work_1(total):\n" + BUF + "    return total\n\n\ndef work(total, log):\n    try:\n"
        "        log.append(total)\n        total = _work_1(total)\n" + tail,
        "work",
        "        if total > 3:",
        5,
        "_work_1",
        refused,
    )


# ---------- the ways around condition C4: a reader of the function's locals, of the stack or of a frame above the
# fragment reached other than by its plain name, and a star import that rebinds the extracted function's name ----------

UNIT = (
    "def unit(n):\n    out = []\n    for i in range(n):\n        if i %% 2:\n            %s\n        else:\n"
    "            out.append(i)\n    return out\n"
)
CUT = (
    "def _unit_1(i, out):\n    if i %% 2:\n        %s\n    else:\n        out.append(i)\n\n\ndef unit(n):\n    out = []\n"
    "    for i in range(n):\n        _unit_1(i, out)\n    return out\n"
)
SHOW = "\n\nprint(unit(3))\n"
WARNED = (
    '\n\nwith warnings.catch_warnings(record=True) as seen:\n    warnings.simplefilter("always")\n'
    '    exec(compile("unit(3)", "other.py", "exec"))\nprint([w.filename.rsplit("/", 1)[-1] for w in seen])\n'
)
STAR = (
    'import sys, types\n\nlib = types.ModuleType("lib")\nsetattr(lib, "_unit" + "_1", lambda *a: "lib")\n'
    'lib.__all__ = ["_unit" + "_1"]\nsys.modules["lib"] = lib\n'
)


def scan(name: str, pre: str, stmt: str, post: str, refused: bool) -> None:
    """The extraction of the branch of `unit` whose first arm is stmt, in the program pre + unit + post."""
    pair(name, pre + UNIT % stmt + post, pre + CUT % stmt + post, "unit", "        if i % 2:", 4, "_unit_1", refused)


for row in [
    (
        "a function that reads its own locals through the builtins module",
        "import builtins\n\n\n",
        "out.append(sorted(builtins.locals()))",
        SHOW,
        True,
    ),
    (
        "a function that reads its own locals through __builtins__",
        "",
        "out.append(sorted(__builtins__.locals()))",
        SHOW,
        True,
    ),
    (
        "a function that reads its own locals through an import alias",
        "from builtins import eval as evaluate\n\n\n",
        'out.append(evaluate("sorted(dir())"))',
        SHOW,
        True,
    ),
    (
        "a function that reads its own locals through a literal getattr",
        "import builtins\n\n\n",
        'out.append(sorted(getattr(builtins, "locals")()))',
        SHOW,
        True,
    ),
    (
        "a function that reads its own locals through a module-level alias",
        "snapshot = locals\n\n\n",
        "out.append(sorted(snapshot()))",
        SHOW,
        True,
    ),
    (
        "a function that calls dir with an empty unpacking",
        "NOARGS = ()\n\n\n",
        "out.append(sorted(dir(*NOARGS)))",
        SHOW,
        True,
    ),
    (
        "a function that calls another builtin through the builtins module",
        "import builtins\n\n\n",
        "out.append(builtins.len(out))",
        SHOW,
        False,
    ),
    (
        "a fragment under traceback.format_stack",
        "import traceback\n\n\n",
        "out.append(len(traceback.format_stack()))",
        SHOW,
        True,
    ),
    (
        "a fragment under a traceback counted by traceback.format_tb",
        "import traceback\n\n\ndef boom(i):\n    raise ValueError(i)\n\n\n",
        "boom(i)",
        "\n\ntry:\n    unit(3)\nexcept ValueError as e:\n    print(len(traceback.format_tb(e.__traceback__)))\n",
        True,
    ),
    (
        "a fragment under a profiler (cProfile)",
        "import cProfile\n\n\n",
        "out.append(-i)",
        "\n\np = cProfile.Profile()\np.enable()\nunit(3)\np.disable()\n"
        "print(len([e for e in p.getstats() if not isinstance(e.code, str)]))\n",
        True,
    ),
    (
        "a fragment beside a traceback formatter that walks no frame",
        "import traceback\n\n\n",
        "out.append(traceback.format_exception_only(ValueError, ValueError(i)))",
        SHOW,
        False,
    ),
    (
        "a fragment under inspect.stack reached by a literal getattr",
        "import inspect\n\n\n",
        'out.append(len(getattr(inspect, "stack")()))',
        SHOW,
        True,
    ),
    (
        "a fragment under inspect.stack reached by __import__",
        "",
        'out.append(len(__import__("inspect").stack()))',
        SHOW,
        True,
    ),
    (
        "a fragment under inspect.stack reached by import_module",
        "import importlib\n\n\n",
        'out.append(len(importlib.import_module("inspect").stack()))',
        SHOW,
        True,
    ),
    (
        "a fragment under inspect.stack reached by an assigned alias",
        "import inspect\n\nins = inspect\n\n\n",
        "out.append(len(ins.stack()))",
        SHOW,
        True,
    ),
    (
        "a fragment beside another member of inspect",
        "import inspect\n\n\n",
        "out.append(inspect.isfunction(unit))",
        SHOW,
        False,
    ),
    (
        "a fragment that names its caller's frame positionally",
        "import warnings\n\n\n",
        'warnings.warn("odd", UserWarning, 2)',
        WARNED,
        True,
    ),
    (
        "a fragment that names its caller's frame through an unpacked dict display",
        "import warnings\n\n\n",
        'warnings.warn("odd", **{"stacklevel": 2})',
        WARNED,
        True,
    ),
    (
        "a fragment that calls a function naming a deeper frame positionally",
        'import warnings\n\n\ndef note():\n    warnings.warn("odd", UserWarning, 3)\n\n\n',
        "note()",
        WARNED,
        True,
    ),
    (
        "a fragment that calls a function naming a deeper frame through a dict",
        'import warnings\n\n\ndef note():\n    opts = {"stacklevel": 3}\n    warnings.warn("odd", **opts)\n\n\n',
        "note()",
        WARNED,
        True,
    ),
    (
        "a fragment that warns with a category and no level",
        "import warnings\n\n\n",
        'warnings.warn("odd", UserWarning)',
        WARNED,
        False,
    ),
    (
        "a function before a star import that rebinds the extracted function's name",
        STAR + "\n\n",
        "out.append(-i)",
        "\n\nfrom lib import *\n\nprint(unit(3))\n",
        True,
    ),
    (
        "a function after a star import that binds the extracted function's name",
        STAR + "from lib import *\n\n\n",
        "out.append(-i)",
        SHOW,
        False,
    ),
]:
    scan(*row)
# ---------- a comprehension's iteration variable is its own; a walrus in it binds the function's local ----------

for name, pre, ret, fragment, refused in (
    (
        "extraction of a comprehension whose walrus binds a local read after it",
        "",
        "key",
        "        rows = [(key := v * 2) for v in xs]\n",
        True,
    ),
    (
        "extraction of a comprehension whose variable is a local's namesake",
        "",
        "key",
        "        rows = [key * 2 for key in xs]\n",
        False,
    ),
    (
        "extraction of a comprehension whose walrus binds a captured local",
        "    get = lambda: key\n",
        "get()",
        "        rows = [(key := v * 2) for v in xs]\n",
        True,
    ),
    (
        "extraction of a comprehension whose variable is a captured local's namesake",
        "    get = lambda: key\n",
        "get()",
        "        rows = [key * 2 for key in xs]\n",
        False,
    ),
    (
        "extraction of a fragment binding a local that is also its comprehension's variable",
        "",
        "key",
        "        rows = [key * 2 for key in xs]\n        key = len(rows)\n",
        True,
    ),
):
    fragment = "    if xs:\n" + fragment + "        log.append(rows)\n    else:\n        log.append(0)\n"
    tail = f"    return {ret}\n\n\nprint(work([1, 2], []), work([], []))\n"
    top = 'def work(xs, log):\n    key = "k"\n' + pre
    pair(
        name,
        top + fragment + tail,
        "def _work_1(xs, log):\n" + fragment + "\n\n" + top + "    _work_1(xs, log)\n" + tail,
        "work",
        "    if xs:",
        fragment.count("\n"),
        "_work_1",
        refused,
    )

# ---------- an output the fragment binds on some paths only: bound after the call site exactly as x left it ----------

WORK = "def work(c, d, log):\n    if c:\n        v = 10\n"
READ = (
    '    try:\n        return v\n    except UnboundLocalError:\n        return "unbound"\n\n\n'
    "for c in (0, 1):\n    for d in (0, 1, 2):\n        log = []\n        try:\n            print(work(c, d, log), log)\n"
    "        except Exception as e:\n            print(type(e).__name__, log)\n"
)
BINDS = "    if d > 1:\n        v = d * 2\n        log.append(v)\n    elif d:\n        log.append(0)\n    else:\n        log.append(-1)\n"
SITE = "    _v_1 = _work_1(d, log)\n    if _v_1 is not _unbound_1:\n        v = _v_1\n    del _v_1\n"


def optional(
    name: str,
    fragment: str,
    site: str,
    refused: bool,
    made: str = "_unbound_1 = []\n\n\n",
    init: str = "    v = _unbound_1\n",
) -> None:
    y = made + "def _work_1(d, log):\n" + init + fragment + "    return v\n\n\n" + WORK + site + READ
    pair(name, WORK + fragment + READ, y, "work", fragment.split("\n")[0], fragment.count("\n"), "_work_1", refused)


optional("extraction of a fragment that binds its output on some paths", BINDS, SITE, False)
optional(
    "optional output unbound by the call site where the fragment did not bind it",
    BINDS,
    "    v = _work_1(d, log)\n    if v is _unbound_1:\n        del v\n",
    True,
)
optional("optional output bound to whatever the extracted function returns", BINDS, "    v = _work_1(d, log)\n", True)
optional(
    "optional output whose sentinel is None, which the fragment may bind",
    BINDS.replace("log.append(0)", "v = None"),
    SITE.replace("_unbound_1", "_none_1"),
    True,
    "_none_1 = None\n\n\n",
    "    v = _none_1\n",
)
optional(
    "optional output the fragment reads before binding it", BINDS.replace("log.append(0)", "log.append(v)"), SITE, True
)
optional(
    "optional output a closure of the fragment reads",
    "    f = lambda: v\n" + BINDS.replace("log.append(0)", "log.append(f())"),
    SITE,
    True,
)
optional("optional output the fragment deletes", BINDS.replace("log.append(0)", "v = 0\n        del v"), SITE, True)
COUNT = "    import sys\n    return sys.getrefcount(v) if d > 1 else 0\n\n\nfor d in (0, 1, 2):\n    print(work(0, d, []))\n"
HELD = BINDS.replace("v = d * 2", "v = [d]")
for site, refused in ((SITE, False), (SITE.replace("    del _v_1\n", ""), True)):
    pair(
        "optional output whose temporary " + ("outlives the call site" if refused else "is deleted at the call site"),
        WORK + HELD + COUNT,
        "_unbound_1 = []\n\n\ndef _work_1(d, log):\n    v = _unbound_1\n"
        + HELD
        + "    return v\n\n\n"
        + WORK
        + site
        + COUNT,
        "work",
        HELD.split("\n")[0],
        HELD.count("\n"),
        "_work_1",
        refused,
    )
# the sentinel is a display: a program that rebinds `object`: None would be a value the fragment may bind
NONE = BINDS.replace("log.append(0)", "v = None")
for how in (
    "import builtins\nbuiltins.object = lambda: None\n",
    'globals()["obj" + "ect"] = lambda: None\n',
    "__builtins__.object = lambda: None\n",
):
    for made, refused in (("[]", False), ("object()", True)):
        pair(
            f"optional output that may be None, its sentinel `{made}`, in a program rebinding object ({how.split(chr(10))[-2]})",
            how + "\n\n" + WORK + NONE + READ,
            how
            + f"\n\n_unbound_1 = {made}\n\n\ndef _work_1(d, log):\n    v = _unbound_1\n"
            + NONE
            + "    return v\n\n\n"
            + WORK
            + SITE
            + READ,
            "work",
            NONE.split("\n")[0],
            NONE.count("\n"),
            "_work_1",
            refused,
        )

# ---------- a scope nested in the extracted function captures what the compiler says it captures, not every namesake ----------

for name, other, refused in (
    (
        "extraction of a fragment whose generator expression reads a local the extracted function is not given",
        "log.extend(str(item.get(key)) for item in items)",
        True,
    ),
    (
        "extraction of a fragment whose generator expression holds a comprehension with a namesake of a captured local",
        "log.extend([key for key in item] for item in items)",
        False,
    ),
):
    fragment = (
        '    if mode == "ids":\n        key = "id"\n        log.append(",".join(str(item[key]) for item in items))\n'
        f"    else:\n        {other}\n"
    )
    top = 'def work(mode, items, log):\n    key = "name"\n'
    tail = (
        '    return log\n\n\nfor mode in ("ids", "all"):\n    try:\n        print(work(mode, [{"id": 1, "name": "a"}], []))\n'
        "    except Exception as e:\n        print(type(e).__name__)\n"
    )
    pair(
        name,
        top + fragment + tail,
        "def _work_1(mode, items, log):\n" + fragment + "\n\n" + top + "    _work_1(mode, items, log)\n" + tail,
        "work",
        '    if mode == "ids":',
        5,
        "_work_1",
        refused,
    )

# ---------- a variable of an enclosing function is passed by value only where it cannot change meanwhile ----------

VISIT = "        if n > 2:\n            out.append(n * scale)\n        else:\n            out.append(n + scale)\n"
RUN = "    return [visit(i) for i in items]\n\n\nprint(outer([1, 5, 2], 3))\n"


def out4(fragment: str) -> str:
    """The fragment, indented one level less."""
    return "".join(line[4:] + "\n" for line in fragment.splitlines())


def free(name: str, pre: str, head: str, fragment: str, post: str, ins: str, refused: bool, run: str = RUN) -> None:
    """outer(items, scale) holding visit(n), whose `fragment` goes to an extracted function given `ins`; pre: module
    code before outer; head: outer's code before visit; post: outer's code after it."""
    top = "def outer(items, scale):\n    out = []\n" + head + "\n    def visit(n):\n"
    end = "        return out[-1]\n\n" + post + run
    pair(
        name,
        pre + top + fragment + end,
        pre
        + f"def _outer_visit_1({ins}):\n"
        + out4(fragment)
        + "\n\n"
        + top
        + f"        _outer_visit_1({ins})\n"
        + end,
        "outer.visit",
        fragment.split("\n")[0],
        fragment.count("\n"),
        "_outer_visit_1",
        refused,
    )


BUMP = "\n    def bump():\n        nonlocal scale\n        scale += 1\n        return scale\n"
BUMPED = VISIT.replace("n * scale", "bump() * scale")
free("free variable bound once before the nested def, passed by value", "", "", VISIT, "", "n, out, scale", False)
free(
    "free variable a sibling rebinds through nonlocal, called by the fragment",
    "",
    BUMP,
    BUMPED,
    "",
    "n, out, bump, scale",
    True,
)
free(
    "free variable not passed: the extracted function reads the module's namesake",
    "scale = 100\n\n\n",
    "",
    VISIT,
    "",
    "n, out",
    True,
)
free(
    "free variable bound on some paths only before the nested def",
    "",
    "    del scale\n    if items[0] > 2:\n        scale = 3\n",
    VISIT.replace("n + scale", "n"),
    "",
    "n, out, scale",
    True,
    "    return [visit(i) for i in items]\n\n\nprint(outer([5, 1], 3))\nprint(outer([1, 2], 3))\n",
)
free(
    "free variable first bound after the nested def has been called",
    "",
    "    del scale\n",
    VISIT.replace("n + scale", "n"),
    "    first = visit(1)\n    scale = 3\n",
    "n, out, scale",
    True,
    "    return first, [visit(i) for i in items]\n\n\nprint(outer([5, 1], 3))\n",
)
free(
    "free variable the owner, a generator, rebinds when the fragment resumes it",
    "",
    "",
    VISIT.replace("n * scale", "next(RUN[0]) + n * scale"),
    "    yield visit\n    scale = 10\n    yield 0\n",
    "n, out, scale",
    True,
    "\n\nRUN = [outer([], 3)]\nvisit = next(RUN[0])\nprint(visit(5))\n",
)
free(
    "free variable of a generator owner, bound once before the nested def",
    "",
    "",
    VISIT.replace("n * scale", "next(RUN[0]) + n * scale"),
    "    yield visit\n    out.append(10)\n    yield 0\n",
    "n, out, scale",
    False,
    "\n\nRUN = [outer([], 3)]\nvisit = next(RUN[0])\nprint(visit(5))\n",
)
WALK = (
    "        if isinstance(n, list):\n            for c in n:\n                visit(c)\n        else:\n"
    "            out.append(n * scale)\n"
)
free(
    "the nested def's own name, free in it: bound with the def, passed by value",
    "",
    "",
    WALK,
    "    visit(items)\n",
    "n, visit, out, scale",
    False,
    "    return out\n\n\nprint(outer([1, [5, [2]]], 3))\n",
)
NOW = "def now(fn):\n    fn(1)\n    return fn\n\n\n"
for deco, refused in (("    @now\n", True), ("", False)):
    top = "def outer(items, scale):\n    out = []\n\n" + deco + "    def visit(n):\n"
    fragment = (
        "        if n > 2:\n            out.append(visit.__name__)\n        else:\n            out.append(n + scale)\n"
    )
    end = "        return out[-1]\n\n    visit(5)\n    return out\n\n\nprint(outer([], 3))\n"
    pair(
        "the nested def's own name, " + ("unbound while its decorator calls it" if refused else "undecorated"),
        NOW + top + fragment + end,
        NOW
        + "def _outer_visit_1(n, out, visit, scale):\n"
        + out4(fragment)
        + "\n\n"
        + top
        + "        _outer_visit_1(n, out, visit, scale)\n"
        + end,
        "outer.visit",
        fragment.split("\n")[0],
        4,
        "_outer_visit_1",
        refused,
    )
HELD = (
    "            if n > 2:\n                out.append(n * scale)\n            else:\n"
    "                out.append(str(err.args[0] + n))\n"
)
for name, head, refused in (
    (
        "free variable a handler binds and deletes at its end, the nested def made inside it",
        "    try:\n        raise ValueError(scale)\n    except ValueError as err:\n",
        True,
    ),
    (
        "free variable bound before a handler, the nested def made inside it",
        "    err = ValueError(scale)\n    try:\n        raise err\n    except ValueError:\n",
        False,
    ),
):
    top = "def outer(items, scale):\n    out = []\n" + head + "        def visit(n):\n"
    end = (
        "            return out[-1]\n    seen = []\n    for i in items:\n        try:\n            seen.append(visit(i))\n"
        "        except NameError:\n            seen.append('gone')\n    return seen, out\n\n\nprint(outer([5, 1], 3))\n"
    )
    pair(
        name,
        top + HELD + end,
        "def _outer_visit_1(n, out, scale, err):\n"
        + out4(out4(HELD))
        + "\n\n"
        + top
        + "            _outer_visit_1(n, out, scale, err)\n"
        + end,
        "outer.visit",
        HELD.split("\n")[0],
        4,
        "_outer_visit_1",
        refused,
    )
# ---------- a reflection module reached as a member of another module: the same module ----------

for name, imports, reader in (
    ("a module that imports it", "import dataclasses\n", "dataclasses.inspect.stack()"),
    ("another module's sys.modules", "import os\nimport dataclasses\n", "os.sys.modules['inspect'].stack()"),
):
    fragment = f"        if x > 2:\n            total += len({reader})\n        elif x:\n            total -= 1\n"
    top = "def work(xs):\n    total = 0\n    for x in xs:\n"
    tail = "    return total\n\n\nprint(work([1, 2, 3, 8]))\n"
    pair(
        "extraction of a fragment that reads the stack through " + name,
        imports + "\n\n" + top + fragment + tail,
        imports
        + "\n\ndef _work_1(x, total):\n"
        + fragment.replace("\n    ", "\n")[4:]
        + "    return total\n\n\n"
        + top
        + "        total = _work_1(x, total)\n"
        + tail,
        "work",
        "        if x > 2:",
        4,
        "_work_1",
        True,
    )
# ---------- a variable the extracted function binds that a scope outside the fragment reads, and one a scope made in the fragment
# declares nonlocal (hand-written: the stages write neither) ----------

pair(
    "a closure made before the fragment reads a local the extracted function binds",
    "def work(c, log):\n    def show():\n        return w\n    if c:\n        w = 5\n        log.append(w)\n    else:\n        log.append(0)\n    return show() if c else None\n\n\nprint(work(1, []), work(0, []))\n",
    "def _work_1(c, log):\n    if c:\n        w = 5\n        log.append(w)\n    else:\n        log.append(0)\n\n\ndef work(c, log):\n    def show():\n        return w\n    _work_1(c, log)\n    return show() if c else None\n\n\nprint(work(1, []), work(0, []))\n",
    "work",
    "    if c:",
    5,
    "_work_1",
    True,
)
pair(
    "a closure made in the fragment declares an output nonlocal and leaves beside it",
    "def work(c, log):\n    n = 0\n    if c:\n        def inc():\n            nonlocal n\n            n += 1\n        f = inc\n    else:\n        f = log.clear\n    f()\n    return n\n\n\nprint(work(1, []), work(0, []))\n",
    "def _work_1(c, log, n):\n    if c:\n        def inc():\n            nonlocal n\n            n += 1\n        f = inc\n    else:\n        f = log.clear\n    return f, n\n\n\ndef work(c, log):\n    n = 0\n    f, n = _work_1(c, log, n)\n    f()\n    return n\n\n\nprint(work(1, []), work(0, []))\n",
    "work",
    "    if c:",
    7,
    "_work_1",
    True,
)
pair(
    "a closure made in the fragment declares an output nonlocal and leaves through a container",
    "def work(c, log):\n    n = 0\n    if c:\n        def inc():\n            nonlocal n\n            n += 1\n        log.append(inc)\n    else:\n        log.append(log.clear)\n    log[-1]()\n    return n\n\n\nprint(work(1, []), work(0, []))\n",
    "def _work_1(c, log, n):\n    if c:\n        def inc():\n            nonlocal n\n            n += 1\n        log.append(inc)\n    else:\n        log.append(log.clear)\n    return n\n\n\ndef work(c, log):\n    n = 0\n    n = _work_1(c, log, n)\n    log[-1]()\n    return n\n\n\nprint(work(1, []), work(0, []))\n",
    "work",
    "    if c:",
    7,
    "_work_1",
    True,
)
pair(
    "a closure made in the fragment declares nonlocal a local the caller reads after it",
    "def work(c, log):\n    n = 0\n    if c:\n        def inc():\n            nonlocal n\n            n += 1\n        log.append(inc)\n    else:\n        log.append(log.clear)\n    log[-1]()\n    return len(log), n\n\n\nprint(work(1, []), work(0, []))\n",
    "def _work_1(c, log, n):\n    if c:\n        def inc():\n            nonlocal n\n            n += 1\n        log.append(inc)\n    else:\n        log.append(log.clear)\n    return n\n\n\ndef work(c, log):\n    n = 0\n    n = _work_1(c, log, n)\n    log[-1]()\n    return len(log), n\n\n\nprint(work(1, []), work(0, []))\n",
    "work",
    "    if c:",
    7,
    "_work_1",
    True,
)
# ---------- a reflection module reached through a name that stands for more than two parts: the
# pair (module, member) is read at every two parts in a row of what the name stands for ----------

pair(
    "extraction of a fragment that reads the stack through a module's member that is another module, bound to a name (three parts)",
    'import unittest.mock\nm = unittest.mock.inspect\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += len(m.stack())\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    'import unittest.mock\nm = unittest.mock.inspect\n\ndef _work_total(x, total):\n    if x > 2:\n        total += len(m.stack())\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
pair(
    "extraction of a fragment that reads the stack through sys.modules reached member by member through other modules",
    'import os\nimport dataclasses\np = os.path\no = p.os\ns = o.sys\nq = s.modules\ni = q[\'inspect\']\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += len(i.stack())\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    'import os\nimport dataclasses\np = os.path\no = p.os\ns = o.sys\nq = s.modules\ni = q[\'inspect\']\n\ndef _work_total(x, total):\n    if x > 2:\n        total += len(i.stack())\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
pair(
    "extraction of a fragment that reads the stack through a module's member that is another module, through an import alias",
    'import unittest.mock as um\ni = um.inspect\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += len(i.stack())\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    'import unittest.mock as um\ni = um.inspect\n\ndef _work_total(x, total):\n    if x > 2:\n        total += len(i.stack())\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
pair(
    "extraction of a fragment that reads the stack through a module's member that is another module, as a parameter's default",
    'import unittest.mock\ndef probe(i=unittest.mock.inspect):\n    return len(i.stack())\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += probe()\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    'import unittest.mock\ndef probe(i=unittest.mock.inspect):\n    return len(i.stack())\n\ndef _work_total(x, total):\n    if x > 2:\n        total += probe()\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
pair(
    "extraction of a fragment that reads the stack through a module's member that is another module, by getattr in two steps",
    "import unittest.mock\ni = getattr(unittest.mock, 'inspect')\ns = getattr(i, 'stack')\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += len(s())\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = (\"exc\", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == \"__main__\":\n    main()\n",
    "import unittest.mock\ni = getattr(unittest.mock, 'inspect')\ns = getattr(i, 'stack')\n\ndef _work_total(x, total):\n    if x > 2:\n        total += len(s())\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = (\"exc\", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == \"__main__\":\n    main()\n",
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
# ---------- a module the readers know reached as a member of another module: the same module, for
# the readers of the function's locals, the importers and the warning's level as for the reflection modules ----------

pair(
    "builtins reached as a member of another module: locals() of the function",
    'import codecs\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += len(codecs.builtins.locals())\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    'import codecs\n\ndef _work_total(x, total):\n    if x > 2:\n        total += len(codecs.builtins.locals())\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
pair(
    "eval through codecs.builtins reads the function's locals by name",
    'import codecs\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += codecs.builtins.eval(\'len(log) + (1 if flag else 0)\')\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    'import codecs\n\ndef _work_total(x, total):\n    if x > 2:\n        total += codecs.builtins.eval(\'len(log) + (1 if flag else 0)\')\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
pair(
    "vars() through os.sys.modules['builtins']",
    'import os\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += len(os.sys.modules[\'builtins\'].vars())\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    'import os\n\ndef _work_total(x, total):\n    if x > 2:\n        total += len(os.sys.modules[\'builtins\'].vars())\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
pair(
    "the same through two names",
    'import codecs\nb = codecs.builtins\nf = b.locals\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += len(f())\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    'import codecs\nb = codecs.builtins\nf = b.locals\n\ndef _work_total(x, total):\n    if x > 2:\n        total += len(f())\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
pair(
    "import_module reached as pkgutil.importlib.import_module",
    'import pkgutil\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += len(pkgutil.importlib.import_module(\'inspect\').stack())\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    'import pkgutil\n\ndef _work_total(x, total):\n    if x > 2:\n        total += len(pkgutil.importlib.import_module(\'inspect\').stack())\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
pair(
    "__import__ reached as codecs.builtins.__import__",
    'import codecs\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += len(codecs.builtins.__import__(\'inspect\').stack())\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    'import codecs\n\ndef _work_total(x, total):\n    if x > 2:\n        total += len(codecs.builtins.__import__(\'inspect\').stack())\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
pair(
    "bare dir() through codecs.builtins",
    'import codecs\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += len(codecs.builtins.dir())\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    'import codecs\n\ndef _work_total(x, total):\n    if x > 2:\n        total += len(codecs.builtins.dir())\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
pair(
    "warnings.warn reached as logging.warnings.warn with a positional stacklevel: one warning per caller line",
    'import logging\nimport sys\nlogging.warnings.showwarning = lambda m, c, f, n, *a: print(m, n)\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += x\n                logging.warnings.warn("big value", UserWarning, 2)\n            elif x:\n                total -= 1\n    return total\na = work([1, 3], True, [])\nb = work([4], True, [])\nc = work([9, 9], True, [])\nprint(a, b, c)\n',
    'import logging\nimport sys\nlogging.warnings.showwarning = lambda m, c, f, n, *a: print(m, n)\ndef _work_total(x, total):\n    if x > 2:\n        total += x\n        logging.warnings.warn("big value", UserWarning, 2)\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\na = work([1, 3], True, [])\nb = work([4], True, [])\nc = work([9, 9], True, [])\nprint(a, b, c)\n',
    "work",
    "            if x > 2:",
    5,
    "_work_total",
    True,
)
# ---------- a literal-name lookup spelled as a method: `get` and `__getitem__` on `sys.modules`
# or a module's namespace are the subscript; `importlib.__import__` imports; a module's `__builtins__` is builtins ----

pair(
    "sys.modules.get by a literal name (a method, not a subscript)",
    'import sys\nimport dataclasses\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += len(sys.modules.get(\'inspect\').stack())\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    'import sys\nimport dataclasses\n\ndef _work_total(x, total):\n    if x > 2:\n        total += len(sys.modules.get(\'inspect\').stack())\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
pair(
    "a member looked up by .get on a module's namespace",
    "import inspect\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += len(inspect.__dict__.get('stack')()) + len(vars(inspect).get('stack')())\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = (\"exc\", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == \"__main__\":\n    main()\n",
    "import inspect\n\ndef _work_total(x, total):\n    if x > 2:\n        total += len(inspect.__dict__.get('stack')()) + len(vars(inspect).get('stack')())\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = (\"exc\", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == \"__main__\":\n    main()\n",
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
pair(
    "importlib.__import__ by a literal name",
    'import importlib\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += len(importlib.__import__(\'inspect\').stack())\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    'import importlib\n\ndef _work_total(x, total):\n    if x > 2:\n        total += len(importlib.__import__(\'inspect\').stack())\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
pair(
    "another module's __builtins__ dict: eval of the function's locals",
    "import codecs\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += codecs.__builtins__['eval']('len(log) + (1 if flag else 0)')\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = (\"exc\", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == \"__main__\":\n    main()\n",
    "import codecs\n\ndef _work_total(x, total):\n    if x > 2:\n        total += codecs.__builtins__['eval']('len(log) + (1 if flag else 0)')\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = (\"exc\", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == \"__main__\":\n    main()\n",
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
pair(
    "locals looked up by .get on builtins' namespace",
    "import builtins\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += len(builtins.__dict__.get('locals')()) + len(vars(builtins).get('locals')())\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = (\"exc\", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == \"__main__\":\n    main()\n",
    "import builtins\n\ndef _work_total(x, total):\n    if x > 2:\n        total += len(builtins.__dict__.get('locals')()) + len(vars(builtins).get('locals')())\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = (\"exc\", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == \"__main__\":\n    main()\n",
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
pair(
    "sys.modules.__getitem__ by a literal name",
    'import sys\nimport dataclasses\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += len(sys.modules.__getitem__(\'inspect\').stack())\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    'import sys\nimport dataclasses\n\ndef _work_total(x, total):\n    if x > 2:\n        total += len(sys.modules.__getitem__(\'inspect\').stack())\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
pair(
    "a reflection module looked up by a literal subscript of globals()",
    'import inspect\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += len(globals()[\'inspect\'].stack())\n            elif x:\n                total -= 1\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    'import inspect\n\ndef _work_total(x, total):\n    if x > 2:\n        total += len(globals()[\'inspect\'].stack())\n    elif x:\n        total -= 1\n    return total\n\n\ndef work(xs, flag, log):\n    total = 0\n    if flag:\n        for x in xs:\n            total = _work_total(x, total)\n    return total\n\n\nARGS = [([1, 2, 3, 8], True), ([4, 5], False), ([], True), ([7, 0, 7], True)]\n\n\ndef main():\n    for args in ARGS:\n        log = []\n        try:\n            r = work(*args, log)\n        except Exception as e:\n            r = ("exc", type(e).__name__, str(e))\n        print(args, r, log)\n\n\nif __name__ == "__main__":\n    main()\n',
    "work",
    "            if x > 2:",
    4,
    "_work_total",
    True,
)
