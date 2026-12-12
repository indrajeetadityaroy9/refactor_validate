"""If/elif chains whose tail is extracted (lib/check_elif_chains.py). The `orelse` of an `if` that holds one `if`
(written `elif`) is a statement list like any other, so a fragment may start there: the function keeps the tests before
it, the extracted function holds the rest (its first line the `elif` line written `if`), and the call site stands under
`else:`. seeds(threshold): name -> program; each program prints what its function `unit` does on every input of a grid.
Its chain has more arms than the threshold and holds what the extraction must carry: arms that return, arms that
fall through binding a name read after the chain, `break` and `continue` in a loop, a chain nested in an arm, a walrus
in an `elif` test whose name is read later, an arm that raises. Generator(rng, parameters, threshold).program() draws a
program mixing them; behaviour(src, n, parameters) is what its `unit` does on the grid."""

import dataclasses
import random
from collections.abc import Callable

GRAMMAR = (3, 8)  # the Python version whose grammar the programs are written in: their newest syntax is the walrus

GRID = "\n\nfor a in range(-1, {n} + 1):\n    for b in range(3):\n        log = []\n        try:\n            print(a, b, unit(a, b, log), log)\n        except ValueError as e:\n            print(a, b, 'raised', e, log)\n"


IND = "    "  # the indent of a chain that is a statement of `unit`


def _on_a(i: int) -> str:
    return f"a == {i}"


def arms(n: int, arm: Callable[[int], list[str]], ind: str, test: Callable[[int], str]) -> str:
    """An if/elif chain of n arms and its else at indent ind: test(i) is arm i's test, arm(i) its body lines (arm(n)
    the else's)."""
    out = []
    for i in range(n + 1):
        out.append(ind + ("else:" if i == n else f"{'el' * bool(i)}if {test(i)}:"))
        out += [ind + "    " + s for s in arm(i)]
    return "\n".join(out) + "\n"


def seeds(threshold: int) -> dict[str, str]:
    """The seeded programs, by name. Their chains have 2 * threshold + 3 arms."""
    n = 2 * threshold + 3
    grid = GRID.format(n=n)

    def nested(i: int) -> list[str]:
        return ["if b == 0:", f"    r = {i}", "elif b == 1:", f"    return -{i}", "else:", f"    r = b + {i}"]

    def jumps(i: int) -> list[str]:
        if i % 4 == 1:
            return ["continue"]
        if i % 4 == 2:
            return ["r += 1", "break"]
        if i % 7 == 6:
            return [f"return {i}"]
        return [f"r += b + {i}"]

    return {
        "returns in arms": "def unit(a, b, log):\n"
        + arms(n, lambda i: [f"return b + {i}"] if i % 3 else [f"log.append({i})", f"return {i}"], IND, _on_a)
        + grid,
        "fall-through arms binding a name read after the ladder": "def unit(a, b, log):\n"
        + arms(n, lambda i: [f"r = b * {i}"] if i % 2 else [f"log.append({i})", f"r = {i} - b"], IND, _on_a)
        + "    log.append(r)\n    return r + 1\n"
        + grid,
        "break and continue in a loop": "def unit(a, b, log):\n    r = 0\n    for k in range(a, a + 4):\n"
        + arms(n, jumps, IND + IND, lambda i: f"k == {i}")
        + "        log.append(k)\n    return r\n"
        + grid,
        "a ladder nested in an arm": "def unit(a, b, log):\n"
        + arms(n, lambda i: nested(i) if i % 3 == 1 else [f"r = {i}"], IND, _on_a)
        + "    return r\n"
        + grid,
        "a walrus in an elif test, its name read later": "def unit(a, b, log):\n    w = -5\n"
        + arms(n, lambda i: [f"r = {i}"], IND, lambda i: f"(w := a * 2 + b) == {2 * i}" if i % 3 == 2 else f"a == {i}")
        + "    return r, w\n"
        + grid,
        "an arm that raises": "def unit(a, b, log):\n"
        + arms(n, lambda i: [f"raise ValueError({i})"] if i % 3 == 1 else [f"r = b + {i}"], IND, _on_a)
        + "    return r\n"
        + grid,
    }


