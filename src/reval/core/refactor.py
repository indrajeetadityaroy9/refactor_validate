"""The Refactor stage of ReVal: the cost of a program's text, and the transformations that lower it.

Cost. cost(files, threshold) = (excess, flagged, size), compared lexicographically.
  excess   the excess complexity: the sum, over the analyser's functions (analyser.functions), of the amount by which
           the function's cyclomatic complexity is above the threshold. The threshold is an argument of every entry
           point (the benchmark's own is analyser.THRESHOLD); nothing here reads it from a module. The complexity
           of a function is 1 plus the analyser's count of decisions, taken on the function's normal form.
  flagged  the number of lines the analyser flags (analyser.flagged).
  size     the sum, over the functions, of the number of nodes of the function's normal form.
Every quantity and every transformation here is a function of the program text alone. The normal form serves for
counting only: the output is always program text, never a normal form.

Stages. fixpoint applies the three stages (STAGES) in turn until none keeps a transformation.
  extract_for_complexity  Extract Function refactorings selected to lower the excess complexity, by an exact dynamic
                          programme (select_extractions).
  extract_for_flagged     Extract Function refactorings selected to lower the flagged lines: the statements that an
                          analyser warning (a finding) depends on move to an extracted function, and the finding is
                          confined to it, neither erased nor diluted (reval.core.flagged_extract).
  rewrite_syntax          local syntax transformations (reval.core.syntax: a `match` for an if/elif chain of literal
                          tests, a plain `if` for an elif after an arm that leaves, and four smaller forms). They
                          change what the normal form ignores or barely counts, so they are judged on the flagged
                          lines: a candidate the validator accepts is kept if and only if the flagged lines fall and
                          the excess complexity does not rise.

Nodes. A counted node is an AST node with a position (KINDS); expression contexts, operators and the nodes without a
position (arguments, comprehension, withitem, match_case) are not counted. A function's nodes are its def, its
parameters and every node of its body, nested scopes included; its decorators, defaults and annotations run where the
function is defined, outside the function.

Normal form. Three steps; none of them inlines a function definition.
  names     names are not counted, so renaming changes no count.
  inlining  a binding that is read exactly once, at the first later sibling statement that mentions the name, and by
            nothing else that may run afterwards, is replaced by its bound expression at that read
            (_inline_single_reads). The moved nodes keep their origin, the position they had in the text. Flat tuple
            assignments are split into single assignments first.
  chains    each `match` becomes its if/elif chain, and each call `T[e](args)` through a literal table T becomes the
            chain of T's entries (_ChainExpansion). Any other dynamic dispatch is left as it is.

Fragments. The fragments of a function are the sequences block[i:j] of consecutive statements of every statement
list `block` of the function's own statements, except the whole body and a fragment that holds the docstring. The
tail of an if/elif chain is a fragment: the `orelse` of an `if` that holds one `if` (written `elif`) is a statement
list. The function then keeps the tests before the fragment and the extracted function holds the others; the first
line of the extracted function is the `elif` line written `if`, and the call site stands under `else:`, one level
deeper.

Exits. Control leaves a fragment r by falling past its end, by `continue` or `break` of a loop around it, or by
`return`. Two of these exits are in one exit class when control continues at the same point with the same value, as
read from the syntax (FunctionFragments): falling through is `continue` where r ends the body of its loop with
nothing left to run before the loop's head, and `return None` where r so ends the function's body; `break` is
`return None` where its loop so ends the function's body.

Extractable fragments. A fragment r is extractable when all of the following hold (FunctionFragments.extractable).
  - r starts its first line and ends its last line (a comment may follow), and control flow reaches r.
  - r is not a single `return` statement.
  - r holds the def of no frozen function. A frozen function is never extracted from, and its text is never moved or
    changed.
  - The function does not read its own local namespace (`locals`, `eval`, `exec`, `vars()` or `dir()` without an
    argument; validator.reads_own), and r holds no call that names a stack level (validator.levels), no `super()`
    without arguments and no `__class__`. In a method, r mentions no class-private name (`__name`): it would be
    mangled differently outside the class.
  - r's own code holds no `await`, `async for`, `async with`, asynchronous comprehension, `global` or `nonlocal`
    statement.
  - A free variable of a function around the enclosing function that r names is passed by value, as an input like a
    local. This requires that its cell is bound and never bound again once a closure of the enclosing function can
    exist (Program.fixed): no scope declares it nonlocal; each binding of it in its function's own code either ends
    before the def or class d of that code that holds the enclosing function and stands in no loop holding d, or is
    d itself, an undecorated def in no loop; and it is definitely bound before d. Every read of it while r runs is
    then the read at r's start.
  - A local that r uses and that a closure outside r captures is passed by value: r does not write it and no scope
    declares it nonlocal.
  - No closure made in r declares nonlocal a local that is mentioned outside r, and none captures a local that is
    stored after r or in a loop around r. Where r stands in a loop of the function, r's own stores count as stores in
    that loop: r runs again in the same frame, where its closures share the function's one cell.
  - Every local that r reads before writing it is definitely bound before r.
  - Per exit class: no local that r writes and that may be read after that exit is deleted by r. A local bound
    neither at each exit of the class nor before r is bound by r on some paths only; it is an optional output. r
    reads it only after binding it, and no closure made in r reads it.
  - No exit of r stands under a `finally` of r's own that names an output: the result of the extracted function is
    built before that `finally` runs.
  - No `with` or `try` handler around r (either may swallow an exception raised in r) and no `finally` around r
    reads what r writes.
  - A fragment that yields additionally satisfies the conditions given under "Generators" below.
No fragment is refused for the stack depth it adds: its extracted function is one more frame wherever it is on the
stack (assumption A3; nesting). A set of extractions must leave no local of the function named in it without a
binding in it, because the name would stop being a local of the function; the extractions that bind such a name are
dropped.

Emitted code. The extracted function is a module-level def placed before the top-level statement that holds the
enclosing function. Its name says what it computes: `_<qualname>_<outputs>`, the names of its outputs as the
enclosing function writes them, in the order of its return, when r has outputs and no file of the program or of
the context holds that word (the validator's condition C3); otherwise `_<qualname>_<k>`, fresh in its file.
  inputs   the locals of the enclosing function that r reads before writing them, in the order of their first read.
  outputs  what r writes that may be read after some exit class of r.
The extracted function is r with each statement that leaves it replaced by a `return` of a tuple: the index of the
exit class when r has several classes, the returned value when a class returns, and the outputs bound at that exit
(None for the others). The same `return` stands where r falls through. The call site binds that result and repeats
the jump of each exit class, with one test per class beyond the first: `h(ins)`, `o = h(ins)`, `return h(ins)`,
`o = h(ins)` then `break`, or `_exit, _value, o = h(ins)` then `if _exit == 1: continue`,
`if _exit == 2: return _value`. A fragment that no exit class leaves (it raises) becomes `return h(ins)`.

Optional outputs. An optional output o is passed through a sentinel, a fresh module-level `_unbound_<k> = []`
placed before the extracted function. A list display makes a fresh object, is compared by identity only and is
built without any name the program could rebind. The extracted function first binds o to the sentinel and every
return returns o. The call site binds the result to a temporary and then runs
`if _o_1 is not _unbound_1: o = _o_1`, one test per optional output, then `del _o_1`, before any jump. So o is bound
after the call site exactly where r bound it and is otherwise what it was (bound or not): a later read reads or
raises as in the original program, and no temporary holds o's value beyond the call site (the value dies where the
original's does).

Generators. A fragment that yields makes its extracted function a generator, and its call site delegates to it:
`yield from h(ins)` wherever `h(ins)` stands above (PEP 380: next, send, throw and close reach the fragment's yields
through the delegation, whose value is the return value of the extracted function). An exception raised at a yield
then leaves the fragment, and a StopIteration that leaves the extracted function is a RuntimeError where it would
have left the enclosing function (PEP 479). Neither may meet a handler, an `__exit__` or a `finally` on its way out,
so a fragment that yields is extractable only if the function is not asynchronous and has no decorator, r stands
in no `try` or `with`, and no `try` or `with` inside r holds a yield.

Effect on the cost. The `global` names of the enclosing function that r assigns are declared again in the extracted
function. An extraction of a decisions with k exit classes and m optional outputs removes a − (k − 1) − m decisions
from the function it is taken from, creates a function of complexity 1 + a and adds the nodes of its call site and
returns to the size, so it lowers the cost only by lowering the excess complexity or the flagged lines. An
extraction for complexity (extract_for_complexity) is kept only if the excess rises by at least 1 when it alone is
removed from the selected set, so the functions created are at most as many as the excess falls. An extraction for
flagged lines (extract_for_flagged) leaves the excess no higher and lowers the flagged lines by confining a finding
to its extracted function.

Selection (select_extractions). Among the sets of extractions of a function, the one with the least
(excess, number of extracted functions, sum of squared complexities, size), lexicographically, where the sums run
over the function and its extracted functions: first what the cost asks, then the fewest new functions, then the
most even split of the decisions, so that an extraction leaves its function room below the threshold for later
changes instead of leaving it exactly at the threshold.
"""

from __future__ import annotations

import ast
import copy
import functools
import hashlib
import io
import itertools
import re
import symtable
import tokenize
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Set
from dataclasses import dataclass, field
from operator import attrgetter
from typing import NamedTuple

from reval.core import analyser, flagged_extract, syntax, validator

# a node: an AST class with a position (the base classes whose _attributes hold lineno)
KINDS = tuple(
    c for c in vars(ast).values() if isinstance(c, type) and c.__bases__ == (ast.AST,) and "lineno" in c._attributes
)
FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
DEFS = (*FUNCS, ast.ClassDef)
COMPS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
# scopes that outlive their statement (the other comprehensions are inlined, PEP 709)
ESCAPING = (*DEFS, ast.Lambda, ast.GeneratorExp)
SCOPES = (*DEFS, ast.Lambda, *COMPS)
LOOPS = (ast.For, ast.AsyncFor, ast.While)
TRIES = (ast.Try, ast.TryStar)
# the analyser's decision nodes (tree-sitter-python names: scb-check's CYC_COMPLEXITY_NODE_TYPES at the version
# analyser.ANALYSER_VERSION) and the Python AST nodes that are those nodes; an `if` node is the elif_clause exactly
# when it is written `elif`
NODES = {
    "if_statement": ast.If,
    "elif_clause": ast.If,
    "for_statement": (ast.For, ast.AsyncFor),
    "while_statement": ast.While,
    "except_clause": ast.ExceptHandler,
    "assert_statement": ast.Assert,
    "boolean_operator": ast.BoolOp,
    "conditional_expression": ast.IfExp,
    "list_comprehension": ast.ListComp,
    "set_comprehension": ast.SetComp,
    "dictionary_comprehension": ast.DictComp,
    "generator_expression": ast.GeneratorExp,
    "if_clause": ast.comprehension,
}
# the decision nodes as AST classes; an if_clause is no node of its own: it is counted with its comprehension
DECISIONS = tuple({c for v in NODES.values() for c in (v if isinstance(v, tuple) else (v,))} - {ast.comprehension})
# Python's rule: a class pattern C(p) of these builtins matches the subject itself against p
SELF_MATCH = {"bool", "bytearray", "bytes", "dict", "float", "frozenset", "int", "list", "set", "str", "tuple"}


def start(s: ast.stmt) -> tuple[int, int]:
    """Where statement s starts in the text: its first decorator, if any."""
    decs = getattr(s, "decorator_list", None)
    return (decs[0].lineno, decs[0].col_offset) if decs else (s.lineno, s.col_offset)


def _defs(tree: ast.Module) -> dict[tuple[str, int], ast.FunctionDef | ast.AsyncFunctionDef]:
    """(qualname: classes and defs dotted, as the analyser names functions; def line) -> def, at any depth."""
    out = {}

    def walk(n: ast.AST, scope: tuple[str, ...]) -> None:
        for c in ast.iter_child_nodes(n):
            inner = (*scope, c.name) if isinstance(c, DEFS) else scope
            if isinstance(c, FUNCS):
                out[(".".join(inner), c.lineno)] = c
            walk(c, inner)

    walk(tree, ())
    return out


# ---------- statement structure ----------


def _owned(s: ast.stmt) -> list[list[ast.stmt]]:
    """The statement lists statement s owns directly (none for a def or class)."""
    if isinstance(s, DEFS):
        return []
    return (
        [b for f in ("body", "orelse", "finalbody") if isinstance(b := getattr(s, f, None), list) and b]
        + [h.body for h in getattr(s, "handlers", [])]
        + [c.body for c in getattr(s, "cases", [])]
    )


def _stmt_lists(t: ast.AST) -> list[list[ast.stmt]]:
    """Every statement list in t, nested scopes included."""
    return [
        b
        for n in ast.walk(t)
        for f in ("body", "orelse", "finalbody")
        if isinstance(b := getattr(n, f, None), list) and b
    ]


def blocks(scope: ast.AST) -> list[list[ast.stmt]]:
    """The statement lists of scope's own statements."""
    todo, out = [scope.body], []
    while todo:
        out.append(body := todo.pop())
        todo += [b for s in body for b in _owned(s)]
    return out


class Around(NamedTuple):
    """A statement around a statement list: the statement that owns the list, whether the list is that statement's
    body, and the statement list that holds the statement."""

    statement: ast.stmt
    is_body: bool
    block: list[ast.stmt]


def frame(scope: ast.AST) -> dict[int, Around]:
    """id(statement list) of scope's own statements -> the statement around it."""
    return {
        id(b): Around(s, b is getattr(s, "body", None), body) for body in blocks(scope) for s in body for b in _owned(s)
    }


def climb(block: list[ast.stmt], owner: dict[int, Around]) -> list[Around]:
    """The statements around block, innermost first (frame's entries)."""
    out = []
    while (around := owner.get(id(block))) is not None:
        out.append(around)
        block = around.block
    return out


def breaks(body: list[ast.stmt]) -> list[ast.stmt]:
    """The break/continue statements of body that target the loop owning body."""
    todo, out = list(body), []
    while todo:
        s = todo.pop()
        if isinstance(s, ast.Break | ast.Continue):
            out.append(s)
        else:  # a nested loop's own body is its own; its else clause runs in this one
            todo += s.orelse if isinstance(s, LOOPS) else [x for b in _owned(s) for x in b]
    return out


# ---------- the normal form of a function whose nodes carry their origin ----------


def _set_origin(tree: ast.AST, a: tuple[int, int]) -> None:
    """Gives the counted nodes of tree that the chain expansion created (they have no origin) the origin a; copied
    nodes keep theirs."""
    for n in ast.walk(tree):
        if isinstance(n, KINDS) and not hasattr(n, "_origin"):
            n._origin = a


def _without_origins(x: ast.AST) -> ast.AST:
    """A copy of x without origins: a table entry is counted where the arm that holds it stands, not where the table
    is built."""
    x = copy.deepcopy(x)
    for n in ast.walk(x):
        n.__dict__.pop("_origin", None)
    return x


def _replace(parent: ast.AST, field_: str, old: ast.AST, new: ast.AST) -> None:
    v = getattr(parent, field_)
    if isinstance(v, list):
        v[next(i for i, x in enumerate(v) if x is old)] = new
    else:
        setattr(parent, field_, new)


def bound(node: ast.AST) -> list[str]:
    """The names node binds or declares other than through an ast.Name."""
    match node:
        case ast.arg(arg=a):
            return [a]
        case ast.FunctionDef(name=n) | ast.AsyncFunctionDef(name=n) | ast.ClassDef(name=n):
            return [n]
        case ast.alias(name=n, asname=a):
            return [a or n.split(".")[0]]
        case ast.ExceptHandler(name=str(n)) | ast.MatchAs(name=str(n)) | ast.MatchStar(name=str(n)):
            return [n]
        case ast.MatchMapping(rest=str(n)):
            return [n]
        case ast.Global(names=ns) | ast.Nonlocal(names=ns):
            return list(ns)
        case ast.TypeVar(name=n) | ast.ParamSpec(name=n) | ast.TypeVarTuple(name=n):
            return [n]
    return []


