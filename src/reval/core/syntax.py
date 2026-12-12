"""The six local syntax transformations: candidates that change how one place in a function is written.

A syntax transformation changes little or nothing of the function's size, which is measured on a normal form that
ignores `match`, names and layout (reval.core.refactor), so the part of the cost it lowers is the number of flagged
lines. Each rule turns a form the analyser flags into the form its message asks for, or into one it does not flag.
The rule names are the `rule` strings of the transformations:

  ladder       tests of one name against literals or dotted constants, written as an if/elif chain or as consecutive
               `if` statements every arm of which leaves, become one `match` on that name: `s == v` is the
               value pattern `v`, `s is None|True|False` the singleton pattern, an `or` of them the or-pattern, as
               is `s in (v, ...)` over str and int literals; the chain's `else` (or what is left of the chain after
               its last such test) `case _`
  split        an `elif` every arm before which leaves (a statement list leaves when it ends in return, raise,
               continue or break, in an `if` whose two arms leave, or in a `match` with an irrefutable last case all
               of whose cases leave) becomes a plain `if`, as the analyser asks of an elif after a return
  conjunction  `if a:` holding only `if b:`, neither with an else, becomes `if a and b:`
  swap         `v if e is None else o` becomes `o if e is not None else v`
  default      `if s is None: s = d` becomes `s = s if s is not None else d`
  return       the `return None` that ends a function's body is dropped

A candidate is text and nothing more. Whether it preserves behaviour is decided by the validator (validator.check
derives every side condition again from the program before the transformation); whether it is kept is decided by
the cost (refactor.rewrite_syntax: the flagged lines fall and the excess complexity does not rise). This module
checks shape only, that is, what it must know to write the text: the statement starts its line, and a body starts
on a line of its own. Comments on the lines a transformation replaces are kept, each on a line of its own before
the new statement or its arm.

Not proposed, each because the new form is not exactly equivalent or the validator cannot derive that it is:
  a subject that is not a plain name (an attribute, a subscript, a call: `match` evaluates it once, the chain once per
  test); a test with the literal on the left (the literal's `__eq__` is asked first); `s == None|True|False` (a
  pattern compares these by identity); a test against a bare name (a capture pattern, it binds); `s in (v, ...)` over
  anything but str and int literals (a float or complex item answers `item == s` itself for an int or float subclass
  whose own `__eq__` the pattern would ask; a list or set is another container), or mixed with `==` tests under one
  `or`; a nested `if` beside other statements or with an else on either (the outer test would run twice);
  `if e.a is None: e.a = d` for a target that is not a plain local (the new form reads it twice and always stores);
  a `return None` that does not end the function's body.
"""

from __future__ import annotations

import ast
import io
import itertools
import tokenize
from bisect import bisect_left
from collections.abc import Callable, Iterator
from dataclasses import dataclass

FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
JUMPS = (ast.Return, ast.Raise, ast.Continue, ast.Break)
NUMBER = (int, float, complex)
LITERAL = (str, bytes, *NUMBER)  # the constants a literal pattern compares by `==` (PEP 634; exact types: no bool)
SINGLETONS = (None, True, False)  # the constants a singleton pattern compares by identity
MEMBER = (str, int)  # those of them whose `==` answers for no other type: `s in (v, ...)` is then `s == v or ...`
# where an expression of these classes stands inside another it is parenthesised (the grammar's loosest forms)
LOOSE = (ast.NamedExpr, ast.Yield, ast.YieldFrom)
BRANCH = (*LOOSE, ast.IfExp, ast.Lambda)  # as the first arm of a conditional expression, or an operand
Position = tuple[int, int]  # (line, character) in a file's text, as tokenize gives the place of a token


@dataclass(frozen=True, slots=True)
class SyntaxTransformation:
    """One candidate: lines [a, b] of path's text (1-based, inclusive), in the function with qualname `unit`, are
    replaced by the lines `new`; `rule` is the name of the rule that proposes it."""

    rule: str
    path: str
    unit: str
    lines: tuple[int, int]
    new: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Edit:
    """What a rule proposes at one place: lines [a, b] of the text (1-based, inclusive) are replaced by the lines
    `new`."""

    lines: tuple[int, int]
    new: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _Ladder:
    """A ladder in a statement list: the index after its last statement, and its `match`."""

    stop: int
    edit: _Edit


