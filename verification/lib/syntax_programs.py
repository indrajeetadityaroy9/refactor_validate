"""Generated programs for the differential test of the local syntax transformations (syntax_differential.py):
program(family, seed) is one self-contained program, deterministic in its seed, that holds statements of one rule
(ladder, split, conjunction, swap, default, return; src/reval/core/syntax.py) in forms the rule applies to and in forms
it must not touch, and drives them over values chosen to tell the two forms apart: objects with their own `__eq__`
(scripted answers, NotImplemented, a result with its own truth, an exception, always True), `__bool__` and `__hash__`,
subclasses of str and int that override `__eq__`, a NaN, class constants read through a logging property and one that is
missing, names that may be unbound, a global and a captured subject. Every call's result or exception and every effect
in order (LOG) is printed; one program in eight ends on an uncaught exception (its exit status and last stderr line are
compared too)."""

import random

PRELUDE = '''import sys
LOG = []


def log(*a):
    LOG.append(a)
    return a[-1]


class Odd:
    """A comparison's result with its own truth."""
    def __init__(self, name, truth):
        self.name, self.truth = name, truth

    def __bool__(self):
        LOG.append(("bool", self.name))
        if self.truth == "raise":
            raise OverflowError(self.name)
        return self.truth

    def __repr__(self):
        return f"Odd({self.name})"


class Loud:
    """__eq__ logs its operand and answers from a script."""
    def __init__(self, name, answers):
        self.name, self.answers = name, list(answers)

    def __eq__(self, other):
        LOG.append(("eq", self.name, repr(other)))
        a = self.answers.pop(0) if self.answers else False
        if a == "raise":
            raise KeyError(self.name)
        if a == "ni":
            return NotImplemented
        if a in ("odd", "even", "bad"):
            return Odd(self.name, {"odd": True, "even": False, "bad": "raise"}[a])
        return a

    def __hash__(self):
        LOG.append(("hash", self.name))
        return 7

    def __bool__(self):
        LOG.append(("bool", self.name))
        return bool(self.answers)

    def __repr__(self):
        return f"Loud({self.name})"


class Yes:
    def __eq__(self, other):
        return True

    def __hash__(self):
        return 1

    def __repr__(self):
        return "Yes()"


class S(str):
    def __eq__(self, other):
        LOG.append(("S.eq", str(self), repr(other)))
        return len(self) == 2

    __hash__ = str.__hash__


class I(int):
    def __eq__(self, other):
        LOG.append(("I.eq", int(self), repr(other)))
        return int(self) > 3

    __hash__ = int.__hash__


class Meta(type):
    @property
    def P(cls):
        LOG.append(("get", "P"))
        return 2

    def __repr__(cls):
        return cls.__name__


class C(metaclass=Meta):
    A = 1
    B = "b"

    class deep:
        X = -1


class T:
    """A test value: its truth is logged, and may raise."""
    def __init__(self, name, truth):
        self.name, self.truth = name, truth

    def __bool__(self):
        LOG.append(("bool", self.name))
        if self.truth == "raise":
            raise ArithmeticError(self.name)
        return self.truth

    def __repr__(self):
        return f"T({self.name})"


def e(name, value="some"):
    LOG.append(("e", name))
    if value == "raise":
        raise LookupError(name)
    return value


def show(v):
    """v as text with no address in it: a function as what it returns."""
    if isinstance(v, (list, tuple)):
        return type(v).__name__ + "(" + ", ".join(map(show, v)) + ")"
    if isinstance(v, dict):
        return "dict(" + ", ".join(f"{k}={show(x)}" for k, x in v.items()) + ")"
    if hasattr(v, "send"):
        return "gen:" + show(list(v))
    if callable(v) and not isinstance(v, type):
        return "fn:" + show(v())
    return repr(v)


def drive(f, *args):
    try:
        r = f(*args)
        if hasattr(r, "send"):
            out = []
            try:
                while True:
                    out.append(r.send(None))
            except StopIteration as stop:
                r = (out, stop.value)
        print("ret", show(r))
    except Exception as err:
        print("exc", type(err).__name__, err.args)
    print(LOG)
    LOG.clear()


RED, OTHER = 1, "a"
'''

