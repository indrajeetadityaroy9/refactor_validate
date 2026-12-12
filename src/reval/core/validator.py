"""The static validator: accepts or refuses one transformation from the source text before and after it.

check(x, y, transformation, context) reads the program before the transformation (x) and after it (y), both as
{path: text}, and decides without running anything and without a model call whether y behaves as x does on every
input. None accepts; any other result is the reason of the refusal, and whatever the validator cannot establish it
refuses. The validator shares no analysis with the code that selected the transformation (it does not import
reval.core.refactor): its facts are CPython's own (`ast`, `symtable`, and the compiler's bytecode read through
`dis`). An accepted y agrees with x on every input under the assumptions A1 to A4 below.

Terms. The fragment is the run of statements an Extract Function refactoring moves; the extracted function is the
def it creates; the call site is the statement that calls it, with the statements after it that bind and dispatch
its result; the caller is the function holding the call site. Slots are the names the call site binds the result
to; outs are the slots that are locals of the caller the fragment writes; the remaining slots are temporaries of
the call site.


Extract Function (kind "outline"): conditions C1 to C4

C1, single change. Only transformation.path changes. y with the extracted function inlined back at its unique direct
call site is x's tree. Each statement by which the extracted function is left (`return T`) faces a `continue`,
`break` or `return` of x, and the continuation of that jump in x is the continuation of the jump the call site issues
for T's exit class: the same loop head, the same next statement, or the function's end for `return None`.

C2, complete interface. Every value the fragment reads from its caller arrives as an argument, everything it writes
that is read later comes back in the result, and no name changes its meaning by moving to another frame:
  - The arguments are the parameters' names.
  - Scopes. No local of the caller is global in the extracted function or in a scope nested in it, nor is a local of
    a function around the caller that the caller no longer names. The extracted function has no free variable.
  - A free variable v of the caller (a cell of a function g around it) passes by value, as an argument, only when
    the fragment and the scopes nested in it never bind it, and its cell is bound and never bound again once a
    closure of the caller can exist (_fixed): no scope declares v nonlocal, so g's own code alone binds it; each
    store or del of v in g's code object stands before d, the def or class of g's own code that holds the caller,
    and in no loop holding d, or is d's own (d an undecorated def in no loop of g, made and bound with nothing run
    between); and v is definitely bound where d is made. A closure of the caller over g's cell exists only after d
    ran in that activation of g, so every read of v while the fragment runs, by the fragment or by a closure it
    makes, reads what the call read: on any thread, whether g is a generator or not.
  - Definite binding. No read in the extracted function, and no read of an argument at the call, may be unbound
    (LOAD_FAST_CHECK). A `del` is read as the use of what it deletes; a local that a nested scope captures is read
    as a plain one, where it stands and where that scope is made.
  - Liveness. A del probe (`p = (ins); del written; slots = f(*p)`, then per exit class a del of the outs that class
    returns as None) must leave every other read, in the caller, of a name the extracted function binds definitely
    bound: nothing the fragment writes is read after it, on a normal or an exceptional exit, except what the
    extracted function returns by name.
  - The extracted function falls off its end only where the call site's continuation is the fragment's.
  - A name the extracted function binds only as the iteration variable of comprehensions is not written by the
    fragment. The language keeps that variable the comprehension's own: in a scope of its own before Python 3.12,
    and from 3.12 in a local the compiler saves before the comprehension and puts back on every way out of it
    (CLEARS). This is read from the running compiler, which shows no store of the name outside those brackets.
  - Cells. A cell of the caller passes by value only when it is read, never written, by the fragment and by every
    nested scope. No closure made in the fragment captures a local the caller stores after the fragment or in a loop
    around it, nor, where the call site stands in a loop of its caller, a local the fragment itself stores: the
    fragment runs again in the same frame, where in x its closures share the function's one cell, which the next
    run rebinds, while each call of the extracted function has a cell of its own.
  - Optional outs. An out the fragment binds on some paths only (bound neither at each exit nor before the
    fragment) is returned through a sentinel. The extracted function's first statement binds the out to a fresh
    module-level name S. S is made by `S = []`, once, before the top-level statement holding the caller: a display
    builds a fresh object and looks no name up, where a call of `object` is whatever the program has made that
    name, in the file, in `builtins` or from another file, and identity is all the call site reads of S. S is named
    nowhere else and is fresh in x and in context. Every return returns the out by name. The call site binds the
    result to a temporary t and the out only `if t is not S`, then deletes its temporaries (`del t`: none holds
    the out's value beyond the call site, so the value dies where x's does), before any jump. After the call site
    the out is bound as x left it (written: the value; not written: what it was, bound or not), so a later read
    reads or raises as in x. For this the fragment reads the out only after binding it (no LOAD_FAST_CHECK in the
    extracted function compiled without the sentinel's statement, its returns not reading the out), deletes it
    nowhere, no scope nested in the extracted function captures it, and the extracted function does not fall off
    its end.
  - The extracted function holds no await, nonlocal, zero-argument super or class-private name.
  - Generators. The extracted function yields if and only if the call site delegates to it (`yield from f(ins)`
    where `f(ins)` would stand: by PEP 380, next, send, throw and close reach the fragment's yields as in x and
    the delegation's value is the extracted function's return). This is accepted only in a synchronous,
    undecorated caller, with no yield under a try or with of the fragment and the call site under none of its
    caller: an exception raised at a yield, and a StopIteration that leaves the extracted function as a
    RuntimeError (PEP 479), then meet no handler, `__exit__` or finally on the way out. A fragment that itself
    delegates is not delegated to in a program that names ITERABLE.

C3, no effect at definition. The def the transformation creates is a plain module-level function, undecorated, its
defaults and evaluated annotations constants, so defining it runs no code of the program. Its name is one x does
not hold and no other file and no string mentions; its one reference is the direct call at its call site; it is
defined before the top-level statement holding its caller. No star import of the changed file runs after the def,
so none rebinds the name.

C4, unobservable call. An extraction changes this much for a program that reflects on itself, and nothing more:
while the extracted function runs one more frame is on the stack, and the caller's code object, cells and source
text are other ones. The scan refuses every program, function and fragment that names a way to observe that.
  - What the scan reads. Names, and what an expression stands for (_stands), which is exactly: a name an import
    binds, or one assigned (or given as a parameter's default) such an expression; an attribute of a module, where
    a member that is a module the tables know is that module (`os.sys`, `codecs.builtins`, a module's
    `__builtins__`); a member looked up by a literal name: getattr, a subscript of a module's namespace
    (`__dict__`, `vars(m)`, the file's own `globals()`) or of `sys.modules`, and `get` or `__getitem__` on either;
    a module imported by a literal name (`__import__`, `import_module`, `importlib.__import__`). The scan reads
    literal names only: a reflection module that reaches the fragment as a value (an argument, an element of a
    container, an attribute of a class or an instance, a function's result, an unpacking, a name computed at run
    time) is outside it and falls under A2.
  - The program. No transformation is accepted in a program with a file that names a primitive reading frames or
    tracing or profiling execution (FRAMES), code objects or source text (CODE, `co_*`), or that reaches a member
    of a module whose readers share common names (OF: inspect's stack and trace, sys.monitoring, the whole of dis
    and of the tracers, profilers and debuggers). Such a module is read at every part of what an expression stands
    for, since a module is also a member of each module that imports it (`dataclasses.inspect.stack`,
    `os.sys.modules["inspect"].stack`).
  - The function. No fragment is extracted from a function that reads its own locals: locals, eval, exec (OWN), or
    vars or dir called without a first positional argument (BARE), by the reader's global name or by any
    expression that stands for it (`builtins.eval`, `__builtins__.locals`, `from builtins import eval as e`,
    `getattr(builtins, "locals")`, `dir(*empty)`).
  - The fragment. No fragment is extracted that names a frame above it (LEVEL): a `stacklevel` keyword, the same key
    of a dict display unpacked into a call, the third positional argument of `warnings.warn`. A level up to NEAR
    names the function it stands in or that function's caller, which no extraction elsewhere displaces; a deeper
    or computed one, or a `stacklevel` named any other way (a parameter, a string, an unpacking into
    `warnings.warn`), counts as a primitive of the program.
  - The name. An extraction binds one fresh underscore-named function at module level and changes no class or
    instance dictionary. A star import of the changed file does not export that name, and a lookup by a computed
    name or an import by name cannot reach a name the program does not have.


Local syntax transformations (kind "notation", the rule one of reval.core.syntax's)

A local syntax transformation creates no def and moves no code between frames, so C2, C3, A3 and A4 have nothing to
say of it and the part of A2 about the context files is not needed. The scan of C4 stands: the transformation
changes source positions and the function's code object. The check has two parts.

Inverse transformation. Only transformation.path changes; x's tree and y's differ at one place (_differ), in the own
code of the function transformation.unit; and the validator's own inverse of the rule, applied to y at that place,
gives x. Per rule:
  ladder       y's `match` on a name is x's sequence of `if` statements as one chain. Each case is read by the
               language's rule (_reads): a value pattern is `s == v`, a singleton pattern `s is c`, an or-pattern
               the `or` of its alternatives in order, or for str and int literals `s in (v, ...)`, which runs the
               same comparisons; a last `case _` is the else; no guard, no capture, no other pattern.
  split        y's sequence of `if` statements as one chain is x's statement.
  conjunction  y's `if a and b`, split at one of its `and`s into an `if` holding only an `if`, neither with an
               else, is x's.
  swap         y's `o if e is not None else v` as `v if e is None else o` is x's.
  default      y's `s = s if s is not None else d` as `if s is None: s = d` is x's.
  return       y's function body with `return None` appended is x's.

Equivalence condition of the rule, read from x. A sequence of `if` statements is one chain when every arm of each
but the last leaves (_leaves, by syntax: the next statement then runs exactly where an else would). The subject of
a ladder and the target of a default are plain locals of their function (_plain: local by the symbol table, a fast
local and no cell in the compiled code), so the tests and the stores of the function's own statements are all
that read or write them: `match` reads its subject once where the chain reads it at every test, and the default's
`s = s` stores what the name already holds. No fact of definite binding is needed: each rewritten form reads the
name first exactly where the original does, and raises there as it did when it is unbound.


Assumptions (stated, not checked)

A1, language implementation. The facts CPython gives of a text (its syntax tree, symbol tables and bytecode) are
sound, and a plain call of a module-level function binds its arguments by reference in a fresh frame.

A2, observation. The program observes itself only in the ways the scan of C4 reads, and the files of `context`
(the program's files no transformation may change: a repository's code the session did not write) observe x only
through its calls. The scan of C4 covers x alone; context is scanned for names only: the name of an extracted
function is fresh in it too. Outside the claim are: the finalisation time of an object bound only inside an
extracted fragment (a file or a TemporaryDirectory now dies at the extracted function's return); the program's own
source positions and frame names in what it prints (tracebacks and their formatters `format_exc`, `print_exc`,
`format_exception`, log records and their `stacklevel`: observable behaviour is compared modulo them); `__name__`
of a function (the def a transformation creates is never a value: C3); reflection reached through data (a reader
passed as an argument, kept in a container or looked up by a computed name; the heap walked through `gc`); and
callers outside the process boundary.

A3, stack depth. An extracted function is one more frame wherever it is on the stack, so the stack depth of the
program after ReVal is at most (1 + d) times the depth before it, d the deepest nesting of extracted functions made
in one function (refactor.nesting). The claim covers the inputs on which the run before uses at most 1/(1 + d) of
the interpreter's stack limit.

A4, namespace. The program does not depend on which private functions a module binds, and binds no private
module-level name it computes. An enumeration of a module's namespace (SPACES: globals(), a `__dict__`, vars or dir
of an object, getmembers) cannot be told from the same call on an instance, and a store through one by a computed
key can meet any fresh name; namespace_readers lists a program's.


Labels in refusal messages

The texts of the refusals are recorded data and keep the labels and words of an earlier naming:
  O1 is C1, O2 is C2, O3 is C3, and "channel" is C4;
  N1 is the inverse-transformation check and N2 the equivalence condition of a local syntax transformation;
  H1 and H2 together are A1, H3 and H6 are A2, H4 is A3 and H5 is A4 (the function namespace_readers lists the
  instances of A4);
  "helper" is the extracted function, "region" the fragment, "site" the call site, "unit" the function, "move" the
  transformation, "outline" and "notation" the two kinds, "x" the program before and "y" the program after.
"""

