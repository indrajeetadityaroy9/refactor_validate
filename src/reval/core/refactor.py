"""The Refactor stage of ReVal: the cost of a program's text, and the transformations that lower it.

Cost. cost(files) = (excess, flagged, size), compared lexicographically.
  excess   the excess complexity: the sum, over the analyser's functions (analyser.functions), of the amount by which
           the function's cyclomatic complexity is above the analyser's threshold (analyser.THRESHOLD). The complexity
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
read from the syntax (Program.fragments): falling through is `continue` where r ends the body of its loop with
nothing left to run before the loop's head, and `return None` where r so ends the function's body; `break` is
`return None` where its loop so ends the function's body.

Extractable fragments. A fragment r is extractable when all of the following hold (Program.fragments checks them).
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
from collections.abc import Callable
from dataclasses import dataclass, field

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


def frame(scope: ast.AST) -> dict[int, tuple[ast.stmt, bool, list[ast.stmt]]]:
    """id(statement list) of scope's own statements -> (its owning statement, whether it is that statement's body, the
    statement list holding the owner)."""
    return {id(b): (s, b is getattr(s, "body", None), body) for body in blocks(scope) for s in body for b in _owned(s)}


def climb(block: list[ast.stmt], owner: dict) -> list[tuple[ast.stmt, bool, list[ast.stmt]]]:
    """The statements enclosing block, innermost first (frame's entries)."""
    out = []
    while (o := owner.get(id(block))) is not None:
        out.append(o)
        block = o[2]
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


def occurrences(scope: ast.AST) -> dict[str, list[tuple]]:
    """Every occurrence (node, nested, parent, parent field, in f-string) of every name in scope's subtree (its body; a
    function's own parameters, decorators, annotations and type parameters as nested)."""
    out: dict[str, list[tuple]] = defaultdict(list)

    def visit(node: ast.AST, nested: bool, fstring: bool, parent: ast.AST | None, field_: str | None) -> None:
        for n in ([node.id] if isinstance(node, ast.Name) else []) + bound(node):
            out[n].append((node, nested, parent, field_, fstring))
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


def _inline_single_reads(t: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """One round of the normal form's inlining in t and its nested defs: each binding that is read exactly once (see
    the module docstring) is replaced by its expression at that read; the bindings inlined in one round do not
    overlap. Returns whether anything changed."""
    changed = _split_tuple_assignments(t)
    found = []
    for scope in [t, *(n for n in ast.walk(t) if isinstance(n, FUNCS) and n is not t)]:
        occ, owner = occurrences(scope), frame(scope)
        for body in blocks(scope):
            for i, s in enumerate(body):
                if not (isinstance(s, ast.Assign) and len(s.targets) == 1 and isinstance(s.targets[0], ast.Name)):
                    continue
                os_ = occ[s.targets[0].id]
                if not all(isinstance(o[0], ast.Name) and not o[1] for o in os_):
                    continue
                mine = {id(o[0]): o for o in os_}
                hits = lambda n, mine=mine: [mine[id(x)] for x in ast.walk(n) if id(x) in mine]
                j = next((k for k in range(i + 1, len(body)) if hits(body[k])), None)
                if j is None or len(hit := hits(body[j])) != 1 or not isinstance(hit[0][0].ctx, ast.Load):
                    continue
                load, _, parent, field_, fstring = hit[0]
                if fstring or any(isinstance(v, ast.NamedExpr) for v in ast.walk(s.value)):
                    continue
                after = list(body[j + 1 :])  # what may run after body[j] completes, up to the scope's end
                for a, isbody, blk in climb(body, owner):
                    if isinstance(a, LOOPS):
                        after.append(a)
                    elif isinstance(a, TRIES):
                        after += [*a.handlers, *a.orelse, *a.finalbody] if isbody else a.finalbody
                    after += blk[blk.index(a) + 1 :]
                if any(o[0] is not s.targets[0] and o[0] is not load for r in after for o in hits(r)):
                    continue
                found.append((s, body, load, parent, field_))
    chosen = []
    for f in found:
        if not any(any(n is f[2] for n in ast.walk(c[0])) or any(n is c[2] for n in ast.walk(f[0])) for c in chosen):
            chosen.append(f)
    for s, body, load, parent, field_ in chosen:
        _replace(parent, field_, load, s.value)
        body.remove(s)
    return changed or bool(chosen)


def _conj(tests: list[ast.expr], op: type[ast.boolop]) -> ast.expr | None:
    """The `and`/`or` of tests; None (no test, irrefutable) when tests is empty."""
    return None if not tests else tests[0] if len(tests) == 1 else ast.BoolOp(op(), tests)


def _call(f: str, *args: ast.expr) -> ast.Call:
    return ast.Call(ast.Name(f, ast.Load()), list(args), [])


def pattern(p: ast.pattern, s: ast.expr) -> tuple[ast.expr | None, list[tuple[str, ast.expr]]]:
    """The if-test equivalent to `case p` on subject s (None when p is irrefutable) and its captures (name,
    expression)."""
    eq = lambda op, v: ast.Compare(s, [op], [v])
    match p:
        case ast.MatchValue(value=v):
            return eq(ast.Eq(), v), []
        case ast.MatchSingleton(value=v):
            return eq(ast.Is(), ast.Constant(v)), []
        case ast.MatchAs(pattern=None, name=n):
            return None, [(n, s)] if n else []
        case ast.MatchAs(pattern=q, name=n):
            t, b = pattern(q, s)
            return t, b + [(n, s)]
        case ast.MatchOr(patterns=ps):
            alts = [pattern(q, s) for q in ps]
            return (None if any(t is None for t, _ in alts) else _conj([t for t, _ in alts], ast.Or)), alts[0][1]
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


class _ChainExpansion:
    """The chain expansion of the normal form, for the functions of one module: each `match`, and each table call
    `T[e](args)` of a literal table T (written inline, or a module-level name bound exactly once in the file, to a
    literal) in a statement that owns no statement list, outside nested scopes, becomes an if/elif chain. Any other
    call through a subscript is left as it is (dynamic dispatch)."""

    def __init__(self, module: ast.Module) -> None:
        names, stores, self.taken = [], [], set()
        for n in ast.walk(module):
            names += bound(n)
            if isinstance(n, ast.Name):
                self.taken.add(n.id)
                stores += [n.id] * (not isinstance(n.ctx, ast.Load))
        binds = Counter(names + stores)
        self.tables = {
            s.targets[0].id: s.value
            for s in module.body
            if isinstance(s, ast.Assign)
            and len(s.targets) == 1
            and isinstance(s.targets[0], ast.Name)
            and binds[s.targets[0].id] == 1
            and _literal(s.value)
        }
        self.taken |= set(names)
        self.fresh = 0
        self.function_lines: set[int] = set()  # the def lines of the file's functions, as the analyser reports them

    def entries(self, t: ast.expr) -> list[tuple[ast.expr, ast.expr]] | None:
        """(key, function) entries of a literal table expression, a later duplicate key winning; None if t is none."""
        v = self.tables.get(t.id) if isinstance(t, ast.Name) else t if _literal(t) else None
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
                sub = dict(b)
                g = ast.NodeTransformer()
                g.visit_Name = lambda n, sub=sub: copy.deepcopy(sub[n.id]) if n.id in sub else n
                t = _conj([x for x in (t, g.visit(copy.deepcopy(c.guard))) if x is not None], ast.And)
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
                new = (
                    self.match(s)
                    if isinstance(s, ast.Match)
                    else None
                    if isinstance(s, DEFS) or _owned(s)
                    else self.table_call(s)
                )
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
    must carry their origin, as _tree sets it). A nested def that the analyser reports as a function of its own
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
    while expansion.step(t) | _inline_single_reads(t):
        pass
    return [n for n in ast.walk(t) if isinstance(n, KINDS)]


def _complexity_and_size(fn: ast.FunctionDef | ast.AsyncFunctionDef, expansion: _ChainExpansion) -> tuple[int, int]:
    """(complexity, size) of fn. The complexity is 1 plus the decisions of fn's normal form (`match` and literal
    tables as their if/elif chains, the decisions of nested defs included) plus those of its own defaults and
    annotations; the size is the number of nodes of the normal form."""
    ns = normal_form(fn, expansion)
    return 1 + _signature_decisions(fn) + sum(map(decisions, ns)), len(ns)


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


@dataclass(eq=False)
class Fragment:
    """The fragment block[i:j] of one statement list of a function, with what the extractability check
    (Program.fragments) established about it. r below is this fragment."""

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
    # r's own return/break/continue statements that leave it, in text order: (statement, kind, the names r bound there)
    exits: list[tuple[ast.stmt, str, set[str]]] = field(default_factory=list)
    bound: dict = field(default_factory=dict)  # (id(block), i) -> the names r has bound before block[i]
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

    def span(self) -> tuple[int, int, int, int]:
        return (*start(self.stmts[0]), self.stmts[-1].end_lineno, self.stmts[-1].end_col_offset)

    def holds(self, r: Fragment) -> bool:
        return r is not self and self.span()[:2] <= r.span()[:2] and r.span()[2:] <= self.span()[2:]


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


def _call_site(
    c: Fragment, names: tuple[str, str, str, str, dict[str, str]], ctx: Fragment | None, ind: str, step: str
) -> list[str]:
    """The lines of the call site of fragment c, at indentation ind (step: one indentation level). The call site
    stands in the extracted function of fragment ctx, or in the original function when ctx is None. names holds, for
    c: the name of its extracted function, of the exit-class index, of the returned value, of the sentinel, and the
    temporary of each optional output (_fresh_names).

    The lines are: the call, with its result bound to the exit-class index (when c has several classes), the
    returned value (when a class of c returns) and c's outputs (an optional output as its temporary); then, per
    optional output, its assignment from the temporary unless the temporary is the sentinel (one test each), and
    the deletion of the temporaries; then the jump of each exit class (_exit_statement), under one test per class
    except the last. That makes (number of classes − 1) + (number of optional outputs) decisions. Falling through
    needs no jump, and neither does `continue` where c ends the body of a loop it stands in. A fragment that no
    class leaves (it raises) becomes `return h(ins)`, so that nothing after it is reachable, as in the original. A
    fragment that yields is delegated to with `yield from`."""
    name, exit_, val, sentinel, temps = names
    cs, call = c.classes, "yield from " * c.yields + f"{name}({', '.join(c.ins)})"
    value = f"({call})" if c.yields else call  # the call where a statement returns it
    here = set(c.outs) - set(c.optional) | (
        ctx.bound.get((id(c.block), c.i), set()) | set(ctx.ins) if ctx is not None else set()
    )
    stays = ctx is None or c.loop is not ctx.loop  # c's break/continue do not leave ctx

    def jump(k: str, value: str | None = None) -> str:
        return _exit_statement(None if stays and k != "ret" else ctx, k, value, here)

    if not cs:
        return [f"{ind}return {value}"]
    if cs == ["ret"]:
        return [ind + jump("ret", value)]
    slots = [exit_] * (len(cs) > 1) + [val] * ("ret" in cs) + [temps.get(o, o) for o in c.outs]
    lines = [ind + f"{', '.join(slots)} = " * bool(slots) + call]
    for o in c.optional:
        lines += [f"{ind}if {temps[o]} is not {sentinel}:", f"{ind}{step}{o} = {temps[o]}"]
    lines += [f"{ind}del {', '.join(temps[o] for o in c.optional)}"] * bool(c.optional)
    free = ["fall"] + ["cont"] * (c.tail and stays)  # the exit classes that control reaches without a jump
    last = next((k for k in cs if k in free), cs[-1])
    for k in cs:
        if k != last:
            lines += [f"{ind}if {exit_} == {cs.index(k)}:", ind + step + jump(k, val * (k == "ret") or None)]
    return lines if last in free else [*lines, ind + jump(last, val * (last == "ret") or None)]


def select_extractions(
    body: list[ast.stmt],
    weights: dict[int, int],
    extra: int,
    outer: list[int],
    fragment: Callable[[list[ast.stmt], int, int], Fragment],
) -> list[Fragment]:
    """The selected extractions of one function, outermost first: the exact minimum, by dynamic programming, of
    (excess, number of extracted functions, sum of squared complexities, size), compared lexicographically, over the
    sets of extractable fragments of the function's statement lists in which any two fragments are nested or
    disjoint.

    A part is the function itself or one extracted function. A part with D decisions has complexity c = 1 + D and
    excess max(0, c − threshold). Among the sets of least excess, the one with the fewest extracted functions wins
    (no extraction is made for one decision where an extraction already made can hold it); then the one with the
    most even parts, that is, the least sum of c² over all parts (the same decisions spread out leave each part room
    below the threshold instead of leaving one part exactly at it); then the one of least size.

    Every component of the key is a sum over the parts, so keeping the least key per state is exact. A table is
    indexed by the number of decisions D that a sequence of statements adds to the part it stands in (the open
    part); each entry is the least (excess, extracted functions, sum of squares, size) of the parts already closed
    inside that sequence, with the fragments extracted. Closing a part with D decisions adds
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
    memo: dict[tuple, list] = {}
    totals: dict[int, int] = {}

    def closed(t: list, around: tuple[int, ...] = (0,)) -> tuple:
        """The best way to close the part whose open table is t: (excess, extracted functions, sum of squares, size,
        extracted fragments), the part's own contribution included."""
        return min(
            (
                (
                    v[0] + sum(max(0, 1 + s + o - analyser.THRESHOLD) for o in around),
                    v[1],
                    v[2] + sum((1 + s + o) ** 2 for o in around),
                    v[3],
                    v[4],
                )
                for s, v in enumerate(t)
                if v is not None
            ),
            key=lambda v: v[:4],
        )

    def decisions_in(s: ast.stmt) -> int:
        if id(s) not in totals:
            totals[id(s)] = weights.get(id(s), 0) + sum(decisions_in(x) for b in _owned(s) for x in b)
        return totals[id(s)]

    def one(d: int, x: int = 0, h: int = 0, q: int = 0, n: int = 0, extractions: tuple = ()) -> list:
        return [None] * d + [(x, h, q, n, extractions)]

    def join(a: list, b: list) -> list:
        t = [None] * (len(a) + len(b) - 1)
        for s1, v1 in enumerate(a):
            if v1 is not None:
                for s2, v2 in enumerate(b, s1):
                    if v2 is not None:
                        v = (v1[0] + v2[0], v1[1] + v2[1], v1[2] + v2[2], v1[3] + v2[3], v1[4] + v2[4])
                        if t[s2] is None or v[:4] < t[s2][:4]:
                            t[s2] = v
        return t

    def table(block: list[ast.stmt], i: int, j: int, part: bool = False) -> list:
        """The table of block[i:j] in the open part. part: block[i:j] is the whole body of a part, so it is not
        itself a fragment to extract from that part."""
        if i == j:
            return one(0)
        if (id(block), i, j, part) not in memo:
            t = one(weights.get(id(block[i]), 0))
            for b in _owned(block[i]):
                t = join(t, table(b, 0, len(b)))
            t = join(t, table(block, i + 1, j))
            for k in range(i + 1, j + 1 - part):
                if any(decisions_in(s) for s in block[i:k]) and (r := fragment(block, i, k)).extractable:
                    x, h, q, n, extractions = closed(table(block, i, k, True))
                    call_decisions = max(0, len(r.classes) - 1) + len(r.optional)
                    u = join(one(call_decisions, x, h + 1, q, n + r.added_nodes, (r, *extractions)), table(block, k, j))
                    t = [
                        a if b is None or (a is not None and a[:4] <= b[:4]) else b
                        for a, b in itertools.zip_longest(t, u)
                    ]
            memo[(id(block), i, j, part)] = t
        return memo[(id(block), i, j, part)]

    return list(closed(join(one(extra), table(body, 0, len(body), True)), (0, *outer))[4])


def _edited(text: str, edits: list[tuple[int, int, tuple[str, ...]]]) -> str:
    """text with the line edits applied. An edit (a, b, new) replaces lines [a, b] by new; b = a − 1 inserts before
    line a. Edits are applied from the bottom up, and at one line the inserts before the replacements."""
    ls = text.split("\n")
    for a, b, new in sorted(edits, key=lambda e: (e[0], e[1] >= e[0]), reverse=True):
        ls[a - 1 : b] = list(new)
    return "\n".join(ls)


# digest of an emitted text and of the lines read in it -> their (excess, size)
_EXCESS_AND_SIZE: dict[bytes, tuple[int, int]] = {}


@functools.lru_cache(maxsize=4096)
def _counted(text: str) -> int:
    """The number of counted nodes of text, parsed once per text (the call site and returns of a fragment are one
    of a few texts)."""
    return sum(isinstance(n, KINDS) for n in ast.walk(ast.parse(text)))


def _tree(text: str) -> ast.Module:
    """text parsed, with the origin (line, column) set on each counted node."""
    tree = ast.parse(text)
    for n in ast.walk(tree):
        if isinstance(n, KINDS):
            n._origin = (n.lineno, n.col_offset)
    return tree


def _fresh_names(
    text: str, base: str, extractions: list[Fragment], taken: set[str], words: frozenset[str]
) -> dict[int, tuple[str, str, str, str, dict[str, str]]]:
    """Fresh names in text for each extraction, by id(fragment): the name of its extracted function (_function_name;
    words: _lexicon) and, where its call site needs them, the names of the exit-class index, of the returned value,
    of the sentinel (a module-level name, so it is no word of words either) and of the temporary of each optional
    output."""
    return {
        id(r): (
            _function_name(text, base, r.outs, taken, words),
            _fresh(text, "exit", taken) if len(r.classes) > 1 else "",
            _fresh(text, "value", taken) if len(r.classes) > 1 and "ret" in r.classes else "",
            _fresh(text, "unbound", taken, words) if r.optional else "",
            {o: _fresh(text, o, taken) for o in r.optional},
        )
        for r in extractions
    }


def _excess_and_size_after(p: Program, u: analyser.Function, extractions: list[Fragment]) -> tuple[int, int]:
    """(excess, size) of what the given extractions of function u change in u's file: the extracted functions and
    the top-level statement that holds u. Both are computed on the emitted text itself, so everything the emission
    changes is counted: what the normal form inlines across a call site, a def that an extraction moves to the top
    level of its extracted function, and the decisions of a nested function counted in its parent. The name of an
    extracted function enters neither number."""
    text, top = p.files[u.path], p.top_level(u)
    names = _fresh_names(text, u.qualname, extractions, set(), frozenset())
    new = _edited(text, _extraction_edits(text, extractions, names, top, p.fn(u)))
    a, b = start(top)[0], top.end_lineno + new.count("\n") - text.count("\n")
    digest = hashlib.sha256(f"{a} {b}\0{new}".encode()).digest()
    if digest not in _EXCESS_AND_SIZE:
        tree = _tree(new)
        expansion = _ChainExpansion(tree)
        expansion.function_lines = set(analyser.starts(new))
        costs = [
            _complexity_and_size(fn, expansion)
            for (_, line), fn in _defs(tree).items()
            if a <= line <= b and line in expansion.function_lines
        ]
        _EXCESS_AND_SIZE[digest] = sum(max(0, c - analyser.THRESHOLD) for c, _ in costs), sum(n for _, n in costs)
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


def _tables(t: symtable.SymbolTable, parent: symtable.SymbolTable | None = None) -> list:
    """(table, parent table) of t and every table nested in it."""
    return [(t, parent)] + [x for c in t.get_children() for x in _tables(c, t)]


class Program:
    """A program analysed for one round of extractions: per file its tree (each counted node with its origin), its
    symbol tables and its chain expansion; the analyser's functions; and the extractions selected in the round.
    frozen holds the functions, as (path, qualname), that no transformation may extract from."""

    def __init__(self, files: dict[str, str], frozen: frozenset[tuple[str, str]]) -> None:
        self.files, self.frozen = files, frozen
        self.trees = {f: _tree(t) for f, t in files.items()}
        self.analysis = analyser.analyse(files)
        self.functions = self.analysis.functions
        self.defs = {f: _defs(t) for f, t in self.trees.items()}
        self.expansions = {f: _ChainExpansion(t) for f, t in self.trees.items()}
        for u in self.functions:
            self.expansions[u.path].function_lines.add(u.start)
        self.owners: dict[int, tuple] = {}  # id(def) -> what owner() computed for it

    @functools.cached_property
    def tables(self) -> dict[str, list]:
        return {f: _tables(symtable.symtable(t, f, "exec")) for f, t in self.files.items()}

    @functools.cached_property
    def ftable(self) -> dict[tuple[str, str, int], tuple]:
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

    def owner(self, path: str, g: ast.FunctionDef | ast.AsyncFunctionDef) -> tuple:
        """What `fixed` needs to know about function g, some of whose variables a nested function reads: what is
        definitely bound before each of g's own statements; the nodes of g's own code that bind each name; the names
        that a scope nested in g declares nonlocal or assigns as free variables; the position (statement list,
        index) of each of g's own statements; and g's frame (see frame)."""
        if id(g) in self.owners:
            return self.owners[id(g)]
        table = self.ftable[(path, g.name, g.lineno)][0]
        a = g.args
        flow = Flow({s.get_name() for s in table.get_symbols() if s.is_local()}, {})
        flow.block(
            g.body, {p.arg for p in (*a.posonlyargs, *a.args, a.vararg, *a.kwonlyargs, a.kwarg) if p is not None}
        )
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
        rebound = {
            s.get_name()
            for t, _ in _tables(table)[1:]
            for s in t.get_symbols()
            if s.is_nonlocal() or (s.is_free() and s.is_assigned())
        }
        self.owners[id(g)] = out = (
            flow.at,
            bindings,
            rebound,
            {id(s): (b, i) for b in blocks(g) for i, s in enumerate(b)},
            frame(g),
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
            for k in range(1, len(above)):
                if isinstance(g := above[k], FUNCS):
                    table = self.ftable[(path, g.name, g.lineno)][0]
                    if v in table.get_identifiers() and table.lookup(v).is_local():
                        at, bindings, rebound, where, frame_ = self.owner(path, g)
                        d = above[k - 1]
                        block, i = where[id(d)]
                        loops = [s for s, _, _ in climb(block, frame_) if isinstance(s, LOOPS)]
                        own = isinstance(d, FUNCS) and not d.decorator_list and not loops
                        if (
                            v not in rebound
                            and all(
                                (n is d and own)
                                or (
                                    (n.end_lineno, n.end_col_offset) <= (d.lineno, d.col_offset)
                                    and not any((lp.lineno, lp.col_offset) <= (n.lineno, n.col_offset) for lp in loops)
                                )
                                for n in bindings.get(v, ())
                            )
                            and ((own and d.name == v) or v in at.get((id(block), i), ()))
                        ):
                            out.add(v)
                        break
                    if v not in table.get_identifiers() or not table.lookup(v).is_free():
                        break
        return out

    def fn(self, u: analyser.Function) -> ast.FunctionDef | ast.AsyncFunctionDef:
        return self.defs[u.path][(u.qualname, u.start)]

    def top_level(self, u: analyser.Function) -> ast.stmt:
        """The top-level statement that holds function u."""
        return next(s for s in self.trees[u.path].body if start(s)[0] <= u.start <= s.end_lineno)

    def fragments(self, u: analyser.Function) -> tuple:
        """What the selection needs of function u, as (fn, fragment, unbound_locals, weights, extra): fn is u's def;
        fragment(block, i, j) is the fragment block[i:j] with the result of the extractability check (module
        docstring, "Extractable fragments"); unbound_locals(extractions) gives the locals that u would still name
        with no binding left once the extractions are made; weights maps id(statement) to the decisions the
        statement holds outside its statement lists, and extra is the number of decisions of u outside its
        statements."""
        fn, lines = self.fn(u), self.files[u.path].split("\n")
        table, parent = self.ftable[(u.path, fn.name, fn.lineno)]
        syms = table.get_symbols()
        local = {s.get_name() for s in syms if s.is_local()}
        glob = {s.get_name() for s in syms if s.is_declared_global()}
        frees = {s.get_name() for s in syms if s.is_free()}
        fixed = self.fixed(u.path, fn, frees) if frees else frees
        a = fn.args
        params = {p.arg for p in (*a.posonlyargs, *a.args, a.vararg, *a.kwonlyargs, a.kwarg) if p is not None}
        flow = Flow(local, {})
        flow.block(fn.body, params)
        before_at, flow.at = flow.at, None
        owner = frame(fn)
        walks: dict[int, list[ast.AST]] = {}  # id(statement) -> its nodes, read once per statement
        owns: dict[int, list[ast.AST]] = {}  # id(statement) -> its own nodes (_own_nodes)

        def walk(s: ast.stmt) -> list[ast.AST]:
            if id(s) not in walks:
                walks[id(s)] = list(ast.walk(s))
            return walks[id(s)]

        def owned(s: ast.stmt) -> list[ast.AST]:
            if id(s) not in owns:
                owns[id(s)] = _own_nodes(s)
            return owns[id(s)]

        every = [n for s in fn.body for n in walk(s)]
        mentions = [(id(n), n.id) for n in every if isinstance(n, ast.Name)]
        # the nodes that bind names, each with its position and the names it binds
        binders = [
            (id(n), (n.lineno, n.col_offset), set(ns))
            for n in every
            if getattr(n, "lineno", None) is not None
            and (ns := [n.id] if isinstance(n, ast.Name) and not isinstance(n.ctx, ast.Load) else _names_bound(n))
        ]
        captured = {sc: fr for s in fn.body for sc, fr in closures(s).items()}
        in_class = parent.get_type() == "class"
        names = validator.names_of(self.files[u.path])
        introspect = validator.reads_own(every, names) or any(
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Name)
            and (
                n.func.id in validator.OWN
                or (n.func.id in validator.BARE and not (n.args and not isinstance(n.args[0], ast.Starred)))
            )
            for n in every
        )
        leveled = {id(k) for k, _ in validator.levels(every, names)}

        def continuation(block: list[ast.stmt]) -> list[tuple[str, list[ast.AST]]]:
            """What may run after block completes normally (exceptions aside), as segments tagged for
            Flow.exposed_of."""
            segs: list[tuple[str, list[ast.AST]]] = []
            for s, isbody, blk in climb(block, owner):
                looped = isinstance(s, LOOPS) and isbody
                if looped:
                    segs.append(("loop", [s]))
                elif isinstance(s, TRIES) and block is not s.finalbody:
                    segs += [("seq", s.orelse)] * isbody + [("seq", s.finalbody)]
                segs.append(("after" if looped else "seq", blk[blk.index(s) + 1 :]))
                block = blk
            return segs

        def stored(nodes: list[ast.AST]) -> set[str]:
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

        flows: dict[tuple[int, int], tuple[Flow, list[tuple[set[str] | None, frozenset[str]]]]] = {}

        def flowed(block: list[ast.stmt], i: int, j: int) -> tuple[Flow, set[str] | None, frozenset[str]]:
            """The flow over block[i:j] starting with nothing bound: (the flow, what is bound at its end, the names
            it exposes). There is one Flow object per (block, i), which walks each statement once, so the flow of a
            fragment is the flow of its prefix plus one statement. Its `exits` and `at` therefore also hold the
            entries of every shorter fragment; each entry is written once and is read by statement or block of the
            fragment asked for. The flow stops where a statement cannot complete, as Flow.block does."""
            if (id(block), i) not in flows:
                flows[(id(block), i)] = (Flow(local, {}), [(set(), frozenset())])
            f, states = flows[(id(block), i)]
            while len(states) <= j - i:
                D = states[-1][0]
                D = None if D is None else f.stmt(block[i + len(states) - 1], set(D))
                states.append((D, frozenset(f.exposed)))
            return (f, *states[j - i])

        writes_of: dict[int, set[str]] = {}  # id(statement) -> the names its own nodes bind

        def wrote(s: ast.stmt) -> set[str]:
            if id(s) not in writes_of:
                writes_of[id(s)] = stored(owned(s))
            return writes_of[id(s)]

        frozen_starts = [f.start for f in self.functions if f.path == u.path and (f.path, f.qualname) in self.frozen]
        reads: dict[tuple, set[str]] = {}  # key of a continuation -> the locals read along it before a definite write

        def exposed(key: tuple, segments: list[tuple[str, list[ast.AST]]]) -> set[str]:
            """flow.exposed_of(segments), computed once per continuation (key identifies segments)."""
            if key not in reads:
                reads[key] = flow.exposed_of(segments)
            return reads[key]

        def extractable(r: Fragment) -> bool:
            """Whether fragment r is extractable (module docstring, "Extractable fragments"). When it is, r's exits,
            inputs, outputs and added nodes are set."""
            st, rest = r.stmts, r.block[r.j :]
            first, last = st[0], st[-1]
            line, col = start(first)
            tail = lines[last.end_lineno - 1].encode()[last.end_col_offset :].strip()
            walked = [n for s in st for n in walk(s)]
            inside = {id(n) for n in walked}
            if (
                introspect
                or any(line <= s <= last.end_lineno for s in frozen_starts)
                or (lines[line - 1].encode()[:col].strip())
                or (tail and not tail.startswith(b"#"))
                or (len(st) == 1 and isinstance(first, ast.Return))
                or (first is fn.body[0] and ast.get_docstring(fn, clean=False) is not None)
            ):
                return False
            own = [n for s in st for n in owned(s)]
            if any(
                isinstance(n, ast.Await | ast.AsyncFor | ast.AsyncWith | ast.Global | ast.Nonlocal)
                or (isinstance(n, COMPS) and any(g.is_async for g in n.generators))
                for n in own
            ):
                return False
            guards = (*TRIES, ast.With)
            r.yields = any(isinstance(n, ast.Yield | ast.YieldFrom) for n in own)
            if r.yields and (
                isinstance(fn, ast.AsyncFunctionDef)
                or fn.decorator_list
                or any(isinstance(s, guards) for s, _, _ in climb(r.block, owner))
                or any(
                    isinstance(y, ast.Yield | ast.YieldFrom)
                    for t in own
                    if isinstance(t, guards)
                    for y in _own_nodes(t)
                )
            ):
                return False
            for n in walked:
                if (
                    (isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "super" and not n.args)
                    or (isinstance(n, ast.Name) and n.id == "__class__")
                    or (id(n) in leveled)
                ):
                    return False
                if in_class and any(
                    i.startswith("__") and not i.endswith("__")
                    for i in (
                        [n.id]
                        if isinstance(n, ast.Name)
                        else [n.attr]
                        if isinstance(n, ast.Attribute)
                        else [n.arg]
                        if isinstance(n, ast.arg)
                        else [n.name]
                        if isinstance(n, DEFS)
                        else []
                    )
                ):
                    return False  # a class-private name is mangled inside the class only
            # r's exits, and which of them continue at the same point
            looped = {id(b) for lp in own if isinstance(lp, LOOPS) for b in breaks(lp.body)}
            leaving = [
                (n, "ret" if isinstance(n, ast.Return) else "brk" if isinstance(n, ast.Break) else "cont")
                for n in own
                if isinstance(n, ast.Return) or (isinstance(n, ast.Break | ast.Continue) and id(n) not in looped)
            ]
            exp, r.end, shown = flowed(r.block, r.i, r.j)
            chain = climb(r.block, owner)

            def onward(block: list[ast.stmt], k: int, ok: bool) -> tuple[bool, bool, int | None]:
                """Where control is after the end of block (chain[k:] are the statements around block; ok: nothing
                has run since r was left): (control is at the head of the innermost loop, control is at the end of
                the function, the index of that loop in chain). Both hold only if nothing runs on the way except the
                `with` exits that a jump to the same point would run too. After a try with a `finally`, or after the
                body of a try with an else block, control is at a point of its own (the validator applies the same
                rule, validator.after)."""
                for at in range(k, len(chain)):
                    s, isbody, blk = chain[at]
                    if isinstance(s, LOOPS) and isbody:
                        return ok, False, at
                    ok = (
                        ok
                        and not blk[blk.index(s) + 1 :]
                        and not (isinstance(s, TRIES) and (s.finalbody or (block is s.body and s.orelse)))
                    )
                    block = blk
                return False, ok, None

            r.tail, ends, at = onward(r.block, 0, not rest)
            r.loop = chain[at][0] if at is not None else None
            kinds = {k for _, k in leaving} | ({"fall"} if r.end is not None else set())
            r.exit_class = {k: k for k in kinds}
            if "fall" in kinds and ((r.tail and "cont" in kinds) or (ends and "ret" in kinds)):
                r.exit_class["fall"] = "cont" if r.tail else "ret"
            if {"brk", "ret"} <= kinds and onward(
                chain[at][2], at + 1, not chain[at][2][chain[at][2].index(r.loop) + 1 :]
            )[1]:
                r.exit_class["brk"] = "ret"
            names = {n.id for n in own if isinstance(n, ast.Name)} | {
                x for n in own if isinstance(n, COMPS) and not isinstance(n, ESCAPING) for x in scope_frees(n)[0]
            }
            outside = {x for i, x in mentions if i not in inside}
            writes = set().union(*(wrote(s) for s in st)) & (local | glob)
            for sc, (fr, _) in captured.items():
                if sc in inside:
                    names |= fr
                else:
                    outside |= fr
            free = names & frees  # the variables of functions around this function that r names
            if free - fixed:
                return False
            end = r.span()[2:]
            inloop = {id(n) for s, _, _ in chain if isinstance(s, LOOPS) for n in walk(s)}
            # a cell that r shares with a closure outside r is passed by value: neither r nor any scope that reaches
            # the cell binds it
            if any(
                sc not in inside and fr & local & (names | writes) & (rebound | writes)
                for sc, (fr, _) in captured.items()
            ):
                return False
            # the locals stored outside r at a place that may run after r: later in the text, or in a loop around r
            later = set().union(*(ns for m, pos, ns in binders if m not in inside and (pos > end or m in inloop)))
            if any(isinstance(s, LOOPS) for s, _, _ in chain):
                later |= writes  # r runs again in the same frame: its own stores are stores in a loop around it
            # a closure made in r would share the function's cell: it may not declare nonlocal a local mentioned
            # outside r, nor capture a local stored later
            if any(sc in inside and (nl & local & outside or fr & local & later) for sc, (fr, nl) in captured.items()):
                return False
            before = before_at.get((id(r.block), r.i))  # None: control flow never reaches r
            ins = set(shown)
            if before is None or ins - before:
                return False  # r reads a local that is not definitely bound before it
            deleted = {
                n.id if isinstance(n, ast.Name) else n.name
                for n in own
                if (isinstance(n, ast.Name) and isinstance(n.ctx, ast.Del))
                or (isinstance(n, ast.ExceptHandler) and n.name)
            }
            # per exit class: what runs after that exit, and what r has bound at each exit of the class
            after_exit = {"fall": [("seq", rest), *continuation(r.block)]}
            if at is not None:
                after = chain[at][2][chain[at][2].index(r.loop) + 1 :]
                after_exit |= {
                    "cont": [("loop", [r.loop]), ("after", after), *continuation(chain[at][2])],
                    "brk": [("seq", after), *continuation(chain[at][2])],
                }
            at_exit: dict[str, list[set[str]]] = defaultdict(list)
            for k, D in [("fall", r.end)] * (r.end is not None) + [
                (k, exp.exits[id(n)]) for n, k in leaving if id(n) in exp.exits
            ]:
                at_exit[r.exit_class[k]].append(D)
            outs, optional = set(), set()
            for k, Ds in at_exit.items():
                if k != "ret":
                    # what runs after an exit depends on r's block and, where r falls through, on where r ends
                    o = writes & exposed((id(r.block), k, r.j if k == "fall" else None), after_exit[k])
                    if o & deleted:
                        return False  # r deletes a local that may be read after this exit
                    # bound neither at an exit nor before r: r binds it on some paths only (an optional output)
                    optional |= set().union(*(o - D - before for D in Ds))
                    ins |= set().union(*(o - D for D in Ds))
                    outs |= o
            if any(sc in inside and fr & optional for sc, (fr, _) in captured.items()):
                return False  # a closure made in r would read the sentinel where the name is unbound
            ins -= optional
            # the result of the extracted function is built before a `finally` of r's own runs, so such a `finally`
            # may not name an output when an exit of r stands under it
            for t in own:
                if (
                    isinstance(t, TRIES)
                    and outs & {x.id for b in t.finalbody for x in ast.walk(b) if isinstance(x, ast.Name)}
                    and any(x is n for n, _ in leaving for b in (*t.body, *t.handlers, *t.orelse) for x in ast.walk(b))
                ):
                    return False
            for s, isbody, blk in chain:
                # an exception raised in r may be swallowed (by the __exit__ of a `with`, by the handlers of a `try`)
                # or pass a `finally`: what runs then must not read what r writes
                if isinstance(s, (ast.With, ast.AsyncWith, *TRIES)) and (isbody or getattr(s, "finalbody", None)):
                    segs = [
                        ("seq", list(getattr(s, "handlers", [])) if isbody else []),
                        ("seq", getattr(s, "finalbody", [])),
                    ]
                    if isbody:
                        segs += [("seq", blk[blk.index(s) + 1 :]), *continuation(blk)]
                    if writes & exposed((id(s), isbody), segs):
                        return False
            order: dict[str, int] = {}
            for n in sorted((n for n in own if isinstance(n, ast.Name)), key=lambda n: (n.lineno, n.col_offset)):
                order.setdefault(n.id, len(order))
            rank = lambda x: (order.get(x, len(order)), x)
            r.ins, r.outs, r.glob = sorted(ins | free, key=rank), sorted(outs, key=rank), sorted(writes & glob)
            r.optional = sorted(optional, key=rank)
            r.exits = sorted(
                ((n, k, exp.exits.get(id(n), set())) for n, k in leaving), key=lambda e: (e[0].lineno, e[0].col_offset)
            )
            r.bound, r.writes = exp.at, writes
            # the nodes the extraction adds: the call site, the def and its parameters, and the return that replaces
            # each exit statement (counted on a stand-in text with placeholder names)
            valued = [getattr(n, "value", None) is not None for n, _, _ in r.exits]
            temps = {o: f"t{i}" for i, o in enumerate(r.optional)}
            new = (
                _call_site(r, ("h", "k", "v", "s", temps), None, "", " ")
                + [f"def h({', '.join(r.ins)}):", " pass"]
                + [f" {' = '.join(r.optional)} = s"] * bool(r.optional)
                + [
                    " " + _exit_statement(r, k, "v" * v or None, D)
                    for (_, k, D), v in zip(r.exits, valued, strict=True)
                ]
                + [" " + _exit_statement(r, "fall", None, r.end) for _ in [0] if r.end is not None]
            )
            r.added_nodes = _counted("\n".join(new)) - 1 - len(valued) - sum(valued)
            return True

        rebound = set().union(*(nl for _, nl in captured.values()))  # the locals some nested scope declares nonlocal
        # id(statement) -> the decisions of the normal-form nodes the statement holds outside its statement lists
        weights: dict[int, int] = defaultdict(int)
        extra = _signature_decisions(fn)
        for v in normal_form(fn, self.expansions[u.path]):  # each node goes to its innermost statement, by origin
            s, lists = None, [fn.body]
            while (
                nxt := next(
                    (x for b in lists for x in b if start(x) <= v._origin < (x.end_lineno, x.end_col_offset)), None
                )
            ) is not None:
                s, lists = nxt, _owned(nxt)
            if s is None:
                extra += decisions(v)
            else:
                weights[id(s)] += decisions(v)
        memo: dict[tuple[int, int, int], Fragment] = {}

        def fragment(block: list[ast.stmt], i: int, j: int) -> Fragment:
            if (id(block), i, j) not in memo:
                memo[(id(block), i, j)] = r = Fragment(block, i, j)
                r.extractable = extractable(r)
            return memo[(id(block), i, j)]

        def unbound_locals(extractions: list[Fragment]) -> set[str]:
            """The locals of the function that it would still name, with no binding of them left in it, once the
            given extractions are made: they would stop being its locals."""
            top = [r for r in extractions if not any(c.holds(r) for c in extractions)]
            gone = {id(n) for r in top for s in r.stmts for n in ast.walk(s)}
            kept = [n for s in fn.body for n in _own_nodes(s) if id(n) not in gone]
            named = (
                {n.id for n in kept if isinstance(n, ast.Name)}
                | {x for r in top for x in r.ins}
                | {x for sc, (fr, _) in captured.items() if sc not in gone for x in fr}
            )
            return named & local - params - stored(kept) - {o for r in top for o in r.outs}

        return fn, fragment, unbound_locals, weights, extra

    def select(self, u: analyser.Function) -> tuple[ast.FunctionDef, list[Fragment]]:
        """(def, selected extractions) of function u: the result of select_extractions when u's complexity is above
        the threshold, without the extractions that would leave a local of u unbound."""
        fn, fragment, unbound_locals, weights, extra = self.fragments(u)
        c = 1 + extra + sum(weights.values())
        # for each function around u, its decisions outside u: its complexity less u's
        outer = [
            _complexity_and_size(self.fn(a), self.expansions[a.path])[0] - c
            for a in self.functions
            if a.path == u.path and a.start < u.start and u.end <= a.end
        ]
        extractions = select_extractions(fn.body, weights, extra, outer, fragment) if c > analyser.THRESHOLD else []
        # A name that no extraction binds is not left unbound by the set (for instance a comprehension's own variable
        # that a scope nested in the comprehension reads). Only the names that some extraction binds cause
        # extractions to be dropped, so the loop terminates.
        while lost := unbound_locals(extractions) & set().union(*(r.writes for r in extractions)):
            extractions = [r for r in extractions if not r.writes & lost]
        return fn, extractions

    @functools.cached_property
    def candidates(self) -> list[analyser.Function]:
        """The functions considered for extraction: not frozen, and with complexity above the threshold or with at
        least one flagged line."""
        fl = analyser.flags(self.analysis, self.files)
        return [
            u
            for u in self.functions
            if (u.path, u.qualname) not in self.frozen
            and (u.c > analyser.THRESHOLD or u.lines & frozenset().union(*fl[u.path].values()))
        ]

    @functools.cached_property
    def selected(self) -> list[tuple[analyser.Function, ast.FunctionDef | ast.AsyncFunctionDef, list[Fragment]]]:
        """The extractions for complexity of one round, as (function, its def, its extractions) per candidate
        function. A function that lies inside a fragment extracted from a function around it moves with that
        fragment, so only the outer extraction is kept. Then extractions are removed, one at a time, until every
        remaining one lowers the excess complexity by at least 1 compared with the set without it; the number of
        extracted functions is then at most the fall of the excess. The comparison is made on the emitted text,
        which accounts for what the normal form inlines across a call site and for the way an extraction nested in
        the removed one then issues its jumps."""
        selected = [[u, *self.select(u)] for u in self.candidates]
        for pl in selected:
            u = pl[0]
            if any(
                q is not pl
                and q[0].path == u.path
                and q[0].start < u.start <= q[0].end
                and any(r.span()[0] <= u.start <= r.span()[2] for r in q[2])
                for q in selected
            ):
                pl[2] = []
        for pl in selected:
            u, _, extractions = pl
            while extractions:
                x, k = _excess_and_size_after(self, u, extractions)
                without = [
                    _excess_and_size_after(self, u, extractions[:j] + extractions[j + 1 :])
                    for j in range(len(extractions))
                ]
                effect = [(x - w[0], k - w[1]) for w in without]
                j = max(range(len(extractions)), key=effect.__getitem__)  # the first of the least useful ones
                if effect[j][0] < 0:
                    break
                extractions = extractions[:j] + extractions[j + 1 :]
            pl[2] = extractions
        return [tuple(pl) for pl in selected]

    @functools.cached_property
    def flagged_extractions(
        self,
    ) -> list[tuple[analyser.Function, ast.FunctionDef | ast.AsyncFunctionDef, list[Fragment]]]:
        """The extractions for flagged lines of one round, as (function, its def, [fragment]): at most one per
        candidate function. The candidate fragments of a function are those that flagged_extract.fragments finds (a
        fragment whose replacement by `pass` removes the flag from lines of the function outside it) that are
        extractable, leave no local without a binding, and whose emitted text erases no finding
        (flagged_extract.erases_nothing) and confines one to the extracted function
        (flagged_extract.confines_finding). For these
        two checks the extracted function together with what remains of the original function is compared with the
        original function, each analysed as a text of its own. The chosen fragment is the candidate whose emitted
        text has the fewest rule-flagged lines, provided that they are fewer than the original function's and that
        the excess complexity of what the extraction changes is not higher. A function that lies inside the
        fragment extracted from a function around it moves with that fragment, so only the outer extraction is
        kept."""
        out = []
        for u in self.candidates:
            text, top, (fn, fragment, unbound_locals, _, _) = self.files[u.path], self.top_level(u), self.fragments(u)
            lists, a, z, col = blocks(fn), start(fn)[0], fn.end_lineno, fn.col_offset
            # the lines of a def moved to column 0
            own = lambda ls, col=col: "\n".join(s[col:] if not s[:col].strip() else s for s in ls)
            old = own(text.split("\n")[a - 1 : z])
            # an accepted candidate -> (the rule-flagged lines of its emitted text, its fragment)
            found: dict[flagged_extract.FragmentKey, tuple[int, Fragment]] = {}

            def accept(
                k: flagged_extract.FragmentKey,
                u: analyser.Function = u,
                fn: ast.AST = fn,
                lists: list = lists,
                text: str = text,
                top: ast.stmt = top,
                a: int = a,
                z: int = z,
                old: str = old,
                found: dict = found,
                own: Callable = own,
                fragment: Callable = fragment,
                unbound_locals: Callable = unbound_locals,
            ) -> bool:
                r = fragment(lists[k[0]], k[1], k[2])
                if (lists[k[0]] is fn.body and k[2] - k[1] == len(fn.body)) or not r.extractable or unbound_locals([r]):
                    return False
                (i, j, call_site), (_, _, definition) = edits = _extraction_edits(
                    text, [r], _fresh_names(text, u.qualname, [r], set(), frozenset()), top, fn
                )
                n = len(definition)
                rest = _edited(text, edits).split("\n")[a + n - 1 : z + n + len(call_site) - (j - i + 1)]
                new = "\n".join(definition) + "\n" + own(rest)
                if flagged_extract.erases_nothing(old, new) and flagged_extract.confines_finding(
                    old, (1, z - a + 1), (i - a + 1, j - a + 1), new, (1, n), (n + 1, n + len(rest))
                ):
                    found[k] = (flagged_extract.rule_flagged_lines(new), r)
                return k in found

            spans = [[(start(s)[0], s.end_lineno) for s in block] for block in lists]
            ks = flagged_extract.fragments(text, u, a, z, spans, accept)
            n, r = min((found[k] for k in ks), key=lambda c: c[0], default=(0, None))
            if (
                r is not None
                and n < flagged_extract.rule_flagged_lines(old)
                and (_excess_and_size_after(self, u, [r])[0] <= _excess_and_size_after(self, u, [])[0])
            ):
                out.append((u, fn, [r]))
        return [
            (u, fn, extractions)
            for u, fn, extractions in out
            if not any(
                q is not u and q.path == u.path and q.start < u.start <= q.end and r.span()[0] <= u.start <= r.span()[2]
                for q, _, (r,) in out
            )
        ]


# ---------- emission ----------


@functools.lru_cache(maxsize=64)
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


@functools.lru_cache(maxsize=64)
def _words(text: str) -> frozenset[str]:
    """Every name token of text."""
    return frozenset(t.string for t in tokenize.generate_tokens(io.StringIO(text).readline) if t.type == tokenize.NAME)


def _seen(text: str, taken: set[str]) -> set[str]:
    """taken, filled with every name token of text the first time it is used (while it is empty)."""
    if not taken:
        taken |= _words(text)
    return taken


def _fresh(text: str, base: str, taken: set[str], words: frozenset[str] = frozenset()) -> str:
    """`_<base>_<k>` for the least k ≥ 1 that is neither a name of text, nor taken, nor a word of words; the name
    is then taken."""
    k = 1
    while _under(base, str(k)) in _seen(text, taken) or _under(base, str(k)) in words:
        k += 1
    taken.add(name := _under(base, str(k)))
    return name


@functools.lru_cache(maxsize=2)
def _lexicon(texts: frozenset[str]) -> frozenset[str]:
    """Every word of texts (validator._vocabulary): a superset of the names that the validator requires the name of
    an extracted function to differ from."""
    return frozenset().union(*map(validator._vocabulary, texts))


def _function_name(text: str, base: str, outs: list[str], taken: set[str], words: frozenset[str]) -> str:
    """The name of an extracted function: `_<base>_<outs>`, with base the qualname of the original function and
    outs the names of the outputs as that function writes them, in the order of the return, when the fragment has
    outputs and that name is neither a word of words nor taken; otherwise `_<base>_<k>`."""
    if not outs or (name := _under(base, *outs)) in words or name in _seen(text, taken):
        return _fresh(text, base, taken)
    taken.add(name)
    return name


def _extraction_edits(
    text: str,
    extractions: list[Fragment],
    names: dict[int, tuple[str, str, str, str, dict[str, str]]],
    toplevel: ast.stmt,
    fn: ast.FunctionDef | ast.AsyncFunctionDef,
) -> list[tuple[int, int, tuple[str, ...]]]:
    """The line edits (see _edited) that extract the given fragments of function fn in text. Any two of the fragments
    are nested or disjoint; names[id(fragment)] gives the names an extraction uses (_fresh_names). Each call site
    replaces its fragment in place. The extracted functions are inserted before toplevel, the top-level statement
    that holds fn, indented by the indentation step of fn's own body. In an extracted function each statement that
    leaves the fragment becomes the corresponding return (_exit_statement), with a returned value kept in place.
    The call site of an extraction nested in another one issues its jumps inside the outer extracted function in
    the same way (_call_site)."""
    lines, verb = text.split("\n"), _verbatim(text)
    step = lines[fn.body[0].lineno - 1][fn.col_offset : fn.body[0].col_offset]

    def enclosing(r: Fragment) -> Fragment | None:
        """The innermost of the extractions that holds r."""
        return max(
            (c for c in extractions if c is not r and c.span()[:2] <= r.span()[:2] and r.span()[2:] <= c.span()[2:]),
            key=lambda c: (c.span()[:2], [-x for x in c.span()[2:]]),
            default=None,
        )

    def elif_(r: Fragment) -> bool:
        """r starts with an `elif` arm: its call site stands under `else:` and its extracted function starts with
        `if`."""
        line, col = start(r.stmts[0])
        return lines[line - 1][col:].startswith("elif")

    def indent(r: Fragment) -> str:
        line, col = start(r.stmts[0])
        return lines[line - 1][:col]

    def call_site(c: Fragment, ctx: Fragment | None) -> list[str]:
        ind = indent(c)
        return [ind + "else:"] * elif_(c) + _call_site(c, names[id(c)], ctx, ind + step * elif_(c), step)

    def body(r: Fragment) -> list[tuple[str, bool]]:
        """The lines of r for its extracted function, each with whether it must be kept verbatim: r's exits are
        replaced by returns and the extractions nested directly in r by their call sites."""
        nested = sorted((c for c in extractions if enclosing(c) is r), key=Fragment.span)
        more = []
        for s, kind, D in r.exits:
            if any(c.span()[:2] <= (s.lineno, s.col_offset) < c.span()[2:] for c in nested):
                continue
            v = getattr(s, "value", None)
            if v is None:
                more.append((s.lineno, s.col_offset, s.end_col_offset, _exit_statement(r, kind, None, D | set(r.ins))))
            elif r.classes != ["ret"]:  # `return e`: the tuple's other parts go around e, parenthesised unless atomic
                head, _, rear = _exit_statement(r, kind, "\0", set()).partition("\0")
                wrap = not isinstance(v, ast.Name | ast.Constant | ast.Attribute | ast.Call | ast.Subscript)
                after = lines[s.lineno - 1].encode()[s.col_offset + 6 :]
                more += [
                    (s.lineno, s.col_offset, s.col_offset + 6 + len(after) - len(after.lstrip()), head + "(" * wrap),
                    (s.end_lineno, s.end_col_offset, s.end_col_offset, ")" * wrap + rear),
                ]

        def fixed(i: int) -> str:
            s = lines[i - 1].encode()
            for _, c0, c1, new in sorted((e for e in more if e[0] == i), key=lambda e: e[1:3], reverse=True):
                s = s[:c0] + new.encode() + s[c1:]
            return s.decode()

        out, at = [], start(r.stmts[0])[0]
        for c in nested:
            out += [(fixed(i), i in verb) for i in range(at, start(c.stmts[0])[0])]
            out += [(s, False) for s in call_site(c, r)]
            at = c.stmts[-1].end_lineno + 1
        return out + [(fixed(i), i in verb) for i in range(at, r.stmts[-1].end_lineno + 1)]

    edits, definitions = [], []
    for r in extractions:
        ind, ls = indent(r), body(r)
        if elif_(r):
            col = start(r.stmts[0])[1]
            ls[0] = (ls[0][0][:col] + ls[0][0][col:].removeprefix("el"), ls[0][1])
        name, _, _, sentinel, _ = names[id(r)]
        definitions += [f"{sentinel} = []", "", ""] * bool(r.optional)
        definitions += [f"def {name}({', '.join(r.ins)}):"] + [f"{step}global {', '.join(r.glob)}"] * bool(r.glob)
        definitions += [f"{step}{' = '.join(r.optional)} = {sentinel}"] * bool(r.optional)
        definitions += [
            s if verbatim or not s.startswith(ind) else step + s[len(ind) :] if s.strip() else "" for s, verbatim in ls
        ]
        fall = _exit_statement(r, "fall", None, r.end | set(r.ins)) if r.end is not None else "return"
        definitions += [step + fall] * (fall != "return") + ["", ""]
        if enclosing(r) is None:
            edits.append((start(r.stmts[0])[0], r.stmts[-1].end_lineno, tuple(call_site(r, None))))
    at = start(toplevel)[0]
    edits.append((at, at - 1, tuple(definitions)))
    return edits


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
    files: dict[str, str], context: dict[str, str], frozen: frozenset[tuple[str, str]], python: tuple[int, int]
) -> tuple[dict[str, str], list[Transformation]]:
    """The complexity extraction stage: applies Extract Function refactorings that lower the excess complexity until
    no further one is kept, and returns the new files and the transformations kept.

    context holds the program's files that are not changed (the validator reads them for names, assumption A2).
    No transformation extracts from a function, given as (path, qualname), of frozen: these are the functions the
    session did not write, and no extraction is selected for them.

    One round selects extractions (_complexity_extractions) and tries them one by one, the shortest first. Each is
    checked as one step
    from the files with the extractions kept so far to the files with this one added, so an extraction is checked
    before the extractions that contain it, and its call site stands in the original function when it is checked.
    An extraction is kept if it is accepted (accepted: the result parses in the language of the interpreter
    `python` and the validator accepts it); a refused one is dropped. Rounds are repeated on the result until a
    round keeps nothing (a function nested in an extracted fragment gets its own selection once that extraction is
    made). The lines of a transformation refer to the text its round started with."""
    transformations = []
    while True:
        kept, cur = [], files
        for m in sorted(
            _complexity_extractions(files, None, frozen, context)[1], key=lambda m: m.lines[1] - m.lines[0]
        ):
            nxt = emit(files, [*kept, m], frozen, context)
            if accepted(cur, nxt, m, context, python):
                kept, cur = [*kept, m], nxt
        if not kept:
            return files, transformations
        files, transformations = cur, [*transformations, *kept]