VALUES = [
    "0",
    "1",
    "2",
    "-1",
    "1.0",
    "2.5",
    "'a'",
    "'b'",
    "b'a'",
    "None",
    "True",
    "False",
    "Yes()",
    "Loud('p', [True])",
    "Loud('q', [False, True, True])",
    "Loud('r', ['ni', 'odd', 'even'])",
    "Loud('x', [False, 'raise'])",
    "Loud('y', ['bad'])",
    "S('a')",
    "S('zz')",
    "I(1)",
    "I(7)",
    "float('nan')",
    "(1,)",
    "C",
    "''",
]
FIT = [
    "{s} == 1",
    "{s} == 2",
    "{s} == -1",
    "{s} == 1.0",
    "{s} == 'a'",
    '{s} == "b"',
    "{s} == b'a'",
    "{s} == C.A",
    "{s} == C.B",
    "{s} == C.P",
    "{s} == C.deep.X",
    "{s} == C.missing",
    "{s} is None",
    "{s} is True",
    "{s} is False",
    "{s} == 0",
    "{s} == ''",
    "{s} == 'a' 'b'",
    "{s} == 2.5",
    "{s} == 1j",
    "{s} in (1, 2)",
    "{s} in ('a', 'b', '')",
    "{s} in ('a',)",
    "{s} in (0, 'b', 7)",
]
UNFIT = [
    "1 == {s}",
    "{s} == None",
    "{s} == True",
    "{s} == RED",
    "{s} in (1.0, 2)",
    "{s} in [1, 2]",
    "{s} in (None, 1)",
    "{s} in (1, C.A)",
    "{s} in (True, 2)",
    "{s} in {{1, 2}}",
    "{s} not in (1, 2)",
    "{s} in (b'a', 1)",
    "{s} != 1",
    "{s} == e('k', 1)",
    "t == 1",
    "{s} is t or {s} is None",
    "'a' == {s}",
    "{s} == (1,)",
    "{s} is OTHER",
    "1.0 == {s}",
    "{s} == 1 and t",
    "{s}.real == 1",
    "{s} == [1][0]",
]


def _test(r, s, unfit):
    if r.random() < unfit:
        return r.choice(UNFIT).format(s=s)
    k = r.choice([1, 1, 1, 2, 3])
    return " or ".join(r.choice(FIT).format(s=s) for _ in range(k))


def _body(r, s, ind, i, leave, loop, gen):
    """Lines of one arm's body: leave: it must not fall through."""
    out = []
    if r.random() < 0.3:
        out.append(f"{ind}log('in{i}')")
    if r.random() < 0.12:
        out.append(f"{ind}# a comment in arm {i}")
    if r.random() < 0.1:
        out += [f'{ind}log("""arm {i}', "  two lines", f'{ind}    """)']
    if r.random() < 0.15:
        out.append(f"{ind}{s} = {r.choice(VALUES)}")
    if gen and r.random() < 0.4:
        out.append(f"{ind}yield 'y{i}'")
    if r.random() < 0.12:
        t = r.choice(["u", s])
        out += [f"{ind}if {t} == 1:", f"{ind}    return 'n{i}a'", f"{ind}elif {t} == 2:", f"{ind}    return 'n{i}b'"]
    kinds = ["ret", "ret", "ret", "raise"] + ["cont", "brk"] * loop + ["fall"] * (not leave)
    k = r.choice(kinds)
    if k == "ret":
        out.append(f"{ind}return {r.choice([repr(f'v{i}'), f'log({i})', s, 'None', '(yield 0)' if gen else '0'])}")
    elif k == "raise":
        out.append(f"{ind}raise ValueError('e{i}')")
    elif k == "cont":
        out.append(f"{ind}continue")
    elif k == "brk":
        out.append(f"{ind}break")
    elif all(x.lstrip().startswith("#") for x in out) or r.random() < 0.5:
        out.append(f"{ind}out.append('f{i}')")
    return out