class Occurrence(NamedTuple):
    """One occurrence of a name in a scope: the node that names it, whether it stands in a nested scope, the node's
    parent and the field of the parent that holds it, and whether it stands in an f-string."""

    node: ast.AST
    nested: bool
    parent: ast.AST | None
    parent_field: str | None
    fstring: bool


def occurrences(scope: ast.AST) -> dict[str, list[Occurrence]]:
    """Every occurrence of every name in scope's subtree (its body; a function's own parameters, decorators,
    annotations and type parameters as nested)."""
    out: dict[str, list[Occurrence]] = defaultdict(list)

    def visit(node: ast.AST, nested: bool, fstring: bool, parent: ast.AST | None, field_: str | None) -> None:
        for n in ([node.id] if isinstance(node, ast.Name) else []) + bound(node):
            out[n].append(Occurrence(node, nested, parent, field_, fstring))
        inner = nested or (isinstance(node, SCOPES) and node is not scope)
        fstring = fstring or isinstance(node, ast.JoinedStr)
        for name, value in ast.iter_fields(node):
            for i, child in enumerate(value if isinstance(value, list) else [value]):
                if not isinstance(child, ast.AST):
                    continue
                if isinstance(node, COMPS) and name == "generators" and i == 0:
                    visit(child.target, inner, fstring, child, "target")  # the first iterable: the enclosing scope's
                    visit(child.iter, nested, fstring, child, "iter")
                    for c in child.ifs:
                        visit(c, inner, fstring, child, "ifs")
                else:
                    visit(child, inner, fstring, node, name)

    for s in scope.body:
        visit(s, False, False, scope, "body")
    for child in (scope.args, *scope.decorator_list, scope.returns, *scope.type_params):
        if child is not None:
            visit(child, True, False, scope, None)
    return out


def _split_tuple_assignments(t: ast.AST) -> bool:
    """Splits `a, b = E0, E1` (flat names, equal arity, no starred element, no Ei reading a target) into one
    assignment per target, each at the origin of the tuple assignment. Returns whether anything changed."""
    changed = False
    for body in _stmt_lists(t):
        for i in range(len(body) - 1, -1, -1):
            s = body[i]
            if (
                isinstance(s, ast.Assign)
                and len(s.targets) == 1
                and isinstance(tt := s.targets[0], ast.Tuple)
                and isinstance(v := s.value, ast.Tuple)
                and len(tt.elts) == len(v.elts) > 0
                and all(isinstance(x, ast.Name) for x in tt.elts)
                and not any(isinstance(x, ast.Starred) for x in v.elts)
                and not {x.id for x in tt.elts} & {n.id for e in v.elts for n in ast.walk(e) if isinstance(n, ast.Name)}
            ):
                body[i : i + 1] = [
                    ast.copy_location(ast.Assign([x], y), s) for x, y in zip(tt.elts, v.elts, strict=True)
                ]
                for a in body[i : i + len(tt.elts)]:
                    a._origin = s._origin
                changed = True
    return changed


@dataclass(frozen=True, slots=True)
class _Inlining:
    """A binding that the normal form inlines: the assignment, the statement list that holds it, and its single read
    (the name node, its parent and the field of the parent that holds it)."""

    assignment: ast.Assign
    body: list[ast.stmt]
    read: ast.AST
    parent: ast.AST
    parent_field: str


def _hits(n: ast.AST, mine: dict[int, Occurrence]) -> list[Occurrence]:
    """The occurrences of mine (by the id of their node) in n's subtree."""
    return [mine[id(x)] for x in ast.walk(n) if id(x) in mine]


def _inline_single_reads(t: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """One round of the normal form's inlining in t and its nested defs: each binding that is read exactly once (see
    the module docstring) is replaced by its expression at that read; the bindings inlined in one round do not
    overlap. Returns whether anything changed."""
    changed = _split_tuple_assignments(t)
    found: list[_Inlining] = []
    for scope in [t, *(n for n in ast.walk(t) if isinstance(n, FUNCS) and n is not t)]:
        occ, owner = occurrences(scope), frame(scope)
        for body in blocks(scope):
            for i, s in enumerate(body):
                if not (isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name)):
                    continue
                target = s.targets[0]
                if not all(isinstance(o.node, ast.Name) and not o.nested for o in occ[target.id]):
                    continue
                mine = {id(o.node): o for o in occ[target.id]}
                j = next((k for k in range(i + 1, len(body)) if _hits(body[k], mine)), None)
                if j is None:
                    continue
                hit = _hits(body[j], mine)
                if len(hit) != 1 or not isinstance(hit[0].node.ctx, ast.Load):
                    continue
                read = hit[0]
                if read.fstring or any(isinstance(v, ast.NamedExpr) for v in ast.walk(s.value)):
                    continue
                after = list(body[j + 1 :])  # what may run after body[j] completes, up to the scope's end
                for a, is_body, blk in climb(body, owner):
                    if isinstance(a, LOOPS):
                        after.append(a)
                    elif isinstance(a, TRIES):
                        after += [*a.handlers, *a.orelse, *a.finalbody] if is_body else a.finalbody
                    after += blk[blk.index(a) + 1 :]
                if any(o.node is not target and o.node is not read.node for r in after for o in _hits(r, mine)):
                    continue
                found.append(_Inlining(s, body, read.node, read.parent, read.parent_field))
    chosen: list[_Inlining] = []
    for f in found:
        if not any(
            any(n is f.read for n in ast.walk(c.assignment)) or any(n is c.read for n in ast.walk(f.assignment))
            for c in chosen
        ):
            chosen.append(f)
    for c in chosen:
        _replace(c.parent, c.parent_field, c.read, c.assignment.value)
        c.body.remove(c.assignment)
    return changed or bool(chosen)


def _conj(tests: list[ast.expr], op: type[ast.boolop]) -> ast.expr | None:
    """The `and`/`or` of tests; None (no test, irrefutable) when tests is empty."""
    if not tests:
        return None
    if len(tests) == 1:
        return tests[0]
    return ast.BoolOp(op(), tests)


def _call(f: str, *args: ast.expr) -> ast.Call:
    return ast.Call(ast.Name(f, ast.Load()), list(args), [])


def pattern(p: ast.pattern, s: ast.expr) -> tuple[ast.expr | None, list[tuple[str, ast.expr]]]:
    """The if-test equivalent to `case p` on subject s (None when p is irrefutable) and its captures (name,
    expression)."""
    match p:
        case ast.MatchValue(value=v):
            return ast.Compare(s, [ast.Eq()], [v]), []
        case ast.MatchSingleton(value=v):
            return ast.Compare(s, [ast.Is()], [ast.Constant(v)]), []
        case ast.MatchAs(pattern=None, name=n):
            return None, [(n, s)] if n else []
        case ast.MatchAs(pattern=q, name=n):
            t, b = pattern(q, s)
            return t, b + [(n, s)]
        case ast.MatchOr(patterns=ps):
            alts = [pattern(q, s) for q in ps]
            _, captures = alts[0]  # every alternative binds the same names
            if any(t is None for t, _ in alts):
                return None, captures
            return _conj([t for t, _ in alts], ast.Or), captures
        case ast.MatchSequence(patterns=ps):
            star = next((i for i, q in enumerate(ps) if isinstance(q, ast.MatchStar)), None)
            k = len(ps)
            tests = [
                _call("isinstance", s, ast.Name("Sequence", ast.Load())),
                ast.Compare(
                    _call("len", s),
                    [ast.GtE() if star is not None else ast.Eq()],
                    [ast.Constant(k - (star is not None))],
                ),
            ]
            binds = []
            for i, q in enumerate(ps):
                if i == star:
                    if q.name:
                        hi = None if i == k - 1 else ast.Constant(i - k + 1)
                        binds.append((q.name, ast.Subscript(s, ast.Slice(ast.Constant(i), hi), ast.Load())))
                    continue
                t, b = pattern(q, ast.Subscript(s, ast.Constant(i if star is None or i < star else i - k), ast.Load()))
                tests += [t] if t is not None else []
                binds += b
            return _conj(tests, ast.And), binds
        case ast.MatchMapping(keys=ks, patterns=ps, rest=r):
            tests, binds = [_call("isinstance", s, ast.Name("Mapping", ast.Load()))], []
            for key_, q in zip(ks, ps, strict=True):
                t, b = pattern(q, ast.Subscript(s, key_, ast.Load()))
                tests += [ast.Compare(key_, [ast.In()], [s])] + ([t] if t is not None else [])
                binds += b
            return _conj(tests, ast.And), binds + ([(r, _call("dict", s))] if r else [])
        case ast.MatchClass(cls=c, patterns=ps, kwd_attrs=ka, kwd_patterns=kp):
            tests, binds = [_call("isinstance", s, c)], []
            whole = isinstance(c, ast.Name) and c.id in SELF_MATCH and len(ps) == 1
            subs = [
                (
                    q,
                    s
                    if whole
                    else _call(
                        "getattr",
                        s,
                        ast.Subscript(ast.Attribute(c, "__match_args__", ast.Load()), ast.Constant(i), ast.Load()),
                    ),
                )
                for i, q in enumerate(ps)
            ] + [(q, ast.Attribute(s, a, ast.Load())) for a, q in zip(ka, kp, strict=True)]
            for q, e in subs:
                t, b = pattern(q, e)
                tests += [t] if t is not None else []
                binds += b
            return _conj(tests, ast.And), binds
    raise ValueError(f"pattern: {ast.dump(p)}")


def _literal(v: ast.expr) -> bool:
    """A literal table: a dict with constant keys (no `**`), or a list or tuple without a starred entry."""
    return (isinstance(v, ast.Dict) and all(isinstance(k, ast.Constant) for k in v.keys)) or (
        isinstance(v, (ast.List, ast.Tuple)) and not any(isinstance(e, ast.Starred) for e in v.elts)
    )


def _chain(arms: list[tuple[ast.expr | None, list[ast.stmt], tuple[int, int]]]) -> list[ast.stmt]:
    """arms (test, body, origin) as `if … elif …`, with a last arm that has no test as `else`; each If stands at the
    origin of its arm. K arms ending in one without a test therefore cost K − 1 decisions."""
    out: list[ast.stmt] = []
    for t, body, a in reversed(arms):
        if t is None and not out:
            out = body
        else:
            out = [ast.If(t, body, out)]
            out[0]._origin = a
    return out


class _Captures(ast.NodeTransformer):
    """Replaces each name that a pattern captures by a copy of the expression captured."""

    def __init__(self, captured: dict[str, ast.expr]) -> None:
        self.captured = captured

    def visit_Name(self, node: ast.Name) -> ast.expr:
        return copy.deepcopy(self.captured[node.id]) if node.id in self.captured else node


class _ChainExpansion:
    """The chain expansion of the normal form, for the functions of one module: each `match`, and each table call
    `T[e](args)` of a literal table T (written inline, or a module-level name bound exactly once in the file, to a
    literal) in a statement that owns no statement list, outside nested scopes, becomes an if/elif chain. Any other
    call through a subscript is left as it is (dynamic dispatch). function_lines holds the def lines of the file's
    functions, as the analyser reports them. The module is never changed (normal_form expands a copy of a
    function), so its names are read only when a table or a fresh name is first asked for."""

    def __init__(self, module: ast.Module, function_lines: Set[int]) -> None:
        self.module, self.function_lines = module, function_lines
        self.fresh = 0

    @functools.cached_property
    def _names(self) -> tuple[Counter[str], set[str]]:
        """(name -> the number of nodes of the module that bind it, every name of the module)."""
        names, stores, taken = [], [], set()
        for n in ast.walk(self.module):
            names += bound(n)
            if isinstance(n, ast.Name):
                taken.add(n.id)
                stores += [n.id] * (not isinstance(n.ctx, ast.Load))
        return Counter(names + stores), taken | set(names)

    @functools.cached_property
    def tables(self) -> dict[str, ast.expr]:
        """The literal tables of the module: name -> literal, for each module-level name bound exactly once in the
        file, to a literal."""
        literals = [
            s
            for s in self.module.body
            if isinstance(s, ast.Assign)
            and len(s.targets) == 1
            and isinstance(s.targets[0], ast.Name)
            and _literal(s.value)
        ]
        if not literals:
            return {}
        binds, _ = self._names
        return {s.targets[0].id: s.value for s in literals if binds[s.targets[0].id] == 1}

    @functools.cached_property
    def taken(self) -> set[str]:
        """Every name of the module; bind adds the names it creates."""
        _, taken = self._names
        return taken

    def entries(self, t: ast.expr) -> list[tuple[ast.expr, ast.expr]] | None:
        """(key, function) entries of a literal table expression, a later duplicate key winning; None if t is none."""
        if isinstance(t, ast.Name):
            v = self.tables.get(t.id)
        elif _literal(t):
            v = t
        else:
            return None
        if v is None:
            return None
        if isinstance(v, ast.Dict):
            return list({k.value: (k, f) for k, f in zip(v.keys, v.values, strict=True)}.values())
        return [(ast.Constant(i), f) for i, f in enumerate(v.elts)]

    def bind(self, e: ast.expr, a: tuple[int, int]) -> tuple[list[ast.stmt], ast.expr]:
        """A name for e: e itself when it is a name, otherwise a fresh name bound before the chain at origin a (e is
        evaluated once, as the author of an if/elif chain would bind the subject)."""
        if isinstance(e, ast.Name):
            return [], e
        while (n := f"_subject{self.fresh}") in self.taken:
            self.fresh += 1
        self.taken.add(n)
        pre = ast.Assign([ast.Name(n, ast.Store())], e)
        _set_origin(pre, a)
        return [pre], ast.Name(n, ast.Load())

    def match(self, m: ast.Match) -> list[ast.stmt]:
        pre, s = self.bind(m.subject, m._origin)
        arms = []
        for c in m.cases:
            t, b = pattern(c.pattern, copy.deepcopy(s))
            if c.guard is not None:
                guard = _Captures(dict(b)).visit(copy.deepcopy(c.guard))
                t = _conj([x for x in (t, guard) if x is not None], ast.And)
            caps = [ast.Assign([ast.Name(n, ast.Store())], copy.deepcopy(e)) for n, e in b]
            for x in [*caps, t] if t is not None else caps:
                _set_origin(x, c.pattern._origin)
            arms.append((t, caps + c.body, c.pattern._origin))
        return pre + _chain(arms)

    def table_call(self, s: ast.stmt) -> list[ast.stmt] | None:
        """The chain for the first table call of s outside nested scopes (breadth-first), if there is one."""
        todo, found = [s], None
        while todo and found is None:
            p = todo.pop(0)
            for f, v in ast.iter_fields(p):
                for i, c in enumerate(v) if isinstance(v, list) else [(None, v)]:
                    if not isinstance(c, ast.AST) or isinstance(c, SCOPES):
                        continue
                    if (
                        isinstance(c, ast.Call)
                        and isinstance(c.func, ast.Subscript)
                        and self.entries(c.func.value) is not None
                    ):
                        found = p, f, i, c
                        break
                    todo.append(c)
                if found is not None:
                    break
        if found is None:
            return None
        p, field_, i, c = found
        pre, e = self.bind(c.func.slice, s._origin)
        entries = self.entries(c.func.value)
        arms = []
        for j, (k, f) in enumerate(entries):
            new = ast.Call(_without_origins(f), c.args, c.keywords)
            _replace(p, field_, c if i is None else getattr(p, field_)[i], new)
            c = new
            body = copy.deepcopy(s)
            _set_origin(body, s._origin)
            test = ast.Compare(copy.deepcopy(e), [ast.Eq()], [_without_origins(k)])
            _set_origin(test, s._origin)
            arms.append((None if j == len(entries) - 1 else test, [body], s._origin))
        return pre + _chain(arms)

    def step(self, t: ast.AST) -> bool:
        """Expands the first `match` or table call of t, if there is one, and returns whether it did. Only one per
        call: a chain holds the statements of the arms it replaces, so the statement lists read before an expansion
        are out of date after it (normal_form repeats the step until nothing changes)."""
        for body in _stmt_lists(t):
            for i, s in enumerate(body):
                if isinstance(s, ast.Match):
                    new = self.match(s)
                elif isinstance(s, DEFS) or _owned(s):
                    continue
                else:
                    new = self.table_call(s)
                if new is not None:
                    body[i : i + 1] = new
                    return True
        return False


