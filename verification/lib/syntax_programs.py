"""Generated programs for the differential test of the local syntax transformations (syntax_differential.py):
program(family, seed, parameters) is one self-contained program, deterministic in its seed, that holds statements of
one rule
(ladder, split, conjunction, swap, default, return; src/reval/core/syntax.py) in forms the rule applies to and in forms
it must not touch, and drives them over values chosen to tell the two forms apart: objects with their own `__eq__`
(scripted answers, NotImplemented, a result with its own truth, an exception, always True), `__bool__` and `__hash__`,
subclasses of str and int that override `__eq__`, a NaN, class constants read through a logging property and one that is
missing, names that may be unbound, a global and a captured subject. Every call's result or exception and every effect
in order (LOG) is printed; some programs (Parameters.uncaught_every) end on an uncaught exception (the exit status and
the last stderr line are compared too)."""

import dataclasses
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


@dataclasses.dataclass(frozen=True, slots=True)
class Parameters:
    """What the distribution of the generated programs depends on, beside the rule and the seed. The values are those
    of the corpus the results were obtained on: another value gives other programs. A tuple with an entry repeated is
    a uniform draw from it, so the repeats are the entry's weight; a float is a probability."""

    # every program
    values: int = 9  # the values of VALUES a program is driven over
    uncaught_every: int = 8  # a program whose seed is a multiple of it ends on an uncaught exception
    # the body of an arm (ladder, split)
    arm_test_comment: float = 0.1  # a comment stands after the arm's test, on its line
    arm_log: float = 0.3  # the body starts with a logging call
    arm_comment: float = 0.12  # it holds a comment line
    arm_multiline: float = 0.1  # it holds a string literal over three lines
    arm_rebinds: float = 0.15  # it rebinds the subject
    arm_yields: float = 0.4  # in a generator: it yields
    arm_nested: float = 0.12  # it holds an if/elif of its own, whose arms return
    arm_ends: tuple[str, ...] = ("ret", "ret", "ret", "raise")  # how it leaves; in a loop, break and continue as well
    arm_fall_effect: float = 0.5  # where it falls through instead: it appends to `out` first
    # ladder
    ladder_subjects: tuple[str, ...] = ("s", "s", "s", "op", "kind")  # the name of the subject
    ladder_unfit: tuple[float, ...] = (0.0, 0.0, 0.0, 0.1, 0.3)  # per program: the probability that a test is of UNFIT
    ladder_shapes: tuple[str, ...] = (  # what the subject is (a parameter, a loop variable, ...) and where f stands
        "param",
        "param",
        "param",
        "loop",
        "loop",
        "local",
        "unbound",
        "global",
        "cell",
        "method",
        "gen",
        "nested",
    )
    ladder_alternatives: tuple[int, ...] = (1, 1, 1, 2, 3)  # the comparisons of FIT joined by `or` in a test
    ladder_statements: tuple[int, ...] = (1, 1, 2, 2, 3)  # the if statements of a ladder, one after another
    ladder_leave: float = 0.8  # no arm of a statement may fall through
    ladder_arms: tuple[int, ...] = (1, 1, 2, 3, 4)  # the arms of a statement that test the subject
    ladder_comment: float = 0.1  # a comment line stands before an arm
    ladder_else: float = 0.2  # the statement ends in an `else`
    ladder_else_or_other: float = 0.35  # it ends in an `else`, or else in an arm that tests another variable
    ladder_second_other: float = 0.5  # that arm is followed by a second one
    ladder_blank: float = 0.1  # a blank line follows the statement
    ladder_end: float = 0.5  # a statement follows the ladder
    # conjunction
    conjunction_statements: tuple[int, ...] = (1, 2, 3)  # the nested pairs of `if` of a program
    conjunction_kinds: tuple[str, ...] = (  # a pair the rule applies to (fit), or one of the forms it must not touch
        "fit",
        "fit",
        "fit",
        "fit",
        "elif",
        "else_in",
        "else_out",
        "two",
        "three",
    )
    conjunction_outer_comment: float = 0.15  # a comment stands on the outer test's line
    conjunction_between: float = 0.1  # a comment line stands between the two tests
    conjunction_inner_comment: float = 0.15  # a comment stands on the inner test's line
    conjunction_multiline: float = 0.3  # the body holds a string literal over three lines
    conjunction_return: float = 0.2  # the body returns
    # swap
    swap_generator: float = 0.15  # f is a generator: a subject may then be a yield
    swap_statements: tuple[int, ...] = (1, 1, 2, 3)  # the conditional expressions of a program
    swap_operators: tuple[str, ...] = ("is", "is", "is", "is", "is", "==", "is not")  # the comparison with None
    # default
    default_targets: tuple[str, ...] = ("s", "s", "acc", "value")  # the name of the target
    default_shapes: tuple[str, ...] = (  # what the target is
        "param",
        "param",
        "param",
        "local",
        "unbound",
        "global",
        "cell",
        "attr",
        "item",
        "class",
        "gen",
    )
    default_operators: tuple[str, ...] = ("is", "is", "is", "is", "is", "is", "==")  # the comparison with None
    default_shown: float = 0.8  # the target is shown after the statement
    default_again: float = 0.3  # a second such statement follows
    # return
    return_functions: tuple[int, ...] = (1, 2, 3)  # the functions of a program
    return_kinds: tuple[
        str, ...
    ] = (  # where the function's `return None` stands, and the forms the rule must not touch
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
    )
    # split
    split_loop: float = 0.3  # the chains stand in a loop
    split_statements: tuple[int, ...] = (1, 1, 2)  # the if statements of a program, one after another
    split_leave: float = 0.85  # no arm of a statement may fall through
    split_arms: tuple[int, ...] = (2, 2, 3, 4, 5)  # the arms of a statement
    split_arm_leaves: float = 0.7  # where arms may fall through: this one may not
    split_else: float = 0.4  # the statement ends in an `else`
    split_else_leaves: float = 0.5  # that `else` may not fall through
    split_mid: float = 0.3  # a statement follows the if statement