def _ladder(r, s, ind, loop, gen, unfit):
    """Lines of one ladder on s at indent ind: statements, each a chain of arms; between statements the arms may
    leave or not."""
    lines, i = [], 0
    for _ in range(r.choice([1, 1, 2, 2, 3])):
        leave = r.random() < 0.8
        arms = r.choice([1, 1, 2, 3, 4])
        for a in range(arms):
            if r.random() < 0.1:
                lines.append(f"{ind}# before arm {i}")
            t = _test(r, s, unfit)
            lines.append(f"{ind}{'elif' if a else 'if'} {t}:" + ("  # arm" if r.random() < 0.1 else ""))
            lines += _body(r, s, ind + "    ", i, leave, loop, gen)
            i += 1
        tail = r.random()
        if tail < 0.2:
            lines.append(f"{ind}else:")
            lines += _body(r, s, ind + "    ", i, leave, loop, gen)
        elif tail < 0.35:
            lines.append(f"{ind}elif t:")
            lines += _body(r, s, ind + "    ", i, leave, loop, gen)
            if r.random() < 0.5:
                lines.append(f"{ind}elif u == 3:")
                lines += _body(r, s, ind + "    ", i + 1, leave, loop, gen)
        i += 2
        if r.random() < 0.1:
            lines.append("")
    return lines


def ladder(r):
    s = r.choice(["s", "s", "s", "op", "kind"])
    unfit = r.choice([0.0, 0.0, 0.0, 0.1, 0.3])
    shape = r.choice(
        ["param", "param", "param", "loop", "loop", "local", "unbound", "global", "cell", "method", "gen", "nested"]
    )
    gen, loop = shape == "gen", shape == "loop"
    head, pre, call = f"def f({s}, t, u):", [], "f(v, t, u)"
    if shape == "loop":
        head, pre = "def f(vals, t, u):", [f"    for {s} in vals:"]
        call = "f([v, 1, 'a', v], t, u)"
    elif shape == "local":
        head, pre = "def f(v, t, u):", [f"    {s} = v"]
    elif shape == "unbound":
        head, pre = "def f(v, t, u):", ["    if t:", f"        {s} = v"]
    elif shape == "global":
        head, pre = "def f(v, t, u):", [f"    global {s}", f"    {s} = v"]
    elif shape == "cell":
        pre = ["    def peek():", f"        return {s}"]
    ind = "        " if loop else "    "
    body = ["    out = []", *pre, *_ladder(r, s, ind, loop, gen, unfit)]
    if loop:
        body.append(f"        out.append(('step', show({s})))")
    if r.random() < 0.5:
        body.append("    out.append('end')")
    body.append(r.choice(["    return out", "    return None", "    return out, t"]))
    fn = [head, *body]
    if shape == "method":
        fn = ["class Host:", *("    " + x if x else x for x in [f"def f(self, {s}, t, u):", *body])]
        call = "Host().f(v, t, u)"
    elif shape == "nested":
        fn = ["def outer(v, t, u):", *("    " + x if x else x for x in fn), "    return f(v, t, u)"]
        call = "outer(v, t, u)"
    drive = ["for v in VALUES():", "    for t, u in ((0, 1), (1, 2), (1, 3)):", f"        drive(lambda: {call})"]
    return fn, drive


TESTS = [
    "T('a', True)",
    "T('b', False)",
    "T('c', 'raise')",
    "a",
    "b",
    "a or b",
    "a and b",
    "not a",
    "(m := a)",
    "a if b else c",
    "a == b",
    "a is None",
    "e('k', 0)",
    "e('k')",
    "e('k', 'raise')",
    "(lambda: a)()",
    "a < 3",
    "T('a', True) or T('b', True)",
    "T('a', True) and T('b', False)",
    "c",
    "(a or\n            b)",
    "(a and b)",
    "a in (1, 2)",
    "a or b and c",
]