# what a function's cost depends on (the key built in _file_excess_and_size) -> its (complexity, size)
_FUNCTION_COSTS: dict[tuple[str, tuple[bool, ...], tuple[tuple[str, str], ...]], tuple[int, int]] = {}


@functools.lru_cache(maxsize=64)
def _file_excess_and_size(text: str) -> tuple[int, int]:
    """(excess, size) of the functions of one file: the file's part of excess_and_size (the normal form of a function
    depends on its own file only). A function is costed once per value of what its cost depends on: its def as a
    tree (positions aside), which of its nested defs the analyser reports as functions, and the file's literal
    tables (for the chain expansion; the names the expansion creates are fresh in the file whatever else the file
    holds, and no count depends on which names they are). A candidate text therefore costs only the functions it
    changed."""
    tree = _tree(text)
    expansion = _ChainExpansion(tree)
    expansion.function_lines = set(analyser.starts(text))
    tables = tuple(sorted((k, ast.dump(v)) for k, v in expansion.tables.items()))
    costs = []
    for fn in (fn for (_, line), fn in _defs(tree).items() if line in expansion.function_lines):
        nested = tuple(n.lineno in expansion.function_lines for n in ast.walk(fn) if isinstance(n, FUNCS))
        key = ast.dump(fn), nested, tables
        if key not in _FUNCTION_COSTS:
            _FUNCTION_COSTS[key] = _complexity_and_size(fn, expansion)
        costs.append(_FUNCTION_COSTS[key])
    return sum(max(0, c - analyser.THRESHOLD) for c, _ in costs), sum(n for _, n in costs)


