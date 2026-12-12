"""Mutation testing of the validator, and the hand-written transformations it must decide.

Mutants (mutants): for an Extract Function refactoring the validator accepted (before -> after), `after` is changed
at the extracted function or at its call site while `before` is kept; validator.check must then refuse. The operators:
  drop_in         a parameter dropped with its argument
  swap_args       two arguments swapped
  drop_out        a returned variable dropped from the call site's targets and from every return
  none_out        a returned variable replaced by None at one return (EQUIVALENT: accepted where the code after the
                  call never reads the variable on that exit, and then no survivor)
  drop_stmt       a statement of the extracted function dropped
  swap_jump       a jump after the call (continue, break, return) changed to another kind
  drop_jump       the jump after the call, or one of the tests that select it, dropped
  swap_class      the exit index of a return changed to another exit's
  late_def        the extracted function defined after its caller
  arm_test, drop_else, drop_arm, swap_arms
                  on every `if` with an `elif` or an `else` of the extracted function, and on the one whose `else:`
                  holds the call site: a test negated, the last `else` body lost, the arm after the first dropped,
                  the first two arms swapped
  undelegate, delegate
                  a delegation `yield from f(...)` made a plain call, a plain call made a delegation
  unyield         the first yield of an extracted generator replaced by its operand
  bind_always, drop_bind, flip_bind, none_opt, keep_temp
                  at a call site with a variable the fragment binds on some paths only: the variable bound whatever
                  is returned, its binding dropped, its test inverted, its value replaced by None at a return, the
                  `del` of the call site's temporaries dropped
  drop_init, late_sentinel, plain_sentinel, call_sentinel
                  the sentinel that stands for "left unbound": its use in the extracted function dropped, the
                  sentinel defined after the program, made None, or built by a call of `object` (a name the program
                  may have rebound).
A mutant the validator accepts is a survivor.

Seeded pairs (seeded; seeds/extraction_pairs.py): a program before and after one extraction, written by hand. Each
unsound pair prints different text before and after, and the validator must refuse it; each has a twin without the
hazard that prints the same text, which the validator must accept, so the refusal is the hazard's."""

import ast
import dataclasses
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path

import extraction_pairs
from snapshots import NONE, Files

from reval.core import refactor, validator
from reval.core.refactor import Transformation

EQUIVALENT = "none_out"  # the operator whose mutants may behave as the original: accepted ones are no survivors
Site = validator._CallSite
Edit = Callable[[ast.Module, ast.FunctionDef, Site], None]  # changes the tree, given the extracted def and its call


@dataclasses.dataclass(frozen=True, slots=True)
class Step:
    """One accepted step of the complexity extraction stage."""

    before: Files
    after: Files
    transformation: Transformation


@dataclasses.dataclass(frozen=True, slots=True)
class Mutant:
    operator: str
    text: str  # the file after the transformation, mutated


@dataclasses.dataclass(frozen=True, slots=True)
class Run:
    status: int  # the exit status
    output: str  # the standard output


def printed(text: str) -> Run:
    """What a program does, run as a script."""
    with tempfile.TemporaryDirectory() as d:
        (Path(d) / "m.py").write_text(text)
        r = subprocess.run([sys.executable, "m.py"], cwd=d, capture_output=True, text=True)
    return Run(r.returncode, r.stdout)


def seeded() -> tuple[list[str], str]:
    """(the names of the seeded pairs decided otherwise than stated, a log of one line per pair)."""
    wrong, log = [], ""
    for pair in extraction_pairs.PAIRS:
        m = Transformation("outline", "m.py", pair.function, pair.lines, helper=pair.extracted)
        refusal = validator.check({"m.py": pair.before}, {"m.py": pair.after}, m, {})
        differ = printed(pair.before) != printed(pair.after)
        a4 = validator.namespace_readers({"m.py": pair.before})
        log += (
            f"seeded: {pair.name}: outputs {'differ' if differ else 'equal'}; "
            f"{'refused: ' + refusal if refusal else 'accepted'}"
            + f"; under assumption A4: {', '.join(a4)}" * bool(a4)
            + "\n"
        )
        if differ != pair.refused or (refusal is not None) != pair.refused:
            wrong.append(pair.name)
    return wrong, log


def chain(files: Files, threshold: int) -> list[Step]:
    """The accepted steps of the complexity extraction stage on files under threshold, pass after pass: in each pass the selected
    extractions are tried shortest first and each one the validator accepts is kept."""
    out = []
    while True:
        kept, cur = [], files
        for m in sorted(
            refactor._complexity_extractions(files, None, NONE, {}, threshold)[1], key=lambda m: m.lines[1] - m.lines[0]
        ):
            nxt = refactor.emit(files, [*kept, m], NONE, {}, threshold)
            if validator.check(cur, nxt, m, {}) is None:
                out.append(Step(cur, nxt, m))
                kept, cur = [*kept, m], nxt
        if not kept:
            return out
        files = cur