def conjunction(r):
    lines = ["def f(a, b, c):", "    out = []"]
    for i in range(r.choice([1, 2, 3])):
        A, B = r.choice(TESTS), r.choice(TESTS)
        kind = r.choice(["fit", "fit", "fit", "fit", "elif", "else_in", "else_out", "two", "three"])
        ind = "    "
        if kind == "elif":
            lines += [f"{ind}if e('pre{i}', c):", f"{ind}    out.append('pre{i}')"]
        lines.append(f"{ind}{'elif' if kind == 'elif' else 'if'} {A}:" + ("  # outer" if r.random() < 0.15 else ""))
        if r.random() < 0.1:
            lines.append(f"{ind}    # between")
        lines.append(f"{ind}    if {B}:" + ("  # inner" if r.random() < 0.15 else ""))
        lines.append(f"{ind}        out.append('body{i}')")
        if r.random() < 0.3:
            lines += [f'{ind}        out.append("""x', "    y", '""")']
        if r.random() < 0.2:
            lines.append(f"{ind}        return out")
        if kind == "three":
            lines += [f"{ind}        if {r.choice(TESTS)}:", f"{ind}            out.append('deep{i}')"]
        if kind == "else_in":
            lines += [f"{ind}    else:", f"{ind}        out.append('else_in{i}')"]
        if kind == "two":
            lines.append(f"{ind}    out.append('two{i}')")
        if kind == "else_out":
            lines += [f"{ind}else:", f"{ind}    out.append('else_out{i}')"]
    lines.append("    return out")
    vals = "(None, 0, 1, 5, '', 'a', T('p', True), T('q', False), T('z', 'raise'), Loud('l', [True, False]))"
    drive = [
        f"for a in {vals}:",
        f"    for b in {vals}:",
        "        for c in (0, 1):",
        "            drive(lambda: f(a, b, c))",
    ]
    return lines, drive


SUBJECTS = [
    "a",
    "e('s', a)",
    "(w := a)",
    "a.real",
    "h.v",
    "(a or b)",
    "(not a)",
    "(a == b)",
    "e('s', 'raise')",
    "h.missing",
    "(a if b else None)",
    "(lambda: a)()",
    "[a][0]",
    "(a and b)",
    "-a",
    "e('s', None)",
    "(a < b)",
    "not a",
    "a or b",
    "(yield a)",
]
ARMS = [
    "e('v', 1)",
    "e('o', 2)",
    "a",
    "b",
    "'lit'",
    "(e('p'), e('q'))",
    "lambda: a",
    "(n := e('n', 3))",
    "e('r', 'raise')",
    "a if b else e('z')",
    "(a if b else e('z'))",
    "None",
    "[e('i', i) for i in (1, 2)]",
    "e('v', 1) if e('s2', a) is None else e('o', 2)",
    "a or b",
    "not b",
    "(e('m', 1) +\n         e('m', 2))",
]
PLACES = [
    "    r = {x}",
    "    r = [{x}, e('after')]",
    "    r = dict(k={x})",
    "    r = ({x},)",
    "    return {x}",
    "    r = (lambda: {x})()",
    "    r = show({x})",
    "    r = [{x} for _ in (1, 2)]",
    "    r = ({x}) if b else 0",
    "    r = e('f', {x})",
    "    r = not ({x})",
    "    if {x}:\n        out.append('t')\n    r = 0",
    "    r = (\n        {x}\n    )",
]


def swap(r):
    lines = ["class H:", "    v = None", "", "", "h = H()", "", "", "def f(a, b):", "    out = []", "    r = None"]
    gen = r.random() < 0.15
    for _ in range(r.choice([1, 1, 2, 3])):
        op = r.choice(["is", "is", "is", "is", "is", "==", "is not"])
        x = f"{r.choice(ARMS)} if {r.choice(SUBJECTS[:-1] + SUBJECTS[-1:] * gen)} {op} None else {r.choice(ARMS)}"
        lines += (
            r.choice([q for q in PLACES if not gen or ("lambda" not in q and " for _ " not in q)])
            .format(x=x)
            .split("\n")
        )
        lines.append("    out.append(show(r))")
    lines.append("    return out")
    drive = [
        "for a in (None, 0, 1, 2.5, 'a', Yes(), Loud('l', [True]), Loud('m', ['odd', 'bad']), S('ab'), I(9)):",
        "    for b in (None, 0, 1, Yes()):",
        "        drive(lambda: f(a, b))",
    ]
    return lines, drive