import ast
import dis
import functools
import itertools
import symtable
from collections.abc import Callable

FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
LOOPS = (ast.For, ast.AsyncFor, ast.While)
JUMPS = (ast.Continue, ast.Break, ast.Return)
# The language's reflection primitives, as identifiers wherever a file names them (a name, an attribute, a keyword, an
# import, the literal name of a LOOKUPS call). FRAMES walk the live stack or a traceback frame by frame, or have the
# interpreter call the program per frame, as the standard library documents them:
FRAMES = frozenset(
    {
        # sys: the stack of this thread and of every thread, the trace and profile hooks
        "_getframe",
        "_getframemodulename",
        "_current_frames",
        "settrace",
        "setprofile",
        "call_tracing",
        "_settraceallthreads",
        "_setprofileallthreads",
        # threading: the same hooks for the threads it starts
        "settrace_all_threads",
        "setprofile_all_threads",
        # inspect: the frames of the stack and of a traceback (its stack and trace are OF's)
        "currentframe",
        "getouterframes",
        "getinnerframes",
        "getframeinfo",
        "getargvalues",
        # traceback: the live stack, and a traceback as one entry per frame
        "extract_stack",
        "format_stack",
        "print_stack",
        "walk_stack",
        "extract_tb",
        "format_tb",
        "print_tb",
        "walk_tb",
        "StackSummary",
        "TracebackException",
        # the attributes of a frame, of a traceback, and of a generator that lead to a frame
        "f_back",
        "f_code",
        "f_locals",
        "f_globals",
        "tb_frame",
        "tb_next",
        "gi_frame",
        "gi_yieldfrom",
        # the builtin and the hook that enter the debugger where they stand
        "breakpoint",
        "breakpointhook",
        # ctypes: the interpreter's C interface, which has all of the above
        "pythonapi",
    }
)
# CODE read a function's code object, cells or source text (with every `co_` attribute of a code object): the
# attributes of a function and of a generator, and inspect's readers of source and of the locals of a suspended frame
CODE = frozenset(
    {
        "__code__",
        "__closure__",
        "gi_code",
        "getsource",
        "getsourcelines",
        "findsource",
        "getblock",
        "getcomments",
        "getclosurevars",
        "getgeneratorlocals",
        "getcoroutinelocals",
        "getasyncgenlocals",
    }
)
# modules whose readers of frames and code have names a program may use for its own: counted as the module's members
# (None: every member). inspect and sys by member; dis (code objects); and the library reference's debugging and
# profiling modules, each of which traces, profiles or walks the stack: bdb, pdb, faulthandler, profile, cProfile,
# pstats, trace, tracemalloc (timeit, of that chapter, only times)
OF = {
    "inspect": frozenset({"stack", "trace"}),
    "sys": frozenset({"monitoring"}),
    "dis": None,
    "bdb": None,
    "pdb": None,
    "faulthandler": None,
    "profile": None,
    "cProfile": None,
    "pstats": None,
    "trace": None,
    "tracemalloc": None,
}
# the name by which a call names a frame above it: a keyword, a key of a dict display unpacked into the call, and
# positionally the third parameter of WARN. Up to NEAR it names the frame of the function it stands in or of that
# function's caller, in the file where that code stands: a fragment holding it is not extracted, and no extraction
# elsewhere displaces that frame. Named any other way (a deeper literal, a computed level, a parameter, a string) it
# counts as a primitive of the program, like one of FRAMES
LEVEL, NEAR, WARN = "stacklevel", 2, "warnings.warn"
OWN = frozenset({"locals", "eval", "exec"})  # read the locals of the function they stand in
BARE = frozenset({"vars", "dir"})  # read them when called without a first positional argument
ELIDED = "-"  # in a dotted name, the parts left out: no identifier
BUILTINS = "builtins"  # the module of OWN and BARE, and of the two builtins that reach a module or a member by name
IMPORTERS = frozenset({f"{BUILTINS}.__import__", "importlib.import_module", "importlib.__import__"})
SPACE = ".__dict__"  # what ends the name of a module's namespace (the mapping of its members by name)
LOOKUPS_OF = ("get", "__getitem__")  # a mapping's lookups by key
HERE = "globals"  # the builtin whose call is the namespace of the file it stands in: SPACE alone names that mapping
LOADED = "sys.modules"  # the modules by name
# the modules the scan's tables name: a member of any module that has one's name is that module (a module another
# module imported is its attribute: `os.sys` is sys, `codecs.builtins` is builtins)
HOMES = frozenset({BUILTINS, *OF, *(m.split(".")[0] for m in (*IMPORTERS, WARN, LOADED))})
# the names that enumerate a namespace (assumption A4)
SPACES = frozenset({"globals", "locals", "vars", "dir", "__dict__", "__globals__", "getmembers"})
LOOKUPS = frozenset({"getattr", "setattr", "delattr", "hasattr"})  # dynamic when their name is not a literal
RESULT = "return"  # the slot of a call site `return f(ins)` (no identifier)
# the names the probes add to a copy of the program: the statement that marks falling off the end, and the packed
# arguments
SENTINEL, PACK = "__cmc_sentinel__", "__cmc_args__"
# types.coroutine makes of a generator function one that may delegate to an awaitable (CO_ITERABLE_COROUTINE, set on
# its code object in place): the `yield from` of a plain extracted function may not
ITERABLE = "coroutine"


def _words(s: str) -> list[str]:
    return "".join(c if c.isalnum() or c == "_" else " " for c in s).split()


@functools.cache
def _vocabulary(text: str) -> frozenset[str]:
    """Every word of a context file: a superset of the names it mentions, read once per text."""
    return frozenset(_words(text))


def _mentions(tree: ast.AST, strings: bool = True) -> tuple[list[str], list[str]]:
    """(every identifier tree mentions: names, attributes, parameters, defs, imports, keywords, declarations, pattern
    and handler bindings; the words of its strings, when `strings`)."""
    out, words = [], []
    for n in ast.walk(tree):
        for f in ("id", "attr", "arg", "name", "asname", "module", "rest"):
            if isinstance(v := getattr(n, f, None), str):
                out += v.split(".")
        if isinstance(n, ast.Global | ast.Nonlocal):
            out += n.names
        elif isinstance(n, ast.MatchMapping | ast.MatchClass):
            out += getattr(n, "kwd_attrs", [])
        elif strings and isinstance(n, ast.Constant) and isinstance(n.value, str | bytes):
            words += _words(n.value if isinstance(n.value, str) else n.value.decode("latin-1"))
    return out, words


def _idents(tree: ast.AST, strings: bool = True) -> list[str]:
    """Every identifier tree mentions and (strings) the words of its strings (_mentions), in no order."""
    out, words = _mentions(tree, strings)
    return out + words


@functools.lru_cache(maxsize=2)
def _parsed(text: str) -> ast.Module:
    """text's tree, shared by the readers of one text: never changed."""
    return ast.parse(text)


@functools.lru_cache(maxsize=2)
def _identified(text: str) -> tuple[list[str], list[str]]:
    """_mentions of a file's text, read once for the readers of one text."""
    return _mentions(_parsed(text))


def _all_codes(co: object) -> list:
    return [co] + [x for c in co.co_consts if hasattr(c, "co_code") for x in _all_codes(c)]


def _literal(n: ast.AST) -> str | None:
    """The literal name of a LOOKUPS call n; None for any other node, and for a computed name."""
    named = isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in LOOKUPS and len(n.args) > 1
    key = n.args[1] if named else None
    return key.value if isinstance(key, ast.Constant) and isinstance(key.value, str) else None


def _member(m: str, member: str) -> bool:
    """`member` of module m reads frames or code (OF; "*": every member, as a star import names them)."""
    return m in OF and (OF[m] is None or member in {*OF[m], "*"})


def _member_of(m: str, member: str) -> str:
    """The dotted name of `member` (itself dotted, maybe) of what m names ("": nothing): from its last part that is a
    module the readers know (HOMES) on, where it has one: that module, reached as a member, is the same module."""
    parts = [*filter(None, m.split(".")), *member.split(".")]
    if "__builtins__" in parts:
        parts = [BUILTINS if p == "__builtins__" else p for p in parts]
    return ".".join(parts[max((i for i, p in enumerate(parts) if p in HOMES), default=0) :])