def mutants(text: str, extracted: str) -> list[Mutant]:
    """Every mutant of the extraction that made the function `extracted` of text."""
    out = []

    def mutate(op: str, edit: Edit) -> None:
        t = ast.parse(text)
        edit(t, validator._top(t, extracted), Site(t, extracted))
        out.append(Mutant(op, ast.unparse(ast.fix_missing_locations(t))))

    t0 = ast.parse(text)
    h0, s0 = validator._top(t0, extracted), Site(t0, extracted)
    slots = []
    if isinstance(s0.stmt, ast.Assign):
        tg = s0.stmt.targets[0]
        slots = [e.id for e in (tg.elts if isinstance(tg, ast.Tuple) else [tg])]
    binds = validator._binds(s0, slots)
    nb = validator._width(binds)
    tests = validator._tests(s0, slots, nb)
    after = s0.block[s0.i + 1 + nb + len(tests) :]
    tail = bool(after) and validator._jump(after[0], slots)
    body0 = h0.body[1:] if isinstance(h0.body[0], ast.Global) else h0.body
    rets = [r for r, _, _ in validator._returns(body0)]
    temps = (
        set(slots[: bool(tests)])
        | {b[0] for b in binds}
        | {j.value.id for j in [*(s.body[0] for _, s in tests), *after[:tail]] if isinstance(j, ast.Return)}
    )
    nin = len(h0.args.args)

    def own_returns(h: ast.FunctionDef) -> list[ast.Return]:
        return [r for r, _, _ in validator._returns(h.body)]

    def elts(r: ast.Return) -> list[ast.expr]:
        return r.value.elts if len(slots) > 1 else [r.value]

    for i in range(nin):

        def drop_in(t: ast.Module, h: ast.FunctionDef, s: Site, i: int = i) -> None:
            del h.args.args[i], s.call.args[i]

        mutate("drop_in", drop_in)
    for i in range(nin - 1):

        def swap_args(t: ast.Module, h: ast.FunctionDef, s: Site, i: int = i) -> None:
            a = s.call.args
            a[i], a[i + 1] = a[i + 1], a[i]

        mutate("swap_args", swap_args)
    for k, o in enumerate(slots):
        if o in temps:
            continue

        def drop_out(t: ast.Module, h: ast.FunctionDef, s: Site, k: int = k) -> None:
            for r in own_returns(h):
                if r.value is None:
                    continue
                if len(slots) == 1:
                    r.value = None
                else:
                    del r.value.elts[k]
                    if len(slots) == 2:
                        r.value = r.value.elts[0]
            if len(slots) == 1:
                s.block[s.i] = ast.Expr(s.stmt.value)
            else:
                del s.stmt.targets[0].elts[k]
                if len(slots) == 2:
                    s.stmt.targets[0] = s.stmt.targets[0].elts[0]

        mutate("drop_out", drop_out)
        for q, r0 in enumerate(rets):
            if r0.value is not None and isinstance(elts(r0)[k], ast.Name):

                def none_out(t: ast.Module, h: ast.FunctionDef, s: Site, k: int = k, q: int = q) -> None:
                    r = own_returns(h)[q]
                    if len(slots) == 1:
                        r.value = ast.Constant(None)
                    else:
                        r.value.elts[k] = ast.Constant(None)

                mutate("none_out", none_out)
    for i in range(len(h0.body)):
        if len(h0.body) > 1:

            def drop_stmt(t: ast.Module, h: ast.FunctionDef, s: Site, i: int = i) -> None:
                del h.body[i]

            mutate("drop_stmt", drop_stmt)
    jumps = [(c, s.body[0]) for c, s in tests] + [(None, j) for j in after[:tail]]
    for q, (_, j) in enumerate(jumps):
        for new in (ast.Continue, ast.Break, ast.Return):
            if not isinstance(j, new):

                def swap_jump(
                    t: ast.Module, h: ast.FunctionDef, s: Site, q: int = q, new: type[ast.stmt] = new
                ) -> None:
                    ts = validator._tests(s, slots, nb)
                    if q < len(ts):
                        ts[q][1].body[0] = new()
                    else:
                        s.block[s.i + 1 + nb + len(ts)] = new()

                mutate("swap_jump", swap_jump)

        def drop_jump(t: ast.Module, h: ast.FunctionDef, s: Site, q: int = q) -> None:
            del s.block[s.i + 1 + nb + q]

        mutate("drop_jump", drop_jump)
    classes = sorted({e.value for r in rets if tests for e in elts(r)[:1] if isinstance(e, ast.Constant)})
    for q, r0 in enumerate(rets):
        for c in classes if tests else []:
            if elts(r0)[0].value != c:

                def swap_class(t: ast.Module, h: ast.FunctionDef, s: Site, q: int = q, c: object = c) -> None:
                    r = own_returns(h)[q]
                    if len(slots) == 1:
                        r.value = ast.Constant(c)
                    else:
                        r.value.elts[0] = ast.Constant(c)

                mutate("swap_class", swap_class)

    # an `if` with an `elif` or an `else` of the extracted function, or the one whose `else:` holds the call site
    def chains(t: ast.Module, h: ast.FunctionDef, s: Site) -> list[ast.If]:
        own = [n for n in ast.walk(h) if isinstance(n, ast.If) and n.orelse]
        p, f, _ = s.up[id(s.stmt)]
        return own + [p] * (isinstance(p, ast.If) and f == "orelse")

    def arms(n: ast.If) -> list[ast.If]:
        """The arms of an if/elif chain, from its first `if`."""
        return [n, *(arms(n.orelse[0]) if len(n.orelse) == 1 and isinstance(n.orelse[0], ast.If) else [])]

    for q, n0 in enumerate(chains(t0, h0, s0)):

        def arm_test(t: ast.Module, h: ast.FunctionDef, s: Site, q: int = q) -> None:
            n = chains(t, h, s)[q]
            n.test = ast.UnaryOp(ast.Not(), n.test)

        mutate("arm_test", arm_test)

        a0 = arms(n0)
        if a0[-1].orelse:

            def drop_else(t: ast.Module, h: ast.FunctionDef, s: Site, q: int = q) -> None:
                arms(chains(t, h, s)[q])[-1].orelse = []

            mutate("drop_else", drop_else)
        if len(a0) > 1:

            def drop_arm(t: ast.Module, h: ast.FunctionDef, s: Site, q: int = q) -> None:
                n = chains(t, h, s)[q]
                n.orelse = n.orelse[0].orelse

            mutate("drop_arm", drop_arm)
            if ast.dump(a0[0].test) != ast.dump(a0[1].test) or [*map(ast.dump, a0[0].body)] != [
                *map(ast.dump, a0[1].body)
            ]:

                def swap_arms(t: ast.Module, h: ast.FunctionDef, s: Site, q: int = q) -> None:
                    a, b = arms(chains(t, h, s)[q])[:2]
                    a.test, a.body, b.test, b.body = b.test, b.body, a.test, a.body

                mutate("swap_arms", swap_arms)

    def late_def(t: ast.Module, h: ast.FunctionDef, s: Site) -> None:
        t.body.remove(h)
        t.body.append(h)

    mutate("late_def", late_def)

    def undelegate(t: ast.Module, h: ast.FunctionDef, s: Site) -> None:
        s.stmt.value = s.call

    def delegate(t: ast.Module, h: ast.FunctionDef, s: Site) -> None:
        s.stmt.value = ast.YieldFrom(s.call)

    if s0.delegated:

        def unyield(t: ast.Module, h: ast.FunctionDef, s: Site) -> None:
            y = next(n for n in ast.walk(h) if isinstance(n, ast.Yield | ast.YieldFrom))
            p, f, _ = s.up[id(y)]
            new = y.value if y.value is not None else ast.Constant(None)
            if isinstance(getattr(p, f), list):
                getattr(p, f)[getattr(p, f).index(y)] = new
            else:
                setattr(p, f, new)

        mutate("undelegate", undelegate)
        mutate("unyield", unyield)
    else:
        mutate("delegate", delegate)
    for k, (slot, _, _, _) in enumerate(binds):

        def bind_always(t: ast.Module, h: ast.FunctionDef, s: Site, k: int = k) -> None:
            s.block[s.i + 1 + k] = s.block[s.i + 1 + k].body[0]

        def drop_bind(t: ast.Module, h: ast.FunctionDef, s: Site, k: int = k) -> None:
            del s.block[s.i + 1 + k]

        def flip_bind(t: ast.Module, h: ast.FunctionDef, s: Site, k: int = k) -> None:
            s.block[s.i + 1 + k].test.ops[0] = ast.Is()

        mutate("bind_always", bind_always)
        mutate("drop_bind", drop_bind)
        mutate("flip_bind", flip_bind)
        for q in range(len(rets)):

            def none_opt(t: ast.Module, h: ast.FunctionDef, s: Site, q: int = q, slot: str = slot) -> None:
                r = own_returns(h)[q]
                if len(slots) == 1:
                    r.value = ast.Constant(None)
                else:
                    r.value.elts[slots.index(slot)] = ast.Constant(None)

            mutate("none_opt", none_opt)
    if binds:

        def keep_temp(t: ast.Module, h: ast.FunctionDef, s: Site) -> None:
            del s.block[s.i + len(binds) + 1]

        mutate("keep_temp", keep_temp)

        def drop_init(t: ast.Module, h: ast.FunctionDef, s: Site) -> None:
            del h.body[isinstance(h.body[0], ast.Global)]

        def late_sentinel(t: ast.Module, h: ast.FunctionDef, s: Site) -> None:
            d = validator._sentinel(t, binds[0][2])[0]
            t.body.remove(d)
            t.body.append(d)

        def plain_sentinel(t: ast.Module, h: ast.FunctionDef, s: Site) -> None:
            validator._sentinel(t, binds[0][2])[0].value = ast.Constant(None)

        def call_sentinel(t: ast.Module, h: ast.FunctionDef, s: Site) -> None:
            validator._sentinel(t, binds[0][2])[0].value = ast.Call(ast.Name("object", ast.Load()), [], [])

        for op in (drop_init, late_sentinel, plain_sentinel, call_sentinel):
            mutate(op.__name__, op)
    return out
