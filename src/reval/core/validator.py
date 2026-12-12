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
import collections
import dataclasses
import dis
import functools
import itertools
import symtable
import types
import typing
from collections.abc import Callable, Iterator

FUNCS = (ast.FunctionDef, ast.AsyncFunctionDef)
LOOPS = (ast.For, ast.AsyncFor, ast.While)
JUMPS = (ast.Continue, ast.Break, ast.Return)
# The language's reflection primitives, as identifiers wherever a file names them (a name, an attribute, a keyword, an
# import, the literal name of a LOOKUPS call). FRAMES walk the live stack or a traceback frame by frame, or have the
# interpreter call the program per frame. Each group is one documented interface of Python 3.12:
FRAMES = frozenset(
    {
        # library reference, `sys`: the stack of this thread and of every thread, the trace and profile hooks
        "_getframe",
        "_getframemodulename",
        "_current_frames",
        "settrace",
        "setprofile",
        "call_tracing",
        "_settraceallthreads",
        "_setprofileallthreads",
        # library reference, `threading`: the same hooks for the threads it starts
        "settrace_all_threads",
        "setprofile_all_threads",
        # library reference, `inspect`, "The interpreter stack", and getargvalues of its "Classes and functions": the
        # frames of the stack and of a traceback (its stack and trace are OF's)
        "currentframe",
        "getouterframes",
        "getinnerframes",
        "getframeinfo",
        "getargvalues",
        # library reference, `traceback`: the live stack, and a traceback as one entry per frame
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
        # language reference, data model, "Frame objects" and "Traceback objects"; `inspect`, "Types and members"
        # (generator): the attributes of a frame, of a traceback, and of a generator that lead to a frame
        "f_back",
        "f_code",
        "f_locals",
        "f_globals",
        "tb_frame",
        "tb_next",
        "gi_frame",
        "gi_yieldfrom",
        # library reference, built-in functions and `sys`: the builtin and the hook that enter the debugger where
        # they stand
        "breakpoint",
        "breakpointhook",
        # library reference, `ctypes`: the interpreter's C interface, which has all of the above
        "pythonapi",
    }
)
# CODE read a function's code object, cells or source text (with every `co_` attribute of a code object: language
# reference, data model, "Code objects"):
CODE = frozenset(
    {
        # language reference, data model, "Callable types" (the special attributes of a function): its code object
        # and its cells
        "__code__",
        "__closure__",
        # library reference, `inspect`, "Types and members" (generator): its code object
        "gi_code",
        # library reference, `inspect`, "Retrieving source code": the source text of an object
        "getsource",
        "getsourcelines",
        "getcomments",
        # `inspect.__all__`, not in the library reference: the readers of source text the three above are made of
        "findsource",
        "getblock",
        # library reference, `inspect`, "Classes and functions": the cells of a function, by name
        "getclosurevars",
        # library reference, `inspect`, "Current state of generators, coroutines, and asynchronous generators": the
        # locals of a suspended frame
        "getgeneratorlocals",
        "getcoroutinelocals",
        "getasyncgenlocals",
    }
)
# modules whose readers of frames and code have names a program may use for its own: counted as the module's members
# (None: every member)
OF = {
    # library reference, `inspect`, "The interpreter stack": the frames of the stack and of the exception handled
    "inspect": frozenset({"stack", "trace"}),
    # library reference, `sys.monitoring`: execution event monitoring
    "sys": frozenset({"monitoring"}),
    # library reference, `dis`: the disassembler of code objects
    "dis": None,
    # library reference, "Debugging and Profiling", each of which traces, profiles or walks the stack (timeit, of
    # that chapter, only times)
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
# positionally the parameter of WARN at LEVEL_AT, by its documented signature `warn(message, category=None,
# stacklevel=1, ...)`. By the same documentation level 1 is the function calling `warn` and 2 its caller: up to NEAR
# it names the frame of the function it stands in or of that function's caller, in the file where that code stands: a
# fragment holding it is not extracted, and no extraction elsewhere displaces that frame. Named any other way (a
# deeper literal, a computed level, a parameter, a string) it counts as a primitive of the program, like one of FRAMES
LEVEL, WARN = "stacklevel", "warnings.warn"
LEVEL_AT = 2  # the index of `stacklevel` among warn's positional parameters
NEAR = 2  # the deepest level that names no frame an extraction displaces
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
KIND = {ast.Continue: "cont", ast.Break: "brk", ast.Return: "ret"}
STORES = ("STORE_FAST", "DELETE_FAST", "STORE_DEREF", "DELETE_DEREF")
CLEARS = "LOAD_FAST_AND_CLEAR"  # saves the function's value of a variable of the comprehension inlined at its span
SCOPED = ("LOAD_NAME", "LOAD_FROM_DICT_OR_GLOBALS")  # a name load that a class body or exec scope may answer
YIELDS = (ast.Yield, ast.YieldFrom)
GUARDS = (ast.Try, ast.TryStar, ast.With, ast.AsyncWith)  # the statements that act on an exception passing them
SCOPED_BY = (*FUNCS, ast.Lambda, ast.ClassDef)  # the nodes that are the scope of what they hold
CALL_SITES = (ast.Expr, ast.Assign, ast.Return)  # the statements a call site may be


class _Transformation(typing.Protocol):
    """What the validator reads of a transformation (refactor.Transformation, which this file does not import)."""

    kind: str
    path: str
    unit: str
    helper: str | None
    rule: str | None


def _words(s: str) -> list[str]:
    return "".join(c if c.isalnum() or c == "_" else " " for c in s).split()


@functools.cache
def _vocabulary(text: str) -> frozenset[str]:
    """Every word of a context file: a superset of the names it mentions, read once per text."""
    return frozenset(_words(text))


def _mentions(tree: ast.AST) -> tuple[list[str], list[str]]:
    """(every identifier tree mentions: names, attributes, parameters, defs, imports, keywords, declarations, pattern
    and handler bindings; the words of its strings)."""
    out, words = [], []
    for n in ast.walk(tree):
        for f in ("id", "attr", "arg", "name", "asname", "module", "rest"):
            if isinstance(v := getattr(n, f, None), str):
                out += v.split(".")
        if isinstance(n, ast.Global | ast.Nonlocal):
            out += n.names
        elif isinstance(n, ast.MatchMapping | ast.MatchClass):
            out += getattr(n, "kwd_attrs", [])
        elif isinstance(n, ast.Constant) and isinstance(n.value, str | bytes):
            words += _words(n.value if isinstance(n.value, str) else n.value.decode("latin-1"))
    return out, words


def _idents(tree: ast.AST) -> list[str]:
    """Every identifier tree mentions and the words of its strings (_mentions), in no order."""
    out, words = _mentions(tree)
    return out + words


@dataclasses.dataclass(frozen=True, slots=True)
class _Scan:
    """What a file's text mentions (_mentions): its identifiers, the words of its strings, and how many of its
    identifiers are LEVEL."""

    named: frozenset[str]
    words: frozenset[str]
    levels: int

    def holds(self, name: str) -> bool:
        """The file mentions name, as an identifier or in a string."""
        return name in self.named or name in self.words


@functools.cache
def _scan(text: str) -> _Scan:
    """The _Scan of a file's text, read once per text. SyntaxError when text is no program of this interpreter."""
    out, words = _mentions(ast.parse(text))
    return _Scan(frozenset(out), frozenset(words), out.count(LEVEL))


@functools.cache
def _reached(text: str) -> frozenset[str]:
    """The words by which a file reaches into another's namespace: its attributes, imports and strings."""
    out: set[str] = set()
    for n in ast.walk(ast.parse(text)):
        if isinstance(n, ast.Attribute):
            out.add(n.attr)
        elif isinstance(n, ast.alias):
            out.update(n.name.split("."))
            if n.asname is not None:
                out.add(n.asname)
        elif isinstance(n, ast.Constant) and isinstance(n.value, str):
            out.update(_words(n.value))
    return frozenset(out)


def _all_codes(co: types.CodeType) -> list[types.CodeType]:
    return [co] + [x for c in co.co_consts if hasattr(c, "co_code") for x in _all_codes(c)]


def _text(a: ast.AST | None) -> str | None:
    """The string a literal a is, None for any other node."""
    return a.value if isinstance(a, ast.Constant) and isinstance(a.value, str) else None


def _literal(n: ast.AST) -> str | None:
    """The literal name of a LOOKUPS call n; None for any other node, and for a computed name."""
    named = isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in LOOKUPS and len(n.args) > 1
    return _text(n.args[1]) if named else None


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
    roots = {m for ms in bound.values() for m in ms}
    for k in keys:
        if (key := _text(k)) is not None:
            roots |= {key, key.split(".")[0]}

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
            new = _stands(value, bound)
            old = bound.setdefault(name, set())
            if new <= old:
                continue
            new = set(map(shorten, new))
            if not new <= old:
                old |= new
                grew = True
    return bound


@functools.cache
def names_of(text: str) -> dict[str, set[str]]:
    """_names of a file's text, read once per text."""
    return _names(list(ast.walk(ast.parse(text))))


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
    if isinstance(n, ast.Name):
        return bound.get(n.id, set())
    if isinstance(n, ast.Attribute):
        base = _stands(n.value, bound)
        return _space(base) if n.attr == "__dict__" else {_member_of(m, n.attr) for m in base if not m.endswith(SPACE)}
    if isinstance(n, ast.Subscript) and (key := _text(n.slice)) is not None:
        base = _stands(n.value, bound)
        return {key if m == LOADED else _member_of(m, key) for m in base if not m.endswith(SPACE)} | (
            bound.get(key, set()) if SPACE in base else set()
        )
    if (
        isinstance(n, ast.Call)
        and n.args
        and isinstance(n.func, ast.Attribute)
        and n.func.attr in LOOKUPS_OF
        and (key := _text(n.args[0])) is not None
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
        key = _text(n.args[0])
        if f & IMPORTERS and key is not None:
            return {key, key.split(".")[0]}
        if f"{BUILTINS}.vars" in f:
            return _space(_stands(n.args[0], bound))
        if f"{BUILTINS}.getattr" in f and len(n.args) > 1 and (key := _text(n.args[1])) is not None:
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
    positional argument at LEVEL_AT) for a call of WARN, and (the call, None) for one whose argument there or
    keywords an unpacking may give."""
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
        if warns and any(isinstance(a, ast.Starred) for a in n.args[: LEVEL_AT + 1]):
            out.append((n, None))
        elif warns and len(n.args) > LEVEL_AT:
            out.append((n, n.args[LEVEL_AT]))
    return out


@functools.cache
def _observer(text: str) -> str | None:
    """The first primitive a file names that reads frames, code objects or source text (C4, the program), None when
    there is none."""
    nodes = list(ast.walk(ast.parse(text)))
    names = _names(nodes)
    scan = _scan(text)
    hit = [
        i
        for i in sorted({*scan.named, *filter(None, map(_literal, nodes))})
        if i in FRAMES or i in CODE or i.startswith("co_")
    ]
    # a level is the program's unless a call names it as a literal up to NEAR; every other mention of the name (a
    # parameter, an attribute, a string that is the name) may be a level reached through data
    lv = levels(nodes, names)
    named = scan.levels + sum(isinstance(n, ast.Constant) and n.value == LEVEL for n in nodes)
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


def _same(a: object, b: object, pairs: list[tuple[ast.AST, object]]) -> bool:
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


def _codes(co: types.CodeType, out: dict | None = None) -> dict[tuple[str, int], types.CodeType]:
    """The code objects nested in co, by (name, first line)."""
    out = {} if out is None else out
    for c in co.co_consts:
        if hasattr(c, "co_code"):
            out[(c.co_name, c.co_firstlineno)] = c
            _codes(c, out)
    return out


def _frees(co: types.CodeType, out: dict | None = None) -> dict[tuple[str, int], set[str]]:
    """The free variables of the code objects nested in co, by (name, first line): a union where two share both."""
    out = {} if out is None else out
    for c in co.co_consts:
        if hasattr(c, "co_code"):
            out.setdefault((c.co_name, c.co_firstlineno), set()).update(c.co_freevars)
            _frees(c, out)
    return out


class _Span(typing.NamedTuple):
    """A source span as the compiler records it, of a node or of an instruction (there any part may be None)."""

    lineno: int | None
    col: int | None
    end_lineno: int | None
    end_col: int | None

    @property
    def start(self) -> tuple[int | None, int | None]:
        return (self.lineno, self.col)

    @property
    def end(self) -> tuple[int | None, int | None]:
        return (self.end_lineno, self.end_col)


def _span(n: ast.AST) -> _Span:
    return _Span(n.lineno, n.col_offset, n.end_lineno, n.end_col_offset)


def _at(i: dis.Instruction) -> _Span:
    p = i.positions
    return _Span(p.lineno, p.col_offset, p.end_lineno, p.end_col_offset)


def _within(p: _Span, q: _Span) -> bool:
    """Position p lies inside span q."""
    return p.lineno is not None and q.start <= p.start and p.end <= q.end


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


def _from_around(s: symtable.Symbol) -> bool:
    """A scope reads the variable of symbol s from around itself: free, or global by no declaration."""
    return s.is_free() or (s.is_global() and not s.is_declared_global())


def _own(stmts: list[ast.stmt]) -> list[ast.AST]:
    """The nodes of stmts outside the defs, lambdas and classes they hold."""
    todo, out = list(stmts), []
    while todo:
        n = todo.pop()
        out.append(n)
        if not isinstance(n, (*FUNCS, ast.Lambda, ast.ClassDef)):
            todo += list(ast.iter_child_nodes(n))
    return out


def _parameters(fn: ast.AST) -> set[str]:
    """The names of the parameters of def fn."""
    return {p.arg for p in ast.walk(fn.args) if isinstance(p, ast.arg)}


def _def_at(tree: ast.AST, fn: ast.AST) -> ast.AST:
    """The def of tree that fn is in another tree of the same text: the one of its name and span."""
    return next(n for n in ast.walk(tree) if isinstance(n, FUNCS) and n.name == fn.name and _span(n) == _span(fn))


class _Plain(ast.NodeTransformer):
    """generic_visit(fn) makes plain locals of fn's cells `names`: every scope nested in fn that captures one (the
    compiler's free variables of its code object, `frees`: a namesake a scope binds for itself is its own) names it
    otherwise, and reads those it named where it is made (when it may first run). The compiler then checks each read
    of them (LOAD_FAST_CHECK), which it does not for a cell."""

    def __init__(self, names: set[str], frees: dict[tuple[str, int], set[str]]) -> None:
        self.names, self.frees = names, frees

    def scope(self, s: ast.AST) -> ast.AST | list[ast.stmt]:
        if isinstance(s, (*FUNCS, ast.ClassDef)):
            at = (s.name, _line(s))
        else:
            at = ("<lambda>" if isinstance(s, ast.Lambda) else "<genexpr>", s.lineno)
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

    def holders(self) -> Iterator[ast.AST]:
        """The nodes of the caller that hold the call site, innermost first."""
        n = self.stmt
        while (n := self.up[id(n)][0]) is not self.caller:
            yield n

    def guarded(self) -> bool:
        """The call site stands under a try or with of its caller."""
        return any(isinstance(n, GUARDS) for n in self.holders())

    def above(self) -> list[ast.AST]:
        """The defs and classes holding the call site, innermost (the caller) first."""
        out, up = [self.caller], self.caller
        while id(up) in self.up:
            up = self.up[id(up)][0]
            if isinstance(up, (*FUNCS, ast.ClassDef)):
                out.append(up)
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


@dataclasses.dataclass(frozen=True, slots=True)
class _Reading:
    """One reading of an extraction's call site in y's tree: which statements after the call are the call site's own,
    and what each of its slots is."""

    tree: ast.Module
    ext: ast.FunctionDef  # the extracted function
    site: _CallSite
    params: list[str]
    glob: list[str]  # the names the extracted function declares global
    body: list[ast.stmt]  # the fragment: the extracted function's statements after its declaration and sentinel
    binds: list[tuple[str, str, str, ast.If]]  # the call site's optional outs (_binds)
    opt: dict[str, str]  # slot -> the optional out the call site binds to it unless it is the sentinel
    tests: list[tuple[int, ast.If]]  # the call site's dispatch (_tests)
    stmts: list[ast.stmt]  # the call site's statements
    default: ast.stmt | None  # the call site's jump for an exit class no test names (None: control falls out of it)
    action: dict[int, ast.stmt]  # exit class -> the call site's jump
    exit_slot: str | None  # the slot of the exit class
    temps: set[str]  # the slots that are temporaries of the call site
    outs: list[str]  # the slots that are locals of the caller the fragment writes
    vslot: str | None  # the slot of the value the call site returns
    slots: list[str]  # the names the call's result fills ([RESULT] for a call site `return f(ins)`)
    span: _Span  # from the start of the call site's first statement to the end of its last
    above: list[ast.AST]  # the defs and classes holding the call site, the caller first


@dataclasses.dataclass(frozen=True, slots=True)
class _Compiled:
    """The compiler's facts on y: the symbol tables and code objects of the extracted function and of the caller."""

    mod: symtable.SymbolTable
    ext_table: symtable.SymbolTable
    caller_table: symtable.SymbolTable
    codes: dict[tuple[str, int], types.CodeType]
    frees: dict[tuple[str, int], set[str]]
    ext_code: types.CodeType
    caller_code: types.CodeType


@dataclasses.dataclass(frozen=True, slots=True)
class _Exit:
    """One return of the extracted function."""

    cls: int | None  # its exit class (None: the call site has no dispatch)
    vals: dict[str, ast.expr]  # the value it returns per slot
    ret: ast.Return
    loop: bool  # a loop of the extracted function holds it


@dataclasses.dataclass(frozen=True, slots=True)
class _Writes:
    """What the extracted function binds, by the symbol tables and the compiled code."""

    binds: set[str]  # every name it or a scope nested in it binds
    stores: dict[str, list[_Span]]  # per name it stores or deletes, where
    local: set[str]  # the locals of the caller
    gone: set[str]  # the names it binds that the caller names no more
    written: list[str]  # the locals of the caller the fragment writes, with its outs


def _fixed(r: _Reading, c: _Compiled, y: str, path: str, v: str) -> str | None:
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
    above = r.above
    for k in range(1, len(above)):
        g = above[k]
        if isinstance(g, FUNCS):
            tg = _table(c.mod, g)
            if tg is None or v not in tg.get_identifiers():
                return why
            if (s := tg.lookup(v)).is_local():
                break
            if not s.is_free():
                return why
    else:
        return why
    d, cg = above[k - 1], c.codes.get((g.name, _line(g)))
    span = _span(d)
    if cg is None or any(
        s.get_name() == v and (s.is_nonlocal() or (s.is_free() and s.is_assigned()))
        for t in _nested(tg)
        for s in t.get_symbols()
    ):
        return why
    loops, n = [], d
    while (n := r.site.up[id(n)][0]) is not g:
        if isinstance(n, LOOPS):
            loops.append(_span(n))
    own = False
    for i in dis.get_instructions(cg):
        if i.opname in STORES and i.argval == v:
            p = _at(i)
            if p == span and isinstance(d, FUNCS) and d.name == v and not d.decorator_list and not loops:
                own = True
            elif None in p or p.end > span.start or any(_within(p, q) for q in loops):
                return why
    if not own:
        t = _facts(y)
        fn = _def_at(t, g)
        _Plain({v}, c.frees).generic_visit(fn)
        co = _codes(compile(ast.fix_missing_locations(t), path, "exec"))[(g.name, _line(g))]
        if {i.opname for i in dis.get_instructions(co) if i.argval == v and _at(i) == span} != {"LOAD_FAST"}:
            return why
    return None


def _defined_before(ytree: ast.Module, ext: ast.AST, top: ast.stmt) -> str | None:
    """C3, the place of the def: before the top-level statement holding its caller, and before no star import, which
    could rebind its name."""
    if ytree.body.index(ext) > ytree.body.index(top):
        return "O3: the helper is defined after the statement holding its caller"
    if any(
        isinstance(n, ast.ImportFrom) and any(a.name == "*" for a in n.names)
        for s in ytree.body[ytree.body.index(ext) + 1 :]
        for n in ast.walk(s)
    ):
        return "O3: a star import after the helper's def may rebind its name"
    return None


def _slots(st: _CallSite) -> list[str] | str:
    """The names the call site binds the call's result to (none where it is an expression statement or a return);
    else why it is no call site (C1)."""
    if not isinstance(st.stmt, ast.Assign):
        return []
    t = st.stmt.targets[0]
    elts = t.elts if isinstance(t, ast.Tuple) else [t]
    if len(st.stmt.targets) != 1 or not all(isinstance(e, ast.Name) for e in elts):
        return "O1: the call's result is not bound to names"
    slots = [e.id for e in elts]
    if len(set(slots)) != len(slots):
        return "O1: a slot is bound twice"
    return slots


def _sentinel_made_once(
    ytree: ast.Module,
    top: ast.stmt,
    binds: list[tuple[str, str, str, ast.If]],
    extracted: str,
    x: str,
    reached: frozenset[str],
    context: dict[str, str],
) -> str | None:
    """C3 on the sentinel of a call site's optional outs: one fresh module-level empty list display, made before the
    statement holding the caller runs, and named nowhere but where the extraction puts it."""
    made = _sentinel(ytree, name := binds[0][2])
    if {b[2] for b in binds} != {name} or len(made) != 1 or ytree.body.index(made[0]) > ytree.body.index(top):
        return "O3: the sentinel is not one module-level `[]` made before the statement holding its caller"
    if (
        name == extracted
        or _scan(x).holds(name)
        or name in reached
        or any(name in _vocabulary(t) for t in context.values())
    ):
        return "O3: the sentinel's name is not fresh"
    # named twice (its definition, the extracted function's first statement) and once per optional out (its test)
    if _idents(ytree).count(name) != 2 + len(binds):
        return "O3: the sentinel is named outside its definition, the helper's first statement and the site's tests"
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
    if _scan(x).holds(extracted) or extracted in reached:
        return "O3: the helper's name is not fresh"
    ytree = ast.parse(y)
    ext = _top(ytree, extracted)
    if ext is None:
        return "O3: no module-level helper"
    if (why := _no_effect_at_definition(ext, ytree)) is not None:
        return why
    a = ext.args
    plain = not (a.defaults or a.kwonlyargs or a.vararg or a.kwarg or a.posonlyargs)
    if not plain or any(p.annotation for p in a.args) or ext.returns:
        return "O3: the helper's signature is not plain parameters"
    st = _CallSite(ytree, extracted)
    if not st.ok:
        return "O1: no unique direct call site"
    if not isinstance(st.caller, FUNCS):
        return "O1: the call site is not in a function"
    if (
        st.delegated
        and any(isinstance(n, ast.YieldFrom) for n in _own(ext.body))
        and any(ITERABLE in _scan(t).named for t in files.values())
    ):
        return "O2: a region that delegates, in a program that may make a generator delegate to an awaitable"
    top = next(t for t in ytree.body if t.lineno <= st.caller.lineno <= t.end_lineno)
    if (why := _defined_before(ytree, ext, top)) is not None:
        return why
    slots = _slots(st)
    if isinstance(slots, str):
        return slots
    binds = _binds(st, slots)
    if binds and (why := _sentinel_made_once(ytree, top, binds, extracted, x, reached, context)) is not None:
        return why
    # the readings of the call site: the jump after its tests is its own or the caller's (tail), and the extracted
    # function's last return is where the fragment falls through or a statement of the fragment (final)
    tests = _tests(st, slots, _width(binds))
    rest = st.block[st.i + 1 + _width(binds) + len(tests) :]
    tails = [True, False] if rest and _jump(rest[0], slots) and not isinstance(st.stmt, ast.Return) else [False]
    body = ext.body[1:] if isinstance(ext.body[0], ast.Global) else ext.body
    falls_at_end = body and isinstance(body[-1], ast.Return) and not isinstance(st.stmt, ast.Return)
    finals = ["fall", "stmt"] if falls_at_end else ["stmt"]
    first = None
    for k, (tail, final) in enumerate(itertools.product(tails, finals)):
        if k:  # a reading changes the tree it is checked on: each one after the first reads y afresh
            ytree = ast.parse(y)
            ext, st = _top(ytree, extracted), _CallSite(ytree, extracted)
        why = _attempt(x, y, path, ytree, ext, st, slots, tail, final)
        if why is None:
            return None
        first = first or why
    return first


def _attempt(
    x: str,
    y: str,
    path: str,
    ytree: ast.Module,
    ext: ast.FunctionDef,
    st: _CallSite,
    slots: list[str],
    tail: bool,
    final: str,
) -> str | None:
    """One reading of the call site st of ytree, y's tree (tail: the jump after its tests is its own; final: the
    extracted function's last return is where the fragment falls through, or a statement of the fragment), checked
    in full: each condition in turn, the first refusal the answer. The tree is changed."""
    r = _reading(ytree, ext, st, slots, tail)
    if isinstance(r, str):
        return r
    ext_idents = set(_idents(ext))
    if (why := _fragment_moves(r, ext_idents) or _temporaries_at_site(r, ext_idents)) is not None:
        return why
    c = _compiled(r, y, path)
    if isinstance(c, str):
        return c
    if (why := _unobservable_call(r, c)) is not None:
        return why
    falls = _falls_off_end(r, path)
    exits = _exits(r, falls)
    if isinstance(exits, str):
        return exits
    return _single_change(r, exits, x, final, falls) or _complete_interface(r, c, exits, falls, y, path)


def _reading(ytree: ast.Module, ext: ast.FunctionDef, st: _CallSite, slots: list[str], tail: bool) -> _Reading | str:
    """The reading of call site st in which the jump after its tests is its own (tail) or not; else why the call, the
    extracted function's first statements and the call site's jumps are not those of an extraction (C2 for the
    arguments and the sentinel, C1 for the slots)."""
    params = [p.arg for p in ext.args.args]
    call = st.call
    if call.keywords or not all(isinstance(e, ast.Name) for e in call.args) or [e.id for e in call.args] != params:
        return "O2: the arguments are not the parameters' names"
    glob = ext.body[0].names if isinstance(ext.body[0], ast.Global) else []
    body = ext.body[1:] if glob else list(ext.body)
    returning = isinstance(st.stmt, ast.Return)
    binds = _binds(st, slots)
    opt = {t: o for t, o, _, _ in binds}
    tests = _tests(st, slots, _width(binds))
    after = st.block[st.i + 1 :]
    tail_jump = after[_width(binds) + len(tests) :][:1] if tail else []
    site_stmts = [st.stmt, *after[: _width(binds)], *(s for _, s in tests), *tail_jump]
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
    if tail:
        default = site_stmts[-1]
    elif returning:
        default = st.stmt
    else:
        default = None
    action = {c: s.body[0] for c, s in tests}
    exit_slot = slots[0] if tests else None
    value_slots = {j.value.id for j in (*action.values(), *tail_jump) if isinstance(j, ast.Return)}
    temps = value_slots | ({exit_slot} if tests else set()) | opt.keys()
    if len(value_slots) > 1 or exit_slot in value_slots or (value_slots | {exit_slot}) & opt.keys():
        return "O1: the site's jumps return different slots"
    if len(set(opt.values())) != len(opt) or set(opt.values()) & {*slots, *params}:
        return "O1: an optional out is bound twice, a slot or a parameter"
    return _Reading(
        tree=ytree,
        ext=ext,
        site=st,
        params=params,
        glob=glob,
        body=body,
        binds=binds,
        opt=opt,
        tests=tests,
        stmts=site_stmts,
        default=default,
        action=action,
        exit_slot=exit_slot,
        temps=temps,
        outs=[s for s in slots if s not in temps],
        vslot=RESULT if returning else next(iter(value_slots), None),
        slots=[RESULT] if returning else slots,
        span=_Span(*_span(site_stmts[0]).start, *_span(site_stmts[-1]).end),
        above=st.above(),
    )


def _fragment_moves(r: _Reading, ext_idents: set[str]) -> str | None:
    """C2, what a fragment in a frame of its own may hold: no await or scope declaration; a yield if and only if the
    call site delegates to the extracted function, and then where no handler meets an exception on its way out; no
    zero-argument super and no class-private name (ext_idents: the identifiers of the extracted function)."""
    st, caller = r.site, r.site.caller
    own = _own(r.body)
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
    if any(i in ("super", "__class__") or (i.startswith("__") and not i.endswith("__")) for i in ext_idents):
        return "O2: super, __class__ or a class-private name in the region"
    return None


def _named(roots: list[ast.AST], names: set[str]) -> int:
    """How many times the trees `roots` name one of `names`."""
    return sum(isinstance(n, ast.Name) and n.id in names for root in roots for n in ast.walk(root))


def _temporaries_at_site(r: _Reading, ext_idents: set[str]) -> str | None:
    """C1, the temporaries: the call site alone names them, so with the call site inlined back they are gone."""
    caller = r.site.caller
    if r.temps & ext_idents:
        return "O1: a site temporary occurs in the helper"
    if _named(r.stmts, r.temps) != _named([caller], r.temps) or r.temps & _parameters(caller):
        return "O1: a site temporary occurs outside the site"
    return None


def _compiled(r: _Reading, y: str, path: str) -> _Compiled | str:
    """The compiler's facts on y (_Compiled); else that it gives none of the extracted function or of the caller."""
    caller = r.site.caller
    mod = symtable.symtable(y, path, "exec")
    ext_table, caller_table = _table(mod, r.ext), _table(mod, caller)
    whole = compile(_facts(y), path, "exec")
    codes, frees = _codes(whole), _frees(whole)
    ext_code, caller_code = codes.get((r.ext.name, _line(r.ext))), codes.get((caller.name, _line(caller)))
    if ext_table is None or caller_table is None or ext_code is None or caller_code is None:
        return "O2: no symbol table or code object"
    return _Compiled(mod, ext_table, caller_table, codes, frees, ext_code, caller_code)


def _unobservable_call(r: _Reading, c: _Compiled) -> str | None:
    """C4, the function and the fragment: the function (the caller's code and the extracted function's) reads its
    own locals, or the fragment names a frame above it."""
    reads = {
        i.argval
        for co in (c.caller_code, c.ext_code)
        for k in _all_codes(co)
        for i in dis.get_instructions(k)
        if i.opname in ("LOAD_GLOBAL", *SCOPED)
    } & (OWN | BARE)
    function_nodes = [n for d in (r.site.caller, r.ext) for n in ast.walk(d)]
    given = {
        id(n.func)
        for n in function_nodes
        if isinstance(n, ast.Call) and n.args and not isinstance(n.args[0], ast.Starred)
    }
    names = _names(list(ast.walk(r.tree)))
    if (
        reads & OWN
        or any(isinstance(n, ast.Name) and n.id in reads and id(n) not in given for n in function_nodes)
        or reads_own(function_nodes, names)
    ):
        return "channel: the unit reads its own locals (locals, eval, exec, vars or dir without a first argument)"
    if levels(list(ast.walk(r.ext)), names):
        return "channel: the region names a frame above it (stacklevel)"
    return None


def _falls_off_end(r: _Reading, path: str) -> bool:
    """The extracted function may fall off its end: the compiler keeps a statement put after the fragment."""
    probe = ast.Module(
        [ast.FunctionDef("p", r.ext.args, [*r.body, ast.Expr(ast.Name(SENTINEL, ast.Load()))], [], None, None, [])], []
    )
    ast.fix_missing_locations(probe)
    return any(
        i.argval == SENTINEL for c in _codes(compile(probe, path, "exec")).values() for i in dis.get_instructions(c)
    )


def _exits(r: _Reading, falls: bool) -> list[_Exit] | str:
    """The exits of the extracted function, one per return; else why one does not fill the call site's slots (C1) or
    returns an out otherwise than by name (C2)."""
    slots, outs = r.slots, r.outs
    if falls and (r.tests or len(slots) > 1 or r.opt):
        return "O2: the helper may fall through without filling the site's slots"
    exits = []
    for ret, loop, fin in _returns(r.body):
        v = ret.value
        if not slots:
            vals = {} if _none(v) else None
        elif len(slots) == 1:
            vals = {slots[0]: v if v is not None else ast.Constant(None)}
        else:
            filled = isinstance(v, ast.Tuple) and len(v.elts) == len(slots)
            vals = dict(zip(slots, v.elts, strict=True)) if filled else None
        if vals is None:
            return "O1: a return of the helper does not fill the site's slots"
        e = vals.get(r.exit_slot)
        if r.tests and not (isinstance(e, ast.Constant) and type(e.value) is int):
            return "O1: a class index is not an integer literal"
        for o in outs:
            if not ((isinstance(vals[o], ast.Name) and vals[o].id == o) or _none(vals[o])):
                return f"O2: out {o} is returned as neither itself nor None"
            if isinstance(vals[o], ast.Name) and o in fin:
                return f"O2: out {o} is returned under a finally that mentions it"
        for t, o in r.opt.items():
            if not (isinstance(vals[t], ast.Name) and vals[t].id == o) or o in fin:
                return f"O2: optional out {o} is not returned by name, or under a finally that mentions it"
        seen = False  # the value is evaluated before the names beside it are read
        for s in reversed(slots):
            if seen and not isinstance(vals[s], ast.Constant):
                return "O2: a name is read before the returned value is evaluated"
            seen = seen or not isinstance(vals[s], ast.Name | ast.Constant)
        exits.append(_Exit(e.value if r.tests else None, vals, ret, loop))
    return exits


def _issued(r: _Reading, goes: dict[str, tuple], cls: int | None, value: ast.expr | None) -> tuple[str, tuple]:
    """The jump the call site issues for exit class cls: its kind and continuation (goes: _CallSite.goes)."""
    j = r.action.get(cls, r.default)
    kind = "fall" if j is None else KIND[type(j)]
    return kind, goes[kind] if kind != "ret" or _none(value) else ("own", "value")


def _single_change(r: _Reading, exits: list[_Exit], x: str, final: str, falls: bool) -> str | None:
    """C1: the extracted function inlined back at its call site is x's tree, each exit facing a jump of x of the
    same continuation (final "fall": the last return stands for the fragment falling through to the statement after
    it). The tree of the reading is changed: it becomes x's."""
    st, vslot = r.site, r.vslot
    goes = st.goes(r.stmts[-1])
    for k, e in enumerate(exits):
        e.ret.tag, e.ret.k = "exit", k
    inlined = list(r.body)
    fell = inlined.pop().k if final == "fall" else None
    st.block[st.i : st.i + len(r.stmts)] = inlined
    r.tree.body.remove(r.ext)
    if r.opt:
        r.tree.body.remove(_sentinel(r.tree, r.binds[0][2])[0])
    pairs: list[tuple[ast.AST, object]] = []
    if not _same(r.tree, ast.parse(x), pairs):
        return "O1: the helper inlined back is not x"
    faced = {a.k: b for a, b in pairs}
    for k, e in enumerate(exits):
        kind, to = _issued(r, goes, e.cls, e.vals.get(vslot))
        src, b = ("fall", None) if k == fell else (KIND[type(faced[k])], faced[k])
        if src in ("cont", "brk") and e.loop:
            return "O1: a jump of a loop inside the region faces a return of the helper"
        if src == kind == "ret":  # the value x returns is the value the call site returns
            if not _same(e.vals[vslot], b.value if b.value is not None else ast.Constant(None), []):
                return "O1: the site returns another value than x"
            continue
        if vslot is not None and not isinstance(e.vals[vslot], ast.Constant):
            return "O1: a value is evaluated where x returns none"
        if (goes[src] if src != "ret" or _none(b.value) else ("own", "x")) != to:
            return f"O1: x leaves by {src}, the site by {kind}, to different continuations"
    # the implicit `return None` of the extracted function
    if falls and _issued(r, goes, None, None)[1] != goes["fall"]:
        return "O1: the helper falls through where the site does not"
    return None


def _complete_interface(r: _Reading, c: _Compiled, exits: list[_Exit], falls: bool, y: str, path: str) -> str | None:
    """C2 by the compiler's facts, each sub-condition in turn: scopes, definite binding, optional outs, cells,
    liveness."""
    cl = {s.get_name(): s for s in c.caller_table.get_symbols()}
    why = _scopes(r, c, cl) or _definitely_bound(r, c, y, path) or _optional_outs_bound_first(r, c, y, path)
    if why is not None:
        return why
    w = _writes(r, c, cl)
    why = _variables_kept(c, w) or _cells(r, c, w, y, path)
    if why is not None or not w.written:
        return why
    return _dead_after(r, exits, falls, w.written, y, path)


def _scopes(r: _Reading, c: _Compiled, cl: dict[str, symtable.Symbol]) -> str | None:
    """C2, scopes (cl: the caller's symbols by name): no name is of another scope class in the extracted function
    than in the caller, and the extracted function has no free variable."""
    around = {
        s.get_name()
        for g in r.above[1:]
        if isinstance(g, FUNCS) and (tg := _table(c.mod, g)) is not None
        for s in tg.get_symbols()
        if s.is_local()
    }
    for d in (c.ext_table, *_nested(c.ext_table)):
        for s in d.get_symbols():
            held = cl.get(s.get_name())
            if d is not c.ext_table and s.is_global() and held is not None and (held.is_local() or held.is_free()):
                return f"O2: caller local {s.get_name()} is global in a scope nested in the helper"
            if s.is_global() and not s.is_declared_global() and held is None and s.get_name() in around:
                return f"O2: {s.get_name()}, a local of a function around the caller, is global in the helper"
    for s in c.ext_table.get_symbols():
        n, held = s.get_name(), cl.get(s.get_name())
        if s.is_free() or (held is not None and held.is_free() and not s.is_parameter()):
            return f"O2: free variable {n}"
        if held is None or held.is_free():
            continue
        if held.is_local() and not s.is_local():
            return f"O2: caller local {n} is global in the helper"
        if not held.is_local() and s.is_local():
            return f"O2: caller global {n} is local in the helper"
    if set(r.glob) - {n for n, held in cl.items() if held.is_declared_global()}:
        return "O2: the helper declares a global the caller does not"
    if not all(o in cl and cl[o].is_local() for o in (*r.outs, *r.opt.values(), *r.temps)):
        return "O2: a slot is not a local of the caller"
    return None


def _checked(co: types.CodeType) -> bool:
    """A read of a local in co may be unbound: the compiler checks it."""
    return any(i.opname == "LOAD_FAST_CHECK" for i in dis.get_instructions(co))


def _definitely_bound(r: _Reading, c: _Compiled, y: str, path: str) -> str | None:
    """C2, definite binding: no read in the extracted function, and no read of an argument at the call, may be
    unbound (LOAD_FAST_CHECK)."""
    if c.ext_code.co_freevars:
        return "O2: free variable in the helper"
    if _checked(c.ext_code):
        return "O2: a helper local may be unbound at a read"
    if any(
        i.opname == "LOAD_FAST_CHECK" and i.argval in r.params and _within(_at(i), r.span)
        for i in dis.get_instructions(c.caller_code)
    ):
        return "O2: an argument may be unbound at the call"
    # a local of the extracted function that a scope nested in it captures: the same reads, as a plain local
    if c.ext_code.co_cellvars:
        t = _facts(y)
        _Plain(set(c.ext_code.co_cellvars), c.frees).generic_visit(_top(t, r.ext.name))
        if _checked(_codes(compile(ast.fix_missing_locations(t), path, "exec"))[(r.ext.name, _line(r.ext))]):
            return "O2: a helper local a nested scope captures may be unbound at a read, or where that scope is made"
    return None


def _optional_outs_bound_first(r: _Reading, c: _Compiled, y: str, path: str) -> str | None:
    """C2, optional outs: the fragment reads an optional out only after binding it. The extracted function without
    the sentinel's statement, its returns not reading the out, has no unchecked read; nothing else may hold the
    sentinel."""
    if not r.opt:
        return None
    if set(r.opt.values()) & set(c.ext_code.co_cellvars):
        return "O2: a scope nested in the helper captures an optional out"
    t = _facts(y)
    stripped = _top(t, r.ext.name)
    del stripped.body[bool(r.glob)]
    for ret, _, _ in _returns(stripped.body):
        for k, s in enumerate(r.slots):
            if s in r.opt and len(r.slots) == 1:
                ret.value = ast.copy_location(ast.Constant(None), ret.value)
            elif s in r.opt:
                ret.value.elts[k] = ast.copy_location(ast.Constant(None), ret.value.elts[k])
    if _checked(_codes(compile(t, path, "exec"))[(r.ext.name, _line(r.ext))]):
        return "O2: the region may read an optional out before binding it"
    return None


def _writes(r: _Reading, c: _Compiled, cl: dict[str, symtable.Symbol]) -> _Writes:
    """What the extracted function binds (cl: the caller's symbols by name). A name it binds only as the iteration
    variable of comprehensions, each of which keeps it as its own (CLEARS), is not written by the fragment."""
    local = {n for n, held in cl.items() if held.is_local()}
    bound = {
        s.get_name() for s in c.ext_table.get_symbols() if s.is_local() and (s.is_assigned() or not s.is_parameter())
    }
    shared = {s.get_name() for d in _nested(c.ext_table) for s in d.get_symbols() if s.is_free() and s.is_assigned()}
    stores: dict[str, list[_Span]] = {}
    kept: dict[str, list[_Span]] = {}  # per name, the spans of the comprehensions that keep it as their own
    for i in dis.get_instructions(c.ext_code):
        if i.opname in STORES or i.opname == CLEARS:
            (kept if i.opname == CLEARS else stores).setdefault(i.argval, []).append(_at(i))
    apart = {n for n, ps in stores.items() if all(any(_within(p, q) for q in kept.get(n, ())) for p in ps)} - shared
    binds = bound | shared | stores.keys()
    return _Writes(
        binds=binds,
        stores=stores,
        local=local,
        gone=(binds - apart) - cl.keys(),
        written=sorted((binds - apart) & local | set(r.outs) | set(r.opt.values())),
    )


def _variables_kept(c: _Compiled, w: _Writes) -> str | None:
    """C2, scopes nested in the caller: a variable the extracted function binds was the caller's in x. A scope of
    the caller outside the fragment that reads it from around itself read that variable (a cell of the caller in x;
    in y the caller names it no more, and the scope reads a global or a variable further out); a scope made in the
    fragment that declares it nonlocal writes the extracted function's variable where in x it wrote the caller's,
    which the caller still reads."""
    if lost := _reached_in(c.caller_table, w.gone, _from_around):
        return f"O2: a scope of the caller outside the region reads {min(lost)}, which the helper binds"
    own = {s.get_name() for s in c.ext_table.get_symbols() if s.is_local()}
    if held := _reached_in(c.ext_table, own & w.local, symtable.Symbol.is_nonlocal):
        return f"O2: a scope made in the region declares {min(held)} nonlocal, a local of the caller"
    return None


def _cells(r: _Reading, c: _Compiled, w: _Writes, y: str, path: str) -> str | None:
    """C2, cells: a cell of the caller passes by value only when nothing can write it while the fragment runs, and
    no closure made in the fragment captures a local that x's one cell would have shared with a later store."""
    params, written = set(r.params), set(w.written)
    cells, frees = set(c.caller_code.co_cellvars), set(c.caller_code.co_freevars)
    ext_cells = set(c.ext_code.co_cellvars)
    byvalue = (params & cells) - written
    fixed = params & frees
    if ((params | written) & (cells | frees)) - byvalue - fixed:
        return "O2: a cell shared with a closure outside the region"
    for v in sorted(fixed):
        if v in w.binds or any(
            s.get_name() == v and s.is_nonlocal() for d in _nested(c.ext_table) for s in d.get_symbols()
        ):
            return f"O2: the region or a scope nested in it binds {v}, a variable of a function around the caller"
        if (why := _fixed(r, c, y, path, v)) is not None:
            return why
    if byvalue and (why := _bound_at_call(r, c, byvalue, y, path)) is not None:
        return why
    loops = [_span(n) for n in r.site.holders() if isinstance(n, LOOPS)]
    late = set()  # the names the caller stores after the call site or in a loop around it
    for i in dis.get_instructions(c.caller_code):
        if i.opname in STORES:
            p = _at(i)
            if (
                p.lineno is not None
                and not _within(p, r.span)
                and (p.start >= r.span.end or any(_within(p, q) for q in loops))
            ):
                late.add(i.argval)
    if late & ext_cells & w.local:
        return "O2: a closure made in the region captures a local the caller stores after it or in a loop around it"
    # read from the extracted function alone: the caller may name the local no more
    if loops and w.stores.keys() & ext_cells:
        return (
            "O2: a closure made in the region captures a local the region stores, and the region runs again (its "
            "site stands in a loop of its caller)"
        )
    return None


def _bound_at_call(r: _Reading, c: _Compiled, byvalue: set[str], y: str, path: str) -> str | None:
    """C2, cells: a local a closure of the caller captures passes by value (byvalue) when no nested scope writes it
    and it is bound at the call. This is read from a compilation of the caller whose nested scopes name it otherwise:
    it is then a plain local, and its load at the call site says so."""
    if any(
        s.get_name() in byvalue and s.is_free() and s.is_assigned()
        for d in _nested(c.caller_table)
        for s in d.get_symbols()
    ):
        return "O2: a closure may write a captured local the region reads"
    t = _facts(y)
    fn = _def_at(t, r.site.caller)
    _Plain(byvalue, c.frees).generic_visit(fn)
    read: dict[str, set[str]] = {}
    code = _codes(compile(ast.fix_missing_locations(t), path, "exec"))[(fn.name, _line(fn))]
    for i in dis.get_instructions(code):
        if i.argval in byvalue and _within(_at(i), r.span):
            read.setdefault(i.argval, set()).add(i.opname)
    if any(read.get(p) != {"LOAD_FAST"} for p in byvalue):
        return "O2: a captured argument may be unbound at the call"
    return None


def _name(w: str, ctx: ast.expr_context, where: ast.AST) -> ast.Name:
    """The name w, placed at `where`."""
    return ast.copy_location(ast.Name(w, ctx), where)


def _delete(ws: set[str] | list[str], where: ast.AST) -> ast.Delete:
    """`del` of the names ws, placed at `where`."""
    return ast.copy_location(ast.Delete([_name(w, ast.Del(), where) for w in sorted(ws)]), where)


def _reads_of(t: ast.Module, fn: ast.AST, r: _Reading, written: list[str], path: str) -> collections.Counter:
    """The reads of `written` by fn, the caller in t (y's tree with a probe's statements), outside the call site and
    as the call's arguments, counted by (opcode, name, position)."""
    passed = {_span(a) for a in r.site.call.args}
    out: collections.Counter = collections.Counter()
    for i in dis.get_instructions(_codes(compile(t, path, "exec"))[(fn.name, _line(fn))]):
        if i.opname.startswith("LOAD_FAST") and i.argval in written:
            p = _at(i)
            if not _within(p, r.span) or p in passed:
                out[(i.opname, i.argval, p)] += 1
    return out


def _dead_after(r: _Reading, exits: list[_Exit], falls: bool, written: list[str], y: str, path: str) -> str | None:
    """C2, liveness after the fragment on every exit, by the del probe: nothing the fragment writes is read after
    it, on a normal or an exceptional exit, except what the extracted function returns by name. The caller's reads of
    `written` are taken twice, with every name of `written` bound at its entry and every optional out bound by the
    call site: as y has them, and with `written` deleted before the call (its arguments read first) and, per exit
    class, the outs it returns as None deleted after it. No read may differ."""
    # per exit class of the call site: the outs some exit returns as None
    dead: dict[int | None, set[str]] = {}
    for e in exits:
        dead.setdefault(e.cls if e.cls in r.action else None, set()).update(o for o in r.outs if _none(e.vals[o]))
    if falls:
        dead.setdefault(None, set()).update(r.outs)
    t = _facts(y)
    s = _CallSite(t, r.ext.name)
    # the optional binds end at the call site's `del`, which _facts leaves last of the statements it puts in its
    # place
    wide = next(k for k, n in enumerate(s.block[s.i + 1 :], 1) if isinstance(n, ast.Delete)) if r.binds else 0
    ts = _tests(s, r.slots, wide)[: len(r.tests)]
    for k in range(len(r.binds)):
        s.block[s.i + 1 + k] = s.block[s.i + 1 + k].body[0]
    fn = s.caller
    head, made = fn.body[0], _parameters(fn)
    fn.body[0:0] = [
        ast.copy_location(ast.Assign([_name(w, ast.Store(), head)], ast.copy_location(ast.Constant(None), head)), head)
        for w in written
        if w not in made
    ]
    base = _reads_of(t, fn, r, written, path)
    if any(opname == "LOAD_FAST_CHECK" for opname, _, _ in base):
        return "O2: a local the region writes is deleted elsewhere in the caller"
    # the probe, on the same tree: the caller's body may have grown before the call site
    for cls, test in ts:
        if dead.get(cls):
            test.body.insert(0, _delete(dead[cls], s.stmt))
    i = s.block.index(s.stmt)
    if dead.get(None):
        s.block.insert(i + wide + len(ts) + 1, _delete(dead[None], s.stmt))
    packed = ast.copy_location(ast.Tuple(s.call.args, ast.Load()), s.stmt)
    pack = ast.copy_location(ast.Assign([_name(PACK, ast.Store(), s.stmt)], packed), s.stmt)
    s.call.args = [ast.copy_location(ast.Starred(_name(PACK, ast.Load(), s.stmt), ast.Load()), s.stmt)]
    s.block[i:i] = [pack, _delete(written, s.stmt)]
    if _reads_of(t, fn, r, written, path) != base:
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


def _chained(ifs: list[ast.stmt]) -> ast.If | str:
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


def _among(qs: list[ast.pattern], s: str) -> list[ast.expr]:
    """`s in (v, ...)` where every pattern of qs is a str or int literal, no test where one is not."""
    if not all(
        isinstance(q, ast.MatchValue) and isinstance(q.value, ast.Constant) and type(q.value.value) in (str, int)
        for q in qs
    ):
        return []
    return [ast.Compare(ast.Name(s, ast.Load()), [ast.In()], [ast.Tuple([q.value for q in qs], ast.Load())])]


def _reads(p: ast.pattern, s: str) -> list[ast.expr]:
    """The tests of a name s that `case p` is, by the language's rules (PEP 634), each exactly: a value pattern is
    `s == v`, a singleton pattern `s is c`, an or-pattern of such the `or` of their tests in order. Where every value
    is a str or int literal it is also `s in (v, ...)`: a tuple asks each item in order `item is s or item == s`, and
    for these two types an identical item is equal with no call, and `item == s` runs what `s == item` runs (the
    literal's own comparison answers only for its own type, and a subclass of it is asked first on either side). No
    test for any other pattern (a wildcard, a capture, a sequence, a mapping, a class: they bind, or test more)."""
    if isinstance(p, ast.MatchValue):
        return [ast.Compare(ast.Name(s, ast.Load()), [ast.Eq()], [p.value]), *_among([p], s)]
    if isinstance(p, ast.MatchSingleton):
        return [ast.Compare(ast.Name(s, ast.Load()), [ast.Is()], [ast.Constant(p.value)])]
    if isinstance(p, ast.MatchOr) and all(isinstance(q, ast.MatchValue | ast.MatchSingleton) for q in p.patterns):
        return [ast.BoolOp(ast.Or(), [_reads(q, s)[0] for q in p.patterns]), *_among(p.patterns, s)]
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


def _split(xs: list, ys: list) -> str | None:
    """y's sequence of `if` statements as one chain is x's statement."""
    if len(xs) != 1 or len(ys) < 2:
        return "N1: the delta is not one statement of x for several of y"
    if isinstance(chain := _chained(ys), str):
        return chain
    return None if _same(chain, xs[0], []) else "N1: y's run as one chain is not x's statement"


def _all_of(vs: list[ast.expr]) -> ast.expr:
    """The conjunction of the operands vs."""
    return vs[0] if len(vs) == 1 else ast.BoolOp(ast.And(), vs)


def _conjunction(a: ast.AST | None, b: ast.AST | None) -> str | None:
    """y's `if a and b` (b), split at one of its `and`s into an `if` holding only an `if`, neither with an else, is
    x's (a)."""
    if not (isinstance(b, ast.If) and isinstance(b.test, ast.BoolOp) and isinstance(b.test.op, ast.And)):
        return "N1: y's delta is not an if on a conjunction"
    vs = b.test.values
    if any(_same(ast.If(_all_of(vs[:j]), [ast.If(_all_of(vs[j:]), b.body, [])], []), a, []) for j in range(1, len(vs))):
        return None
    return "N1: no split of y's conjunction into an if holding only an if is x"


def _is_not_none(t: ast.expr) -> bool:
    """t is a test `e is not None`."""
    return (
        isinstance(t, ast.Compare) and len(t.ops) == 1 and isinstance(t.ops[0], ast.IsNot) and _none(t.comparators[0])
    )


def _is_none(t: ast.Compare) -> ast.Compare:
    """`e is None` for the test t on e."""
    return ast.Compare(t.left, [ast.Is()], t.comparators)


def _swap(a: ast.AST | None, b: ast.AST | None) -> str | None:
    """y's `o if e is not None else v` (b) as `v if e is None else o` is x's (a)."""
    if not (isinstance(b, ast.IfExp) and _is_not_none(b.test)):
        return "N1: y's delta is not a conditional expression on `is not None`"
    if _same(ast.IfExp(_is_none(b.test), b.orelse, b.body), a, []):
        return None
    return "N1: y's arms swapped back under `is None` are not x"


def _default(a: ast.AST | None, b: ast.AST | None, x: str, path: str, fn: ast.AST) -> str | None:
    """y's `s = s if s is not None else d` (b) as `if s is None: s = d` is x's (a); s is a plain local of fn."""
    if not (
        isinstance(b, ast.Assign)
        and len(b.targets) == 1
        and isinstance(t := b.targets[0], ast.Name)
        and isinstance(e := b.value, ast.IfExp)
        and _is_not_none(e.test)
        and all(isinstance(n, ast.Name) and n.id == t.id for n in (e.test.left, e.body))
    ):
        return "N1: y's delta is not `s = s if s is not None else d`"
    if not _same(ast.If(_is_none(e.test), [ast.Assign(b.targets, e.orelse)], []), a, []):
        return "N1: `if s is None: s = d` is not x"
    return None if _plain(x, path, fn, t.id) else "N2: the target is not a plain local of its function"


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
    # the one node of x and the one of y that differ, where there is one of each
    a, b = (xs[0], ys[0]) if len(xs) == len(ys) == 1 else (None, None)
    if rule == "ladder":
        return _ladder(xs, ys, x, path, fn)
    if rule == "split":
        return _split(xs, ys)
    if rule == "conjunction":
        return _conjunction(a, b)
    if rule == "swap":
        return _swap(a, b)
    if rule == "default":
        return _default(a, b, x, path, fn)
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


def check(x: dict[str, str], y: dict[str, str], transformation: _Transformation, context: dict[str, str]) -> str | None:
    """None when y behaves as x does by `transformation` (module docstring: C1 to C4 for an Extract Function
    refactoring, the inverse transformation and the rule's equivalence condition for a local syntax transformation)
    beside the program's unchanged files `context` (assumption A2); else the reason it is refused."""
    if x.keys() != y.keys() or any(x[f] != y[f] for f in x if f != transformation.path):
        return "O1: a file other than the move's changed"
    path = transformation.path
    try:
        for t in x.values():  # every file of x is a program of this interpreter (SyntaxError when not)
            _scan(t)
        if (why := _observers(x)) is not None:
            return f"channel: {why}"
        if transformation.kind == "notation":
            return _syntax(x[path], y[path], path, transformation.unit, transformation.rule)
        if transformation.kind != "outline":
            return "unknown move kind"
        if any(transformation.helper in _vocabulary(t) for t in context.values()):
            return "O3: the helper's name is not fresh"
        return _extraction(x[path], y[path], path, transformation.helper, x, context)
    except SyntaxError as e:
        return f"O1: {e.msg}"