def decisions(n: ast.AST) -> int:
    """The number of decisions the analyser counts for node n: one per DECISIONS node, one per operator of a boolean
    operation (tree-sitter's binary nodes), one per `if` clause of a comprehension. For the def of a nested function
    that normal_form reduced to its def statement, the decisions of that function are added (_nested_decisions): the
    analyser counts a nested function's decisions in its parent as well."""
    d = (len(n.values) - 1 if isinstance(n, ast.BoolOp) else 1) if isinstance(n, DECISIONS) else 0
    return d + sum(len(g.ifs) for g in getattr(n, "generators", ())) + n.__dict__.get("_nested_decisions", 0)


def _signature_decisions(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> int:
    """The decisions in fn's own defaults and annotations. They count in fn's complexity (the analyser reads the def
    as a whole) and not in its size (they run where fn is defined)."""
    a = fn.args
    parts = (
        *a.defaults,
        *(k for k in a.kw_defaults if k is not None),
        fn.returns,
        *(p.annotation for p in ast.walk(a) if isinstance(p, ast.arg)),
    )
    return sum(decisions(x) for part in parts if part is not None for x in ast.walk(part))


def normal_form(fn: ast.FunctionDef | ast.AsyncFunctionDef, expansion: _ChainExpansion) -> list[ast.AST]:
    """The counted nodes of fn's normal form, each with `_origin`, its position in the program text (the nodes of fn
    must carry their origin, as _mark_origins sets it). A nested def that the analyser reports as a function of its own
    (expansion.function_lines) keeps only its def statement, because its parameters and body are the nodes of that
    function; its decisions are kept on the def as `_nested_decisions`."""
    t = copy.deepcopy(fn)
    for n in [n for n in ast.walk(t) if n is not t and isinstance(n, FUNCS) and n.lineno in expansion.function_lines]:
        n._nested_decisions = sum(
            decisions(x)
            for part in (*n.body, *n.args.posonlyargs, *n.args.args, *n.args.kwonlyargs)
            for x in ast.walk(part)
        )
        n.body, n.args.posonlyargs, n.args.args, n.args.kwonlyargs = [], [], [], []
        n.args.vararg = n.args.kwarg = None
    t.decorator_list, t.returns, t.type_params = [], None, []
    a = t.args
    a.defaults, a.kw_defaults = [], [None] * len(a.kwonlyargs)
    for p in (*a.posonlyargs, *a.args, *a.kwonlyargs, *(x for x in (a.vararg, a.kwarg) if x is not None)):
        p.annotation = None
    changed = True
    while changed:  # both steps run in every round
        expanded = expansion.step(t)
        inlined = _inline_single_reads(t)
        changed = expanded or inlined
    return [n for n in ast.walk(t) if isinstance(n, KINDS)]


class Cost(NamedTuple):
    """What one function costs: its cyclomatic complexity and its size."""

    complexity: int
    size: int


def _complexity_and_size(fn: ast.FunctionDef | ast.AsyncFunctionDef, expansion: _ChainExpansion) -> Cost:
    """The cost of fn. The complexity is 1 plus the decisions of fn's normal form (`match` and literal tables as their
    if/elif chains, the decisions of nested defs included) plus those of its own defaults and annotations; the size
    is the number of nodes of the normal form."""
    ns = normal_form(fn, expansion)
    return Cost(1 + _signature_decisions(fn) + sum(map(decisions, ns)), len(ns))


# ---------- scopes and flow ----------


def _names_bound(n: ast.AST) -> list[str]:
    """Names a node binds in its scope other than through an ast.Name (no parameters, no declarations)."""
    return [] if isinstance(n, ast.arg | ast.Global | ast.Nonlocal) else bound(n)


def _own_nodes(root: ast.AST) -> list[ast.AST]:
    """root's subtree without the insides of nested scopes: a scope node with its parts evaluated where it stands
    (decorators, defaults, bases, a comprehension's first iterable), root included."""
    todo, out = [root], []
    while todo:
        out.append(n := todo.pop())
        if isinstance(n, COMPS):
            todo.append(n.generators[0].iter)
        elif isinstance(n, (*FUNCS, ast.Lambda)):
            todo += [*n.args.defaults, *(x for x in n.args.kw_defaults if x is not None)]
            todo += getattr(n, "decorator_list", [])
        elif isinstance(n, ast.ClassDef):
            todo += [*n.decorator_list, *n.bases, *n.keywords]
        else:
            todo.extend(ast.iter_child_nodes(n))
    return out


def scope_frees(s: ast.AST) -> tuple[set[str], set[str]]:
    """For a nested scope s: (its free names, those of them that a nonlocal declaration in s or in a scope nested in
    s rebinds). The free names of the scopes nested in s are included."""
    bound_, refs, glob, nl, through = set(), set(), set(), set(), set()
    if isinstance(s, (*FUNCS, ast.Lambda)):
        a = s.args
        bound_ |= {p.arg for p in (*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg) if p is not None}
        inner = s.body if isinstance(s.body, list) else [s.body]
    elif isinstance(s, ast.ClassDef):
        inner = s.body
    else:
        inner = [s.elt] if hasattr(s, "elt") else [s.key, s.value]
        for k, g in enumerate(s.generators):
            inner += [g.target, *g.ifs] + ([g.iter] if k else [])
            bound_ |= {x.id for x in ast.walk(g.target) if isinstance(x, ast.Name)}
    for r in inner:
        for n in _own_nodes(r):
            if isinstance(n, ast.Name):
                refs.add(n.id)
                if not isinstance(n.ctx, ast.Load) and not isinstance(s, COMPS):
                    bound_.add(n.id)
            elif isinstance(n, ast.Global):
                glob |= set(n.names)
            elif isinstance(n, ast.Nonlocal):
                nl |= set(n.names)
            elif isinstance(n, SCOPES):
                if isinstance(n, DEFS):
                    bound_.add(n.name)
                fr, rebinds = scope_frees(n)
                refs |= fr
                through |= rebinds
            else:
                bound_ |= set(_names_bound(n))
    return (refs - (bound_ - nl) - glob) | nl, nl | (through - (bound_ - nl) - glob)


def closures(root: ast.AST, hidden: frozenset[str] = frozenset()) -> dict[int, tuple[set[str], set[str]]]:
    """id(scope) -> (free names, names declared nonlocal) for the escaping scopes that root's own code creates: the
    scopes that lie inside no other escaping scope (the scopes nested in a scope are covered by its free names). The
    names bound by a comprehension around a scope are left out: they are that comprehension's own variables, not
    locals of the function."""
    out: dict[int, tuple[set[str], set[str]]] = {}
    for n in _own_nodes(root):
        if isinstance(n, ESCAPING):
            fr, nl = scope_frees(n)
            out[id(n)] = (fr - hidden, nl)
        elif isinstance(n, COMPS):
            own = hidden | {x.id for g in n.generators for x in ast.walk(g.target) if isinstance(x, ast.Name)}
            for part in [n.elt] if hasattr(n, "elt") else [n.key, n.value]:
                out |= closures(part, own)
            for k, g in enumerate(n.generators):
                for part in (*g.ifs, *([g.iter] if k else [])):
                    out |= closures(part, own)
    return out


def _meet(*ds: set[str] | None) -> set[str] | None:
    live = [d for d in ds if d is not None]
    return set.intersection(*live) if live else None


class Flow:
    """Definite assignment and exposed reads over the statements of a function, for the names `tracked` (its locals).
    D always denotes the set of tracked names that are definitely bound at the current point; a read is exposed when
    its name is not in D. When `at` is a dict, it records (id(block), i) -> D before block[i]."""

    def __init__(self, tracked: set[str], at: dict | None = None) -> None:
        self.tracked, self.at = tracked, at
        self.exposed: set[str] = set()
        self.jumps: list[tuple[type, set[str]]] = []  # break/continue met outside any loop being walked, with their D
        self.exits: dict[int, set[str]] = {}  # id(return/break/continue statement) -> D there

    def load(self, name: str, D: set[str]) -> None:
        if name in self.tracked and name not in D:
            self.exposed.add(name)

    def ev(self, e: ast.AST | None, D: set[str]) -> set[str]:
        """Reads of e exposed against D; D with e's walrus bindings."""
        if e is None:
            return D
        new = set()
        for n in _own_nodes(e):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load):
                self.load(n.id, D)
            elif isinstance(n, SCOPES):
                for x in scope_frees(n)[0]:
                    self.load(x, D)
                if isinstance(n, COMPS):
                    new |= {w.target.id for w in ast.walk(n) if isinstance(w, ast.NamedExpr)}
            elif isinstance(n, ast.NamedExpr):
                new.add(n.target.id)
        return D | (new & self.tracked)

    def store(self, t: ast.AST, D: set[str]) -> set[str]:
        out = set(D)
        for n in _own_nodes(t):
            if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store):
                out.add(n.id)
            elif isinstance(n, ast.Name):
                self.load(n.id, D)
                if isinstance(n.ctx, ast.Del):
                    out.discard(n.id)
            elif isinstance(n, SCOPES):
                for x in scope_frees(n)[0]:
                    self.load(x, D)
        return out

    def block(self, body: list[ast.stmt], D: set[str] | None) -> set[str] | None:
        """D after body (None: body cannot complete normally)."""
        for i, s in enumerate(body):
            if D is None:
                return None
            if self.at is not None:
                self.at[(id(body), i)] = frozenset(D)
            D = self.stmt(s, D)
        return D

    def loop(self, body: list[ast.stmt], D: set[str]) -> None:
        held, self.jumps = self.jumps, []  # its body's break/continue target it, not an outer loop
        self.block(body, D)
        self.jumps = held

    def stmt(self, s: ast.stmt, D: set[str]) -> set[str] | None:
        match s:
            case ast.Assign() | ast.Delete():
                D = self.ev(getattr(s, "value", None), D)
                for t in s.targets:
                    D = self.store(t, D)
                return D
            case ast.AugAssign():
                D = self.ev(s.value, D)
                if isinstance(s.target, ast.Name):
                    self.load(s.target.id, D)
                return self.store(s.target, D)
            case ast.AnnAssign():
                return self.store(s.target, self.ev(s.value, D)) if s.value is not None else D
            case ast.Return() | ast.Raise():
                for c in ast.iter_child_nodes(s):
                    self.ev(c, D)
                self.exits[id(s)] = set(D)
                return None
            case ast.Break() | ast.Continue():
                self.jumps.append((type(s), set(D)))  # control goes on at the loop's head or after it
                self.exits[id(s)] = set(D)
                return None
            case ast.If():
                D = self.ev(s.test, D)
                return _meet(self.block(s.body, set(D)), self.block(s.orelse, set(D)))
            case ast.While():
                D = self.ev(s.test, D)
                self.loop(s.body, set(D))
                self.block(s.orelse, set(D))
                forever = (
                    isinstance(s.test, ast.Constant)
                    and bool(s.test.value)
                    and not any(isinstance(b, ast.Break) for b in breaks(s.body))
                )
                return None if forever else D
            case ast.For() | ast.AsyncFor():
                D = self.ev(s.iter, D)
                self.loop(s.body, self.store(s.target, D))
                self.block(s.orelse, set(D))
                return D
            case ast.Try() | ast.TryStar():
                Db = self.block(s.body, set(D))
                hs = []
                for h in s.handlers:
                    self.ev(h.type, D)
                    Dh = self.block(h.body, set(D) | ({h.name} & self.tracked if h.name else set()))
                    hs.append(None if Dh is None else Dh - {h.name})
                De = self.block(s.orelse, Db) if Db is not None else None
                Df = self.block(s.finalbody, set(D))
                if Df is None:
                    return None
                out = _meet(De, *hs)
                return None if out is None else out | Df
            case ast.With() | ast.AsyncWith():
                Di = D
                for it in s.items:
                    Di = self.ev(it.context_expr, Di)
                    if it.optional_vars is not None:
                        Di = self.store(it.optional_vars, Di)
                # any __exit__ may swallow a raise out of the body, as a handler of a try body does
                return _meet(self.block(s.body, set(Di)), Di)
            case ast.Match():
                D = self.ev(s.subject, D)
                outs = []
                for c in s.cases:
                    Dc = set(D) | ({n for x in ast.walk(c.pattern) for n in bound(x)} & self.tracked)
                    outs.append(self.block(c.body, self.ev(c.guard, Dc)))
                last = s.cases[-1]
                total = isinstance(last.pattern, ast.MatchAs) and last.pattern.pattern is None and last.guard is None
                return _meet(*outs) if total else _meet(*outs, D)
            case ast.FunctionDef() | ast.AsyncFunctionDef() | ast.ClassDef():
                self.ev(s, D)
                return D | ({s.name} & self.tracked)
            case ast.Import() | ast.ImportFrom():
                return D | ({b for a in s.names for b in bound(a)} & self.tracked)
        for c in ast.iter_child_nodes(s):
            D = self.ev(c, D)
        return D

    def exposed_of(self, segments: list[tuple[str, list[ast.AST]]]) -> set[str]:
        """The tracked names read before any definite write along segments, which run in order. A segment tagged
        "seq" simply continues; "loop" is a loop entered again at its head, where a `continue` met earlier lands;
        "after" is what follows that loop, where a `break` lands. A handler runs with its name bound."""
        saved, self.exposed = self.exposed, set()
        held, self.jumps = self.jumps, []
        D: set[str] | None = set()
        for tag, seg in segments:
            if tag != "seq":
                kind = ast.Continue if tag == "loop" else ast.Break
                D = _meet(D, *(d for k, d in self.jumps if k is kind))
                self.jumps = [(k, d) for k, d in self.jumps if k is not kind]
            for x in seg:
                if D is None:
                    break
                if isinstance(x, ast.ExceptHandler):
                    self.block(x.body, set(D) | ({x.name} if x.name else set()))
                else:
                    D = self.stmt(x, D)
        out, self.exposed, self.jumps = self.exposed, saved, held
        return out


# ---------- fragments, selection and the code of an extraction ----------

EXITS = ("fall", "cont", "brk", "ret")  # how control leaves a fragment: past its end, by continue, break or return
JUMPS = {"cont": "continue", "brk": "break"}
EXIT_KIND = {ast.Return: "ret", ast.Break: "brk", ast.Continue: "cont"}


class Span(NamedTuple):
    """Where a fragment stands in the text: from (line, col), where its first statement starts (start), to
    (end_line, end_col), where its last statement ends. Spans order as their fields do."""

    line: int
    col: int
    end_line: int
    end_col: int

    @property
    def start(self) -> tuple[int, int]:
        return self.line, self.col

    @property
    def end(self) -> tuple[int, int]:
        return self.end_line, self.end_col


@dataclass(frozen=True, slots=True)
class Exit:
    """A return, break or continue statement of a fragment's own code that leaves the fragment: the statement, its
    kind ("ret", "brk" or "cont") and the names the fragment has bound there."""

    statement: ast.stmt
    kind: str
    bound: set[str]