def _names(nodes: list[ast.AST]) -> dict[str, set[str]]:
    """What the names of a file may stand for, as dotted names (`inspect`, `inspect.stack`, `builtins.eval`): what an
    import binds, the builtins _stands reads, and to a fixed point what a plain assignment or a parameter's default
    gives a name. Every binding of a name counts, in whatever scope and order."""
    bound = {i: {f"{BUILTINS}.{i}"} for i in (*OWN, *BARE, "__import__", "getattr", HERE)}
    bound |= {"__builtins__": {BUILTINS}}
    gives = []
    for n in nodes:
        if isinstance(n, ast.Import):
            for a in n.names:
                bound.setdefault(a.asname or a.name.split(".")[0], set()).add(
                    _member_of("", a.name) if a.asname else a.name.split(".")[0]
                )
        elif isinstance(n, ast.ImportFrom) and not n.level:
            for a in n.names:
                bound.setdefault(a.asname or a.name, set()).add(_member_of(n.module, a.name))
        elif isinstance(n, ast.Assign):
            gives += [(t.id, n.value) for t in n.targets if isinstance(t, ast.Name)]
        elif isinstance(n, ast.AnnAssign | ast.NamedExpr) and isinstance(n.target, ast.Name) and n.value is not None:
            gives.append((n.target.id, n.value))
        elif isinstance(n, ast.arguments):
            pos = [*n.posonlyargs, *n.args]
            gives += [(p.arg, d) for p, d in zip(pos[len(pos) - len(n.defaults) :], n.defaults, strict=True)]
            gives += [(p.arg, d) for p, d in zip(n.kwonlyargs, n.kw_defaults, strict=True) if d is not None]
    # A binding through itself (`m = m.a`, m a module) stands for m.a, m.a.a, ... without end, so long names are
    # shortened. What reads a dotted name reads it whole when it has at most two parts, and of any name whether two
    # parts in a row are a reader of OF (_member; a name's last part with the part an attribute adds next). A name no
    # attribute made (an import's, a literal's that names a module or a member: `roots`, finitely many) is kept
    # whole; any other of more than two parts is shortened to ELIDED, its first two parts in a row that are such a
    # reader if any (beside them the name is one whatever follows) and its last part: every reader answers of it,
    # and of what an attribute makes of it, as of the whole name. The names are then finitely many: at most a few
    # per part.
    keys = [
        n.slice if isinstance(n, ast.Subscript) else n.args[0]
        for n in nodes
        if isinstance(n, ast.Subscript) or (isinstance(n, ast.Call) and n.args)
    ]
    roots = {m for ms in bound.values() for m in ms} | {
        w
        for k in keys
        if isinstance(k, ast.Constant) and isinstance(k.value, str)
        for w in (k.value, k.value.split(".")[0])
    }

    def shorten(m: str) -> str:
        if m.endswith(SPACE):
            return shorten(m[: -len(SPACE)]) + SPACE
        parts = m.split(".")
        if len(parts) < 3 or m in roots:
            return m
        return ".".join([ELIDED, *next(([a, b] for a, b in itertools.pairwise(parts) if _member(a, b)), []), parts[-1]])

    grew = True
    while grew:
        grew = False
        for name, value in gives:
            if (
                not (new := _stands(value, bound)) <= (old := bound.setdefault(name, set()))
                and not (new := set(map(shorten, new))) <= old
            ):
                old |= new
                grew = True
    return bound


@functools.lru_cache(maxsize=1024)
def names_of(text: str) -> dict[str, set[str]]:
    """_names of a file's text, read once per text."""
    return _names(list(ast.walk(ast.parse(text))))


def _text(a: ast.AST) -> str | None:
    """The string a literal a is, None for any other node."""
    return a.value if isinstance(a, ast.Constant) and isinstance(a.value, str) else None


def _space(ms: set[str]) -> set[str]:
    """What the namespaces of the modules ms stand for: the modules, and each one's mapping (SPACE)."""
    return ms | {m + SPACE for m in ms if not m.endswith(SPACE)}


def _stands(n: ast.AST, bound: dict[str, set[str]]) -> set[str]:
    """The dotted names expression n may stand for under bound (_names): a bound name, an attribute of what stands
    for a module, its member by a literal name (getattr, a subscript of it, of its `__dict__` or of vars of it), a
    module by a literal name (`__import__`, `import_module`, a subscript of `sys.modules`). A module's namespace
    stands for the module and, under its own name (the module's and SPACE), for the mapping: its lookups by a literal
    key (LOOKUPS_OF), and those of `sys.modules`, are the subscript; the file's own namespace (a call of HERE) is the
    mapping SPACE alone names, and its member by a literal name is what that name stands for."""
    text = _text
    if isinstance(n, ast.Name):
        return bound.get(n.id, set())
    if isinstance(n, ast.Attribute):
        base = _stands(n.value, bound)
        return _space(base) if n.attr == "__dict__" else {_member_of(m, n.attr) for m in base if not m.endswith(SPACE)}
    if isinstance(n, ast.Subscript) and (key := text(n.slice)) is not None:
        base = _stands(n.value, bound)
        return {key if m == LOADED else _member_of(m, key) for m in base if not m.endswith(SPACE)} | (
            bound.get(key, set()) if SPACE in base else set()
        )
    if (
        isinstance(n, ast.Call)
        and n.args
        and isinstance(n.func, ast.Attribute)
        and n.func.attr in LOOKUPS_OF
        and (key := text(n.args[0])) is not None
    ):
        base = _stands(n.func.value, bound)
        if looked := {
            key if m == LOADED else _member_of(m[: -len(SPACE)], key)
            for m in base
            if m == LOADED or (m.endswith(SPACE) and m != SPACE)
        } | (bound.get(key, set()) if SPACE in base else set()):
            return looked
    if isinstance(n, ast.Call) and not n.args and not n.keywords and f"{BUILTINS}.{HERE}" in _stands(n.func, bound):
        return {SPACE}
    if isinstance(n, ast.Call) and n.args and (f := _stands(n.func, bound)):
        key = text(n.args[0])
        if f & IMPORTERS and key is not None:
            return {key, key.split(".")[0]}
        if f"{BUILTINS}.vars" in f:
            return _space(_stands(n.args[0], bound))
        if f"{BUILTINS}.getattr" in f and len(n.args) > 1 and (key := text(n.args[1])) is not None:
            return (
                _space(_stands(n.args[0], bound))
                if key == "__dict__"
                else {_member_of(m, key) for m in _stands(n.args[0], bound) if not m.endswith(SPACE)}
            )
    return set()


def reads_own(nodes: list[ast.AST], bound: dict[str, set[str]]) -> bool:
    """Whether one of `nodes` (the nodes of a function) reads that function's locals other than by the reader's own
    name: an expression it loads that stands for one of OWN, or for one of BARE and is not called with a first
    positional argument."""
    given = {id(n.func) for n in nodes if isinstance(n, ast.Call) and n.args and not isinstance(n.args[0], ast.Starred)}
    for n in nodes:
        if (
            isinstance(n, ast.expr)
            and not (isinstance(n, ast.Name) and n.id in OWN | BARE)
            and not isinstance(getattr(n, "ctx", None), ast.Store | ast.Del)
        ):
            s = {m[len(BUILTINS) + 1 :] for m in _stands(n, bound) if m.startswith(BUILTINS + ".")}
            if s & OWN or (s & BARE and id(n) not in given):
                return True
    return False


def levels(nodes: list[ast.AST], bound: dict[str, set[str]]) -> list[tuple[ast.AST, ast.expr | None]]:
    """Every place a call of nodes names a frame above it (LEVEL), with the level's expression: (the keyword, its
    value) for a `stacklevel` keyword and for that key of a dict display unpacked into the call; (the call, its
    third positional argument) for a call of WARN, and (the call, None) for one whose third argument or keywords
    an unpacking may give."""
    out = []
    for n in nodes:
        if not isinstance(n, ast.Call):
            continue
        warns = WARN in _stands(n.func, bound)
        for k in n.keywords:
            if k.arg == LEVEL:
                out.append((k, k.value))
            elif k.arg is None and isinstance(k.value, ast.Dict) and None not in k.value.keys:
                out += [
                    (k, v)
                    for key, v in zip(k.value.keys, k.value.values, strict=True)
                    if isinstance(key, ast.Constant) and key.value == LEVEL
                ]
                if warns and not all(isinstance(key, ast.Constant) for key in k.value.keys):
                    out.append((n, None))
            elif k.arg is None and warns:
                out.append((n, None))
        if warns and any(isinstance(a, ast.Starred) for a in n.args[:3]):
            out.append((n, None))
        elif warns and len(n.args) > 2:
            out.append((n, n.args[2]))
    return out


@functools.lru_cache(maxsize=4096)
def _observer(text: str) -> str | None:
    """The first primitive a file names that reads frames, code objects or source text (C4, the program), None when
    there is none."""
    t = ast.parse(text)
    nodes = list(ast.walk(t))
    names = _names(nodes)
    idents = _identified(text)[0]
    hit = [
        i
        for i in sorted({*idents, *filter(None, map(_literal, nodes))})
        if i in FRAMES or i in CODE or i.startswith("co_")
    ]
    # a level is the program's unless a call names it as a literal up to NEAR; every other mention of the name (a
    # parameter, an attribute, a string that is the name) may be a level reached through data
    lv = levels(nodes, names)
    named = idents.count(LEVEL) + sum(isinstance(n, ast.Constant) and n.value == LEVEL for n in nodes)
    if named > sum(isinstance(k, ast.keyword) for k, _ in lv) or not all(
        isinstance(v, ast.Constant) and type(v.value) is int and v.value <= NEAR for _, v in lv
    ):
        hit.append(LEVEL)
    stood = {d for n in nodes if isinstance(n, ast.expr) for d in _stands(n, names)}
    stood |= {a.name for n in nodes if isinstance(n, ast.Import) for a in n.names}
    stood |= {f"{n.module}.{a.name}" for n in nodes if isinstance(n, ast.ImportFrom) and not n.level for a in n.names}
    for d in sorted(stood):
        # every part of a stood name is read as a module: one reached as a member of another module
        # (`dataclasses.inspect.stack`, `os.sys.modules["inspect"].stack`) is the same module
        parts = d.split(".")
        if any(_member(m, member) for m, member in zip(parts, [*parts[1:], ""], strict=True)):
            hit.append(d)
    return hit[0] if hit else None


def _observers(files: dict[str, str]) -> str | None:
    """The first primitive a file of the program names that reads frames, code objects or source text (C4, the
    program), None when there is none."""
    for f, text in files.items():
        if (hit := _observer(text)) is not None:
            return f"{hit} in {f}"
    return None


def namespace_readers(files: dict[str, str]) -> list[str]:
    """The instances of assumption A4 in the program: the namespace enumerators it reads as a global name or an
    attribute, as `name in file`."""
    read = {
        f: {
            i.argval
            for c in _all_codes(compile(text, f, "exec"))
            for i in dis.get_instructions(c)
            if i.opname in ("LOAD_GLOBAL", "LOAD_ATTR", *SCOPED)
        }
        for f, text in files.items()
    }
    return sorted(f"{i} in {f}" for f, names in read.items() for i in names & SPACES)


def _no_effect_at_definition(fn: ast.AST, tree: ast.Module) -> str | None:
    """C3 on a def of tree: a plain module-level function whose definition runs no code of the program."""
    if not isinstance(fn, ast.FunctionDef) or fn not in tree.body or fn.decorator_list or fn.type_params:
        return "O3: not an undecorated module-level function"
    a = fn.args
    if not all(isinstance(d, ast.Constant) for d in (*a.defaults, *a.kw_defaults) if d is not None):
        return "O3: a default is not a constant"
    lazy = any(
        isinstance(s, ast.ImportFrom) and s.module == "__future__" and any(al.name == "annotations" for al in s.names)
        for s in tree.body
    )
    notes = [p.annotation for p in ast.walk(a) if isinstance(p, ast.arg)] + [fn.returns]
    if not lazy and not all(isinstance(e, ast.Constant) for e in notes if e is not None):
        return "O3: an annotation is evaluated at definition"
    return None


def _top(tree: ast.Module, name: str) -> ast.AST | None:
    """The one module-level def of name."""
    ds = [s for s in tree.body if isinstance(s, (*FUNCS, ast.ClassDef)) and s.name == name]
    return ds[0] if len(ds) == 1 else None