def default(r):
    s = r.choice(["s", "s", "acc", "value"])
    shape = r.choice(["param", "param", "param", "local", "unbound", "global", "cell", "attr", "item", "class", "gen"])
    D = r.choice(
        [
            "e('d', 1)",
            "[]",
            "e('d', 'raise')",
            "1, 2",
            "(yield 'd')" if shape == "gen" else "{}",
            "lambda: 0",
            "(n := e('n', 4))",
            "e('d', None)",
            "a",
            "e(\n        'd', 5)",
            "a or e('d', 6)",
            "e('x') if a else e('y')",
            "-1",
            "'text'",
        ]
    )
    tgt = {"attr": "h.v", "item": "box[0]"}.get(shape, s)
    op = r.choice(["is", "is", "is", "is", "is", "is", "=="])
    site = r.choice(
        [
            [f"    if {tgt} {op} None:", f"        {tgt} = {D}"],
            [f"    if {tgt} {op} None:  # default", "        # because", f"        {tgt} = {D}"],
            [f"    if {tgt} {op} None: {tgt} = {D}"]
            if "\n" not in D
            else [f"    if {tgt} {op} None:", f"        {tgt} = {D}"],
            [f"    if {tgt} {op} None:", f"        {tgt} = {D}", "    else:", "        out.append('had')"],
            [f"    if {tgt} {op} None:", f"        {tgt} = {D}", "        out.append('set')"],
            ["    if a is None:", f"        {tgt} = {D}"]
            if shape in ("param", "local")
            else [f"    if {tgt} {op} None:", f"        {tgt} = {D}"],
        ]
    )
    site = "\n".join(site).split("\n")
    pre = {
        "param": [],
        "local": [f"    {s} = v"],
        "unbound": ["    if a:", f"        {s} = v"],
        "global": [f"    global {s}", f"    {s} = v"],
        "cell": ["    def peek():", f"        return {s}"],
        "attr": ["    h.v = v"],
        "item": ["    box = [v]"],
        "gen": [],
    }.get(shape, [])
    head = f"def f({s}, a):" if shape in ("param", "cell", "gen") else "def f(v, a):"
    post = [f"    out.append(show({tgt}))"] * (r.random() < 0.8) + ["    out.append('peek' + show(peek()))"] * (
        shape == "cell"
    )
    if shape == "gen":
        post.append("    yield 'g'")
    if r.random() < 0.3:
        post += [f"    if {tgt} is None:", f"        {tgt} = 'again'", f"    out.append(show({tgt}))"]
    lines = [
        "class H:",
        "    v = None",
        "",
        "",
        "h = H()",
        "",
        "",
        head,
        "    out = []",
        *pre,
        *site,
        *post,
        "    return out",
    ]
    if shape == "class":
        lines = [
            "class Spy(dict):",
            "    def __setitem__(self, k, v):",
            "        LOG.append(('set', k))",
            "        super().__setitem__(k, v)",
            "",
            "",
            "class M(type):",
            "    @classmethod",
            "    def __prepare__(mcs, name, bases):",
            "        return Spy()",
            "",
            "",
            "def f(v, a):",
            "    class Body(metaclass=M):",
            f"        {s} = v",
            f"        if {s} {op} None:",
            f"            {s} = {D if 'yield' not in D else '0'}",
            f"    return show(Body.{s})",
        ]
    drive = [
        "for v in (None, 0, 1, 'a', Yes(), Loud('l', [True]), [], S('ab')):",
        "    for a in (None, 0, 1):",
        "        drive(lambda: f(v, a))",
    ]
    return lines, drive