@dataclass(eq=False)
class Fragment:
    """The fragment block[i:j] of one statement list of a function, with what the extractability check
    (FunctionFragments.extractable) established about it. r below is this fragment."""

    block: list[ast.stmt]
    i: int
    j: int
    extractable: bool = False
    ins: list[str] = field(default_factory=list)  # the inputs: parameters of the extracted function
    outs: list[str] = field(default_factory=list)  # the outputs: what the extracted function returns
    optional: list[str] = field(default_factory=list)  # the outputs r binds on some paths only (via a sentinel)
    glob: list[str] = field(default_factory=list)  # the function's `global` names that r assigns
    # each kind of exit r has ("fall", "cont", "brk", "ret") -> the kind whose exit class it belongs to
    exit_class: dict[str, str] = field(default_factory=dict)
    exits: list[Exit] = field(default_factory=list)  # r's own statements that leave it, in text order
    # (id(block), i) -> the names r has bound before block[i]
    bound: dict[tuple[int, int], frozenset[str]] = field(default_factory=dict)
    writes: set[str] = field(default_factory=set)  # the function's names that r binds
    end: set[str] | None = None  # the names r has bound where it falls through (None: it cannot fall through)
    loop: ast.stmt | None = None  # the loop that r's break/continue leave
    tail: bool = False  # falling through r continues at that loop's head
    yields: bool = False  # r yields: its extracted function is a generator and its call site delegates to it
    added_nodes: int = 0  # the nodes that r's call site and returns add to the size

    @property
    def stmts(self) -> list[ast.stmt]:
        return self.block[self.i : self.j]

    @property
    def classes(self) -> list[str]:
        """r's exit classes, in the order of EXITS: the extracted function returns the index of a class in this
        list, and the call site repeats the jump of that class."""
        return [k for k in EXITS if k in self.exit_class.values()]

    @functools.cached_property
    def span(self) -> Span:
        first, last = self.block[self.i], self.block[self.j - 1]
        return Span(*start(first), last.end_lineno, last.end_col_offset)

    def holds(self, r: Fragment) -> bool:
        """Whether r is another fragment that lies within this one."""
        return r is not self and self.span.start <= r.span.start and r.span.end <= self.span.end


@dataclass(frozen=True, slots=True)
class Names:
    """The fresh names that one extraction uses (_fresh_names). A name its call site does not need is empty."""

    function: str  # the extracted function
    exit: str  # the index of the exit class
    value: str  # the returned value
    sentinel: str  # the module-level sentinel of the optional outputs
    temporaries: dict[str, str]  # optional output -> its temporary at the call site


def _exit_statement(ctx: Fragment | None, kind: str, value: str | None, bound: set[str]) -> str:
    """The statement that leaves by an exit of kind `kind` (value: the text of a return's value), where the code
    stands in the extracted function of fragment ctx: the `return` of the index of the exit class (when ctx has
    several classes), the value (when a class of ctx returns) and each output of ctx (its name when it is bound
    here, as given by `bound`, or optional; None otherwise). Where the code stands in the original function (ctx is
    None), the statement is the jump itself."""
    if ctx is None:
        return JUMPS.get(kind) or "return" + f" {value}" * bool(value)
    cs = ctx.classes
    parts = (
        [str(cs.index(ctx.exit_class[kind]))] * (len(cs) > 1)
        + [value or "None"] * ("ret" in cs)
        + [o if o in bound or o in ctx.optional else "None" for o in ctx.outs]
    )
    return "return" + f" {', '.join(parts)}" * (parts not in ([], ["None"]))


def _call_site(c: Fragment, names: Names, ctx: Fragment | None, ind: str, step: str) -> list[str]:
    """The lines of the call site of fragment c, at indentation ind (step: one indentation level). The call site
    stands in the extracted function of fragment ctx, or in the original function when ctx is None. names holds the
    names c's extraction uses.

    The lines are: the call, with its result bound to the exit-class index (when c has several classes), the
    returned value (when a class of c returns) and c's outputs (an optional output as its temporary); then, per
    optional output, its assignment from the temporary unless the temporary is the sentinel (one test each), and
    the deletion of the temporaries; then the jump of each exit class (_exit_statement), under one test per class
    except the last. That makes (number of classes − 1) + (number of optional outputs) decisions. Falling through
    needs no jump, and neither does `continue` where c ends the body of a loop it stands in. A fragment that no
    class leaves (it raises) becomes `return h(ins)`, so that nothing after it is reachable, as in the original. A
    fragment that yields is delegated to with `yield from`."""
    cs, call = c.classes, "yield from " * c.yields + f"{names.function}({', '.join(c.ins)})"
    value = f"({call})" if c.yields else call  # the call where a statement returns it
    here = set(c.outs) - set(c.optional)  # the names bound after the call
    if ctx is not None:
        here |= ctx.bound.get((id(c.block), c.i), set()) | set(ctx.ins)
    stays = ctx is None or c.loop is not ctx.loop  # c's break/continue do not leave ctx

    def jump(k: str, value: str | None) -> str:
        return _exit_statement(None if stays and k != "ret" else ctx, k, value, here)

    if not cs:
        return [f"{ind}return {value}"]
    if cs == ["ret"]:
        return [ind + jump("ret", value)]
    slots = [names.exit] * (len(cs) > 1) + [names.value] * ("ret" in cs) + [names.temporaries.get(o, o) for o in c.outs]
    lines = [ind + f"{', '.join(slots)} = " * bool(slots) + call]
    for o in c.optional:
        temporary = names.temporaries[o]
        lines += [f"{ind}if {temporary} is not {names.sentinel}:", f"{ind}{step}{o} = {temporary}"]
    lines += [f"{ind}del {', '.join(names.temporaries[o] for o in c.optional)}"] * bool(c.optional)
    free = ["fall"] + ["cont"] * (c.tail and stays)  # the exit classes that control reaches without a jump
    last = next((k for k in cs if k in free), cs[-1])
    for k in cs:
        if k != last:
            lines += [
                f"{ind}if {names.exit} == {cs.index(k)}:",
                ind + step + jump(k, names.value if k == "ret" else None),
            ]
    return lines if last in free else [*lines, ind + jump(last, names.value if last == "ret" else None)]


class Sums(NamedTuple):
    """What select_extractions minimises, compared lexicographically. Each component is a sum over the parts (the
    function and its extracted functions): the excess complexity, the number of extracted functions, the squared
    complexities, and the nodes that the extractions add to the size."""

    excess: int = 0
    functions: int = 0
    squares: int = 0
    size: int = 0

    def plus(self, other: Sums) -> Sums:
        return Sums(
            self.excess + other.excess,
            self.functions + other.functions,
            self.squares + other.squares,
            self.size + other.size,
        )


@dataclass(frozen=True, slots=True)
class Selection:
    """An entry of the tables of select_extractions: the least sums of the parts closed so far, and the fragments
    extracted to reach them, outermost first."""

    sums: Sums
    extractions: tuple[Fragment, ...]


NOTHING_EXTRACTED = Selection(Sums(), ())


# a table of select_extractions: the decisions D that a sequence of statements adds to the open part -> the best
# selection with that D (None: no selection has it)
Table = list[Selection | None]


def select_extractions(
    body: list[ast.stmt],
    weights: dict[int, int],
    extra: int,
    outer: list[int],
    fragment: Callable[[list[ast.stmt], int, int], Fragment],
    threshold: int,
) -> list[Fragment]:
    """The selected extractions of one function, outermost first: the exact minimum, by dynamic programming, of
    (excess, number of extracted functions, sum of squared complexities, size), compared lexicographically (Sums),
    over the sets of extractable fragments of the function's statement lists in which any two fragments are nested or
    disjoint.

    A part is the function itself or one extracted function. A part with D decisions has complexity c = 1 + D and
    excess max(0, c − threshold). Among the sets of least excess, the one with the fewest extracted functions wins
    (no extraction is made for one decision where an extraction already made can hold it); then the one with the
    most even parts, that is, the least sum of c² over all parts (the same decisions spread out leave each part room
    below the threshold instead of leaving one part exactly at it); then the one of least size.

    Every component of the key is a sum over the parts, so keeping the least key per state is exact. A table is
    indexed by the number of decisions D that a sequence of statements adds to the part it stands in (the open
    part); each entry is the least (excess, extracted functions, sum of squares, size) of the parts already closed
    inside that sequence, with the fragments extracted (Selection). Closing a part with D decisions adds
    (max(0, 1 + D − threshold), 0, (1 + D)², 0).

    The analyser counts the decisions of a nested def in every function around it. `outer` lists, for each function
    that encloses this one, its decisions outside this one; closing the function's own part also adds
    (max(0, 1 + D + o − threshold), 0, (1 + D + o)², 0) for each o of outer, so a nested function is also split for
    the sake of the functions around it.

    table(block, i, j) considers two cases for block[i]: it stays in the open part (its own decisions, from
    `weights`, then its statement lists), or a fragment block[i:k] that holds a decision is extracted. An extracted
    fragment closes its own part, adds the decisions of its call site (number of exit classes − 1 + number of
    optional outputs) to the open part and the nodes of its call site and returns (Fragment.added_nodes) to the
    size. Between equal keys the earlier candidate is kept: not extracting before extracting, and a shorter fragment
    before a longer one.

    weights maps id(statement) to the decisions the statement holds outside its statement lists; extra is the number
    of decisions of the function outside its statements. The cost is O(m²(mD + D²)) per list of m statements, where
    D is the number of decisions of the function."""
    memo: dict[tuple[int, int, int, bool], Table] = {}
    totals: dict[int, int] = {}

    def closed(t: Table, around: tuple[int, ...] = (0,)) -> Selection:
        """The best way to close the part whose open table is t, the part's own contribution included; between equal
        sums, the one with the fewest decisions in the part."""
        ways = [
            Selection(
                best.sums.plus(
                    Sums(
                        excess=sum(max(0, 1 + d + o - threshold) for o in around),
                        squares=sum((1 + d + o) ** 2 for o in around),
                    )
                ),
                best.extractions,
            )
            for d, best in enumerate(t)
            if best is not None
        ]
        return min(ways, key=attrgetter("sums"))

    def decisions_in(s: ast.stmt) -> int:
        if id(s) not in totals:
            totals[id(s)] = weights.get(id(s), 0) + sum(decisions_in(x) for b in _owned(s) for x in b)
        return totals[id(s)]

    def only(d: int, selection: Selection = NOTHING_EXTRACTED) -> Table:
        """The table whose one entry is selection, with d decisions in the open part."""
        return [None] * d + [selection]

    def join(a: Table, b: Table) -> Table:
        """The table of a sequence followed by another one, from their tables."""
        t: Table = [None] * (len(a) + len(b) - 1)
        for d1, best1 in enumerate(a):
            if best1 is not None:
                for d, best2 in enumerate(b, d1):
                    if best2 is not None:
                        sums = best1.sums.plus(best2.sums)
                        if t[d] is None or sums < t[d].sums:
                            t[d] = Selection(sums, best1.extractions + best2.extractions)
        return t

    def table(block: list[ast.stmt], i: int, j: int, part: bool = False) -> Table:
        """The table of block[i:j] in the open part. part: block[i:j] is the whole body of a part, so it is not
        itself a fragment to extract from that part."""
        if i == j:
            return only(0)
        if (id(block), i, j, part) not in memo:
            t = only(weights.get(id(block[i]), 0))
            for b in _owned(block[i]):
                t = join(t, table(b, 0, len(b)))
            t = join(t, table(block, i + 1, j))
            for k in range(i + 1, j + 1 - part):
                if any(decisions_in(s) for s in block[i:k]) and (r := fragment(block, i, k)).extractable:
                    inner = closed(table(block, i, k, True))
                    extracted = Selection(
                        inner.sums.plus(Sums(functions=1, size=r.added_nodes)), (r, *inner.extractions)
                    )
                    call_decisions = max(0, len(r.classes) - 1) + len(r.optional)
                    u = join(only(call_decisions, extracted), table(block, k, j))
                    t = [
                        a if b is None or (a is not None and a.sums <= b.sums) else b
                        for a, b in itertools.zip_longest(t, u)
                    ]
            memo[(id(block), i, j, part)] = t
        return memo[(id(block), i, j, part)]

    return list(closed(join(only(extra), table(body, 0, len(body), True)), (0, *outer)).extractions)


class Edit(NamedTuple):
    """A line edit of a text: lines first..last are replaced by `lines`; last = first − 1 inserts before line
    first."""

    first: int
    last: int
    lines: tuple[str, ...]


def _edit_order(e: Edit) -> tuple[int, bool]:
    """Edits order by their first line and, at one line, the inserts before the replacements."""
    return e.first, e.last >= e.first


def _edited(text: str, edits: list[Edit]) -> str:
    """text with the line edits applied, from the bottom up."""
    ls = text.split("\n")
    for e in sorted(edits, key=_edit_order, reverse=True):
        ls[e.first - 1 : e.last] = list(e.lines)
    return "\n".join(ls)


@functools.cache
def _counted(text: str) -> int:
    """The number of counted nodes of text, parsed once per text (the call site and returns of a fragment are one
    of a few texts)."""
    return sum(isinstance(n, KINDS) for n in ast.walk(ast.parse(text)))


def _mark_origins(tree: ast.AST) -> None:
    """Sets on each counted node of tree its origin: its position (line, column) in the text."""
    for n in ast.walk(tree):
        if isinstance(n, KINDS):
            n._origin = (n.lineno, n.col_offset)


def _tree(text: str) -> ast.Module:
    """text parsed, with the origin set on each counted node."""
    tree = ast.parse(text)
    _mark_origins(tree)
    return tree


def _excess(costs: Iterable[Cost], threshold: int) -> int:
    """The excess complexity of functions with the given costs: the sum of their complexity above the threshold."""
    return sum(max(0, c.complexity - threshold) for c in costs)


# what a function's cost depends on (the key built in _function_costs) -> its cost
_FUNCTION_COSTS: dict[tuple[str, tuple[bool, ...], tuple[tuple[str, str], ...]], Cost] = {}


def _function_costs(text: str, first: int, last: int) -> list[Cost]:
    """The cost of each of the analyser's functions of text whose def stands on lines first..last (the normal form of
    a function depends on its own file only). A function is costed once per value of what its cost depends on: its
    def as a tree (positions aside), which of its nested defs the analyser reports as functions, and the file's
    literal tables (for the chain expansion; the names the expansion creates are fresh in the file whatever else the
    file holds, and no count depends on which names they are). A candidate text therefore costs only the functions
    it changed."""
    tree = ast.parse(text)
    expansion = _ChainExpansion(tree, analyser.starts(text))
    tables = tuple(sorted((k, ast.dump(v)) for k, v in expansion.tables.items()))
    costs = []
    for top in tree.body:
        if start(top)[0] > last or top.end_lineno < first:
            continue
        for fn in ast.walk(top):
            if isinstance(fn, FUNCS) and first <= fn.lineno <= last and fn.lineno in expansion.function_lines:
                nested = tuple(n.lineno in expansion.function_lines for n in ast.walk(fn) if isinstance(n, FUNCS))
                key = ast.dump(fn), nested, tables
                if key not in _FUNCTION_COSTS:
                    _mark_origins(fn)
                    _FUNCTION_COSTS[key] = _complexity_and_size(fn, expansion)
                costs.append(_FUNCTION_COSTS[key])
    return costs


class ExcessAndSize(NamedTuple):
    """The excess complexity and the size of some functions."""

    excess: int
    size: int


# digest of an emitted text, of the lines read in it and of the threshold -> their excess and size
_EXCESS_AND_SIZE: dict[bytes, ExcessAndSize] = {}


def _fresh_names(
    text: str, base: str, extractions: list[Fragment], taken: set[str], texts: tuple[str, ...]
) -> dict[Fragment, Names]:
    """Fresh names in text for each extraction: the name of its extracted function (_function_name; texts: the
    texts whose words it avoids) and, where its call site needs them, the names of the exit-class index, of the
    returned value, of the sentinel (a module-level name, so it is no word of texts either) and of the temporary
    of each optional output. The names are added to taken."""
    names = {}
    for r in extractions:
        several = len(r.classes) > 1
        names[r] = Names(
            _function_name(text, base, r.outs, taken, texts),
            _fresh(text, "exit", taken) if several else "",
            _fresh(text, "value", taken) if several and "ret" in r.classes else "",
            _fresh(text, "unbound", taken, texts) if r.optional else "",
            {o: _fresh(text, o, taken) for o in r.optional},
        )
    return names