@dataclasses.dataclass(frozen=True, slots=True)
class Parameters:
    """What the distribution of the generated programs depends on, beside the seed and the threshold. The values are
    those of the corpus the results were obtained on: another value gives other programs. A count is given by its
    bounds, both included; a tuple with an entry repeated is a uniform draw from it, so the repeats are the entry's
    weight."""

    arms_over_threshold: int = 1  # the shortest chain has this many arms more than the threshold
    arms_per_threshold: int = 3  # the longest chain has this many times the threshold
    in_loop: float = 0.5  # probability that the chain stands in a loop over k (it then tests k, else a)
    loop_steps: int = 3  # the iterations of that loop
    arm_kinds: tuple[str, ...] = ("set", "set", "set", "log", "ret", "raise", "nest")  # what an arm's body does
    loop_arm_kinds: tuple[str, ...] = ("brk", "cont")  # the kinds drawn as well for an arm in the loop
    nested_arms: tuple[int, int] = (1, 4)  # the arms of a chain nested in an arm
    marks: tuple[int, int] = (0, 1)  # the lines `t = <arm>` that end an arm's body
    plain_test_weight: int = 2  # the weight of the test `v == <arm>`; each of the four other forms has weight 1
    range_width: tuple[int, int] = (1, 2)  # the width of the test `<arm> <= v < <arm> + width`
    no_else: float = 0.3  # probability that the chain has no `else`
    comment: float = 0.2  # probability that a comment line stands before an `elif`
    blank_lines: tuple[int, int] = (0, 1)  # the blank lines before such a comment
    grid_b: int = 4  # behaviour(): b takes the values 0 .. grid_b - 1

    def most_arms(self, threshold: int) -> int:
        return self.arms_per_threshold * threshold


class Generator:
    """A random program: unit(a, b, log), an if/elif chain on its own or in a loop, each arm drawn from the seeded
    kinds, with comments and blank lines between arms."""

    def __init__(self, rng: random.Random, parameters: Parameters, threshold: int) -> None:
        self.r, self.p = rng, parameters
        self.n = rng.randint(threshold + parameters.arms_over_threshold, parameters.most_arms(threshold))

    def arm(self, i: int, loop: bool, deep: bool = False) -> list[str]:
        """The body lines of arm i; deep: the arm stands in a nested chain, which holds no chain."""
        r, p = self.r, self.p
        kind = r.choice([*p.arm_kinds, *p.loop_arm_kinds * loop])
        if kind == "nest" and not deep:
            m = r.randint(*p.nested_arms)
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
        }[kind] + [f"t = {i}"] * r.randint(*p.marks)

    def test(self, i: int, v: str) -> str:
        """The test of arm i on the variable v."""
        return self.r.choice(
            [
                *[f"{v} == {i}"] * self.p.plain_test_weight,
                f"{v} == {i} and b < 2",
                f"{v} == {i} or b == {i}",
                f"(w := {v} * 2 + b) == {2 * i}",
                f"{i} <= {v} < {i + self.r.randint(*self.p.range_width)}",
            ]
        )

    def program(self) -> str:
        """The text of the program: `unit` alone (the checks call it on a grid)."""
        r, p = self.r, self.p
        loop = r.random() < p.in_loop
        ind, v = ("        ", "k") if loop else ("    ", "a")
        chain = arms(self.n, lambda i: self.arm(i, loop), ind, lambda i: self.test(i, v)).split("\n")
        if r.random() < p.no_else:
            chain = chain[: max(k for k, s in enumerate(chain) if s == ind + "else:")] + [""]
        out = []
        for s in chain:
            if s.startswith(ind + "elif") and r.random() < p.comment:
                out += [""] * r.randint(*p.blank_lines) + [ind + "# the next arm"]
            out.append(s)
        head = "def unit(a, b, log):\n    r = w = t = 0\n" + f"    for k in range(a, a + {p.loop_steps}):\n" * loop
        rest = "        log.append((k, r))\n" * loop + r.choice(
            ["    return r, w, t\n", "    return r\n", "    log.append(t)\n"]
        )
        return head + "\n".join(out) + rest


def behaviour(src: str, n: int, parameters: Parameters) -> list[tuple]:
    """What `unit` of a program whose chain has at most n arms does on the grid: per input (a from one below the first
    arm's number to one above the else's) its result or its exception, and its log. An exception of the program is
    an outcome like a result."""
    ns: dict = {}
    exec(compile(src, "<ladder>", "exec"), ns)
    out = []
    for a in range(-1, n + 2):
        for b in range(parameters.grid_b):
            log: list = []
            try:
                res = ("ok", ns["unit"](a, b, log))
            except Exception as e:
                res = (type(e).__name__, str(e) if isinstance(e, ValueError) else "")
            out.append((a, b, res, log))
    return out
