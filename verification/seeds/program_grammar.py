"""Generated programs over a closed statement grammar (lib/generated_differential.py, lib/check_closure_variables.py).

Generator(rng, parameters).program() is PRELUDE and one function `unit(p, q)` over {assignment, del, if/elif/else,
for(+else),
while, try/except/else/finally, with, break, continue, return, raise, closures (lambda, def, def with nonlocal, each
made and called apart), comprehensions whose variable is a local of the function or not, with and without a walrus,
generator expressions consumed in place (sum, any, next, join) or kept and consumed later}. A subset of the function's
locals is bound at its entry: the others are bound on some paths only, so a read, a del or a closure's read may meet
an unbound name. Every statement logs to TRACE. behaviour(src, bits): per assignment of the conditions' bits, what
`unit` returns or raises (type and message) and the trace."""

import dataclasses
import itertools
import random

PRELUDE = """TRACE, BITS, SEEN = [], [], {}
class Ctx:
    def __init__(self, k, swallow): self.k, self.swallow = k, swallow
    def __enter__(self): TRACE.append(("enter", self.k)); return self.k
    def __exit__(self, t, v, tb): TRACE.append(("exit", self.k, t.__name__ if t else None)); return self.swallow and t is ValueError
def show(v):
    if isinstance(v, (list, tuple)): return [show(x) for x in v]
    if isinstance(v, dict): return {k: show(x) for k, x in v.items()}
    return v if v is None or isinstance(v, (int, str, bool)) else "<" + type(v).__name__ + ">"
def e(k, *vals):
    TRACE.append((k, show(vals))); return k + len(vals)
def c(k):
    TRACE.append(("c", k)); return BITS[k % len(BITS)]
def w(k):
    SEEN[k] = SEEN.get(k, 0) + 1; TRACE.append(("w", k)); return SEEN[k] < 3 and BITS[(k + SEEN[k]) % len(BITS)]
def seq(k):
    TRACE.append(("seq", k)); return [k, k + 1]
"""
VARS = "abmn"
LATE = "uz"  # the extra locals of the late profile: bound at no entry, assigned on some paths, read under a condition
JUMPS = ("return", "raise", "break", "continue")


@dataclasses.dataclass(frozen=True, slots=True)
class Parameters:
    """What the distribution of the generated programs depends on, beside the seed. The values are those of the corpus
    the results were obtained on: another value gives other programs. A count is given by its bounds, both included;
    a tuple with an entry repeated is a uniform draw from it, so the repeats are the entry's weight."""

    late: bool = False  # the late profile: the names of LATE are bound on some paths only, those of VARS at entry
    entry_bound: tuple[int, int] = (0, 3)  # the locals of VARS bound at the function's entry (not late)
    closures_bound: float = 0.8  # probability that `f = g = None` stands at the function's entry
    depth: tuple[int, int] = (2, 4)  # the levels of compound statements under the function's body
    body_statements: tuple[int, int] = (3, 7)  # the statements drawn for the function's body
    block_statements: tuple[int, int] = (1, 4)  # the statements drawn for any other block
    stop_after_jump: float = 0.9  # probability that a block ends at the return, raise, break or continue it drew
    read_names: tuple[int, int] = (0, 2)  # the locals of VARS an assignment or an effect reads
    late_read: float = 0.15  # late: probability that it reads a name of LATE as well
    simple_weights: tuple[tuple[str, int], ...] = (  # the statement kinds drawn at any depth, each with its weight
        ("assign", 5),
        ("effect", 2),
        ("return", 2),
        ("raise", 1),
        ("aug", 1),
        ("del", 1),
        ("closure", 5),
    )
    compound_weights: tuple[tuple[str, int], ...] = (  # those drawn as well while a level of `depth` is left
        ("if", 8),
        ("for", 3),
        ("while", 2),
        ("try", 3),
        ("with", 1),
    )
    chain_weight: int = 8  # late: the weight, among the compound kinds, of a chain whose arms bind a name of LATE
    jump_weights: tuple[tuple[str, int], ...] = (("break", 2), ("continue", 2))  # those drawn as well inside a loop
    late_assign: float = 0.6  # late: probability that an assignment binds a name of LATE
    late_del: float = 0.3  # late: probability that a `del` deletes one
    chain_arms: tuple[int, int] = (3, 5)  # late: the arms of such a chain
    chain_arm_statement: float = 0.3  # late: probability that an arm holds a statement after its binding
    chain_else: float = 0.4  # late: probability that the chain ends in an `else` (which binds nothing)
    elif_arms: tuple[int, ...] = (0, 0, 1, 2)  # the `elif` arms of an `if`
    if_else: float = 0.5  # probability that an `if` has an `else`
    for_iterations: tuple[int, ...] = (1, 2, 3)  # the iterations of a `for`
    for_else: float = 0.25  # probability that a `for` has an `else`
    with_swallows: float = 0.3  # probability that a `with` suppresses a ValueError raised in it
    with_binds: float = 0.3  # probability that a `with` binds its value (`as`)
    try_shapes: tuple[str, ...] = ("except", "except", "finally", "both", "else")  # the clauses of a `try`