def _excess_and_size_after(p: Program, u: analyser.Function, extractions: list[Fragment]) -> ExcessAndSize:
    """The excess and size of what the given extractions of function u change in u's file: the extracted functions
    and the top-level statement that holds u. Both are computed on the emitted text itself, so everything the
    emission changes is counted: what the normal form inlines across a call site, a def that an extraction moves to
    the top level of its extracted function, and the decisions of a nested function counted in its parent. The name
    of an extracted function enters neither number."""
    text, top = p.files[u.path], p.top_level(u)
    names = _fresh_names(text, u.qualname, extractions, set(), ())
    new = _edited(text, _extraction_edits(text, extractions, names, top, p.fn(u)))
    first, last = start(top)[0], top.end_lineno + new.count("\n") - text.count("\n")
    digest = hashlib.sha256(f"{p.threshold} {first} {last}\0{new}".encode()).digest()
    if digest not in _EXCESS_AND_SIZE:
        costs = _function_costs(new, first, last)
        _EXCESS_AND_SIZE[digest] = ExcessAndSize(_excess(costs, p.threshold), sum(c.size for c in costs))
    return _EXCESS_AND_SIZE[digest]


@dataclass(frozen=True)
class Transformation:
    """One transformation. For an Extract Function refactoring, kind is "outline": the fragment at `lines` of the
    function with qualname `unit` is extracted, and `helper` is the name of the extracted function. For a local
    syntax transformation, kind is "notation": `lines` of the function `unit` are changed by the rule `rule`
    (reval.core.syntax). The kind and rule strings and the field names are part of recorded data."""

    kind: str
    path: str
    unit: str
    lines: tuple[int, int]
    helper: str | None = None
    rule: str | None = None


# what names a transformation among those selected in one round: its kind, path, function and lines
TransformationKey = tuple[str, str, str, tuple[int, int]]


def _key(m: Transformation) -> TransformationKey:
    return m.kind, m.path, m.unit, m.lines


def _length(m: Transformation) -> int:
    """The number of lines of m's fragment, less one: the extractions of a round are tried shortest first."""
    first, last = m.lines
    return last - first


@dataclass(slots=True)
class Plan:
    """The extractions selected for one function in one round: the function, its def and its fragments."""

    function: analyser.Function
    fn: ast.FunctionDef | ast.AsyncFunctionDef
    extractions: list[Fragment]


def _inside_extraction(u: analyser.Function, plan: Plan) -> bool:
    """Whether function u lies inside a fragment that plan extracts from a function around u: u then moves with that
    fragment."""
    q = plan.function
    return (
        q.path == u.path
        and q.start < u.start <= q.end
        and any(r.span.line <= u.start <= r.span.end_line for r in plan.extractions)
    )


SymbolTables = list[tuple[symtable.SymbolTable, symtable.SymbolTable | None]]


def _tables(t: symtable.SymbolTable, parent: symtable.SymbolTable | None = None) -> SymbolTables:
    """(table, parent table) of t and every table nested in it."""
    return [(t, parent)] + [x for c in t.get_children() for x in _tables(c, t)]


def _parameters(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> set[str]:
    """The names of fn's parameters."""
    a = fn.args
    return {p.arg for p in (*a.posonlyargs, *a.args, a.vararg, *a.kwonlyargs, a.kwarg) if p is not None}


def _stored(nodes: list[ast.AST]) -> set[str]:
    """The names that nodes (the own nodes of one scope) bind."""
    out = set()
    for n in nodes:
        if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load):
            out.add(n.id)
        elif isinstance(n, COMPS):
            out |= {w.target.id for w in ast.walk(n) if isinstance(w, ast.NamedExpr)}
        elif isinstance(n, DEFS):
            out.add(n.name)
        elif not isinstance(n, ast.Lambda):
            out |= set(_names_bound(n))
    return out


@dataclass(frozen=True, slots=True)
class _Owner:
    """What Program.fixed needs to know about a function g, some of whose variables a nested function reads."""

    bound_before: dict[tuple[int, int], frozenset[str]]  # (id(block), i) -> definitely bound before block[i]
    bindings: dict[str, list[ast.AST]]  # name -> the nodes of g's own code that bind it
    rebound: set[str]  # the names that a scope nested in g declares nonlocal or assigns as free variables
    position: dict[int, tuple[list[ast.stmt], int]]  # id(statement of g's own) -> (its statement list, its index)
    frame: dict[int, Around]  # frame(g)


class Program:
    """A program analysed for one round of extractions under one threshold: per file its tree (each counted node with
    its origin), its symbol tables and its chain expansion; the analyser's functions; and the extractions selected
    in the round. frozen holds the functions, as (path, qualname), that no transformation may extract from."""

    def __init__(self, files: dict[str, str], frozen: frozenset[tuple[str, str]], threshold: int) -> None:
        self.files, self.frozen, self.threshold = files, frozen, threshold
        self.trees = {f: _tree(t) for f, t in files.items()}
        self.analysis = analyser.analyse(files)
        self.functions = self.analysis.functions
        self.defs = {f: _defs(t) for f, t in self.trees.items()}
        function_lines: dict[str, set[int]] = defaultdict(set)
        for u in self.functions:
            function_lines[u.path].add(u.start)
        self.expansions = {f: _ChainExpansion(t, function_lines[f]) for f, t in self.trees.items()}
        self.owners: dict[int, _Owner] = {}  # id(def) -> what owner() computed for it
        self.analysed: dict[analyser.Function, FunctionFragments] = {}  # what fragments() computed

    @functools.cached_property
    def tables(self) -> dict[str, SymbolTables]:
        return {f: _tables(symtable.symtable(t, f, "exec")) for f, t in self.files.items()}

    @functools.cached_property
    def ftable(self) -> dict[tuple[str, str, int], tuple[symtable.SymbolTable, symtable.SymbolTable | None]]:
        """(file, name, def line) -> (the function's symbol table, its parent's)."""
        return {
            (f, t.get_name(), t.get_lineno()): (t, p)
            for f, ts in self.tables.items()
            for t, p in ts
            if t.get_type() == "function"
        }

    @functools.cached_property
    def holders(self) -> dict[int, ast.AST]:
        """id(def or class) -> the def or class holding it, over every file (none for a top-level one)."""
        out: dict[int, ast.AST] = {}
        todo: list[tuple[ast.AST, ast.AST | None]] = [(t, None) for t in self.trees.values()]
        while todo:
            n, scope = todo.pop()
            for c in ast.iter_child_nodes(n):
                if isinstance(c, DEFS):
                    if scope is not None:
                        out[id(c)] = scope
                    todo.append((c, c))
                else:
                    todo.append((c, scope))
        return out

    def owner(self, path: str, g: ast.FunctionDef | ast.AsyncFunctionDef) -> _Owner:
        """What `fixed` needs to know about function g, some of whose variables a nested function reads: what is
        definitely bound before each of g's own statements; the nodes of g's own code that bind each name; the names
        that a scope nested in g declares nonlocal or assigns as free variables; the position (statement list,
        index) of each of g's own statements; and g's frame (see frame)."""
        if id(g) in self.owners:
            return self.owners[id(g)]
        table, _ = self.ftable[(path, g.name, g.lineno)]
        flow = Flow({s.get_name() for s in table.get_symbols() if s.is_local()}, {})
        flow.block(g.body, _parameters(g))
        bindings: dict[str, list[ast.AST]] = defaultdict(list)
        for s in g.body:
            for n in _own_nodes(s):
                if isinstance(n, ast.Name):
                    if not isinstance(n.ctx, ast.Load):
                        bindings[n.id].append(n)
                elif isinstance(n, COMPS):
                    for w in ast.walk(n):
                        if isinstance(w, ast.NamedExpr):
                            bindings[w.target.id].append(w.target)
                else:
                    for x in _names_bound(n):
                        bindings[x].append(n)
        _, *nested = _tables(table)  # the scopes nested in g
        rebound = {
            s.get_name()
            for t, _ in nested
            for s in t.get_symbols()
            if s.is_nonlocal() or (s.is_free() and s.is_assigned())
        }
        self.owners[id(g)] = out = _Owner(
            flow.at, bindings, rebound, {id(s): (b, i) for b in blocks(g) for i, s in enumerate(b)}, frame(g)
        )
        return out

    def fixed(self, path: str, fn: ast.FunctionDef | ast.AsyncFunctionDef, frees: set[str]) -> set[str]:
        """The free variables of function fn, among frees, that can be passed by value. Let g be the nearest function
        around fn in which the variable v is a local (classes in between are skipped), and d the def or class of g's
        own code that holds fn. v qualifies when it is bound and never bound again once d has run: no scope declares
        v nonlocal; each binding of v in g's own code either ends before d and stands in no loop that holds d, or is
        d itself (an undecorated def in no loop of g); and v is definitely bound before d where d does not bind it.
        A closure of fn over g's cell exists only after d has run, so every read of v while a fragment of fn runs
        gives the value v had at the fragment's start."""
        above, out = [fn], set()
        while (g := self.holders.get(id(above[-1]))) is not None:
            above.append(g)
        for v in frees:
            for d, g in itertools.pairwise(above):
                if not isinstance(g, FUNCS):
                    continue
                table, _ = self.ftable[(path, g.name, g.lineno)]
                if v in table.get_identifiers() and table.lookup(v).is_local():
                    if self._bound_once_before(path, g, d, v):
                        out.add(v)
                    break
                if v not in table.get_identifiers() or not table.lookup(v).is_free():
                    break
        return out

    def _bound_once_before(self, path: str, g: ast.FunctionDef | ast.AsyncFunctionDef, d: ast.AST, v: str) -> bool:
        """Whether the local v of function g is bound and never bound again once d, a def or class of g's own code,
        has run (the condition of `fixed`)."""
        owner = self.owner(path, g)
        block, i = owner.position[id(d)]
        loops = [a.statement for a in climb(block, owner.frame) if isinstance(a.statement, LOOPS)]
        own = isinstance(d, FUNCS) and not d.decorator_list and not loops
        return (
            v not in owner.rebound
            and all(
                (n is d and own)
                or (
                    (n.end_lineno, n.end_col_offset) <= (d.lineno, d.col_offset)
                    and not any((lp.lineno, lp.col_offset) <= (n.lineno, n.col_offset) for lp in loops)
                )
                for n in owner.bindings.get(v, ())
            )
            and ((own and d.name == v) or v in owner.bound_before.get((id(block), i), ()))
        )

    def fn(self, u: analyser.Function) -> ast.FunctionDef | ast.AsyncFunctionDef:
        return self.defs[u.path][(u.qualname, u.start)]

    def top_level(self, u: analyser.Function) -> ast.stmt:
        """The top-level statement that holds function u."""
        return next(s for s in self.trees[u.path].body if start(s)[0] <= u.start <= s.end_lineno)

    def fragments(self, u: analyser.Function) -> FunctionFragments:
        """The fragments of function u and their extractability, analysed once for the program: the selection for
        complexity and the selection for flagged lines ask for the same fragments."""
        if u not in self.analysed:
            self.analysed[u] = FunctionFragments(self, u)
        return self.analysed[u]

    def select(self, u: analyser.Function) -> Plan:
        """The selected extractions of function u: the result of select_extractions when u's complexity is above the
        threshold, without the extractions that would leave a local of u unbound."""
        fragments = self.fragments(u)
        c = 1 + fragments.extra + sum(fragments.weights.values())
        # for each function around u, its decisions outside u: its complexity less u's
        outer = [
            _complexity_and_size(self.fn(a), self.expansions[a.path]).complexity - c
            for a in self.functions
            if a.path == u.path and a.start < u.start and u.end <= a.end
        ]
        extractions = []
        if c > self.threshold:
            extractions = select_extractions(
                fragments.fn.body, fragments.weights, fragments.extra, outer, fragments.fragment, self.threshold
            )
        # A name that no extraction binds is not left unbound by the set (for instance a comprehension's own variable
        # that a scope nested in the comprehension reads). Only the names that some extraction binds cause
        # extractions to be dropped, so the loop terminates.
        while lost := fragments.unbound_locals(extractions) & set().union(*(r.writes for r in extractions)):
            extractions = [r for r in extractions if not r.writes & lost]
        return Plan(u, fragments.fn, extractions)

    @functools.cached_property
    def candidates(self) -> list[analyser.Function]:
        """The functions considered for extraction: not frozen, and with complexity above the threshold or with at
        least one flagged line."""
        fl = analyser.flags(self.analysis, self.files)
        return [
            u
            for u in self.functions
            if (u.path, u.qualname) not in self.frozen
            and (u.c > self.threshold or u.lines & frozenset().union(*fl[u.path].values()))
        ]

    @functools.cached_property
    def selected(self) -> list[Plan]:
        """The extractions for complexity of one round, per candidate function. A function that lies inside a
        fragment extracted from a function around it moves with that fragment, so only the outer extraction is kept
        (the functions are taken outermost first, so an extraction already dropped moves nothing). Then the
        extractions that do not lower the excess complexity are removed (_lowering)."""
        plans = [self.select(u) for u in self.candidates]
        for plan in plans:
            if any(_inside_extraction(plan.function, q) for q in plans):
                plan.extractions = []
        for plan in plans:
            plan.extractions = self._lowering(plan.function, plan.extractions)
        return plans

    def _lowering(self, u: analyser.Function, extractions: list[Fragment]) -> list[Fragment]:
        """extractions of function u without those that do not lower the excess complexity: extractions are removed,
        one at a time, until every remaining one lowers the excess by at least 1 compared with the set without it;
        the number of extracted functions is then at most the fall of the excess. The one removed is the first of
        those whose removal costs the least (excess, then size). The comparison is made on the emitted text, which
        accounts for what the normal form inlines across a call site and for the way an extraction nested in the
        removed one then issues its jumps."""
        while extractions:
            now = _excess_and_size_after(self, u, extractions)
            without = [
                _excess_and_size_after(self, u, extractions[:j] + extractions[j + 1 :]) for j in range(len(extractions))
            ]
            effect = [(now.excess - w.excess, now.size - w.size) for w in without]
            j = max(range(len(extractions)), key=effect.__getitem__)  # the first of the least useful ones
            if now.excess < without[j].excess:
                break
            extractions = extractions[:j] + extractions[j + 1 :]
        return extractions

    @functools.cached_property
    def flagged_extractions(self) -> list[Plan]:
        """The extractions for flagged lines of one round: at most one per candidate function (_flagged_extraction).
        A function that lies inside the fragment extracted from a function around it moves with that fragment, so
        only the outer extraction is kept."""
        plans = []
        for u in self.candidates:
            r = self._flagged_extraction(u)
            if r is not None:
                plans.append(Plan(u, self.fn(u), [r]))
        return [plan for plan in plans if not any(_inside_extraction(plan.function, q) for q in plans)]

    def _flagged_extraction(self, u: analyser.Function) -> Fragment | None:
        """The extraction for flagged lines of function u, if there is one. The candidate fragments are those that
        flagged_extract.fragments finds (a fragment whose replacement by `pass` removes the flag from lines of the
        function outside it) that are extractable, leave no local without a binding, and whose emitted text erases
        no finding (flagged_extract.erases_nothing) and confines one to the extracted function
        (flagged_extract.confines_finding). For these two checks the extracted function together with what remains
        of the original function is compared with the original function, each analysed as a text of its own. The
        chosen fragment is the first candidate whose emitted text has the fewest rule-flagged lines, provided that
        they are fewer than the original function's and that the excess complexity of what the extraction changes
        is not higher."""
        text, top, fragments = self.files[u.path], self.top_level(u), self.fragments(u)
        fn = fragments.fn
        lists, first, last = blocks(fn), start(fn)[0], fn.end_lineno
        old = _at_column_0(text.split("\n")[first - 1 : last], fn.col_offset)
        flagged: dict[flagged_extract.FragmentKey, int] = {}  # accepted candidate -> rule-flagged lines of its text
        found: dict[flagged_extract.FragmentKey, Fragment] = {}  # accepted candidate -> its fragment

        def accept(k: flagged_extract.FragmentKey) -> bool:
            block = lists[k.block]
            r = fragments.fragment(block, k.start, k.stop)
            whole = block is fn.body and k.stop - k.start == len(fn.body)
            if whole or not r.extractable or fragments.unbound_locals([r]):
                return False
            names = _fresh_names(text, u.qualname, [r], set(), ())
            site, definition = _extraction_edits(text, [r], names, top, fn)
            n = len(definition.lines)
            replaced = site.last - site.first + 1
            rest = _edited(text, [site, definition]).split("\n")[first + n - 1 : last + n + len(site.lines) - replaced]
            new = "\n".join(definition.lines) + "\n" + _at_column_0(rest, fn.col_offset)
            if flagged_extract.erases_nothing(old, new) and flagged_extract.confines_finding(
                old,
                (1, last - first + 1),
                (site.first - first + 1, site.last - first + 1),
                new,
                (1, n),
                (n + 1, n + len(rest)),
            ):
                flagged[k] = flagged_extract.rule_flagged_lines(new)
                found[k] = r
            return k in found

        spans = [[(start(s)[0], s.end_lineno) for s in block] for block in lists]
        ks = flagged_extract.fragments(text, u, first, last, spans, accept)
        if not ks:
            return None
        best = min(ks, key=flagged.__getitem__)  # the first of the candidates with the fewest
        if (
            flagged[best] < flagged_extract.rule_flagged_lines(old)
            and _excess_and_size_after(self, u, [found[best]]).excess <= _excess_and_size_after(self, u, []).excess
        ):
            return found[best]
        return None