def _test(r: random.Random, p: Parameters, s: str, unfit: float) -> str:
    """A test of a ladder's arm on the subject s."""
    if r.random() < unfit:
        return r.choice(UNFIT).format(s=s)
    k = r.choice(p.ladder_alternatives)
    return " or ".join(r.choice(FIT).format(s=s) for _ in range(k))


def _body(r: random.Random, p: Parameters, s: str, ind: str, i: int, leave: bool, loop: bool, gen: bool) -> list[str]:
    """Lines of the body of arm i at indent ind; leave: it must not fall through; loop, gen: it stands in a loop, in a
    generator."""
    out = []
    if r.random() < p.arm_log:
        out.append(f"{ind}log('in{i}')")
    if r.random() < p.arm_comment:
        out.append(f"{ind}# a comment in arm {i}")
    if r.random() < p.arm_multiline:
        out += [f'{ind}log("""arm {i}', "  two lines", f'{ind}    """)']
    if r.random() < p.arm_rebinds:
        out.append(f"{ind}{s} = {r.choice(VALUES)}")
    if gen and r.random() < p.arm_yields:
        out.append(f"{ind}yield 'y{i}'")
    if r.random() < p.arm_nested:
        t = r.choice(["u", s])
        out += [f"{ind}if {t} == 1:", f"{ind}    return 'n{i}a'", f"{ind}elif {t} == 2:", f"{ind}    return 'n{i}b'"]
    kinds = [*p.arm_ends] + ["cont", "brk"] * loop + ["fall"] * (not leave)
    k = r.choice(kinds)
    if k == "ret":
        out.append(f"{ind}return {r.choice([repr(f'v{i}'), f'log({i})', s, 'None', '(yield 0)' if gen else '0'])}")
    elif k == "raise":
        out.append(f"{ind}raise ValueError('e{i}')")
    elif k == "cont":
        out.append(f"{ind}continue")
    elif k == "brk":
        out.append(f"{ind}break")
    elif all(x.lstrip().startswith("#") for x in out) or r.random() < p.arm_fall_effect:
        out.append(f"{ind}out.append('f{i}')")
    return out


def _ladder(r: random.Random, p: Parameters, s: str, ind: str, loop: bool, gen: bool, unfit: float) -> list[str]:
    """Lines of one ladder on s at indent ind: statements, each a chain of arms; between statements the arms may
    leave or not."""
    lines, i = [], 0
    for _ in range(r.choice(p.ladder_statements)):
        leave = r.random() < p.ladder_leave
        arms = r.choice(p.ladder_arms)
        for a in range(arms):
            if r.random() < p.ladder_comment:
                lines.append(f"{ind}# before arm {i}")
            t = _test(r, p, s, unfit)
            lines.append(f"{ind}{'elif' if a else 'if'} {t}:" + ("  # arm" if r.random() < p.arm_test_comment else ""))
            lines += _body(r, p, s, ind + "    ", i, leave, loop, gen)
            i += 1
        tail = r.random()
        if tail < p.ladder_else:
            lines.append(f"{ind}else:")
            lines += _body(r, p, s, ind + "    ", i, leave, loop, gen)
        elif tail < p.ladder_else_or_other:
            lines.append(f"{ind}elif t:")
            lines += _body(r, p, s, ind + "    ", i, leave, loop, gen)
            if r.random() < p.ladder_second_other:
                lines.append(f"{ind}elif u == 3:")
                lines += _body(r, p, s, ind + "    ", i + 1, leave, loop, gen)
        i += 2
        if r.random() < p.ladder_blank:
            lines.append("")
    return lines


