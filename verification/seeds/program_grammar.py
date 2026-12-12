"""Generated programs over a closed statement grammar (lib/generated_differential.py, lib/check_closure_variables.py).

Generator(rng).program() is PRELUDE and one function `unit(p, q)` over {assignment, del, if/elif/else, for(+else),
while, try/except/else/finally, with, break, continue, return, raise, closures (lambda, def, def with nonlocal, each
made and called apart), comprehensions whose variable is a local of the function or not, with and without a walrus,
generator expressions consumed in place (sum, any, next, join) or kept and consumed later}. A subset of the function's
locals is bound at its entry: the others are bound on some paths only, so a read, a del or a closure's read may meet
an unbound name. Every statement logs to TRACE. behaviour(src, bits): per assignment of the conditions' bits, what
`unit` returns or raises (type and message) and the trace."""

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


class Generator:
    """late: every local of VARS is bound at the function's entry and the names of LATE are bound on some paths only, so
    what a fragment reads is bound and what it leaves bound may not be."""

    def __init__(self, rng: object, late: bool = False) -> None:
        self.rng, self.k, self.late = rng, 0, late

    def K(self) -> int:
        self.k += 1
        return self.k

    def reads(self) -> str:
        names = self.rng.sample(VARS, self.rng.randint(0, 2))
        return ", ".join(names + ([self.rng.choice(LATE)] if self.late and self.rng.random() < 0.15 else []))

    def block(self, depth: int, loop: bool, ind: str, n: int | None = None) -> list[str]:
        out: list[str] = []
        for _ in range(n or self.rng.randint(1, 4)):
            out += self.stmt(depth, loop, ind)
            if out[-1].split()[0] in JUMPS and self.rng.random() < 0.9:
                break
        return out

    def closure(self, ind: str, sub: str) -> list[str]:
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
        r = self.rng
        kinds = ["assign"] * 5 + ["effect"] * 2 + ["return"] * 2 + ["raise", "aug", "del"] + ["closure"] * 5
        if depth > 0:
            kinds += ["if"] * 8 + ["for"] * 3 + ["while"] * 2 + ["try"] * 3 + ["with"] + ["chain"] * 8 * self.late
        if loop:
            kinds += ["break"] * 2 + ["continue"] * 2
        k, sub, v = r.choice(kinds), ind + "    ", r.choice(VARS)
        if self.late and (k == "chain" or (k in ("assign", "del") and r.random() < (0.6 if k == "assign" else 0.3))):
            v = r.choice(LATE)
        if k == "chain":  # arms that bind a late local, and maybe one that does not
            out = []
            for j in range(r.randint(3, 5)):
                out += [f"{ind}{'el' * bool(j)}if c({self.K()}):", f"{sub}{v} = e({self.K()})"]
                out += self.block(depth - 1, loop, sub, 1) if r.random() < 0.3 else []
            return out + ([f"{ind}else:"] + self.block(depth - 1, loop, sub, 1) if r.random() < 0.4 else [])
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
            for _ in range(r.choice([0, 0, 1, 2])):
                out += [f"{ind}elif c({self.K()}):"] + self.block(depth - 1, loop, sub)
            return out + ([f"{ind}else:"] + self.block(depth - 1, loop, sub) if r.random() < 0.5 else [])
        if k == "for":
            out = [f"{ind}for {r.choice([*'ij', v])} in range({r.choice([1, 2, 3])}):"] + self.block(
                depth - 1, True, sub
            )
            return out + ([f"{ind}else:"] + self.block(depth - 1, loop, sub) if r.random() < 0.25 else [])
        if k == "while":
            return [f"{ind}while w({self.K()}):"] + self.block(depth - 1, True, sub)
        if k == "with":
            head = f"{ind}with Ctx({self.K()}, {r.random() < 0.3}){' as ' + v if r.random() < 0.3 else ''}:"
            return [head] + self.block(depth - 1, loop, sub)
        out = [f"{ind}try:"] + self.block(depth - 1, loop, sub)
        shape = r.choice(["except", "except", "finally", "both", "else"])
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
        r = self.rng
        init = list(VARS) if self.late else r.sample(VARS, r.randint(0, 3))
        body = [f"    {' = '.join(init)} = 0"] * bool(init) + ["    f = g = None"] * (r.random() < 0.8)
        body += self.block(r.randint(2, 4), False, "    ", r.randint(3, 7))
        body += [f"    if c({self.K()}):", f"        e({self.K()}, {', '.join(LATE)})"] * self.late
        return PRELUDE + "def unit(p, q):\n" + "\n".join(body) + f"\n    return e({self.K()}, a, b)\n"


def behaviour(src: str, bits: list[tuple[bool, ...]]) -> list[tuple]:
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