class FunctionFragments:
    """The fragments of one function u of a program, as the selection needs them: `fn` is u's def;
    fragment(block, i, j) is the fragment block[i:j] with the result of the extractability check;
    unbound_locals(extractions) gives the locals that u would still name with no binding left once the extractions
    are made; `weights` maps id(statement) to the decisions the statement holds outside its statement lists, and
    `extra` is the number of decisions of u outside its statements.

    The extractability check (extractable) applies the conditions of the module docstring ("Extractable
    fragments") in a fixed order, one method per condition or group of conditions. The facts the conditions share
    (the nodes of a statement, the flow over a fragment, the reads along a continuation) are computed once per
    function and kept here."""

    def __init__(self, program: Program, u: analyser.Function) -> None:
        text = program.files[u.path]
        self.fn = fn = program.fn(u)
        self.lines = text.split("\n")
        table, parent = program.ftable[(u.path, fn.name, fn.lineno)]
        symbols = table.get_symbols()
        self.local = {s.get_name() for s in symbols if s.is_local()}
        self.glob = {s.get_name() for s in symbols if s.is_declared_global()}
        self.frees = {s.get_name() for s in symbols if s.is_free()}
        # the free variables that can be passed by value
        self.fixed = program.fixed(u.path, fn, self.frees) if self.frees else self.frees
        self.params = _parameters(fn)
        before = Flow(self.local, {})
        before.block(fn.body, self.params)
        self.bound_before = before.at  # (id(block), i) -> the locals definitely bound before block[i]
        self.flow = Flow(self.local)  # reads the continuations (exposed)
        self.around = frame(fn)
        self.walks: dict[int, list[ast.AST]] = {}  # id(statement) -> its nodes, read once per statement
        self.owns: dict[int, list[ast.AST]] = {}  # id(statement) -> its own nodes (_own_nodes)
        self.writes_of: dict[int, set[str]] = {}  # id(statement) -> the names its own nodes bind
        every = [n for s in fn.body for n in self.walk(s)]
        self.mentions = [(id(n), n.id) for n in every if isinstance(n, ast.Name)]
        # the nodes that bind names, each with its position and the names it binds
        self.binders = [
            (id(n), (n.lineno, n.col_offset), set(ns))
            for n in every
            if getattr(n, "lineno", None) is not None
            and (ns := [n.id] if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load) else _names_bound(n))
        ]
        # id(escaping scope that the function's own code creates) -> (its free names, those it declares nonlocal)
        self.captured = {sc: fr for s in fn.body for sc, fr in closures(s).items()}
        self.rebound = set().union(*(nl for _, nl in self.captured.values()))  # the locals declared nonlocal below
        self.in_class = parent.get_type() == "class"
        names = validator.names_of(text)
        # the function reads its own local namespace
        self.introspects = validator.reads_own(every, names) or any(
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name)
            and (
                n.func.id in validator.OWN
                or (n.func.id in validator.BARE and not (n.args and not isinstance(n.args[0], ast.Starred)))
            )
            for n in every
        )
        self.leveled = {id(k) for k, _ in validator.levels(every, names)}  # the calls that name a stack level
        self.frozen_starts = [
            f.start for f in program.functions if f.path == u.path and (f.path, f.qualname) in program.frozen
        ]
        # (id(block), i) -> the flow over block[i:] so far and, per length, (what is bound at its end, what it exposes)
        self.flows: dict[tuple[int, int], tuple[Flow, list[tuple[set[str] | None, frozenset[str]]]]] = {}
        self.reads: dict[tuple, set[str]] = {}  # key of a continuation -> the locals read along it before a write
        self.weights, self.extra = _statement_decisions(fn, program.expansions[u.path])
        self.memo: dict[tuple[int, int, int], Fragment] = {}

    def walk(self, s: ast.stmt) -> list[ast.AST]:
        if id(s) not in self.walks:
            self.walks[id(s)] = list(ast.walk(s))
        return self.walks[id(s)]

    def own_nodes(self, s: ast.stmt) -> list[ast.AST]:
        if id(s) not in self.owns:
            self.owns[id(s)] = _own_nodes(s)
        return self.owns[id(s)]

    def wrote(self, s: ast.stmt) -> set[str]:
        if id(s) not in self.writes_of:
            self.writes_of[id(s)] = _stored(self.own_nodes(s))
        return self.writes_of[id(s)]

    def continuation(self, block: list[ast.stmt]) -> list[tuple[str, list[ast.AST]]]:
        """What may run after block completes normally (exceptions aside), as segments tagged for
        Flow.exposed_of."""
        segs: list[tuple[str, list[ast.AST]]] = []
        for s, is_body, blk in climb(block, self.around):
            looped = isinstance(s, LOOPS) and is_body
            if looped:
                segs.append(("loop", [s]))
            elif isinstance(s, TRIES) and block is not s.finalbody:
                segs += [("seq", s.orelse)] * is_body + [("seq", s.finalbody)]
            segs.append(("after" if looped else "seq", blk[blk.index(s) + 1 :]))
            block = blk
        return segs

    def flowed(self, block: list[ast.stmt], i: int, j: int) -> tuple[Flow, set[str] | None, frozenset[str]]:
        """The flow over block[i:j] starting with nothing bound: (the flow, what is bound at its end, the names it
        exposes). There is one Flow object per (block, i), which walks each statement once, so the flow of a
        fragment is the flow of its prefix plus one statement. Its `exits` and `at` therefore also hold the entries
        of every other fragment that starts there; each entry is written once and is read by statement or block of
        the fragment asked for. The flow stops where a statement cannot complete, as Flow.block does."""
        if (id(block), i) not in self.flows:
            self.flows[(id(block), i)] = (Flow(self.local, {}), [(set(), frozenset())])
        f, states = self.flows[(id(block), i)]
        while len(states) <= j - i:
            D, _ = states[-1]
            D = None if D is None else f.stmt(block[i + len(states) - 1], set(D))
            states.append((D, frozenset(f.exposed)))
        return (f, *states[j - i])

    def exposed(self, key: tuple, segments: list[tuple[str, list[ast.AST]]]) -> set[str]:
        """Flow.exposed_of(segments), computed once per continuation (key identifies segments)."""
        if key not in self.reads:
            self.reads[key] = self.flow.exposed_of(segments)
        return self.reads[key]

    def fragment(self, block: list[ast.stmt], i: int, j: int) -> Fragment:
        """The fragment block[i:j], checked once."""
        if (id(block), i, j) not in self.memo:
            self.memo[(id(block), i, j)] = r = Fragment(block, i, j)
            r.extractable = self.extractable(r)
        return self.memo[(id(block), i, j)]

    def unbound_locals(self, extractions: list[Fragment]) -> set[str]:
        """The locals of the function that it would still name, with no binding of them left in it, once the given
        extractions are made: they would stop being its locals."""
        top = [r for r in extractions if not any(c.holds(r) for c in extractions)]
        gone = {id(n) for r in top for s in r.stmts for n in ast.walk(s)}
        kept = [n for s in self.fn.body for n in _own_nodes(s) if id(n) not in gone]
        named = (
            {n.id for n in kept if isinstance(n, ast.Name)}
            | {x for r in top for x in r.ins}
            | {x for sc, (fr, _) in self.captured.items() if sc not in gone for x in fr}
        )
        return named & self.local - self.params - _stored(kept) - {o for r in top for o in r.outs}

    def extractable(self, r: Fragment) -> bool:
        """Whether fragment r is extractable: the conditions of the module docstring ("Extractable fragments"), in
        the order of the steps below. When it is, r's exits, inputs, outputs and added nodes are set."""
        if not self._is_whole_text(r):
            return False
        own = [n for s in r.stmts for n in self.own_nodes(s)]
        if not (self._is_synchronous(own) and self._may_yield(r, own) and self._names_no_frame(r)):
            return False
        inside = {id(n) for s in r.stmts for n in self.walk(s)}
        chain = climb(r.block, self.around)
        leaving, flow, shown, at = self._set_exits(r, own, chain)
        names, outside = self._names_inside_and_outside(own, inside)
        writes = set().union(*(self.wrote(s) for s in r.stmts)) & (self.local | self.glob)
        free = names & self.frees  # the variables of functions around this function that r names
        if free - self.fixed:
            return False  # one of them cannot be passed by value
        if not self._shares_no_cell(r, chain, inside, names, outside, writes):
            return False
        before = self.bound_before.get((id(r.block), r.i))  # None: control flow never reaches r
        if before is None or shown - before:
            return False  # r reads a local that is not definitely bound before it
        results = self._outputs(r, own, chain, at, leaving, flow, writes, before, inside)
        if results is None:
            return False
        outs, optional, passed = results
        if not (self._builds_result_before_finally(own, leaving, outs) and self._unread_by_guards(chain, writes)):
            return False
        ins = (set(shown) | passed) - optional
        self._set_interface(r, own, ins | free, outs, optional, writes, leaving, flow)
        return True

    def _is_whole_text(self, r: Fragment) -> bool:
        """r can be taken out of the function as text: the function does not read its own local namespace; r holds
        the def of no frozen function; r starts its first line and ends its last line (a comment may follow); r is
        not a single `return` statement; and r does not hold the function's docstring."""
        first, last = r.stmts[0], r.stmts[-1]
        line, col = start(first)
        tail = self.lines[last.end_lineno - 1].encode()[last.end_col_offset :].strip()
        return not (
            self.introspects
            or any(line <= s <= last.end_lineno for s in self.frozen_starts)
            or self.lines[line - 1].encode()[:col].strip()
            or (tail and not tail.startswith(b"#"))
            or (len(r.stmts) == 1 and isinstance(first, ast.Return))
            or (first is self.fn.body[0] and ast.get_docstring(self.fn, clean=False) is not None)
        )

    def _is_synchronous(self, own: list[ast.AST]) -> bool:
        """r's own code holds no `await`, `async for`, `async with`, asynchronous comprehension, `global` or
        `nonlocal` statement."""
        return not any(
            isinstance(n, ast.Await | ast.AsyncFor | ast.AsyncWith | ast.Global | ast.Nonlocal)
            or (isinstance(n, COMPS) and any(g.is_async for g in n.generators))
            for n in own
        )

    def _may_yield(self, r: Fragment, own: list[ast.AST]) -> bool:
        """Sets whether r yields. A fragment that yields is extractable only if the function is not asynchronous and
        has no decorator, r stands in no `try` or `with`, and no `try` or `with` inside r holds a yield (module
        docstring, "Generators")."""
        guards = (*TRIES, ast.With)
        r.yields = any(isinstance(n, ast.Yield | ast.YieldFrom) for n in own)
        return not r.yields or not (
            isinstance(self.fn, ast.AsyncFunctionDef)
            or self.fn.decorator_list
            or any(isinstance(a.statement, guards) for a in climb(r.block, self.around))
            or any(
                isinstance(y, ast.Yield | ast.YieldFrom) for t in own if isinstance(t, guards) for y in _own_nodes(t)
            )
        )

    def _names_no_frame(self, r: Fragment) -> bool:
        """r holds no call that names a stack level (validator.levels), no `super()` without arguments and no
        `__class__`. In a method, r mentions no class-private name (`__name`): it is mangled inside the class
        only."""
        for s in r.stmts:
            for n in self.walk(s):
                if (
                    (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "super" and not n.args)
                    or (isinstance(n, ast.Name) and n.id == "__class__")
                    or (id(n) in self.leveled)
                ):
                    return False
                if self.in_class:
                    name = _identifier(n)
                    if name is not None and name.startswith("__") and not name.endswith("__"):
                        return False
        return True

    def _set_exits(
        self, r: Fragment, own: list[ast.AST], chain: list[Around]
    ) -> tuple[list[tuple[ast.stmt, str]], Flow, frozenset[str], int | None]:
        """Sets how control leaves r and which exits are in one exit class (module docstring, "Exits"): where r
        falls through (r.end), the loop its break/continue leave (r.loop), whether falling through continues at
        that loop's head (r.tail), and the class of each kind of exit (r.exit_class). Returns r's own statements
        that leave it with their kind, the flow over r, the locals r reads before writing them, and the index in
        chain of r's loop."""
        looped = {id(b) for lp in own if isinstance(lp, LOOPS) for b in breaks(lp.body)}
        leaving = [
            (n, EXIT_KIND[type(n)])
            for n in own
            if isinstance(n, ast.Return) or (isinstance(n, ast.Break | ast.Continue) and id(n) not in looped)
        ]
        flow, r.end, shown = self.flowed(r.block, r.i, r.j)
        r.tail, ends, at = _onward(chain, r.block, 0, not r.block[r.j :])
        r.loop = chain[at].statement if at is not None else None
        kinds = {k for _, k in leaving} | ({"fall"} if r.end is not None else set())
        r.exit_class = {k: k for k in EXITS if k in kinds}
        if "fall" in kinds and ((r.tail and "cont" in kinds) or (ends and "ret" in kinds)):
            r.exit_class["fall"] = "cont" if r.tail else "ret"
        if {"brk", "ret"} <= kinds:
            loop_block = chain[at].block
            _, ends, _ = _onward(chain, loop_block, at + 1, not loop_block[loop_block.index(r.loop) + 1 :])
            if ends:
                r.exit_class["brk"] = "ret"
        return leaving, flow, shown, at

    def _names_inside_and_outside(self, own: list[ast.AST], inside: set[int]) -> tuple[set[str], set[str]]:
        """(the names r mentions, the names mentioned outside r), each with the free names of the closures made
        there. inside holds the ids of r's nodes."""
        names = {n.id for n in own if isinstance(n, ast.Name)} | {
            x for n in own if isinstance(n, COMPS) and not isinstance(n, ESCAPING) for x in scope_frees(n)[0]
        }
        outside = {x for i, x in self.mentions if i not in inside}
        for sc, (fr, _) in self.captured.items():
            if sc in inside:
                names |= fr
            else:
                outside |= fr
        return names, outside

    def _shares_no_cell(
        self, r: Fragment, chain: list[Around], inside: set[int], names: set[str], outside: set[str], writes: set[str]
    ) -> bool:
        """A local that r uses and that a closure outside r captures is passed by value: r does not write it and no
        scope declares it nonlocal. No closure made in r declares nonlocal a local that is mentioned outside r, and
        none captures a local that is stored after r or in a loop around r; where r stands in a loop of the
        function, r's own stores count as stores in that loop."""
        end = r.span.end
        inloop = {id(n) for a in chain if isinstance(a.statement, LOOPS) for n in self.walk(a.statement)}
        # a cell that r shares with a closure outside r is passed by value: neither r nor any scope that reaches
        # the cell binds it
        if any(
            sc not in inside and fr & self.local & (names | writes) & (self.rebound | writes)
            for sc, (fr, _) in self.captured.items()
        ):
            return False
        # the locals stored outside r at a place that may run after r: later in the text, or in a loop around r
        later = set().union(*(ns for m, pos, ns in self.binders if m not in inside and (pos > end or m in inloop)))
        if any(isinstance(a.statement, LOOPS) for a in chain):
            later |= writes  # r runs again in the same frame: its own stores are stores in a loop around it
        # a closure made in r would share the function's cell
        return not any(
            sc in inside and (nl & self.local & outside or fr & self.local & later)
            for sc, (fr, nl) in self.captured.items()
        )

    def _outputs(
        self,
        r: Fragment,
        own: list[ast.AST],
        chain: list[Around],
        at: int | None,
        leaving: list[tuple[ast.stmt, str]],
        flow: Flow,
        writes: set[str],
        before: frozenset[str],
        inside: set[int],
    ) -> tuple[set[str], set[str], set[str]] | None:
        """(outputs, optional outputs, outputs that are also passed in), or None when r is not extractable. Per exit
        class, the outputs are what r writes that may be read after that exit; r deletes none of them. An output
        that is not bound at some exit of its class is passed in when it is definitely bound before r; otherwise r
        binds it on some paths only and it is optional, and then no closure made in r reads it."""
        deleted = {
            n.id if isinstance(n, ast.Name) else n.name
            for n in own
            if (isinstance(n, ast.Name) and isinstance(n.ctx, ast.Del)) or (isinstance(n, ast.ExceptHandler) and n.name)
        }
        # per exit class: what runs after that exit, and what r has bound at each exit of the class
        after_exit = {"fall": [("seq", r.block[r.j :]), *self.continuation(r.block)]}
        if at is not None:
            loop_block = chain[at].block
            after = loop_block[loop_block.index(r.loop) + 1 :]
            after_exit |= {
                "cont": [("loop", [r.loop]), ("after", after), *self.continuation(loop_block)],
                "brk": [("seq", after), *self.continuation(loop_block)],
            }
        at_exit: dict[str, list[set[str]]] = defaultdict(list)
        if r.end is not None:
            at_exit[r.exit_class["fall"]].append(r.end)
        for n, k in leaving:
            if id(n) in flow.exits:
                at_exit[r.exit_class[k]].append(flow.exits[id(n)])
        outs, optional, passed = set(), set(), set()
        for k, Ds in at_exit.items():
            if k != "ret":
                # what runs after an exit depends on r's block and, where r falls through, on where r ends
                o = writes & self.exposed((id(r.block), k, r.j if k == "fall" else None), after_exit[k])
                if o & deleted:
                    return None  # r deletes a local that may be read after this exit
                # bound neither at an exit nor before r: r binds it on some paths only (an optional output)
                optional |= set().union(*(o - D - before for D in Ds))
                passed |= set().union(*(o - D for D in Ds))
                outs |= o
        if any(sc in inside and fr & optional for sc, (fr, _) in self.captured.items()):
            return None  # a closure made in r would read the sentinel where the name is unbound
        return outs, optional, passed

    def _builds_result_before_finally(
        self, own: list[ast.AST], leaving: list[tuple[ast.stmt, str]], outs: set[str]
    ) -> bool:
        """No exit of r stands under a `finally` of r's own that names an output: the result of the extracted
        function is built before that `finally` runs."""
        return not any(
            isinstance(t, TRIES)
            and outs & {x.id for b in t.finalbody for x in ast.walk(b) if isinstance(x, ast.Name)}
            and any(x is n for n, _ in leaving for b in (*t.body, *t.handlers, *t.orelse) for x in ast.walk(b))
            for t in own
        )

    def _unread_by_guards(self, chain: list[Around], writes: set[str]) -> bool:
        """No `with` or `try` handler around r and no `finally` around r reads what r writes: an exception raised in
        r may be swallowed (by the `__exit__` of a `with`, by the handlers of a `try`) or pass a `finally`, and
        what runs then would read the function's variable where the extracted function has written its own."""
        for s, is_body, blk in chain:
            if isinstance(s, (ast.With, ast.AsyncWith, *TRIES)) and (is_body or getattr(s, "finalbody", None)):
                segs = [
                    ("seq", list(getattr(s, "handlers", [])) if is_body else []),
                    ("seq", getattr(s, "finalbody", [])),
                ]
                if is_body:
                    segs += [("seq", blk[blk.index(s) + 1 :]), *self.continuation(blk)]
                if writes & self.exposed((id(s), is_body), segs):
                    return False
        return True

    def _set_interface(
        self,
        r: Fragment,
        own: list[ast.AST],
        ins: set[str],
        outs: set[str],
        optional: set[str],
        writes: set[str],
        leaving: list[tuple[ast.stmt, str]],
        flow: Flow,
    ) -> None:
        """Sets what the emission needs of an extractable fragment r: its inputs and outputs in the order of their
        first mention in r (then by name), the globals it assigns, its exits in text order, what it has bound at
        each of its statements, and the nodes its extraction adds to the size."""
        order: dict[str, int] = {}
        for n in sorted((n for n in own if isinstance(n, ast.Name)), key=_position):
            order.setdefault(n.id, len(order))

        def rank(name: str) -> tuple[int, str]:
            return order.get(name, len(order)), name

        r.ins, r.outs, r.glob = sorted(ins, key=rank), sorted(outs, key=rank), sorted(writes & self.glob)
        r.optional = sorted(optional, key=rank)
        r.exits = [Exit(n, k, flow.exits.get(id(n), set())) for n, k in sorted(leaving, key=_exit_position)]
        r.bound, r.writes = flow.at, writes
        # the nodes the extraction adds: the call site, the def and its parameters, and the return that replaces
        # each exit statement. They are counted on a stand-in text with placeholder names, less the stand-in's
        # `pass` and, per exit, the statement it replaces and the value that statement returned.
        valued = [getattr(x.statement, "value", None) is not None for x in r.exits]
        stand_in = Names("h", "k", "v", "s", {o: f"t{i}" for i, o in enumerate(r.optional)})
        new = (
            _call_site(r, stand_in, None, "", " ")
            + [f"def h({', '.join(r.ins)}):", " pass"]
            + [f" {' = '.join(r.optional)} = s"] * bool(r.optional)
            + [
                " " + _exit_statement(r, x.kind, "v" if v else None, x.bound)
                for x, v in zip(r.exits, valued, strict=True)
            ]
            + ([" " + _exit_statement(r, "fall", None, r.end)] if r.end is not None else [])
        )
        r.added_nodes = _counted("\n".join(new)) - 1 - len(valued) - sum(valued)