class _Source:
    """A file's text by position: its comments, its `:` tokens and the lines inside a multi-line string
    (re-indenting one would change it)."""

    def __init__(self, text: str) -> None:
        self.lines = text.split("\n")
        self.comments: dict[Position, str] = {}  # in the order of the text
        self.colons: list[Position] = []  # in the order of the text
        self.verbatim: set[int] = set()
        fstrings: list[int] = []  # the first line of each f-string that is open
        for t in tokenize.generate_tokens(io.StringIO(text).readline):
            if t.type == tokenize.COMMENT:
                self.comments[t.start] = t.string
            elif t.type == tokenize.OP and t.string == ":":
                self.colons.append(t.start)
            elif t.type == tokenize.STRING and t.end[0] > t.start[0]:
                self.verbatim |= set(range(t.start[0] + 1, t.end[0] + 1))
            elif t.type == tokenize.FSTRING_START:
                fstrings.append(t.start[0])
            elif t.type == tokenize.FSTRING_END:
                self.verbatim |= set(range(fstrings.pop() + 1, t.end[0] + 1))

    def at(self, line: int, col: int) -> Position:
        """An AST position (its column counts UTF-8 bytes) as (line, character)."""
        return line, len(self.lines[line - 1].encode()[:col].decode())

    def start(self, n: ast.AST) -> Position:
        return self.at(n.lineno, n.col_offset)

    def end(self, n: ast.AST) -> Position:
        return self.at(n.end_lineno, n.end_col_offset)

    def between(self, p: Position, q: Position) -> str:
        """The text from p up to q."""
        (first, start), (last, stop) = p, q
        ls = self.lines[first - 1 : last]
        ls[-1] = ls[-1][:stop]
        ls[0] = ls[0][start:]
        return "\n".join(ls)

    def seg(self, n: ast.AST) -> str:
        return self.between(self.start(n), self.end(n))

    def indent(self, n: ast.AST) -> str | None:
        """The whitespace before n when n starts its line."""
        line, col = self.start(n)
        s = self.lines[line - 1][:col]
        return None if s.strip() else s

    def keyword(self, n: ast.If) -> str:
        line, col = self.start(n)
        return "elif" if self.lines[line - 1].startswith("elif", col) else "if"

    def comments_in(self, p: Position, q: Position, indent: str) -> list[str]:
        """The comments from p up to q, each as a line at indent."""
        return [indent + c for at, c in self.comments.items() if p <= at < q]

    def shift(self, a: int, b: int, old: str, new: str) -> list[str]:
        """Lines a..b with the indentation old replaced by new (a line inside a string, and one that does not start
        with old, as it is)."""
        return [
            s if i in self.verbatim or not s.startswith(old) else new + s[len(old) :]
            for i, s in enumerate(self.lines[a - 1 : b], a)
        ]

    def wrap(self, n: ast.expr, loose: tuple[type, ...]) -> str:
        """n's text, parenthesised where it would not stay one operand: n is of a loose class, a tuple written
        without parentheses, or runs over a line end outside brackets. The last two are asked of CPython's parser
        (_single, _parses)."""
        s = self.seg(n)
        if isinstance(n, loose) or (isinstance(n, ast.Tuple) and not _single(s)) or ("\n" in s and not _parses(s)):
            return f"({s})"
        return s

    def test(self, n: ast.If) -> str:
        """The test of `if`/`elif` statement n as written, with the parentheses around it if it has them (the text
        from its keyword to its `:`), one operand of an `and`."""
        t = n.test
        line, col = self.start(n)
        colon = self.colons[bisect_left(self.colons, self.end(t))]  # the first `:` after the test
        full = self.between((line, col + len(self.keyword(n))), colon).strip()
        if full != self.seg(t):
            return full
        loose = BRANCH
        if isinstance(t, ast.BoolOp) and isinstance(t.op, ast.Or):
            loose = (*BRANCH, ast.BoolOp)
        return self.wrap(t, loose)


def _parses(s: str) -> bool:
    """s alone is an expression. CPython's parser decides: a text that runs over a line end outside brackets is
    none, and its SyntaxError is that answer (the rule of _Source.wrap)."""
    try:
        ast.parse(s, mode="eval")
    except SyntaxError:
        return False
    return True