def rewrite_syntax(
    files: dict[str, str], context: dict[str, str], frozen: frozenset[tuple[str, str]], python: tuple[int, int]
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
        a = analyser.analyse(files)
        kept, cur, flagged = [], files, analyser.union(a, files)
        frozen_spans = [(u.path, u.start, u.end) for u in a.functions if (u.path, u.qualname) in frozen]
        for r in (r for f in sorted(files) for r in syntax.candidates(f, files[f])):
            if any(
                path == r.path and first <= r.lines[0] and r.lines[1] <= last for path, first, last in frozen_spans
            ) or any(k.path == r.path and k.lines[0] <= r.lines[1] and r.lines[0] <= k.lines[1] for k in kept):
                continue
            m = Transformation("notation", r.path, r.unit, r.lines, rule=r.rule)
            nxt = {**cur, r.path: syntax.apply(files[r.path], [r, *(k for k in kept if k.path == r.path)])}
            if (
                (after := analyser.flagged(nxt)) < flagged
                and accepted(cur, nxt, m, context, python)
                and _file_excess_and_size(nxt[r.path])[0] <= _file_excess_and_size(cur[r.path])[0]
            ):
                kept, cur, flagged = [*kept, r], nxt, after
                transformations.append(m)
        if not kept:
            return files, transformations
        files = cur


def extract_for_flagged(
    files: dict[str, str], context: dict[str, str], frozen: frozenset[tuple[str, str]], python: tuple[int, int]
) -> tuple[dict[str, str], list[Transformation]]:
    """The stage of extraction for flagged lines: applies Extract Function refactorings selected to lower the number
    of flagged lines (where extract_for_complexity selects them to lower the excess complexity), and returns the new
    files and the transformations kept. Each kept extraction confines a finding of the analyser to its extracted
    function and erases none (reval.core.flagged_extract).

    One round proposes at most one extraction per function that is not in frozen and holds flagged lines
    (_flagged_extractions),
    and tries them one by one, the shortest first, each as one step from the files with the extractions kept so
    far. An extraction changes one file. It is kept when, compared with the previous text of that file, the new text
    has no rule with fewer findings (flagged_extract.erases_nothing), fewer rule-flagged lines
    (flagged_extract.rule_flagged_lines),
    fewer flagged lines (the file analysed alone, analyser.flagged) and an excess complexity that is not higher,
    and when it is accepted (accepted). A round is kept as a whole only if the number of flagged lines of the whole
    program, analysed on the round's result, is lower than before the round (clones and trivial wrappers relate
    files to each other). Rounds are repeated until one keeps nothing or is not kept. The number of flagged lines is
    a non-negative integer that falls with each round kept, so the cost falls and the stage terminates."""
    transformations, flagged = [], analyser.flagged(files)
    alone = lambda f, text: analyser.flagged({f: text})
    while True:
        kept, cur = [], files
        for m in sorted(_flagged_extractions(files, None, frozen, context)[1], key=lambda m: m.lines[1] - m.lines[0]):
            f = m.path
            nxt = _flagged_extractions(files, {(k.kind, k.path, k.unit, k.lines) for k in (*kept, m)}, frozen, context)[
                0
            ]
            if (
                flagged_extract.erases_nothing(cur[f], nxt[f])
                and flagged_extract.rule_flagged_lines(nxt[f]) < flagged_extract.rule_flagged_lines(cur[f])
                and alone(f, nxt[f]) < alone(f, cur[f])
                and _file_excess_and_size(nxt[f])[0] <= _file_excess_and_size(cur[f])[0]
                and accepted(cur, nxt, m, context, python)
            ):
                kept, cur = [*kept, m], nxt
        if not kept or (after := analyser.flagged(cur)) >= flagged:
            return files, transformations
        files, transformations, flagged = cur, [*transformations, *kept], after


def fixpoint(
    files: dict[str, str], context: dict[str, str], frozen: frozenset[tuple[str, str]], python: tuple[int, int]
) -> tuple[dict[str, str], list[Transformation]]:
    """The Refactor stage as a whole: the new files and the transformations kept, for files that are a program of
    the interpreter `python` (its (major, minor) version).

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
        files, kept = stage(files, context, frozen, python)
        transformations += kept
        quiet = 0 if kept else quiet + 1
        if quiet >= len(STAGES) - 1 and i >= len(STAGES) - 1:
            return files, transformations


STAGES = (extract_for_complexity, extract_for_flagged, rewrite_syntax)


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

        def below(q: str, calls: dict = calls, depth: dict = depth) -> int:
            if q not in depth:
                depth[q] = max((1 + below(h) for h in calls.get(q, ())), default=0)
            return depth[q]

        out |= {(f, q): below(q) for q, hs in calls.items() if hs and (f, q) not in made}
    return out


def emit(
    files: dict[str, str],
    transformations: list[Transformation],
    frozen: frozenset[tuple[str, str]],
    context: dict[str, str],
) -> dict[str, str]:
    """files with exactly the given transformations applied; they are a subset of the extractions that one round of
    extract_for_complexity selected for files. Each call site is emitted for the extractions around it that are in
    the subset."""
    return _complexity_extractions(
        files, {(m.kind, m.path, m.unit, m.lines) for m in transformations}, frozen, context
    )[0]


@functools.lru_cache(maxsize=2)
def _program(items: tuple[tuple[str, str], ...], frozen: frozenset[tuple[str, str]]) -> Program:
    """The program analysed once for all the emissions of one round (the cache holds the last two programs)."""
    return Program(dict(items), frozen)


def _complexity_extractions(
    files: dict[str, str], want: set | None, frozen: frozenset[tuple[str, str]], context: dict[str, str]
) -> tuple[dict[str, str], list[Transformation]]:
    """The extractions for complexity of files: those that select_extractions selects in every candidate function
    (Program.selected). Returns the files with the extractions in want applied together (all of them when want is
    None; want holds (kind, path, unit, lines) keys) and those extractions as transformations. The extracted
    functions get names that occur neither in files nor in context (_function_name)."""
    p = _program(tuple(sorted(files.items())), frozen)
    return _emitted(files, p, p.selected, want, _lexicon(frozenset((*files.values(), *context.values()))))


def _flagged_extractions(
    files: dict[str, str], want: set | None, frozen: frozenset[tuple[str, str]], context: dict[str, str]
) -> tuple[dict[str, str], list[Transformation]]:
    """The extractions for flagged lines of files (Program.flagged_extractions), with want and the result as in
    _complexity_extractions; the extracted functions are named in the same way."""
    p = _program(tuple(sorted(files.items())), frozen)
    return _emitted(files, p, p.flagged_extractions, want, _lexicon(frozenset((*files.values(), *context.values()))))


def _emitted(
    files: dict[str, str], p: Program, selected: list, want: set | None, words: frozenset[str]
) -> tuple[dict[str, str], list[Transformation]]:
    """Emits, together, those of the selected extractions (per function: the function, its def, its fragments) that
    are in want (all of them when want is None): the files with them applied, and the extractions as
    transformations. words: _lexicon."""
    transformations: list[Transformation] = []
    edits: dict[str, list[tuple[int, int, tuple[str, ...]]]] = {f: [] for f in files}  # line edits, as in _edited
    taken: dict[str, set[str]] = {f: set() for f in files}
    for u, fn, extractions in selected:
        names = _fresh_names(files[u.path], u.qualname, extractions, taken[u.path], words)
        made = [
            Transformation("outline", u.path, u.qualname, (r.span()[0], r.span()[2]), helper=names[id(r)][0])
            for r in extractions
        ]
        kept = [
            (r, m)
            for r, m in zip(extractions, made, strict=True)
            if want is None or (m.kind, m.path, m.unit, m.lines) in want
        ]
        if kept:
            edits[u.path] += _extraction_edits(files[u.path], [r for r, _ in kept], names, p.top_level(u), fn)
            transformations += [m for _, m in kept]
    return {f: _edited(t, edits[f]) for f, t in files.items()}, transformations


def excess_and_size(files: dict[str, str]) -> tuple[int, int]:
    """(excess, size) of files: the sum over the analyser's functions of the complexity above the threshold, and the
    sum over them of the size of the normal form (module docstring, "Cost")."""
    p = Program(files, frozenset())
    v = [_complexity_and_size(p.fn(u), p.expansions[u.path]) for u in p.functions]
    return sum(max(0, c - analyser.THRESHOLD) for c, _ in v), sum(k for _, k in v)


def cost(files: dict[str, str]) -> tuple[int, int, int]:
    """The cost (excess, flagged, size) of files, compared lexicographically: the two numbers of excess_and_size and,
    between them, the number of lines the analyser flags (analyser.flagged)."""
    excess, size = excess_and_size(files)
    return excess, analyser.flagged(files), size