def _position(n: ast.AST) -> tuple[int, int]:
    return n.lineno, n.col_offset


def _exit_position(leaving: tuple[ast.stmt, str]) -> tuple[int, int]:
    statement, _ = leaving
    return _position(statement)


def _identifier(n: ast.AST) -> str | None:
    """The identifier that node n writes in the text, if it is a name, an attribute, a parameter, a def or a
    class."""
    match n:
        case ast.Name(id=name) | ast.Attribute(attr=name) | ast.arg(arg=name):
            return name
        case ast.FunctionDef(name=name) | ast.AsyncFunctionDef(name=name) | ast.ClassDef(name=name):
            return name
    return None


def _onward(chain: list[Around], block: list[ast.stmt], k: int, ok: bool) -> tuple[bool, bool, int | None]:
    """Where control is after the end of block (chain[k:] are the statements around block; ok: nothing has run since
    the fragment was left): (control is at the head of the innermost loop, control is at the end of the function,
    the index of that loop in chain). Both hold only if nothing runs on the way except the `with` exits that a jump
    to the same point would run too. After a try with a `finally`, or after the body of a try with an else block,
    control is at a point of its own (the validator applies the same rule, validator.after)."""
    for at in range(k, len(chain)):
        s, is_body, blk = chain[at]
        if isinstance(s, LOOPS) and is_body:
            return ok, False, at
        ok = (
            ok
            and not blk[blk.index(s) + 1 :]
            and not (isinstance(s, TRIES) and (s.finalbody or (block is s.body and s.orelse)))
        )
        block = blk
    return False, ok, None


def _statement_decisions(
    fn: ast.FunctionDef | ast.AsyncFunctionDef, expansion: _ChainExpansion
) -> tuple[dict[int, int], int]:
    """(id(statement) -> the decisions of the normal-form nodes that the statement of fn holds outside its statement
    lists, the decisions of fn outside its statements). Each node that holds a decision goes to its innermost
    statement, by origin."""
    weights: dict[int, int] = defaultdict(int)
    extra = _signature_decisions(fn)
    for v in normal_form(fn, expansion):
        held = decisions(v)
        if not held:
            continue
        s, lists = None, [fn.body]
        while (
            inner := next(
                (x for b in lists for x in b if start(x) <= v._origin < (x.end_lineno, x.end_col_offset)), None
            )
        ) is not None:
            s, lists = inner, _owned(inner)
        if s is None:
            extra += held
        else:
            weights[id(s)] += held
    return weights, extra


def _at_column_0(lines: list[str], col: int) -> str:
    """lines, the text of a def at column col, as the text of that def at column 0. A line with text in its first
    col columns (inside a multi-line string) is kept as it is."""
    return "\n".join(s[col:] if not s[:col].strip() else s for s in lines)


# ---------- emission ----------


@functools.cache
def _verbatim(text: str) -> frozenset[int]:
    """The lines inside a multi-line string or f-string after its first line: changing their indentation would
    change the string."""
    out, fs = set(), []
    for t in tokenize.generate_tokens(io.StringIO(text).readline):
        if t.type == tokenize.STRING and t.end[0] > t.start[0]:
            out |= set(range(t.start[0] + 1, t.end[0] + 1))
        elif t.type == tokenize.FSTRING_START:
            fs.append(t.start[0])
        elif t.type == tokenize.FSTRING_END:
            out |= set(range(fs.pop() + 1, t.end[0] + 1))
    return frozenset(out)


def _under(*parts: str) -> str:
    """parts as one private identifier: joined by underscores, dots replaced by underscores, no doubled underscore."""
    return "_" + re.sub(r"_+", "_", "_".join(parts).replace(".", "_")).strip("_")


@functools.cache
def _words(text: str) -> frozenset[str]:
    """Every name token of text."""
    return frozenset(t.string for t in tokenize.generate_tokens(io.StringIO(text).readline) if t.type == tokenize.NAME)


def _is_word(name: str, texts: tuple[str, ...]) -> bool:
    """Whether name is a word of one of texts (validator._vocabulary): the words are a superset of the names that the
    validator requires the name of an extracted function to differ from."""
    return any(name in validator._vocabulary(t) for t in texts)


def _fresh(text: str, base: str, taken: set[str], texts: tuple[str, ...] = ()) -> str:
    """`_<base>_<k>` for the least k ≥ 1 that is neither a name of text, nor taken, nor a word of texts; the name
    is then taken."""
    k = 1
    while (name := _under(base, str(k))) in _words(text) or name in taken or _is_word(name, texts):
        k += 1
    taken.add(name)
    return name


def _function_name(text: str, base: str, outs: list[str], taken: set[str], texts: tuple[str, ...]) -> str:
    """The name of an extracted function: `_<base>_<outs>`, with base the qualname of the original function and
    outs the names of the outputs as that function writes them, in the order of the return, when the fragment has
    outputs and that name is neither a word of texts, nor a name of text, nor taken; otherwise `_<base>_<k>`, fresh
    in text."""
    if not outs or _is_word(name := _under(base, *outs), texts) or name in _words(text) or name in taken:
        return _fresh(text, base, taken)
    taken.add(name)
    return name


class _Splice(NamedTuple):
    """A change within one line: its bytes first..last (columns as the AST gives them) are replaced by text."""

    line: int
    first: int
    last: int
    text: str


def _spliced(line: str, splices: list[_Splice]) -> str:
    """line with its splices applied, from the right."""
    s = line.encode()
    for e in sorted(splices, key=attrgetter("first", "last"), reverse=True):
        s = s[: e.first] + e.text.encode() + s[e.last :]
    return s.decode()


def _depth(c: Fragment) -> tuple[tuple[int, int], tuple[int, int]]:
    """Orders the fragments that hold one fragment: the innermost is the greatest."""
    return c.span.start, (-c.span.end_line, -c.span.end_col)


class _Emission:
    """The text that extracting the given fragments of function fn of text needs: the call sites and the extracted
    functions. Any two of the fragments are nested or disjoint; names gives the names an extraction uses
    (_fresh_names)."""

    def __init__(
        self,
        text: str,
        extractions: list[Fragment],
        names: dict[Fragment, Names],
        fn: ast.FunctionDef | ast.AsyncFunctionDef,
    ) -> None:
        self.extractions, self.names = extractions, names
        self.lines, self.verbatim = text.split("\n"), _verbatim(text)
        # one indentation level: that of fn's own body
        self.step = self.lines[fn.body[0].lineno - 1][fn.col_offset : fn.body[0].col_offset]
        # each extraction -> the innermost of the extractions that holds it
        self.enclosing = {r: max((c for c in extractions if c.holds(r)), key=_depth, default=None) for r in extractions}

    def starts_with_elif(self, r: Fragment) -> bool:
        """r starts with an `elif` arm: its call site stands under `else:` and its extracted function starts with
        `if`."""
        return self.lines[r.span.line - 1][r.span.col :].startswith("elif")

    def indent(self, r: Fragment) -> str:
        return self.lines[r.span.line - 1][: r.span.col]

    def call_site(self, c: Fragment, ctx: Fragment | None) -> list[str]:
        """The lines of c's call site (_call_site), where it stands in the extracted function of ctx or, when ctx
        is None, in the original function."""
        ind, deeper = self.indent(c), self.starts_with_elif(c)
        return [ind + "else:"] * deeper + _call_site(c, self.names[c], ctx, ind + self.step * deeper, self.step)

    def returns(self, r: Fragment, nested: list[Fragment]) -> list[_Splice]:
        """The changes that turn each statement that leaves r into the corresponding return of r's extracted
        function (_exit_statement), a returned value kept in place. The exits inside the extractions nested in r
        are left to their call sites."""
        splices: list[_Splice] = []
        for x in r.exits:
            s = x.statement
            if any(c.span.start <= (s.lineno, s.col_offset) < c.span.end for c in nested):
                continue
            v = getattr(s, "value", None)
            if v is None:
                jump = _exit_statement(r, x.kind, None, x.bound | set(r.ins))
                splices.append(_Splice(s.lineno, s.col_offset, s.end_col_offset, jump))
            elif r.classes != ["ret"]:  # `return e`: the tuple's other parts go around e, parenthesised unless atomic
                head, _, rear = _exit_statement(r, x.kind, "\0", set()).partition("\0")
                wrap = not isinstance(v, ast.Name | ast.Constant | ast.Attribute | ast.Call | ast.Subscript)
                keyword_end = s.col_offset + len("return")
                after = self.lines[s.lineno - 1].encode()[keyword_end:]
                value_start = keyword_end + len(after) - len(after.lstrip())
                splices += [
                    _Splice(s.lineno, s.col_offset, value_start, head + "(" * wrap),
                    _Splice(s.end_lineno, s.end_col_offset, s.end_col_offset, ")" * wrap + rear),
                ]
        return splices

    def body(self, r: Fragment) -> list[tuple[str, bool]]:
        """The lines of r for its extracted function, each with whether it must be kept verbatim: r's exits are
        replaced by returns and the extractions nested directly in r by their call sites."""
        nested = sorted((c for c in self.extractions if self.enclosing[c] is r), key=attrgetter("span"))
        splices = self.returns(r, nested)

        def own(first: int, last: int) -> list[tuple[str, bool]]:
            return [
                (_spliced(self.lines[i - 1], [e for e in splices if e.line == i]), i in self.verbatim)
                for i in range(first, last + 1)
            ]

        out, at = [], r.span.line
        for c in nested:
            out += own(at, c.span.line - 1)
            out += [(s, False) for s in self.call_site(c, r)]
            at = c.span.end_line + 1
        return out + own(at, r.span.end_line)

    def definition(self, r: Fragment) -> list[str]:
        """The lines of r's extracted function, at the top level and indented by one step, followed by two blank
        lines: the sentinel of its optional outputs, the def, the `global` declaration of the globals r assigns,
        the binding of the optional outputs to the sentinel, r's body, and the return where r falls through."""
        ind, ls = self.indent(r), self.body(r)
        if self.starts_with_elif(r):
            first, keep = ls[0]
            ls[0] = (first[: r.span.col] + first[r.span.col :].removeprefix("el"), keep)
        step, sentinel = self.step, self.names[r].sentinel
        out = [f"{sentinel} = []", "", ""] * bool(r.optional)
        out += [f"def {self.names[r].function}({', '.join(r.ins)}):"]
        out += [f"{step}global {', '.join(r.glob)}"] * bool(r.glob)
        out += [f"{step}{' = '.join(r.optional)} = {sentinel}"] * bool(r.optional)
        for s, keep in ls:
            if keep or not s.startswith(ind):
                out.append(s)
            else:
                out.append(step + s[len(ind) :] if s.strip() else "")
        fall = _exit_statement(r, "fall", None, r.end | set(r.ins)) if r.end is not None else "return"
        return out + [step + fall] * (fall != "return") + ["", ""]