def return_(r):
    lines, calls = [], []
    for i in range(r.choice([1, 2, 3])):
        kind = r.choice(
            [
                "plain",
                "plain",
                "plain",
                "gen",
                "method",
                "nested",
                "inner_if",
                "middle",
                "only",
                "value",
                "bare",
                "try",
                "comment",
                "loop",
                "async",
            ]
        )
        name, ind = f"f{i}", ""
        if kind == "method":
            lines.append(f"class K{i}:")
            ind = "    "
        head = f"{ind}{'async ' if kind == 'async' else ''}def {name}({'self, ' if kind == 'method' else ''}a):"
        b = ind + "    "
        body = [f"{b}log('{name}', a)"] * (kind != "only")
        if kind == "gen":
            body.append(f"{b}yield a")
        if kind == "nested":
            body += [f"{b}def inner(z):", f"{b}    log('inner', z)", f"{b}    return None", f"{b}inner(a)"]
        if kind == "inner_if":
            body += [f"{b}if a:", f"{b}    log('t')", f"{b}    return None"]
        elif kind == "middle":
            body += [f"{b}if a:", f"{b}    return None", f"{b}log('rest')", f"{b}return a"]
        elif kind == "value":
            body.append(f"{b}return a")
        elif kind == "bare":
            body.append(f"{b}return")
        elif kind == "try":
            body += [
                f"{b}try:",
                f"{b}    if a:",
                f"{b}        return 'early'",
                f"{b}finally:",
                f"{b}    log('fin')",
                f"{b}return None",
            ]
        elif kind == "comment":
            body += [f"{b}# done", f"{b}return None  # nothing"]
        elif kind == "loop":
            body += [f"{b}for i in range(2):", f"{b}    if a == i:", f"{b}        return i", f"{b}return None"]
        else:
            body.append(f"{b}return None")
        lines += [head, *body, "", ""]
        calls.append(f"K{i}().{name}(a)" if kind == "method" else f"{name}(a)")
    drive = ["for a in (0, 1, None, 'x'):"] + [f"    drive(lambda: {c})" for c in calls]
    return lines, drive


GUARDS = [
    "a == 1",
    "T('a', a)",
    "b",
    "e('k', a) == b",
    "a is None",
    "isinstance(a, str)",
    "a in (1, 2)",
    "not b",
    "(m := e('w', b))",
    "a == 'a' and b",
    "e('k', 'raise')",
    "a != b",
    "T('z', 'raise')",
    "a == 2 or a == 'b'",
]


def split(r):
    """Chains of arbitrary tests whose arms leave or do not, alone or one after another."""
    lines = ["def f(a, b, s, u=3):", "    out = []"]
    loop = r.random() < 0.3
    ind = "    "
    if loop:
        lines.append("    for s in (a, b, s):")
        ind = "        "
    i = 0
    for _ in range(r.choice([1, 1, 2])):
        leave = r.random() < 0.85
        for k in range(r.choice([2, 2, 3, 4, 5])):
            lines.append(f"{ind}{'elif' if k else 'if'} {r.choice(GUARDS)}:" + ("  # arm" if r.random() < 0.1 else ""))
            lines += _body(r, "s", ind + "    ", i, leave or r.random() < 0.7, loop, False)
            i += 1
        if r.random() < 0.4:
            lines.append(f"{ind}else:")
            lines += _body(r, "s", ind + "    ", i, r.random() < 0.5, loop, False)
            i += 1
        if r.random() < 0.3:
            lines.append(f"{ind}out.append('mid')")
    lines.append("    return out")
    vals = "(None, 0, 1, 2, 'a', 'b', T('p', True), T('q', False), Loud('l', [True, False, True]))"
    drive = [
        f"for a in {vals}:",
        f"    for b in {vals}:",
        "        for u in (1, 2):",
        "            drive(lambda: f(a, b, 2))",
    ]
    return lines, drive


FAMILIES = {
    "ladder": ladder,
    "split": split,
    "conjunction": conjunction,
    "swap": swap,
    "default": default,
    "return": return_,
}


def program(family, seed):
    r = random.Random(f"{family}:{seed}")
    lines, drive = FAMILIES[family](r)
    values = r.sample(VALUES, 9)
    text = PRELUDE + "\n\ndef VALUES():\n    return [" + ", ".join(values) + "]\n\n\n" + "\n".join(lines) + "\n\n\n"
    text += "\n".join(drive) + "\n"
    if seed % 8 == 0:
        text += "print(len(LOG))\nraise SystemExit(3) if LOG else KeyError('uncaught')\n"
    return text