def _same(a: object, b: object, pairs: list) -> bool:
    """a and b are one tree. A tagged node of a is paired with the node it faces; one tagged as an exit faces any
    jump."""
    if (tag := getattr(a, "tag", None)) is not None:
        pairs.append((a, b))
        if tag == "exit":
            return isinstance(b, JUMPS)
    if type(a) is not type(b):
        return False
    if isinstance(a, ast.AST):
        return all(_same(getattr(a, f, None), getattr(b, f, None), pairs) for f in a._fields)
    if isinstance(a, list):
        return len(a) == len(b) and all(_same(p, q, pairs) for p, q in zip(a, b, strict=True))
    return a == b


def _codes(co: object, out: dict | None = None) -> dict:
    """The code objects nested in co, by (name, first line)."""
    out = {} if out is None else out
    for c in co.co_consts:
        if hasattr(c, "co_code"):
            out[(c.co_name, c.co_firstlineno)] = c
            _codes(c, out)
    return out


def _frees(co: object, out: dict | None = None) -> dict:
    """The free variables of the code objects nested in co, by (name, first line): a union where two share both."""
    out = {} if out is None else out
    for c in co.co_consts:
        if hasattr(c, "co_code"):
            out.setdefault((c.co_name, c.co_firstlineno), set()).update(c.co_freevars)
            _frees(c, out)
    return out


def _span(n: ast.AST) -> tuple[int, int, int, int]:
    return (n.lineno, n.col_offset, n.end_lineno, n.end_col_offset)


def _within(p: tuple, q: tuple) -> bool:
    """Position p lies inside span q."""
    return p[0] is not None and q[:2] <= p[:2] and p[2:] <= q[2:]


def _at(i: dis.Instruction) -> tuple:
    p = i.positions
    return (p.lineno, p.col_offset, p.end_lineno, p.end_col_offset)


def _line(fn: ast.AST) -> int:
    """A def's first line as its code object records it."""
    return min([fn.lineno] + [d.lineno for d in fn.decorator_list])


def _table(st: symtable.SymbolTable, fn: ast.AST) -> symtable.SymbolTable | None:
    for c in st.get_children():
        if c.get_type() == "function" and c.get_name() == fn.name and c.get_lineno() == fn.lineno:
            return c
        if (r := _table(c, fn)) is not None:
            return r
    return None


def _nested(t: symtable.SymbolTable) -> list[symtable.SymbolTable]:
    return [c for d in t.get_children() for c in (d, *_nested(d))]


def _reached_in(t: symtable.SymbolTable, names: set[str], how: Callable[[symtable.Symbol], bool]) -> set[str]:
    """The variables `names` of scope t that a scope nested in t names as `how` says of its symbol, through no function
    scope between that binds the name for itself (there it is that scope's variable)."""
    out = set()
    for c in t.get_children():
        syms = {s.get_name(): s for s in c.get_symbols() if s.get_name() in names}
        out |= {n for n, s in syms.items() if how(s)}
        out |= _reached_in(c, names - {n for n, s in syms.items() if s.is_local() and c.get_type() == "function"}, how)
    return out


def _own(stmts: list[ast.stmt]) -> list[ast.AST]:
    """The nodes of stmts outside the defs, lambdas and classes they hold."""
    todo, out = list(stmts), []
    while todo:
        n = todo.pop()
        out.append(n)
        if not isinstance(n, (*FUNCS, ast.Lambda, ast.ClassDef)):
            todo += list(ast.iter_child_nodes(n))
    return out


class _Plain(ast.NodeTransformer):
    """generic_visit(fn) makes plain locals of fn's cells `names`: every scope nested in fn that captures one (the
    compiler's free variables of its code object, `frees`: a namesake a scope binds for itself is its own) names it
    otherwise, and reads those it named where it is made (when it may first run). The compiler then checks each read
    of them (LOAD_FAST_CHECK), which it does not for a cell."""

    def __init__(self, names: set[str], frees: dict) -> None:
        self.names, self.frees = names, frees

    def scope(self, s: ast.AST) -> ast.AST | list[ast.stmt]:
        at = (
            (s.name, _line(s))
            if isinstance(s, (*FUNCS, ast.ClassDef))
            else ("<lambda>" if isinstance(s, ast.Lambda) else "<genexpr>", s.lineno)
        )
        free = self.names & self.frees.get(at, self.names)
        hit = [n for n in ast.walk(s) if isinstance(n, ast.Name) and n.id in free]
        reads = ast.Tuple([ast.Name(v, ast.Load()) for v in sorted({n.id for n in hit})], ast.Load())
        for n in hit:
            n.id = PACK + n.id
        if isinstance(s, ast.stmt):
            return [ast.copy_location(ast.Expr(reads), s), s]
        return ast.Tuple([reads, s], ast.Load())

    visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = visit_Lambda = visit_GeneratorExp = scope


def _deleted(s: ast.Delete) -> ast.stmt:
    """A read of the names `del` s deletes, at s: a `del` of an unbound name raises as a read of it does, and the
    compiler checks a read (LOAD_FAST_CHECK) where it has no checked form of DELETE_FAST."""
    names = [
        ast.Name(n.id, ast.Load())
        for t in s.targets
        for n in ast.walk(t)
        if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Del)
    ]
    return ast.fix_missing_locations(ast.copy_location(ast.Expr(ast.Tuple(names, ast.Load())), s))


def _facts(y: str) -> ast.Module:
    """y as the validator compiles it for the compiler's facts: each `del` after the read it stands for (_deleted).
    Only the statement lists are walked (a statement stands in a list of a module, a statement, a handler or a case)."""
    tree = ast.parse(y)
    todo: list[ast.AST] = [tree]
    while todo:
        n = todo.pop()
        for f in n._fields:
            b = getattr(n, f, None)
            if isinstance(b, list) and b and isinstance(b[0], ast.stmt | ast.ExceptHandler | ast.match_case):
                todo += b
                if any(isinstance(c, ast.Delete) for c in b):
                    b[:] = [z for c in b for z in ((_deleted(c), c) if isinstance(c, ast.Delete) else (c,))]
    return tree


def _returns(stmts: list[ast.stmt], loop: bool = False, final: frozenset = frozenset()) -> list[tuple]:
    """The extracted function's own return statements in text order, each with whether a loop of the extracted
    function holds it and the names the `finally` blocks around it mention."""
    out = []
    for s in stmts:
        if isinstance(s, ast.Return):
            out.append((s, loop, final))
        elif isinstance(s, LOOPS):
            out += _returns(s.body, True, final) + _returns(s.orelse, loop, final)
        elif isinstance(s, ast.Try | ast.TryStar):
            inner = final | {n.id for t in s.finalbody for n in ast.walk(t) if isinstance(n, ast.Name)}
            out += _returns(s.body, loop, inner)
            for h in s.handlers:
                out += _returns(h.body, loop, inner)
            out += _returns(s.orelse, loop, inner) + _returns(s.finalbody, loop, final)
        elif isinstance(s, ast.If):
            out += _returns(s.body, loop, final) + _returns(s.orelse, loop, final)
        elif isinstance(s, ast.With | ast.AsyncWith):
            out += _returns(s.body, loop, final)
        elif isinstance(s, ast.Match):
            for c in s.cases:
                out += _returns(c.body, loop, final)
    return out


KIND = {ast.Continue: "cont", ast.Break: "brk", ast.Return: "ret"}
STORES = ("STORE_FAST", "DELETE_FAST", "STORE_DEREF", "DELETE_DEREF")
CLEARS = "LOAD_FAST_AND_CLEAR"  # saves the function's value of a variable of the comprehension inlined at its span
SCOPED = ("LOAD_NAME", "LOAD_FROM_DICT_OR_GLOBALS")  # a name load that a class body or exec scope may answer
YIELDS = (ast.Yield, ast.YieldFrom)
GUARDS = (ast.Try, ast.TryStar, ast.With, ast.AsyncWith)  # the statements that act on an exception passing them
SCOPED_BY = (*FUNCS, ast.Lambda, ast.ClassDef)  # the nodes that are the scope of what they hold
CALL_SITES = (ast.Expr, ast.Assign, ast.Return)  # the statements a call site may be


class _CallSite:
    """The unique direct call of the extracted function in tree (ok: there is one), plain or delegated to (`yield
    from`): its statement, the list holding it, its enclosing scope, and every statement's place (the node, field
    and list holding it)."""

    def __init__(self, tree: ast.Module, extracted: str) -> None:
        self.up: dict[int, tuple[ast.AST, str, list]] = {}
        found: list[tuple] = []
        named = 0  # the names that are the extracted function's
        todo: list[tuple[ast.AST, ast.AST | None]] = [(tree, None)]
        while todo:
            n, scope = todo.pop()
            named += isinstance(n, ast.Name) and n.id == extracted
            for field in n._fields:
                b = getattr(n, field, None)
                if isinstance(b, list):
                    for c in b:
                        if isinstance(c, ast.AST):
                            self.up[id(c)] = (n, field, b)
                            todo.append((c, c if isinstance(c, SCOPED_BY) else scope))
                elif isinstance(b, ast.AST):
                    self.up[id(b)] = (n, field, [b])
                    todo.append((b, b if isinstance(b, SCOPED_BY) else scope))
            if isinstance(n, CALL_SITES):
                v = getattr(n, "value", None)
                call = v.value if isinstance(v, ast.YieldFrom) else v
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Name) and call.func.id == extracted:
                    found.append((n, scope))
        self.ok = len(found) == 1 == named
        if self.ok:
            self.stmt, self.caller = found[0]
            self.delegated = isinstance(self.stmt.value, ast.YieldFrom)
            self.call = self.stmt.value.value if self.delegated else self.stmt.value
            self.block = self.up[id(self.stmt)][2]
            self.i = self.block.index(self.stmt)

    def guarded(self) -> bool:
        """The call site stands under a try or with of its caller."""
        n, out = self.stmt, False
        while (n := self.up[id(n)][0]) is not self.caller:
            out = out or isinstance(n, GUARDS)
        return out

    def after(self, s: ast.stmt) -> tuple:
        """Where control goes on when statement s completes: ("end",) the function's end, ("head", loop) the head of
        the loop whose body it ends, ("at", statement) the next statement; a point of its own where a `finally` or a
        try's else block intervenes."""
        while True:
            p, field, block = self.up[id(s)]
            if block[-1] is not s:
                return ("at", id(block[block.index(s) + 1]))
            if isinstance(p, FUNCS):
                return ("end",)
            if isinstance(p, LOOPS) and field == "body":
                return ("head", id(p))
            # a case or a handler goes on where an else block does
            if isinstance(p, ast.match_case | ast.ExceptHandler):
                p, field = self.up[id(p)][0], "orelse"
            if isinstance(p, ast.Try | ast.TryStar):
                if p.finalbody or (field == "body" and p.orelse):
                    return ("own", id(s))
            elif not isinstance(p, (*LOOPS, ast.If, ast.With, ast.AsyncWith, ast.Match)):
                return ("own", id(s))
            s = p

    def loop(self, s: ast.stmt) -> ast.stmt | None:
        """The loop a `break` or `continue` standing at s leaves."""
        while True:
            p, field, _ = self.up[id(s)]
            if isinstance(p, ast.match_case | ast.ExceptHandler):
                p, field = self.up[id(p)][0], ""
            if isinstance(p, LOOPS) and field == "body":
                return p
            if not isinstance(p, ast.stmt) or isinstance(p, (*FUNCS, ast.ClassDef)):
                return None
            s = p

    def goes(self, last: ast.stmt) -> dict[str, tuple]:
        """The continuation of each exit kind taken where the call site stands (last: its last statement); `ret`: of
        a `return None`."""
        lp = self.loop(self.stmt)
        return {
            "fall": self.after(last),
            "ret": ("end",),
            "cont": ("own", "cont") if lp is None else ("head", id(lp)),
            "brk": ("own", "brk") if lp is None else self.after(lp),
        }