def _single(s: str) -> bool:
    """s is one argument where it stands in a call. CPython's parser decides: a tuple written without parentheses
    is several arguments. A text it does not read between the brackets of a call (a tuple's text is read unless the
    call's brackets exceed the parser's nesting limit) is none, and is parenthesised like the others (the rule of
    _Source.wrap)."""
    try:
        return len(ast.parse(f"f({s})", mode="eval").body.args) == 1
    except SyntaxError:
        return False


def _leaves(body: list[ast.stmt]) -> bool:
    """No execution of body reaches its end: it ends in a jump, in an `if` whose two arms leave, or in a `match` whose
    last case is irrefutable and whose every case leaves."""
    s = body[-1]
    if isinstance(s, ast.If):
        return bool(s.orelse) and _leaves(s.body) and _leaves(s.orelse)
    if isinstance(s, ast.Match):
        last = s.cases[-1]
        return (
            last.guard is None
            and isinstance(last.pattern, ast.MatchAs)
            and last.pattern.pattern is None
            and all(_leaves(c.body) for c in s.cases)
        )
    return isinstance(s, JUMPS)


def _arms(src: _Source, n: ast.If) -> list[ast.If]:
    """The arms of the chain `if` statement n starts: n and its `elif`s."""
    out = [n]
    while len(r := out[-1].orelse) == 1 and isinstance(r[0], ast.If) and src.keyword(r[0]) == "elif":
        out.append(r[0])
    return out


def _none(t: ast.expr, op: type[ast.cmpop]) -> bool:
    """t is `e <op> None`."""
    return (
        isinstance(t, ast.Compare)
        and len(t.ops) == 1
        and isinstance(t.ops[0], op)
        and isinstance(c := t.comparators[0], ast.Constant)
        and c.value is None
    )


def _value(v: ast.expr) -> bool:
    """v may stand as a value pattern compared by `==`: a literal number, string or bytes, a negative number, or a
    dotted name."""
    if isinstance(v, ast.UnaryOp) and isinstance(v.op, ast.USub):
        return isinstance(v.operand, ast.Constant) and type(v.operand.value) in NUMBER
    if isinstance(v, ast.Constant):
        return type(v.value) in LITERAL
    if not isinstance(v, ast.Attribute):
        return False
    while isinstance(v, ast.Attribute):
        v = v.value
    return isinstance(v, ast.Name)


def _subject(t: ast.expr) -> str | None:
    """The name the leftmost comparison of test t has on its left."""
    while isinstance(t, ast.BoolOp):
        t = t.values[0]
    return t.left.id if isinstance(t, ast.Compare) and isinstance(t.left, ast.Name) else None


def _pattern(src: _Source, t: ast.expr, s: str) -> str | None:
    """The pattern of test t on subject s; None when t is no ladder test of s."""
    if isinstance(t, ast.BoolOp) and isinstance(t.op, ast.Or):
        ps = [_pattern(src, v, s) for v in t.values if isinstance(v, ast.Compare) and not isinstance(v.ops[0], ast.In)]
        return " | ".join(ps) if len(ps) == len(t.values) and None not in ps else None
    if not (isinstance(t, ast.Compare) and isinstance(t.left, ast.Name) and t.left.id == s and len(t.ops) == 1):
        return None
    v, text = t.comparators[0], src.seg(t.comparators[0])
    if (
        isinstance(t.ops[0], ast.In)
        and isinstance(v, ast.Tuple)
        and v.elts
        and all(isinstance(c, ast.Constant) and type(c.value) in MEMBER for c in v.elts)
    ):
        text = " | ".join(src.seg(c) for c in v.elts)
        return text if "\n" not in text else None
    by_value = isinstance(t.ops[0], ast.Eq) and _value(v)
    by_identity = isinstance(t.ops[0], ast.Is) and isinstance(v, ast.Constant) and any(v.value is c for c in SINGLETONS)
    return text if (by_value or by_identity) and "\n" not in text else None