def _extraction_edits(
    text: str,
    extractions: list[Fragment],
    names: dict[Fragment, Names],
    toplevel: ast.stmt,
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
) -> list[Edit]:
    """The line edits (see _edited) that extract the given fragments of function fn in text: the call site of each
    fragment that lies in no other one, in the order of extractions, then the definitions. Each call site replaces
    its fragment in place; the call site of an extraction nested in another one stands in the outer extracted
    function and issues its jumps there. The extracted functions are inserted before toplevel, the top-level
    statement that holds fn."""
    emission = _Emission(text, extractions, names, fn)
    sites = [
        Edit(r.span.line, r.span.end_line, tuple(emission.call_site(r, None)))
        for r in extractions
        if emission.enclosing[r] is None
    ]
    at = start(toplevel)[0]
    return [*sites, Edit(at, at - 1, tuple(line for r in extractions for line in emission.definition(r)))]


def accepted(
    before: dict[str, str], after: dict[str, str], m: Transformation, context: dict[str, str], python: tuple[int, int]
) -> bool:
    """Whether transformation m, which turns the files `before` into the files `after`, may be kept. The file it
    emits must parse by the grammar of the interpreter that runs the program (python: its (major, minor) version),
    so that no transformation writes a construct the program's own language lacks; and the validator must accept the
    transformation from the text before and after (validator.check)."""
    try:
        ast.parse(after[m.path], feature_version=python)
    except SyntaxError:
        return False
    return validator.check(before, after, m, context) is None


def extract_for_complexity(
    files: dict[str, str],
    context: dict[str, str],
    frozen: frozenset[tuple[str, str]],
    python: tuple[int, int],
    threshold: int,
) -> tuple[dict[str, str], list[Transformation]]:
    """The complexity extraction stage: applies Extract Function refactorings that lower the excess complexity until
    no further one is kept, and returns the new files and the transformations kept.

    context holds the program's files that are not changed (the validator reads them for names, assumption A2).
    No transformation extracts from a function, given as (path, qualname), of frozen: these are the functions the
    session did not write, and no extraction is selected for them.

    One round selects extractions (_complexity_extractions) and tries them one by one, the shortest first. Each is
    checked as one step from the files with the extractions kept so far to the files with this one added, so an
    extraction is checked before the extractions that contain it, and its call site stands in the original function
    when it is checked. An extraction is kept if it is accepted (accepted: the result parses in the language of the
    interpreter `python` and the validator accepts it); a refused one is dropped. Rounds are repeated on the result
    until a round keeps nothing (a function nested in an extracted fragment gets its own selection once that
    extraction is made). The lines of a transformation refer to the text its round started with."""
    transformations = []
    while True:
        kept, cur = [], files
        _, selected = _complexity_extractions(files, None, frozen, context, threshold)
        for m in sorted(selected, key=_length):
            nxt = emit(files, [*kept, m], frozen, context, threshold)
            if accepted(cur, nxt, m, context, python):
                kept, cur = [*kept, m], nxt
        if not kept:
            return files, transformations
        files, transformations = cur, [*transformations, *kept]
        _program.cache_clear()  # the round's text is replaced, so its analysis is not asked for again


@functools.cache
def _file_excess(text: str, threshold: int) -> int:
    """The excess complexity of the functions of one file: the file's part of the excess of excess_and_size. Kept per
    text, because a stage compares each candidate text of a file with the text it was made from."""
    return _excess(_function_costs(text, 1, text.count("\n") + 1), threshold)


def rewrite_syntax(
    files: dict[str, str],
    context: dict[str, str],
    frozen: frozenset[tuple[str, str]],
    python: tuple[int, int],
    threshold: int,
) -> tuple[dict[str, str], list[Transformation]]:
    """The syntax stage: applies local syntax transformations until no further one is kept, and returns the new
    files and the transformations kept.

    The candidates are those of syntax.candidates (each changes one place, as text). None is taken inside the lines of
    a function of frozen; the functions are the analyser's, so a def whose decisions the analyser counts in its
    parent only is part of that parent's text. One round takes the candidates of its text, the narrowest first, and
    keeps each one that (1) shares no line with a candidate already kept, (2) lowers the number of flagged lines of
    the whole program, analysed on the emitted text, (3) is accepted on the text with the candidates kept so far
    (accepted; for instance a `match` is not accepted for a program whose interpreter has none) and (4) does not
    raise the excess complexity of its file. The cost therefore falls. The flagged lines are tested first, because
    that test is the cheapest of the three and the one most candidates fail; the excess is tested last, on what the
    validator accepted. Rounds are repeated on the result until a round keeps nothing (a candidate inside a changed
    place, or an if/elif chain under a new `case`, appears only then). The lines of a transformation refer to the
    text its round started with."""
    transformations = []
    while True:
        analysis = analyser.analyse(files)
        kept, cur, flagged = [], files, analyser.union(analysis, files)
        frozen_spans = [(u.path, u.start, u.end) for u in analysis.functions if (u.path, u.qualname) in frozen]
        for r in (r for f in sorted(files) for r in syntax.candidates(f, files[f])):
            first, last = r.lines
            if any(path == r.path and a <= first and last <= z for path, a, z in frozen_spans) or any(
                k.path == r.path and k.lines[0] <= last and first <= k.lines[1] for k in kept
            ):
                continue
            m = Transformation("notation", r.path, r.unit, r.lines, rule=r.rule)
            nxt = {**cur, r.path: syntax.apply(files[r.path], [r, *(k for k in kept if k.path == r.path)])}
            if (
                (after := analyser.flagged(nxt)) < flagged
                and accepted(cur, nxt, m, context, python)
                and _file_excess(nxt[r.path], threshold) <= _file_excess(cur[r.path], threshold)
            ):
                kept, cur, flagged = [*kept, r], nxt, after
                transformations.append(m)
        if not kept:
            return files, transformations
        files = cur


def extract_for_flagged(
    files: dict[str, str],
    context: dict[str, str],
    frozen: frozenset[tuple[str, str]],
    python: tuple[int, int],
    threshold: int,
) -> tuple[dict[str, str], list[Transformation]]:
    """The stage of extraction for flagged lines: applies Extract Function refactorings selected to lower the number
    of flagged lines (where extract_for_complexity selects them to lower the excess complexity), and returns the new
    files and the transformations kept. Each kept extraction confines a finding of the analyser to its extracted
    function and erases none (reval.core.flagged_extract).

    One round proposes at most one extraction per function that is not in frozen and holds flagged lines
    (_flagged_extractions), and tries them one by one, the shortest first, each as one step from the files with the
    extractions kept so far. An extraction changes one file. It is kept when, compared with the previous text of
    that file, the new text has no rule with fewer findings (flagged_extract.erases_nothing), fewer rule-flagged
    lines (flagged_extract.rule_flagged_lines), fewer flagged lines (the file analysed alone, analyser.flagged) and
    an excess complexity that is not higher, and when it is accepted (accepted). A round is kept as a whole only if
    the number of flagged lines of the whole program, analysed on the round's result, is lower than before the round
    (clones and trivial wrappers relate files to each other). Rounds are repeated until one keeps nothing or is not
    kept. The number of flagged lines is a non-negative integer that falls with each round kept, so the cost falls
    and the stage terminates."""
    transformations, flagged = [], analyser.flagged(files)
    while True:
        kept, cur = [], files
        _, selected = _flagged_extractions(files, None, frozen, context, threshold)
        for m in sorted(selected, key=_length):
            f = m.path
            nxt, _ = _flagged_extractions(files, {_key(k) for k in (*kept, m)}, frozen, context, threshold)
            if (
                flagged_extract.erases_nothing(cur[f], nxt[f])
                and flagged_extract.rule_flagged_lines(nxt[f]) < flagged_extract.rule_flagged_lines(cur[f])
                and analyser.flagged({f: nxt[f]}) < analyser.flagged({f: cur[f]})
                and _file_excess(nxt[f], threshold) <= _file_excess(cur[f], threshold)
                and accepted(cur, nxt, m, context, python)
            ):
                kept, cur = [*kept, m], nxt
        if not kept or (after := analyser.flagged(cur)) >= flagged:
            return files, transformations
        files, transformations, flagged = cur, [*transformations, *kept], after
        _program.cache_clear()  # the round's text is replaced, so its analysis is not asked for again


def fixpoint(
    files: dict[str, str],
    context: dict[str, str],
    frozen: frozenset[tuple[str, str]],
    python: tuple[int, int],
    threshold: int,
) -> tuple[dict[str, str], list[Transformation]]:
    """The Refactor stage as a whole: the new files and the transformations kept, for files that are a program of
    the interpreter `python` (its (major, minor) version), under the given complexity threshold.

    The stages of STAGES are applied in turn, each until it keeps nothing more: extraction for complexity, then
    extraction for flagged lines (an extracted function may itself be above the threshold), then the syntax
    transformations (a new `match` adds statement lists in which fragments can be selected). The cycle stops when
    every stage except the one that last kept a transformation has kept nothing since; the text is then a fixed
    point of every stage. Every kept transformation, or kept round of extract_for_flagged, lowers the cost
    (excess, flagged, size), so the cycle terminates. Every emitted file parses by the grammar of that interpreter
    (accepted)."""
    transformations: list[Transformation] = []
    quiet = 0  # the number of consecutive stages that kept nothing
    for i, stage in enumerate(itertools.cycle(STAGES)):
        files, kept = stage(files, context, frozen, python, threshold)
        transformations += kept
        quiet = 0 if kept else quiet + 1
        if quiet >= len(STAGES) - 1 and i >= len(STAGES) - 1:
            _program.cache_clear()  # no stage asks for an analysis of these files again
            return files, transformations


STAGES = (extract_for_complexity, extract_for_flagged, rewrite_syntax)


def _calls_below(q: str, calls: dict[str, set[str]], depth: dict[str, int]) -> int:
    """The length of the longest chain of calls from the def q to extracted functions, each calling the next (calls:
    def -> the extracted functions it calls); depth keeps the lengths already computed."""
    if q not in depth:
        depth[q] = max((1 + _calls_below(h, calls, depth) for h in calls.get(q, ())), default=0)
    return depth[q]


def nesting(files: dict[str, str], transformations: list[Transformation]) -> dict[tuple[str, str], int]:
    """For each def of files, as (path, qualname), that calls a function extracted by transformations: the length of
    the longest chain of calls from one extracted function to another below it. Assumption A3: an extracted function
    is one more frame wherever it is on the stack, so the stack of the transformed program is at most 1 + d times
    as deep as the original's, d being the largest value returned; the validator's claim covers the inputs on which
    the original program uses at most 1/(1 + d) of the interpreter's stack limit."""
    made = {(m.path, m.helper) for m in transformations}
    out: dict[tuple[str, str], int] = {}
    for f, text in files.items():
        calls = {
            q: {
                c.func.id
                for c in ast.walk(fn)
                if isinstance(c, ast.Call) and isinstance(c.func, ast.Name) and (f, c.func.id) in made
            }
            - {q}
            for (q, _), fn in _defs(ast.parse(text)).items()
        }
        depth: dict[str, int] = {}
        out |= {(f, q): _calls_below(q, calls, depth) for q, hs in calls.items() if hs and (f, q) not in made}
    return out


def emit(
    files: dict[str, str],
    transformations: list[Transformation],
    frozen: frozenset[tuple[str, str]],
    context: dict[str, str],
    threshold: int,
) -> dict[str, str]:
    """files with exactly the given transformations applied; they are a subset of the extractions that one round of
    extract_for_complexity selected for files under threshold. Each call site is emitted for the extractions around
    it that are in the subset."""
    emitted, _ = _complexity_extractions(files, {_key(m) for m in transformations}, frozen, context, threshold)
    return emitted


@functools.cache
def _program(items: tuple[tuple[str, str], ...], frozen: frozenset[tuple[str, str]], threshold: int) -> Program:
    """The program analysed once for all the selections and emissions of one round. The analysis is kept until the
    stage that asked for it replaces the round's text, or the fixed point is reached (cache_clear): a round that
    keeps nothing leaves it to the stage that runs next on the same text."""
    return Program(dict(items), frozen, threshold)


def _complexity_extractions(
    files: dict[str, str],
    want: set[TransformationKey] | None,
    frozen: frozenset[tuple[str, str]],
    context: dict[str, str],
    threshold: int,
) -> tuple[dict[str, str], list[Transformation]]:
    """The extractions for complexity of files: those that select_extractions selects in every candidate function
    (Program.selected). Returns the files with the extractions in want applied together (all of them when want is
    None) and those extractions as transformations. The extracted functions get names that are words of neither
    files nor context (_function_name)."""
    p = _program(tuple(sorted(files.items())), frozen, threshold)
    return _emitted(files, p, p.selected, want, (*files.values(), *context.values()))


def _flagged_extractions(
    files: dict[str, str],
    want: set[TransformationKey] | None,
    frozen: frozenset[tuple[str, str]],
    context: dict[str, str],
    threshold: int,
) -> tuple[dict[str, str], list[Transformation]]:
    """The extractions for flagged lines of files (Program.flagged_extractions), with want and the result as in
    _complexity_extractions; the extracted functions are named in the same way."""
    p = _program(tuple(sorted(files.items())), frozen, threshold)
    return _emitted(files, p, p.flagged_extractions, want, (*files.values(), *context.values()))


def _emitted(
    files: dict[str, str], p: Program, plans: list[Plan], want: set[TransformationKey] | None, texts: tuple[str, ...]
) -> tuple[dict[str, str], list[Transformation]]:
    """Emits, together, those of the planned extractions that are in want (all of them when want is None): the
    files with them applied, and the extractions as transformations. A file without an extraction is returned as
    it is. texts: the texts whose words the name of an extracted function avoids (_function_name)."""
    transformations: list[Transformation] = []
    edits: dict[str, list[Edit]] = defaultdict(list)
    taken: dict[str, set[str]] = defaultdict(set)  # per file, the names given to its extractions so far
    for plan in plans:
        u = plan.function
        names = _fresh_names(files[u.path], u.qualname, plan.extractions, taken[u.path], texts)
        made = [
            Transformation("outline", u.path, u.qualname, (r.span.line, r.span.end_line), helper=names[r].function)
            for r in plan.extractions
        ]
        kept = [(r, m) for r, m in zip(plan.extractions, made, strict=True) if want is None or _key(m) in want]
        if kept:
            edits[u.path] += _extraction_edits(files[u.path], [r for r, _ in kept], names, p.top_level(u), plan.fn)
            transformations += [m for _, m in kept]
    return {f: _edited(t, edits[f]) if f in edits else t for f, t in files.items()}, transformations


def excess_and_size(files: dict[str, str], threshold: int) -> tuple[int, int]:
    """(excess, size) of files: the sum over the analyser's functions of the complexity above threshold, and the sum
    over them of the size of the normal form (module docstring, "Cost")."""
    p = Program(files, frozenset(), threshold)
    costs = [_complexity_and_size(p.fn(u), p.expansions[u.path]) for u in p.functions]
    return _excess(costs, threshold), sum(c.size for c in costs)


def cost(files: dict[str, str], threshold: int) -> tuple[int, int, int]:
    """The cost (excess, flagged, size) of files under threshold, compared lexicographically: the two numbers of
    excess_and_size and, between them, the number of lines the analyser flags (analyser.flagged)."""
    excess, size = excess_and_size(files, threshold)
    return excess, analyser.flagged(files), size