def _none(v: ast.expr | None) -> bool:
    return v is None or (isinstance(v, ast.Constant) and v.value is None)


def _jump(s: ast.stmt, slots: list[str]) -> bool:
    return isinstance(s, ast.Continue | ast.Break) or (
        isinstance(s, ast.Return) and isinstance(s.value, ast.Name) and s.value.id in slots
    )


def _binds(st: _CallSite, slots: list[str]) -> list[tuple[str, str, str, ast.If]]:
    """The call site's optional outs: the statements `if <slot> is not <sentinel>: <out> = <slot>` that follow the
    call, as (slot, out, sentinel, statement), where the statement after them is the `del` of exactly their slots
    (the temporaries then hold nothing: the out's value lives as long as x's does); none otherwise."""
    out = []
    for s in st.block[st.i + 1 :]:
        t, a = (s.test, s.body[0]) if isinstance(s, ast.If) and len(s.body) == 1 and not s.orelse else (None, None)
        if not (
            isinstance(t, ast.Compare)
            and isinstance(t.left, ast.Name)
            and t.left.id in slots
            and len(t.ops) == 1
            and isinstance(t.ops[0], ast.IsNot)
            and isinstance(t.comparators[0], ast.Name)
            and isinstance(a, ast.Assign)
            and len(a.targets) == 1
            and isinstance(a.targets[0], ast.Name)
            and isinstance(a.value, ast.Name)
            and a.value.id == t.left.id
        ):
            break
        out.append((t.left.id, a.targets[0].id, t.comparators[0].id, s))
    freed = st.block[st.i + 1 + len(out) :][:1]
    if not (
        freed
        and isinstance(d := freed[0], ast.Delete)
        and all(isinstance(t, ast.Name) for t in d.targets)
        and [t.id for t in d.targets] == [b[0] for b in out]
    ):
        return []
    return out


def _width(binds: list) -> int:
    """The statements of a call site that bind its optional outs: one test each, and the `del` of their
    temporaries."""
    return len(binds) + bool(binds)


def _tests(st: _CallSite, slots: list[str], skip: int) -> list[tuple[int, ast.If]]:
    """The call site's dispatch: the statements `if <first slot> == <int>: <jump>` that follow the call and the
    `skip` statements binding its optional outs."""
    out = []
    for s in st.block[st.i + 1 + skip :]:
        t = s.test if isinstance(s, ast.If) else None
        if not (
            slots
            and isinstance(t, ast.Compare)
            and isinstance(t.left, ast.Name)
            and t.left.id == slots[0]
            and len(t.ops) == 1
            and isinstance(t.ops[0], ast.Eq)
            and isinstance(c := t.comparators[0], ast.Constant)
            and type(c.value) is int
            and len(s.body) == 1
            and _jump(s.body[0], slots)
            and not s.orelse
        ):
            break
        out.append((c.value, s))
    return out


def _sentinel(tree: ast.Module, name: str) -> list[ast.stmt]:
    """The module-level statements `name = []` of tree: a display builds a fresh object with no name lookup the
    program could redirect (a call of `object` is whatever `object` then names), and identity is all a call site
    reads."""
    return [
        s
        for s in tree.body
        if isinstance(s, ast.Assign)
        and len(s.targets) == 1
        and isinstance(t := s.targets[0], ast.Name)
        and t.id == name
        and isinstance(s.value, ast.List)
        and not s.value.elts
    ]


@functools.lru_cache(maxsize=4096)
def _reached(text: str) -> frozenset[str]:
    """The words by which a file reaches into another's namespace: its attributes, imports and strings."""
    return frozenset(
        w
        for n in ast.walk(_parsed(text))
        for w in (
            [n.attr]
            if isinstance(n, ast.Attribute)
            else [*n.name.split("."), n.asname]
            if isinstance(n, ast.alias)
            else _words(n.value)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            else []
        )
    )


@functools.lru_cache(maxsize=4096)
def _mentioned(text: str, strings: bool) -> frozenset[str]:
    """_idents of a file's text, read once per text."""
    out, words = _identified(text)
    return frozenset(out + words if strings else out)


def _fixed(
    st: _CallSite, above: list[ast.AST], mod: symtable.SymbolTable, codes: dict, frees: dict, y: str, path: str, v: str
) -> str | None:
    """Why v, a free variable of the call site's caller that the call passes, may be another value (or unbound) at a
    read of the fragment than at the call; None: it may not. Its owner g is the nearest function around the caller
    holding it as a local (a class between them is skipped, as the language skips it) and d the def or class of g's
    own code that holds the caller: a closure of the caller over g's cell exists only once d has run in that
    activation of g.
    From then on the cell is bound and never bound again, by anything, on any thread, g a generator or not: no scope
    declares v nonlocal, so g's own code alone binds it; each store or del of v in g's code object stands before d
    and in no loop holding d, or is d's own (d an undecorated def in no loop of g: made and bound with nothing run
    between, once per activation); and where no store is d's own, v is definitely bound where d is made (g compiled
    with v a plain local, _Plain, reads it there by LOAD_FAST)."""
    why = f"O2: {v}, a variable of a function around the caller, may be bound again or unbound while the region runs"
    for k in range(1, len(above)):
        g = above[k]
        if isinstance(g, FUNCS):
            tg = _table(mod, g)
            if tg is None or v not in tg.get_identifiers():
                return why
            if (s := tg.lookup(v)).is_local():
                break
            if not s.is_free():
                return why
    else:
        return why
    d, cg = above[k - 1], codes.get((g.name, _line(g)))
    span = _span(d)
    if cg is None or any(
        s.get_name() == v and (s.is_nonlocal() or (s.is_free() and s.is_assigned()))
        for t in _nested(tg)
        for s in t.get_symbols()
    ):
        return why
    loops, n = [], d
    while (n := st.up[id(n)][0]) is not g:
        if isinstance(n, LOOPS):
            loops.append(_span(n))
    own = False
    for i in dis.get_instructions(cg):
        if i.opname in STORES and i.argval == v:
            p = _at(i)
            if p == span and isinstance(d, FUNCS) and d.name == v and not d.decorator_list and not loops:
                own = True
            elif None in p or p[2:] > span[:2] or any(_within(p, q) for q in loops):
                return why
    if not own:
        t = _facts(y)
        fn = next(n for n in ast.walk(t) if isinstance(n, FUNCS) and n.name == g.name and _span(n) == _span(g))
        _Plain({v}, frees).generic_visit(fn)
        co = _codes(compile(ast.fix_missing_locations(t), path, "exec"))[(g.name, _line(g))]
        if {i.opname for i in dis.get_instructions(co) if i.argval == v and _at(i) == span} != {"LOAD_FAST"}:
            return why
    return None


def _extraction(
    x: str, y: str, path: str, extracted: str, files: dict[str, str], context: dict[str, str]
) -> str | None:
    """An Extract Function refactoring from x to y of file `path`: C3 on the def and its name, the shape of the call
    site, then C1, C2 and the function and fragment parts of C4 for each way the call site can be read (_attempt).
    None accepts; else the first reason of refusal."""
    # the name of the extracted function is fresh: x's file does not hold it, and no other file reaches into that
    # file's namespace for it (an attribute, an import, a string); another module's own binding of the name is
    # another name
    reached = frozenset().union(*(_reached(t) for f, t in files.items() if f != path))
    if extracted in _mentioned(x, True) or extracted in reached:
        return "O3: the helper's name is not fresh"
    ytree = ast.parse(y)
    ext = _top(ytree, extracted)
    if ext is None or (why := _no_effect_at_definition(ext, ytree)) is not None:
        return why or "O3: no module-level helper"
    a = ext.args
    if (
        a.defaults
        or a.kwonlyargs
        or a.vararg
        or a.kwarg
        or a.posonlyargs
        or any(p.annotation for p in a.args)
        or ext.returns
    ):
        return "O3: the helper's signature is not plain parameters"
    st = _CallSite(ytree, extracted)
    if not st.ok:
        return "O1: no unique direct call site"
    if not isinstance(st.caller, FUNCS):
        return "O1: the call site is not in a function"
    if (
        st.delegated
        and any(isinstance(n, ast.YieldFrom) for n in _own(ext.body))
        and any(ITERABLE in _mentioned(t, False) for t in files.values())
    ):
        return "O2: a region that delegates, in a program that may make a generator delegate to an awaitable"
    top = next(t for t in ytree.body if t.lineno <= st.caller.lineno <= t.end_lineno)
    if ytree.body.index(ext) > ytree.body.index(top):
        return "O3: the helper is defined after the statement holding its caller"
    if any(
        isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names)
        for s in ytree.body[ytree.body.index(ext) + 1 :]
        for n in ast.walk(s)
    ):
        return "O3: a star import after the helper's def may rebind its name"
    slots = []
    if isinstance(st.stmt, ast.Assign):
        t = st.stmt.targets[0]
        elts = t.elts if isinstance(t, ast.Tuple) else [t]
        if len(st.stmt.targets) != 1 or not all(isinstance(e, ast.Name) for e in elts):
            return "O1: the call's result is not bound to names"
        slots = [e.id for e in elts]
        if len(set(slots)) != len(slots):
            return "O1: a slot is bound twice"
    binds = _binds(st, slots)
    if binds:  # the sentinel: one fresh module-level empty list display, made before the caller's statement runs
        made = _sentinel(ytree, name := binds[0][2])
        if {b[2] for b in binds} != {name} or len(made) != 1 or ytree.body.index(made[0]) > ytree.body.index(top):
            return "O3: the sentinel is not one module-level `[]` made before the statement holding its caller"
        if (
            name == extracted
            or name in _mentioned(x, True)
            or name in reached
            or any(name in _vocabulary(t) for t in context.values())
        ):
            return "O3: the sentinel's name is not fresh"
        if _idents(ytree).count(name) != 2 + len(binds):
            return "O3: the sentinel is named outside its definition, the helper's first statement and the site's tests"
    tests = _tests(st, slots, _width(binds))
    rest = st.block[st.i + 1 + _width(binds) + len(tests) :]
    tails = [True, False] if rest and _jump(rest[0], slots) and not isinstance(st.stmt, ast.Return) else [False]
    body = ext.body[1:] if isinstance(ext.body[0], ast.Global) else ext.body
    falls_at_end = body and isinstance(body[-1], ast.Return) and not isinstance(st.stmt, ast.Return)
    finals = ["fall", "stmt"] if falls_at_end else ["stmt"]
    first = None
    for tail in tails:
        for final in finals:
            why = _attempt(x, y, path, extracted, slots, len(tests), tail, final)
            if why is None:
                return None
            first = first or why
    return first