def _ladder(src: _Source, body: list[ast.stmt], i: int) -> _Ladder | None:
    """The ladder that starts at body[i]."""
    first = body[i]
    if not isinstance(first, ast.If) or src.keyword(first) != "if":
        return None
    s = _subject(first.test)
    if s is None or _pattern(src, first.test, s) is None:
        return None
    ind = src.indent(first)
    if ind is None:
        return None
    arms: list[ast.If] = []
    own = 0  # the index in arms of body[k]'s first arm
    k, node = i, first
    tail: ast.If | list[ast.stmt] | None = None  # after the last arm: an `elif` that is no test of s, or an `else`
    while True:
        arms.append(node)
        rest = node.orelse
        if len(rest) == 1 and isinstance(rest[0], ast.If) and src.keyword(rest[0]) == "elif":
            if _pattern(src, rest[0].test, s) is not None:
                node = rest[0]
                continue
            tail = rest[0]
        elif rest:
            tail = rest
        elif (
            k + 1 < len(body)
            and isinstance(nxt := body[k + 1], ast.If)
            and src.keyword(nxt) == "if"
            and _pattern(src, nxt.test, s) is not None
            and all(_leaves(a.body) for a in arms[own:])
        ):
            k, node, own = k + 1, nxt, len(arms)
            continue
        break
    inner = src.indent(first.body[0])
    if len(arms) < 2 or inner is None or not inner.startswith(ind) or inner == ind:
        return None
    step = inner[len(ind) :]  # one level of indentation, as the first arm's body has it
    case = ind + step
    new = [f"{ind}match {s}:"]
    at = src.start(first)
    for a in arms:
        if src.indent(a) != ind or src.indent(a.body[0]) is None:
            return None
        new += src.comments_in(at, src.start(a.body[0]), case) + [f"{case}case {_pattern(src, a.test, s)}:"]
        new += src.shift(a.body[0].lineno, a.body[-1].end_lineno, ind, case)
        at = (a.body[-1].end_lineno + 1, 0)
    if isinstance(tail, ast.If):  # the rest of the chain, its `elif` an `if` under `case _`
        deep = case + step
        rest = src.shift(tail.lineno, tail.end_lineno, ind, deep)
        rest[0] = deep + rest[0][len(deep) + len("el") :]
        new += src.comments_in(at, src.start(tail), case) + [f"{case}case _:"] + rest
    elif tail is not None:
        if src.indent(tail[0]) is None:
            return None
        new += src.comments_in(at, src.start(tail[0]), case) + [f"{case}case _:"]
        new += src.shift(tail[0].lineno, tail[-1].end_lineno, ind, case)
    return _Ladder(k + 1, _Edit((first.lineno, body[k].end_lineno), tuple(new)))


def _split(src: _Source, n: ast.stmt) -> _Edit | None:
    if not isinstance(n, ast.If) or src.keyword(n) != "if":
        return None
    new = src.lines[n.lineno - 1 : n.end_lineno]
    split = False
    for before, arm in itertools.pairwise(_arms(src, n)):
        if not _leaves(before.body):
            break
        line, col = src.start(arm)
        row = line - n.lineno
        new[row] = new[row][:col] + new[row][col + len("el") :]
        split = True
    return _Edit((n.lineno, n.end_lineno), tuple(new)) if split else None


def _conjunction(src: _Source, n: ast.stmt) -> _Edit | None:
    if not (
        isinstance(n, ast.If)
        and not n.orelse
        and len(n.body) == 1
        and isinstance(m := n.body[0], ast.If)
        and not m.orelse
    ):
        return None
    ind, mid, inner = src.indent(n), src.indent(m), src.indent(m.body[0])
    if ind is None or mid is None or inner is None:
        return None
    a, b = src.test(n), src.test(m)
    kept = [
        c
        for at, c in src.comments.items()
        if src.start(n) <= at < src.start(m.body[0])
        and not any(src.start(x) <= at < src.end(x) for x in (n.test, m.test))
    ]
    head = f"{ind}{src.keyword(n)} {a} and {b}:".split("\n")
    new = (*(ind + c for c in kept), *head, *src.shift(m.body[0].lineno, m.end_lineno, inner, mid))
    return _Edit((n.lineno, n.end_lineno), new)


def _default(src: _Source, n: ast.stmt) -> _Edit | None:
    if not (
        isinstance(n, ast.If)
        and not n.orelse
        and len(n.body) == 1
        and isinstance(a := n.body[0], ast.Assign)
        and len(a.targets) == 1
        and isinstance(t := a.targets[0], ast.Name)
        and _none(n.test, ast.Is)
        and isinstance(n.test.left, ast.Name)
        and n.test.left.id == t.id
    ):
        return None
    ind = src.indent(n)
    if ind is None or src.keyword(n) != "if":
        return None
    kept = [
        ind + c
        for at, c in src.comments.items()
        if src.start(n) <= at < (n.end_lineno + 1, 0) and not src.start(a.value) <= at < src.end(a.value)
    ]
    text = f"{ind}{t.id} = {t.id} if {t.id} is not None else {src.wrap(a.value, LOOSE)}"
    return _Edit((n.lineno, n.end_lineno), (*kept, *text.split("\n")))