def _weighted(weights: tuple[tuple[str, int], ...]) -> list[str]:
    """Each kind as many times as its weight, in the order given: a uniform draw from the list is the weighted one."""
    return [kind for kind, weight in weights for _ in range(weight)]


class Generator:
    """One program per instance: the draws of rng under the distribution of parameters. With parameters.late, every
    local of VARS is bound at the function's entry and the names of LATE are bound on some paths only, so what a
    fragment reads is bound and what it leaves bound may not be."""

    def __init__(self, rng: random.Random, parameters: Parameters) -> None:
        self.rng, self.k, self.p, self.late = rng, 0, parameters, parameters.late

    def K(self) -> int:
        """The next number of the program: every logged event carries its own."""
        self.k += 1
        return self.k

    def reads(self) -> str:
        """The names an assignment or an effect reads, as the text of arguments."""
        names = self.rng.sample(VARS, self.rng.randint(*self.p.read_names))
        late = [self.rng.choice(LATE)] if self.late and self.rng.random() < self.p.late_read else []
        return ", ".join(names + late)

    def block(self, depth: int, loop: bool, ind: str, n: int | None = None) -> list[str]:
        """The lines of n statements (None: a number drawn) at indent ind; loop: the block stands in a loop."""
        out: list[str] = []
        for _ in range(n or self.rng.randint(*self.p.block_statements)):
            out += self.stmt(depth, loop, ind)
            if out[-1].split()[0] in JUMPS and self.rng.random() < self.p.stop_after_jump:
                break
        return out

    def body(self, ind: str) -> list[str]:
        """The lines of the function's body at indent ind, without its last statement."""
        r, p = self.rng, self.p
        init = list(VARS) if self.late else r.sample(VARS, r.randint(*p.entry_bound))
        lines = [f"{ind}{' = '.join(init)} = 0"] * bool(init) + [f"{ind}f = g = None"] * (r.random() < p.closures_bound)
        return lines + self.block(r.randint(*p.depth), False, ind, r.randint(*p.body_statements))

    def closure(self, ind: str, sub: str) -> list[str]:
        """The lines of one closure statement at indent ind (sub: the indent of a def's body): a closure made, one
        called, or a comprehension or generator expression, drawn uniformly from the forms."""
        r, v, u = self.rng, self.rng.choice(VARS), self.rng.choice(VARS)
        f, it = r.choice("fg"), r.choice([*VARS, "i", "j"])
        forms = [
            f"{f} = lambda: e({self.K()}, {v})",
            f"def {f}():\n{sub}return e({self.K()}, {v})",
            f"def {f}():\n{sub}nonlocal {v}\n{sub}{v} = e({self.K()}, {u})",
            f"{v} = {f}()",
            f"{f}()",
            f"{v} = sum(e({self.K()}, {u}) for _ in seq({self.K()}))",
            f"{v} = any(e({self.K()}, {u}, {it}) > 9 for {it} in seq({self.K()}))",
            f"{v} = next((e({self.K()}, {u}, {it}) for {it} in seq({self.K()}) if c({self.K()})), None)",
            f"{v} = ', '.join(str(e({self.K()}, {u})) for {it} in seq({self.K()}))",
            f"{f} = (e({self.K()}, {u}, {it}) for {it} in seq({self.K()}))",
            f"{v} = next({f}, None)",
            f"{v} = [e({self.K()}, {u}, {it}) for {it} in seq({self.K()})]",
            f"{v} = {{{it}: e({self.K()}, {u}) for {it} in seq({self.K()})}}",
            f"{v} = [({u} := e({self.K()}, i)) for i in seq({self.K()})]",
            f"{v} = [lambda: e({self.K()}, {u}, {it}) for {it} in seq({self.K()})]",
            f"{v} = [x() for x in {u}]",
        ]
        return [ind + line for line in r.choice(forms).split("\n")]

    def stmt(self, depth: int, loop: bool, ind: str) -> list[str]:
        """The lines of one statement at indent ind; depth: the levels of compound statements it may still hold; loop:
        it stands in a loop."""
        r, p = self.rng, self.p
        kinds = _weighted(p.simple_weights)
        if depth > 0:
            kinds += _weighted(p.compound_weights) + ["chain"] * p.chain_weight * self.late
        if loop:
            kinds += _weighted(p.jump_weights)
        k, sub, v = r.choice(kinds), ind + "    ", r.choice(VARS)
        if self.late and (
            k == "chain" or (k in ("assign", "del") and r.random() < (p.late_assign if k == "assign" else p.late_del))
        ):
            v = r.choice(LATE)
        if k == "chain":  # arms that bind a late local, and maybe one that does not
            out = []
            for j in range(r.randint(*p.chain_arms)):
                out += [f"{ind}{'el' * bool(j)}if c({self.K()}):", f"{sub}{v} = e({self.K()})"]
                out += self.block(depth - 1, loop, sub, 1) if r.random() < p.chain_arm_statement else []
            return out + ([f"{ind}else:"] + self.block(depth - 1, loop, sub, 1) if r.random() < p.chain_else else [])
        if k == "assign":
            return [f"{ind}{v} = e({self.K()}{', ' * bool(a := self.reads())}{a})"]
        if k == "aug":
            return [f"{ind}{v} = e({self.K()}, {v})"]
        if k == "effect":
            return [f"{ind}e({self.K()}, {self.reads()})"]
        if k == "del":
            return [f"{ind}del {v}"]
        if k == "return":
            return [
                ind + r.choice(["return", f"return e({self.K()}, {v})", f"return {v}, e({self.K()})", f"return {v}"])
            ]
        if k == "raise":
            return [f"{ind}raise {r.choice(['ValueError', 'KeyError'])}({self.K()})"]
        if k in ("break", "continue"):
            return [ind + k]
        if k == "closure":
            return self.closure(ind, sub)
        if k == "if":
            out = [f"{ind}if c({self.K()}):"] + self.block(depth - 1, loop, sub)
            for _ in range(r.choice(p.elif_arms)):
                out += [f"{ind}elif c({self.K()}):"] + self.block(depth - 1, loop, sub)
            return out + ([f"{ind}else:"] + self.block(depth - 1, loop, sub) if r.random() < p.if_else else [])
        if k == "for":
            head = f"{ind}for {r.choice([*'ij', v])} in range({r.choice(p.for_iterations)}):"
            out = [head] + self.block(depth - 1, True, sub)
            return out + ([f"{ind}else:"] + self.block(depth - 1, loop, sub) if r.random() < p.for_else else [])
        if k == "while":
            return [f"{ind}while w({self.K()}):"] + self.block(depth - 1, True, sub)
        if k == "with":
            swallows = r.random() < p.with_swallows
            head = f"{ind}with Ctx({self.K()}, {swallows}){' as ' + v if r.random() < p.with_binds else ''}:"
            return [head] + self.block(depth - 1, loop, sub)
        out = [f"{ind}try:"] + self.block(depth - 1, loop, sub)
        shape = r.choice(p.try_shapes)
        if shape != "finally":
            name = r.choice(
                ["ValueError", "KeyError", "Exception", f"ValueError as {v}", "UnboundLocalError", "NameError"]
            )
            out += [f"{ind}except {name}:"] + self.block(depth - 1, loop, sub)
        if shape == "else":
            out += [f"{ind}else:"] + self.block(depth - 1, loop, sub)
        if shape in ("finally", "both"):
            out += [f"{ind}finally:"] + self.block(depth - 1, loop, sub)
        return out

    def program(self) -> str:
        """The text of the program."""
        body = self.body("    ")
        body += [f"    if c({self.K()}):", f"        e({self.K()}, {', '.join(LATE)})"] * self.late
        return PRELUDE + "def unit(p, q):\n" + "\n".join(body) + f"\n    return e({self.K()}, a, b)\n"


def assignments(bits: int) -> list[tuple[bool, ...]]:
    """Every assignment of that many condition bits: the inputs a program is run on."""
    return list(itertools.product([False, True], repeat=bits))


def behaviour(src: str, bits: list[tuple[bool, ...]]) -> list[tuple]:
    """Per assignment of the conditions' bits: what `unit` returns or raises (type and message), and the trace. An
    exception of the program is an outcome like a value; only a RecursionError is not one (the stack depth is
    assumption A3) and is raised."""
    env: dict = {}
    exec(compile(src, "m.py", "exec"), env)
    out = []
    for bs in bits:
        env["TRACE"].clear()
        env["SEEN"].clear()
        env["BITS"][:] = bs
        try:
            res = ("value", repr(env["show"](env["unit"](1, 2))))
        except RecursionError:
            raise
        except BaseException as ex:
            res = (type(ex).__name__, str(ex))
        out.append((res, list(env["TRACE"])))
    return out