def _attempt(
    x: str, y: str, path: str, extracted: str, slots: list[str], ntests: int, tail: bool, final: str
) -> str | None:
    """One reading of the call site (tail: the jump after its tests is its own; final: the extracted function's last
    return is where the fragment falls through, or a statement of the fragment) checked in full."""
    ytree = ast.parse(y)
    ext, st = _top(ytree, extracted), _CallSite(ytree, extracted)
    caller, call = st.caller, st.call
    params = [p.arg for p in ext.args.args]
    if call.keywords or not all(isinstance(e, ast.Name) for e in call.args) or [e.id for e in call.args] != params:
        return "O2: the arguments are not the parameters' names"
    glob = ext.body[0].names if isinstance(ext.body[0], ast.Global) else []
    body = ext.body[1:] if glob else list(ext.body)
    returning = isinstance(st.stmt, ast.Return)
    binds = _binds(st, slots)
    # slot -> the optional out the call site binds to it unless it is the sentinel
    opt = {t: o for t, o, _, _ in binds}
    tests = _tests(st, slots, _width(binds))[:ntests]
    site_stmts = [
        st.stmt,
        *st.block[st.i + 1 :][: _width(binds)],
        *(s for _, s in tests),
        *st.block[st.i + 1 + _width(binds) + len(tests) :][:tail],
    ]
    if opt:
        first = body[0] if body else None
        if not (
            isinstance(first, ast.Assign)
            and all(isinstance(t, ast.Name) for t in first.targets)
            and sorted(t.id for t in first.targets) == sorted(opt.values())
            and isinstance(first.value, ast.Name)
            and first.value.id == binds[0][2]
        ):
            return "O2: the helper does not begin by binding its optional outs to the sentinel"
        body = body[1:]
    # the call site's jump per exit class (None: control falls out of the call site) and the slots that are its
    # temporaries; a call site `return f(ins)` is the one jump `return` of the slot the result itself fills (RESULT)
    default = site_stmts[-1] if tail else st.stmt if returning else None
    action = {c: s.body[0] for c, s in tests}
    exit_slot = slots[0] if tests else None
    value_slots = {j.value.id for j in (*action.values(), *site_stmts[1:][-1:] * tail) if isinstance(j, ast.Return)}
    temps = value_slots | ({exit_slot} if tests else set()) | opt.keys()
    if len(value_slots) > 1 or exit_slot in value_slots or (value_slots | {exit_slot}) & opt.keys():
        return "O1: the site's jumps return different slots"
    if len(set(opt.values())) != len(opt) or set(opt.values()) & {*slots, *params}:
        return "O1: an optional out is bound twice, a slot or a parameter"
    outs = [s for s in slots if s not in temps]
    vslot = RESULT if returning else next(iter(value_slots), None)
    slots = [RESULT] if returning else slots
    own = _own(body)
    if any(
        isinstance(n, ast.Await | ast.AsyncFor | ast.AsyncWith | ast.Nonlocal | ast.Global)
        or (isinstance(n, ast.comprehension) and n.is_async)
        for n in own
    ):
        return "O2: an await or scope declaration in the region"
    if any(isinstance(n, YIELDS) for n in own) != st.delegated:
        return "O2: the site delegates to the helper iff the helper yields"
    if st.delegated and (not isinstance(caller, ast.FunctionDef) or caller.decorator_list):
        return (
            "O2: a delegation in an async or decorated function (a decorator may make of its generator another "
            "kind, whose delegations a plain generator's are not)"
        )
    if st.delegated and any(isinstance(n, YIELDS) for t in own if isinstance(t, GUARDS) for n in _own([t])):
        return "O2: a yield under a try or with of the region (an exception raised at it would not leave the region)"
    if st.delegated and st.guarded():
        return (
            "O2: the delegation stands under a try or with of its caller (a StopIteration leaving the helper "
            "would reach it as a RuntimeError)"
        )
    ext_idents = set(_idents(ext))
    if any(i in ("super", "__class__") or (i.startswith("__") and not i.endswith("__")) for i in ext_idents):
        return "O2: super, __class__ or a class-private name in the region"
    if temps & ext_idents:
        return "O1: a site temporary occurs in the helper"
    count = lambda roots: sum(isinstance(n, ast.Name) and n.id in temps for r in roots for n in ast.walk(r))
    if count(site_stmts) != count([caller]) or temps & {p.arg for p in ast.walk(caller.args) if isinstance(p, ast.arg)}:
        return "O1: a site temporary occurs outside the site"
    goes = st.goes(site_stmts[-1])
    site_span = (*_span(site_stmts[0])[:2], *_span(site_stmts[-1])[2:])
    inside = lambda p: _within(p, site_span)
    loops = [_span(n) for n in ast.walk(caller) if isinstance(n, LOOPS) and any(c is st.stmt for c in ast.walk(n))]
    # the compiler's facts on y: symbol tables and code objects of the extracted function and of the caller
    mod = symtable.symtable(y, path, "exec")
    ext_table, caller_table = _table(mod, ext), _table(mod, caller)
    whole = compile(_facts(y), path, "exec")
    codes, frees = _codes(whole), _frees(whole)
    ext_code, caller_code = codes.get((extracted, _line(ext))), codes.get((caller.name, _line(caller)))
    if ext_table is None or caller_table is None or ext_code is None or caller_code is None:
        return "O2: no symbol table or code object"
    # C4, the function and the fragment: the function (the caller's code and the extracted function's) reads its own
    # locals, or the fragment names a frame above it
    reads = {
        i.argval
        for co in (caller_code, ext_code)
        for k in _all_codes(co)
        for i in dis.get_instructions(k)
        if i.opname in ("LOAD_GLOBAL", *SCOPED)
    } & (OWN | BARE)
    function_nodes = [n for d in (caller, ext) for n in ast.walk(d)]
    given = {
        id(n.func)
        for n in function_nodes
        if isinstance(n, ast.Call) and n.args and not isinstance(n.args[0], ast.Starred)
    }
    names = _names(list(ast.walk(ytree)))
    if (
        reads & OWN
        or any(isinstance(n, ast.Name) and n.id in reads and id(n) not in given for n in function_nodes)
        or reads_own(function_nodes, names)
    ):
        return "channel: the unit reads its own locals (locals, eval, exec, vars or dir without a first argument)"
    if levels(list(ast.walk(ext)), names):
        return "channel: the region names a frame above it (stacklevel)"
    probe = ast.Module(
        [ast.FunctionDef("p", ext.args, [*body, ast.Expr(ast.Name(SENTINEL, ast.Load()))], [], None, None, [])], []
    )
    ast.fix_missing_locations(probe)
    falls = any(
        i.argval == SENTINEL for c in _codes(compile(probe, path, "exec")).values() for i in dis.get_instructions(c)
    )
    if falls and (tests or len(slots) > 1 or opt):
        return "O2: the helper may fall through without filling the site's slots"
    # the exits of the extracted function: (exit class, the value per slot, the return, whether a loop of the
    # extracted function holds it)
    exits = []
    for r, loop, fin in _returns(body):
        v = r.value
        if not slots:
            vals = {} if _none(v) else None
        elif len(slots) == 1:
            vals = {slots[0]: v if v is not None else ast.Constant(None)}
        else:
            filled = isinstance(v, ast.Tuple) and len(v.elts) == len(slots)
            vals = dict(zip(slots, v.elts, strict=True)) if filled else None
        if vals is None:
            return "O1: a return of the helper does not fill the site's slots"
        e = vals.get(exit_slot)
        if tests and not (isinstance(e, ast.Constant) and type(e.value) is int):
            return "O1: a class index is not an integer literal"
        for o in outs:
            if not ((isinstance(vals[o], ast.Name) and vals[o].id == o) or _none(vals[o])):
                return f"O2: out {o} is returned as neither itself nor None"
            if isinstance(vals[o], ast.Name) and o in fin:
                return f"O2: out {o} is returned under a finally that mentions it"
        for t, o in opt.items():
            if not (isinstance(vals[t], ast.Name) and vals[t].id == o) or o in fin:
                return f"O2: optional out {o} is not returned by name, or under a finally that mentions it"
        seen = False  # the value is evaluated before the names beside it are read
        for s in reversed(slots):
            if seen and not isinstance(vals[s], ast.Constant):
                return "O2: a name is read before the returned value is evaluated"
            seen = seen or not isinstance(vals[s], ast.Name | ast.Constant)
        exits.append((e.value if tests else None, vals, r, loop))
    # C1: the extracted function inlined back is x's tree, each exit facing a jump of the same continuation
    for k, (_, _, r, _) in enumerate(exits):
        r.tag, r.k = "exit", k
    inlined = list(body)
    # the exit that stands for the fragment falling through to the statement after it
    fell = inlined.pop().k if final == "fall" else None
    st.block[st.i : st.i + len(site_stmts)] = inlined
    ytree.body.remove(ext)
    if opt:
        ytree.body.remove(_sentinel(ytree, binds[0][2])[0])
    pairs: list = []
    if not _same(ytree, ast.parse(x), pairs):
        return "O1: the helper inlined back is not x"
    faced = {a.k: b for a, b in pairs}

    def issued(c: int | None, value: ast.expr | None) -> tuple[str, tuple]:
        """The jump the call site issues for exit class c: its kind and continuation."""
        j = action.get(c, default)
        kind = "fall" if j is None else KIND[type(j)]
        return kind, goes[kind] if kind != "ret" or _none(value) else ("own", "value")

    for k, (c, vals, _, loop) in enumerate(exits):
        kind, to = issued(c, vals.get(vslot))
        src, b = ("fall", None) if k == fell else (KIND[type(faced[k])], faced[k])
        if src in ("cont", "brk") and loop:
            return "O1: a jump of a loop inside the region faces a return of the helper"
        if src == kind == "ret":  # the value x returns is the value the call site returns
            if not _same(vals[vslot], b.value if b.value is not None else ast.Constant(None), []):
                return "O1: the site returns another value than x"
            continue
        if vslot is not None and not isinstance(vals[vslot], ast.Constant):
            return "O1: a value is evaluated where x returns none"
        if (goes[src] if src != "ret" or _none(b.value) else ("own", "x")) != to:
            return f"O1: x leaves by {src}, the site by {kind}, to different continuations"
    if falls and issued(None, None)[1] != goes["fall"]:  # the implicit `return None` of the extracted function
        return "O1: the helper falls through where the site does not"
    # C2: scope classes (symtable)
    cl = {s.get_name(): s for s in caller_table.get_symbols()}
    above, up = [st.caller], st.caller  # the defs and classes holding the call site, innermost first
    while id(up) in st.up:
        up = st.up[id(up)][0]
        if isinstance(up, (*FUNCS, ast.ClassDef)):
            above.append(up)
    around = {
        s.get_name()
        for g in above[1:]
        if isinstance(g, FUNCS) and (tg := _table(mod, g)) is not None
        for s in tg.get_symbols()
        if s.is_local()
    }
    for d in (ext_table, *_nested(ext_table)):
        for s in d.get_symbols():
            c = cl.get(s.get_name())
            if d is not ext_table and s.is_global() and c is not None and (c.is_local() or c.is_free()):
                return f"O2: caller local {s.get_name()} is global in a scope nested in the helper"
            if s.is_global() and not s.is_declared_global() and c is None and s.get_name() in around:
                return f"O2: {s.get_name()}, a local of a function around the caller, is global in the helper"
    for s in ext_table.get_symbols():
        n, c = s.get_name(), cl.get(s.get_name())
        if s.is_free() or (c is not None and c.is_free() and not s.is_parameter()):
            return f"O2: free variable {n}"
        if c is None or c.is_free():
            continue
        if c.is_local() and not s.is_local():
            return f"O2: caller local {n} is global in the helper"
        if not c.is_local() and s.is_local():
            return f"O2: caller global {n} is local in the helper"
    if set(glob) - {n for n, c in cl.items() if c.is_declared_global()}:
        return "O2: the helper declares a global the caller does not"
    if not all(o in cl and cl[o].is_local() for o in (*outs, *opt.values(), *temps)):
        return "O2: a slot is not a local of the caller"
    # C2: definite binding (LOAD_FAST_CHECK)
    if ext_code.co_freevars:
        return "O2: free variable in the helper"
    if any(i.opname == "LOAD_FAST_CHECK" for i in dis.get_instructions(ext_code)):
        return "O2: a helper local may be unbound at a read"
    if any(
        i.opname == "LOAD_FAST_CHECK" and i.argval in params and inside(_at(i))
        for i in dis.get_instructions(caller_code)
    ):
        return "O2: an argument may be unbound at the call"
    # a local of the extracted function that a scope nested in it captures: the same reads, as a plain local
    if ext_code.co_cellvars:
        t = _facts(y)
        _Plain(set(ext_code.co_cellvars), frees).generic_visit(_top(t, extracted))
        if any(
            i.opname == "LOAD_FAST_CHECK"
            for i in dis.get_instructions(
                _codes(compile(ast.fix_missing_locations(t), path, "exec"))[(extracted, _line(ext))]
            )
        ):
            return "O2: a helper local a nested scope captures may be unbound at a read, or where that scope is made"
    # the fragment reads an optional out only after binding it: the extracted function without the sentinel's
    # statement, its returns not reading the out, has no unchecked read; nothing else may hold the sentinel
    if opt:
        if set(opt.values()) & set(ext_code.co_cellvars):
            return "O2: a scope nested in the helper captures an optional out"
        t = _facts(y)
        stripped = _top(t, extracted)
        del stripped.body[bool(glob)]
        for r, _, _ in _returns(stripped.body):
            for k, s in enumerate(slots):
                if s in opt and len(slots) == 1:
                    r.value = ast.copy_location(ast.Constant(None), r.value)
                elif s in opt:
                    r.value.elts[k] = ast.copy_location(ast.Constant(None), r.value.elts[k])
        if any(
            i.opname == "LOAD_FAST_CHECK"
            for i in dis.get_instructions(_codes(compile(t, path, "exec"))[(extracted, _line(ext))])
        ):
            return "O2: the region may read an optional out before binding it"
    # C2: cells. A local a closure of the caller captures passes by value when nothing can write it meanwhile: the
    # fragment does not, no nested scope does, and it is bound at the call (read from a compilation of the caller
    # whose nested scopes name it otherwise: it is then a plain local, and its load at the call site says so)
    local = {n for n, c in cl.items() if c.is_local()}
    bound = {
        s.get_name() for s in ext_table.get_symbols() if s.is_local() and (s.is_assigned() or not s.is_parameter())
    }
    shared = {s.get_name() for d in _nested(ext_table) for s in d.get_symbols() if s.is_free() and s.is_assigned()}
    stores: dict[str, list[tuple]] = {}
    kept: dict[str, list[tuple]] = {}  # per name, the spans of the comprehensions that keep it as their own
    for i in dis.get_instructions(ext_code):
        if i.opname in STORES or i.opname == CLEARS:
            (kept if i.opname == CLEARS else stores).setdefault(i.argval, []).append(_at(i))
    apart = {n for n, ps in stores.items() if all(any(_within(p, q) for q in kept.get(n, ())) for p in ps)} - shared
    # a variable the extracted function binds was the caller's in x. A scope of the caller outside the fragment that
    # reads it from around itself read that variable (a cell of the caller in x; in y the caller names it no more,
    # and the scope reads a global or a variable further out); a scope made in the fragment that declares it nonlocal
    # writes the extracted function's variable where in x it wrote the caller's, which the caller still reads
    gone = ((bound | shared | stores.keys()) - apart) - cl.keys()
    if lost := _reached_in(caller_table, gone, lambda s: s.is_free() or (s.is_global() and not s.is_declared_global())):
        return f"O2: a scope of the caller outside the region reads {min(lost)}, which the helper binds"
    if held := _reached_in(
        ext_table, {s.get_name() for s in ext_table.get_symbols() if s.is_local()} & local, symtable.Symbol.is_nonlocal
    ):
        return f"O2: a scope made in the region declares {min(held)} nonlocal, a local of the caller"
    written = sorted(((bound | shared | stores.keys()) - apart) & local | set(outs) | set(opt.values()))
    byvalue = (set(params) & set(caller_code.co_cellvars)) - set(written)
    fixed = set(params) & set(caller_code.co_freevars)
    if ((set(params) | set(written)) & (set(caller_code.co_cellvars) | set(caller_code.co_freevars))) - byvalue - fixed:
        return "O2: a cell shared with a closure outside the region"
    for v in sorted(fixed):
        if v in bound | shared | stores.keys() or any(
            s.get_name() == v and s.is_nonlocal() for d in _nested(ext_table) for s in d.get_symbols()
        ):
            return f"O2: the region or a scope nested in it binds {v}, a variable of a function around the caller"
        if (why := _fixed(st, above, mod, codes, frees, y, path, v)) is not None:
            return why
    if byvalue:
        if any(
            s.get_name() in byvalue and s.is_free() and s.is_assigned()
            for d in _nested(caller_table)
            for s in d.get_symbols()
        ):
            return "O2: a closure may write a captured local the region reads"
        t = _facts(y)
        fn = _CallSite(t, extracted).caller
        _Plain(byvalue, frees).generic_visit(fn)
        read: dict[str, set[str]] = {}
        code = _codes(compile(ast.fix_missing_locations(t), path, "exec"))[(fn.name, _line(fn))]
        for i in dis.get_instructions(code):
            if i.argval in byvalue and inside(_at(i)):
                read.setdefault(i.argval, set()).add(i.opname)
        if any(read.get(p) != {"LOAD_FAST"} for p in byvalue):
            return "O2: a captured argument may be unbound at the call"
    late = {
        i.argval
        for i in dis.get_instructions(caller_code)
        if i.opname in STORES
        and _at(i)[0] is not None
        and not inside(_at(i))
        and (_at(i)[:2] >= site_span[2:] or any(_within(_at(i), q) for q in loops))
    }
    if late & set(ext_code.co_cellvars) & local:
        return "O2: a closure made in the region captures a local the caller stores after it or in a loop around it"
    # read from the extracted function alone: the caller may name the local no more
    if loops and stores.keys() & set(ext_code.co_cellvars):
        return (
            "O2: a closure made in the region captures a local the region stores, and the region runs again (its "
            "site stands in a loop of its caller)"
        )
    # C2: liveness after the fragment on every exit, by the del probe
    if written:
        made = {p.arg for p in ast.walk(caller.args) if isinstance(p, ast.arg)}
        # per exit class of the call site: the outs some exit returns as None
        dead: dict[int | None, set[str]] = {}
        for c, vals, _, _ in exits:
            dead.setdefault(c if c in action else None, set()).update(o for o in outs if _none(vals[o]))
        if falls:
            dead.setdefault(None, set()).update(outs)

        passed = {_span(a) for a in call.args}

        def loads(probe: bool) -> dict:
            """The caller's reads of `written` outside the call site and as the call's arguments, by (opcode, name,
            position), with every name of `written` bound at its entry and every optional out bound by the call
            site; probe: `written` deleted before the call (its arguments read first), and per exit class the outs
            it returns as None after it."""
            t = _facts(y)
            s = _CallSite(t, extracted)
            # the optional binds end at the call site's `del`, which _facts leaves last of the statements it puts
            # in its place
            wide = next(k for k, n in enumerate(s.block[s.i + 1 :], 1) if isinstance(n, ast.Delete)) if binds else 0
            ts = _tests(s, slots, wide)[:ntests]
            for k in range(len(binds)):
                s.block[s.i + 1 + k] = s.block[s.i + 1 + k].body[0]
            new = lambda n: ast.copy_location(n, s.stmt)
            name = lambda w, ctx: new(ast.Name(w, ctx))
            delete = lambda ws: new(ast.Delete([name(w, ast.Del()) for w in sorted(ws)]))
            if probe:
                for c, test in ts:
                    if dead.get(c):
                        test.body.insert(0, delete(dead[c]))
                if dead.get(None):
                    s.block.insert(s.i + wide + len(ts) + 1, delete(dead[None]))
                pack = new(ast.Assign([name(PACK, ast.Store())], new(ast.Tuple(s.call.args, ast.Load()))))
                s.call.args = [new(ast.Starred(name(PACK, ast.Load()), ast.Load()))]
                s.block[s.i : s.i] = [pack, delete(written)]
            fn, at = s.caller, lambda n: ast.copy_location(n, s.caller.body[0])
            fn.body[0:0] = [
                at(ast.Assign([at(ast.Name(w, ast.Store()))], at(ast.Constant(None)))) for w in written if w not in made
            ]
            out: dict = {}
            for i in dis.get_instructions(_codes(compile(t, path, "exec"))[(fn.name, _line(fn))]):
                if (
                    i.opname.startswith("LOAD_FAST")
                    and i.argval in written
                    and (not inside(_at(i)) or _at(i) in passed)
                ):
                    out[(i.opname, i.argval, _at(i))] = out.get((i.opname, i.argval, _at(i)), 0) + 1
            return out

        base = loads(False)
        if any(k[0] == "LOAD_FAST_CHECK" for k in base):
            return "O2: a local the region writes is deleted elsewhere in the caller"
        if loads(True) != base:
            return "O2: a local the region writes is read after it and not returned (normal or exceptional exit)"
    return None


