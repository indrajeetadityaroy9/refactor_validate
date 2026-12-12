"""If/elif chains whose tail is extracted (lib/check_elif_chains.py). The `orelse` of an `if` that holds one `if`
(written `elif`) is a statement list like any other, so a fragment may start there: the function keeps the tests before
it, the extracted function holds the rest (its first line the `elif` line written `if`), and the call site stands under
`else:`. seeds(n): (name, program) pairs; each program prints what its function `unit` does on every input of a grid.
Its chain has n arms (more than the threshold) and holds what the extraction must carry: arms that return, arms that
fall through binding a name read after the chain, `break` and `continue` in a loop, a chain nested in an arm, a walrus
in an `elif` test whose name is read later, an arm that raises. Generator(rng, lo, hi).program() draws a program mixing
them; behaviour(src, n) is what its `unit` does on the grid."""

import random

GRID = "\n\nfor a in range(-1, {n} + 1):\n    for b in range(3):\n        log = []\n        try:\n            print(a, b, unit(a, b, log), log)\n        except ValueError as e:\n            print(a, b, 'raised', e, log)\n"


def arms(n: int, arm, ind: str = "    ", test=lambda i: f"a == {i}") -> str:
    """An if/elif chain of n arms and its else: arm(i) is arm i's body lines (arm(n) the else's)."""
    out = []
    for i in range(n + 1):
        out.append(ind + (f"if {test(i)}:" if i == 0 else f"elif {test(i)}:" if i < n else "else:"))
        out += [ind + "    " + s for s in arm(i)]
    return "\n".join(out) + "\n"


def seeds(n: int) -> list[tuple[str, str]]:
    """The seeded programs, their chains of n arms."""
    grid = GRID.format(n=n)
    nested = lambda i: ["if b == 0:", f"    r = {i}", "elif b == 1:", f"    return -{i}", "else:", f"    r = b + {i}"]
    return [
        (
            "returns in arms",
            "def unit(a, b, log):\n"
            + arms(n, lambda i: [f"return b + {i}"] if i % 3 else [f"log.append({i})", f"return {i}"])
            + grid,
        ),
        (
            "fall-through arms binding a name read after the ladder",
            "def unit(a, b, log):\n"
            + arms(n, lambda i: [f"r = b * {i}"] if i % 2 else [f"log.append({i})", f"r = {i} - b"])
            + "    log.append(r)\n    return r + 1\n"
            + grid,
        ),
        (
            "break and continue in a loop",
            "def unit(a, b, log):\n    r = 0\n    for k in range(a, a + 4):\n"
            + arms(
                n,
                lambda i: (
                    ["continue"]
                    if i % 4 == 1
                    else ["r += 1", "break"]
                    if i % 4 == 2
                    else [f"return {i}"]
                    if i % 7 == 6
                    else [f"r += b + {i}"]
                ),
                "        ",
                lambda i: f"k == {i}",
            )
            + "        log.append(k)\n    return r\n"
            + grid,
        ),
        (
            "a ladder nested in an arm",
            "def unit(a, b, log):\n"
            + arms(n, lambda i: nested(i) if i % 3 == 1 else [f"r = {i}"])
            + "    return r\n"
            + grid,
        ),
        (
            "a walrus in an elif test, its name read later",
            "def unit(a, b, log):\n    w = -5\n"
            + arms(
                n, lambda i: [f"r = {i}"], test=lambda i: f"(w := a * 2 + b) == {2 * i}" if i % 3 == 2 else f"a == {i}"
            )
            + "    return r, w\n"
            + grid,
        ),
        (
            "an arm that raises",
            "def unit(a, b, log):\n"
            + arms(n, lambda i: [f"raise ValueError({i})"] if i % 3 == 1 else [f"r = b + {i}"])
            + "    return r\n"
            + grid,
        ),
    ]


class Generator:
    """A random program: unit(a, b, log), an if/elif chain of lo..hi arms on its own or in a loop, each arm drawn
    from the seeded kinds, with comments and blank lines between arms."""

    def __init__(self, rng: random.Random, lo: int, hi: int) -> None:
        self.r, self.n = rng, rng.randint(lo, hi)

    def arm(self, i: int, loop: bool, deep: bool = False) -> list[str]:
        r = self.r
        kind = r.choice(["set", "set", "set", "log", "ret", "raise", "nest"] + ["brk", "cont"] * loop)
        if kind == "nest" and not deep:
            m = r.randint(1, 4)
            return (
                arms(
                    m,
                    lambda j: self.arm(i * 10 + j, loop, True),
                    "",
                    lambda j: r.choice([f"b == {j}", f"b == {j} or a > {i}", f"(w := b + {j}) > 2"]),
                )
                .rstrip("\n")
                .split("\n")
            )
        return {
            "set": [f"r = r + b + {i}"],
            "log": [f"log.append({i})", f"r = {i}"],
            "ret": [f"return r, {i}"],
            "raise": [f"raise ValueError({i})"],
            "brk": [f"r -= {i}", "break"],
            "cont": ["continue"],
            "nest": [f"r = w + {i}"],
        }[kind] + [f"t = {i}"] * r.randint(0, 1)

    def test(self, i: int, v: str) -> str:
        return self.r.choice(
            [
                f"{v} == {i}",
                f"{v} == {i}",
                f"{v} == {i} and b < 2",
                f"{v} == {i} or b == {i}",
                f"(w := {v} * 2 + b) == {2 * i}",
                f"{i} <= {v} < {i + self.r.randint(1, 2)}",
            ]
        )

    def program(self) -> str:
        r = self.r
        loop = r.random() < 0.5
        ind, v = ("        ", "k") if loop else ("    ", "a")
        chain = arms(self.n, lambda i: self.arm(i, loop), ind, lambda i: self.test(i, v)).split("\n")
        if r.random() < 0.3:  # no else
            chain = chain[: max(k for k, s in enumerate(chain) if s == ind + "else:")] + [""]
        out = []
        for s in chain:
            if s.startswith(ind + "elif") and r.random() < 0.2:
                out += [""] * r.randint(0, 1) + [ind + "# the next arm"]
            out.append(s)
        head = "def unit(a, b, log):\n    r = w = t = 0\n" + "    for k in range(a, a + 3):\n" * loop
        rest = "        log.append((k, r))\n" * loop + r.choice(
            ["    return r, w, t\n", "    return r\n", "    log.append(t)\n"]
        )
        return head + "\n".join(out) + rest


def behaviour(src: str, n: int) -> list:
    """What `unit` does on the grid: per input its result or its exception, and its log."""
    ns: dict = {}
    exec(compile(src, "<ladder>", "exec"), ns)
    out = []
    for a in range(-1, n + 2):
        for b in range(4):
            log: list = []
            try:
                res = ("ok", ns["unit"](a, b, log))
            except Exception as e:
                res = (type(e).__name__, str(e) if isinstance(e, ValueError) else "")
            out.append((a, b, res, log))
    return out