def _swap(src: _Source, e: ast.IfExp) -> _Edit | None:
    if not _none(e.test, ast.Is):
        return None
    left = e.test.left
    operand = (*BRANCH, ast.BoolOp, ast.Compare)
    if isinstance(left, ast.UnaryOp) and isinstance(left.op, ast.Not):
        operand = (*operand, ast.UnaryOp)
    text = f"{src.wrap(e.orelse, BRANCH)} if {src.wrap(left, operand)} is not None else {src.wrap(e.body, LOOSE)}"
    (a, c0), (b, c1) = src.start(e), src.end(e)
    return _Edit((a, b), tuple((src.lines[a - 1][:c0] + text + src.lines[b - 1][c1:]).split("\n")))


def _return(src: _Source, fn: ast.FunctionDef | ast.AsyncFunctionDef) -> _Edit | None:
    r = fn.body[-1]
    if not (
        len(fn.body) > 1
        and isinstance(r, ast.Return)
        and isinstance(r.value, ast.Constant)
        and r.value.value is None
        and fn.body[-2].end_lineno < r.lineno
    ):
        return None
    ind = src.indent(r)
    if ind is None:
        return None
    return _Edit((r.lineno, r.end_lineno), tuple(src.comments_in(src.start(r), (r.end_lineno + 1, 0), ind)))


# the rules that are asked of each statement of a statement list, in the order their candidates are proposed
_STATEMENT_RULES: dict[str, Callable[[_Source, ast.stmt], _Edit | None]] = {
    "split": _split,
    "conjunction": _conjunction,
    "default": _default,
}


def _candidates(
    src: _Source, path: str, node: ast.AST, scope: tuple[str, ...], in_function: bool
) -> Iterator[SyntaxTransformation]:
    """Every candidate under node whose innermost def or class is a function (in_function: node's is one; scope: the
    names of the defs and classes around node)."""
    unit = ".".join(scope)
    for _, value in ast.iter_fields(node):
        if in_function and isinstance(value, list) and value and isinstance(value[0], ast.stmt):
            i = 0
            while i < len(value):
                ladder = _ladder(src, value, i)
                if ladder is None:
                    i += 1
                else:
                    yield SyntaxTransformation("ladder", path, unit, ladder.edit.lines, ladder.edit.new)
                    i = ladder.stop
            for s in value:
                for rule, propose in _STATEMENT_RULES.items():
                    edit = propose(src, s)
                    if edit is not None:
                        yield SyntaxTransformation(rule, path, unit, edit.lines, edit.new)
        for child in value if isinstance(value, list) else [value]:
            if isinstance(child, (*FUNCS, ast.ClassDef)):
                inner = (*scope, child.name)
                if isinstance(child, FUNCS) and (edit := _return(src, child)) is not None:
                    yield SyntaxTransformation("return", path, ".".join(inner), edit.lines, edit.new)
                yield from _candidates(src, path, child, inner, isinstance(child, FUNCS))
            elif isinstance(child, ast.AST):
                if in_function and isinstance(child, ast.IfExp) and (edit := _swap(src, child)) is not None:
                    yield SyntaxTransformation("swap", path, unit, edit.lines, edit.new)
                yield from _candidates(src, path, child, scope, in_function)


def candidates(path: str, text: str) -> list[SyntaxTransformation]:
    """Every candidate syntax transformation in the file's functions, the narrowest first (a candidate inside the
    lines of another comes before it)."""

    def width_then_place(r: SyntaxTransformation) -> tuple[int, tuple[int, int]]:
        first, last = r.lines
        return last - first, r.lines

    return sorted(_candidates(_Source(text), path, ast.parse(text), (), False), key=width_then_place)


def apply(text: str, rs: list[SyntaxTransformation]) -> str:
    """text with the transformations rs applied (all of this text, no two sharing a line)."""
    ls = text.split("\n")
    for r in sorted(rs, key=lambda r: r.lines, reverse=True):
        first, last = r.lines
        ls[first - 1 : last] = r.new
    return "\n".join(ls)