# ---------- local syntax transformations ----------


def _leaves(body: list[ast.stmt]) -> bool:
    """No execution of `body` completes it: it ends in a return, a raise, a continue or a break, in an `if`
    whose two arms leave, or in a `match` whose last case is irrefutable and whose every case leaves."""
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
    return isinstance(s, (*JUMPS, ast.Raise))


def _chained(ifs: list) -> ast.If | str:
    """A sequence of `if` statements as the one chain it is when every arm of each but the last leaves (the statement
    after it then runs exactly where its else would: it is the chain's next arm); else why it is none. The nodes of
    the sequence are changed."""
    ifs = list(ifs)
    if not ifs or not all(isinstance(s, ast.If) for s in ifs):
        return "N1: the delta is not a run of if statements"
    while len(ifs) > 1:
        tail, arm = ifs.pop(), ifs[-1]
        while True:
            if not _leaves(arm.body):
                return "N2: an arm may fall through to the next statement's test"
            if not arm.orelse:
                break
            if len(arm.orelse) != 1 or not isinstance(arm.orelse[0], ast.If):
                return "N2: an else before the next statement's test"
            arm = arm.orelse[0]
        arm.orelse = [tail]
    return ifs[0]


def _differ(a: ast.AST, b: ast.AST, above: list[ast.AST]) -> tuple[list, list, list[ast.AST], str | None] | None:
    """Where trees a and b differ, None when they do not: (a's nodes, b's nodes, the nodes of a around them,
    innermost last, the field of the innermost that holds them). Where one list field alone differs the two results
    are what is left of the two lists once their common ends are dropped (two results of one node each of one class
    are entered); where more differs, or a node's class, they are the two nodes themselves (no field)."""
    diff = [f for f in a._fields if not _same(getattr(a, f, None), getattr(b, f, None), [])]
    if not diff:
        return None
    va, vb = getattr(a, diff[0], None), getattr(b, diff[0], None)
    if len(diff) == 1 and isinstance(va, list) and isinstance(vb, list):
        i = j = 0
        while i < min(len(va), len(vb)) and _same(va[i], vb[i], []):
            i += 1
        while j < min(len(va), len(vb)) - i and _same(va[-1 - j], vb[-1 - j], []):
            j += 1
        ra, rb = va[i : len(va) - j], vb[i : len(vb) - j]
        if len(ra) == len(rb) == 1 and isinstance(ra[0], ast.AST) and type(ra[0]) is type(rb[0]):
            return _differ(ra[0], rb[0], [*above, a])
        return ra, rb, [*above, a], diff[0]
    if len(diff) == 1 and isinstance(va, ast.AST) and type(va) is type(vb):
        return _differ(va, vb, [*above, a])
    return [a], [b], above, None