def ladder(r: random.Random, p: Parameters) -> tuple[list[str], list[str]]:
    """(the lines of a function f with a ladder on a subject, the lines that drive it)."""
    s = r.choice(p.ladder_subjects)
    unfit = r.choice(p.ladder_unfit)
    shape = r.choice(p.ladder_shapes)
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
    body = ["    out = []", *pre, *_ladder(r, p, s, ind, loop, gen, unfit)]
    if loop:
        body.append(f"        out.append(('step', show({s})))")
    if r.random() < p.ladder_end:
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


def conjunction(r: random.Random, p: Parameters) -> tuple[list[str], list[str]]:
    lines = ["def f(a, b, c):", "    out = []"]
    for i in range(r.choice(p.conjunction_statements)):
        A, B = r.choice(TESTS), r.choice(TESTS)
        kind = r.choice(p.conjunction_kinds)
        ind = "    "
        if kind == "elif":
            lines += [f"{ind}if e('pre{i}', c):", f"{ind}    out.append('pre{i}')"]
        outer = "  # outer" if r.random() < p.conjunction_outer_comment else ""
        lines.append(f"{ind}{'elif' if kind == 'elif' else 'if'} {A}:" + outer)
        if r.random() < p.conjunction_between:
            lines.append(f"{ind}    # between")
        lines.append(f"{ind}    if {B}:" + ("  # inner" if r.random() < p.conjunction_inner_comment else ""))
        lines.append(f"{ind}        out.append('body{i}')")
        if r.random() < p.conjunction_multiline:
            lines += [f'{ind}        out.append("""x', "    y", '""")']
        if r.random() < p.conjunction_return:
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


def swap(r: random.Random, p: Parameters) -> tuple[list[str], list[str]]:
    lines = ["class H:", "    v = None", "", "", "h = H()", "", "", "def f(a, b):", "    out = []", "    r = None"]
    gen = r.random() < p.swap_generator
    for _ in range(r.choice(p.swap_statements)):
        op = r.choice(p.swap_operators)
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


def default(r: random.Random, p: Parameters) -> tuple[list[str], list[str]]:
    """(the lines of a function f that gives a target a default where it is None, the lines that drive it)."""
    s = r.choice(p.default_targets)
    shape = r.choice(p.default_shapes)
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
    op = r.choice(p.default_operators)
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
    post = [f"    out.append(show({tgt}))"] * (r.random() < p.default_shown) + [
        "    out.append('peek' + show(peek()))"
    ] * (shape == "cell")
    if shape == "gen":
        post.append("    yield 'g'")
    if r.random() < p.default_again:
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


def return_(r: random.Random, p: Parameters) -> tuple[list[str], list[str]]:
    """(the lines of functions that end, or do not end, in `return None`, the lines that drive them)."""
    lines, calls = [], []
    for i in range(r.choice(p.return_functions)):
        kind = r.choice(p.return_kinds)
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


def split(r: random.Random, p: Parameters) -> tuple[list[str], list[str]]:
    """Chains of arbitrary tests whose arms leave or do not, alone or one after another."""
    lines = ["def f(a, b, s, u=3):", "    out = []"]
    loop = r.random() < p.split_loop
    ind = "    "
    if loop:
        lines.append("    for s in (a, b, s):")
        ind = "        "
    i = 0
    for _ in range(r.choice(p.split_statements)):
        leave = r.random() < p.split_leave
        for k in range(r.choice(p.split_arms)):
            guard = r.choice(GUARDS)
            comment = "  # arm" if r.random() < p.arm_test_comment else ""
            lines.append(f"{ind}{'elif' if k else 'if'} {guard}:" + comment)
            lines += _body(r, p, "s", ind + "    ", i, leave or r.random() < p.split_arm_leaves, loop, False)
            i += 1
        if r.random() < p.split_else:
            lines.append(f"{ind}else:")
            lines += _body(r, p, "s", ind + "    ", i, r.random() < p.split_else_leaves, loop, False)
            i += 1
        if r.random() < p.split_mid:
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


def program(family: str, seed: int, parameters: Parameters) -> str:
    """The program of the rule `family` and the seed, under the distribution of parameters."""
    r = random.Random(f"{family}:{seed}")
    lines, drive = FAMILIES[family](r, parameters)
    values = r.sample(VALUES, parameters.values)
    text = PRELUDE + "\n\ndef VALUES():\n    return [" + ", ".join(values) + "]\n\n\n" + "\n".join(lines) + "\n\n\n"
    text += "\n".join(drive) + "\n"
    if seed % parameters.uncaught_every == 0:
        text += "print(len(LOG))\nraise SystemExit(3) if LOG else KeyError('uncaught')\n"
    return text