def _plain(x: str, path: str, fn: ast.AST, name: str) -> bool:
    """name is a plain local of function fn of x, by the symbol table and by the compiled code: bound in fn's own
    frame and held in no cell, so nothing but fn's own statements reads or writes it."""
    t = _table(symtable.symtable(x, path, "exec"), fn)
    co = _codes(compile(x, path, "exec")).get((fn.name, _line(fn)))
    if t is None or co is None or name not in t.get_identifiers():
        return False
    s = t.lookup(name)
    return (
        s.is_local() and not s.is_global() and not s.is_free() and name in co.co_varnames and name not in co.co_cellvars
    )


def _reads(p: ast.pattern, s: str) -> list[ast.expr]:
    """The tests of a name s that `case p` is, by the language's rules (PEP 634), each exactly: a value pattern is
    `s == v`, a singleton pattern `s is c`, an or-pattern of such the `or` of their tests in order. Where every value
    is a str or int literal it is also `s in (v, ...)`: a tuple asks each item in order `item is s or item == s`, and
    for these two types an identical item is equal with no call, and `item == s` runs what `s == item` runs (the
    literal's own comparison answers only for its own type, and a subclass of it is asked first on either side). No
    test for any other pattern (a wildcard, a capture, a sequence, a mapping, a class: they bind, or test more)."""
    name = lambda: ast.Name(s, ast.Load())
    plain = lambda q: (
        isinstance(q, ast.MatchValue) and isinstance(q.value, ast.Constant) and type(q.value.value) in (str, int)
    )
    member = lambda qs: (
        [ast.Compare(name(), [ast.In()], [ast.Tuple([q.value for q in qs], ast.Load())])] * all(map(plain, qs))
    )
    if isinstance(p, ast.MatchValue):
        return [ast.Compare(name(), [ast.Eq()], [p.value]), *member([p])]
    if isinstance(p, ast.MatchSingleton):
        return [ast.Compare(name(), [ast.Is()], [ast.Constant(p.value)])]
    if isinstance(p, ast.MatchOr) and all(isinstance(q, ast.MatchValue | ast.MatchSingleton) for q in p.patterns):
        return [ast.BoolOp(ast.Or(), [_reads(q, s)[0] for q in p.patterns]), *member(p.patterns)]
    return []


def _ladder(xs: list, ys: list, x: str, path: str, fn: ast.AST) -> str | None:
    """y's `match` on a name, case by case one of the tests its pattern is (_reads) with the case's body, a last
    `case _` the else, is x's sequence of `if` statements as one chain; the name is a plain local of fn."""
    if len(ys) != 1 or not isinstance(m := ys[0], ast.Match) or not isinstance(m.subject, ast.Name):
        return "N1: y's delta is not one match on a name"
    if isinstance(chain := _chained(xs), str):
        return chain
    rest: list[ast.stmt] = [chain]
    for k, c in enumerate(m.cases):
        p = c.pattern
        if c.guard is not None:
            return "N1: a guarded case"
        if k and k == len(m.cases) - 1 and isinstance(p, ast.MatchAs) and p.pattern is None and p.name is None:
            if not rest or not _same(c.body, rest, []):
                return "N1: the last case is not x's else"
            rest = []
            break
        if not (tests := _reads(p, m.subject.id)):
            return "N1: a pattern that is not a value, a singleton or alternatives of them"
        if (
            len(rest) != 1
            or not isinstance(arm := rest[0], ast.If)
            or not _same(c.body, arm.body, [])
            or not any(_same(t, arm.test, []) for t in tests)
        ):
            return "N1: a case is not x's arm"
        rest = arm.orelse
    if rest:
        return "N1: x's chain goes on after the last case"
    return None if _plain(x, path, fn, m.subject.id) else "N2: the subject is not a plain local of its function"


def _syntax(x: str, y: str, path: str, function: str, rule: str) -> str | None:
    """A local syntax transformation from x to y of file `path`. Inverse transformation: x and y differ at one
    place, in the own code of `function`, and the inverse of `rule` applied to y there gives x. Equivalence
    condition of the rule: read from x. None accepts; else the reason of refusal."""
    d = _differ(ast.parse(x), ast.parse(y), [])
    if d is None:
        return "N1: y is x"
    xs, ys, above, field = d
    scopes = [n for n in above if isinstance(n, (*FUNCS, ast.ClassDef))]
    if not scopes or not isinstance(fn := scopes[-1], FUNCS) or ".".join(n.name for n in scopes) != function:
        return "N1: the delta is not in the move's unit's own code"
    a, b = (xs[0], ys[0]) if len(xs) == len(ys) == 1 else (None, None)
    none = lambda t, op: (
        isinstance(t, ast.Compare) and len(t.ops) == 1 and isinstance(t.ops[0], op) and _none(t.comparators[0])
    )
    undone = lambda t: ast.Compare(t.left, [ast.Is()], t.comparators)
    if rule == "ladder":
        return _ladder(xs, ys, x, path, fn)
    if rule == "split":
        if len(xs) != 1 or len(ys) < 2:
            return "N1: the delta is not one statement of x for several of y"
        if isinstance(chain := _chained(ys), str):
            return chain
        return None if _same(chain, xs[0], []) else "N1: y's run as one chain is not x's statement"
    if rule == "conjunction":
        if not (isinstance(b, ast.If) and isinstance(b.test, ast.BoolOp) and isinstance(b.test.op, ast.And)):
            return "N1: y's delta is not an if on a conjunction"
        vs = b.test.values
        part = lambda v: v[0] if len(v) == 1 else ast.BoolOp(ast.And(), v)
        if any(_same(ast.If(part(vs[:j]), [ast.If(part(vs[j:]), b.body, [])], []), a, []) for j in range(1, len(vs))):
            return None
        return "N1: no split of y's conjunction into an if holding only an if is x"
    if rule == "swap":
        if not (isinstance(b, ast.IfExp) and none(b.test, ast.IsNot)):
            return "N1: y's delta is not a conditional expression on `is not None`"
        return (
            None
            if _same(ast.IfExp(undone(b.test), b.orelse, b.body), a, [])
            else "N1: y's arms swapped back under `is None` are not x"
        )
    if rule == "default":
        if not (
            isinstance(b, ast.Assign)
            and len(b.targets) == 1
            and isinstance(t := b.targets[0], ast.Name)
            and isinstance(e := b.value, ast.IfExp)
            and none(e.test, ast.IsNot)
            and all(isinstance(n, ast.Name) and n.id == t.id for n in (e.test.left, e.body))
        ):
            return "N1: y's delta is not `s = s if s is not None else d`"
        if not _same(ast.If(undone(e.test), [ast.Assign(b.targets, e.orelse)], []), a, []):
            return "N1: `if s is None: s = d` is not x"
        return None if _plain(x, path, fn, t.id) else "N2: the target is not a plain local of its function"
    if rule == "return":
        if (
            ys
            or len(xs) != 1
            or above[-1] is not fn
            or field != "body"
            or fn.body[-1] is not xs[0]
            or not _same(xs[0], ast.Return(ast.Constant(None)), [])
        ):
            return "N1: x's delta is not a `return None` ending its function's body, gone in y"
        return None
    return "unknown notation rule"


@functools.lru_cache(maxsize=4096)
def _parses(text: str) -> None:
    """text is a program of this interpreter (SyntaxError when not), read once per text."""
    _parsed(text)


def check(x: dict[str, str], y: dict[str, str], transformation: object, context: dict[str, str]) -> str | None:
    """None when y behaves as x does by `transformation` (module docstring: C1 to C4 for an Extract Function
    refactoring, the inverse transformation and the rule's equivalence condition for a local syntax transformation)
    beside the program's unchanged files `context` (assumption A2); else the reason it is refused."""
    if x.keys() != y.keys() or any(x[f] != y[f] for f in x if f != transformation.path):
        return "O1: a file other than the move's changed"
    try:
        for t in x.values():
            _parses(t)
        if (why := _observers(x)) is not None:
            return f"channel: {why}"
        if transformation.kind == "notation":
            return _syntax(
                x[transformation.path],
                y[transformation.path],
                transformation.path,
                transformation.unit,
                transformation.rule,
            )
        if transformation.kind != "outline":
            return "unknown move kind"
        if any(transformation.helper in _vocabulary(t) for t in context.values()):
            return "O3: the helper's name is not fresh"
        return _extraction(
            x[transformation.path], y[transformation.path], transformation.path, transformation.helper, x, context
        )
    except SyntaxError as e:
        return f"O1: {e.msg}"
