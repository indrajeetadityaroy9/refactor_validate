"""Extractions that pass a variable of an enclosing function by value: check_closure_variables.py <seed0> <count>.

Generated programs: the statements of seeds/program_grammar.py as the body of `inner`, a function nested in
`outer(h, k)` that reads outer's h and k, its own name and its sibling `bump`, directly and through closures it makes.
Per program, outer either binds h and k before the def only (the variables then never change while `inner` runs, so a
fragment that reads them can be extracted and they are passed by value), or leaves h bound on some paths only, or
rebinds k while a fragment runs: through `bump` (nonlocal), after the def, or as a generator that the fragment resumes.

Per seed and threshold in (2, 3), along the accepted steps of the complexity extraction stage (mutants.chain): the
program before and the program after the last step must agree on what `unit` returns or raises and on the trace, for
every assignment of the conditions' bits, and the last program must be a fixed point. Every accepted step whose
extracted function is given a variable v of outer is mutated on both sides alike, in outer's own code: rebind_after
(v = v after the def), nonlocal_store (a sibling that declares v nonlocal and stores it), unbind_before (a `del` of v
on some path before the def) and decorate (the def of `inner` under a decorator; v is then inner's own name). The
validator must refuse each. Prints one JSON line."""

import ast
import collections
import itertools
import json
import random
import sys
import traceback
import warnings

import mutants
import program_grammar as grammar

from reval.core import analyser, refactor, validator

BITS = list(itertools.product([False, True], repeat=4))
OWNED = ("h", "k", "inner", "bump")  # outer's locals that inner reads
PRELUDE = (
    grammar.PRELUDE + "GEN = []\ndef resume():\n    return next(GEN[0], None) if GEN else None\n"
    "def keep(f):\n    return f\n"
)
DEF = "    def inner(p, q):\n"


class Nested(grammar.Generator):
    def reads(self) -> str:
        return ", ".join([*filter(None, [super().reads()]), *(n for n in "hk" if self.rng.random() < 0.3)])

    def closure(self, ind: str, sub: str) -> list[str]:
        r, v = self.rng, self.rng.choice(grammar.VARS)
        if r.random() > 0.4:
            return super().closure(ind, sub)
        forms = [
            f"{v} = bump()",
            f"{v} = resume()",
            f"e({self.K()}, inner.__name__, h)",
            f"{v} = (lambda: e({self.K()}, h, k))()",
            f"f = lambda: e({self.K()}, k, h)",
            f"{v} = sum(e({self.K()}, k, i) for i in seq({self.K()}))",
            f"def g():\n{sub}return e({self.K()}, h, k)",
            f"{v} = [lambda: e({self.K()}, h, i) for i in seq({self.K()})]",
        ]
        return [ind + line for line in r.choice(forms).split("\n")]

    def program(self) -> str:
        r = self.rng
        init = r.sample(grammar.VARS, r.randint(0, 3))
        body = [f"        {' = '.join(init)} = 0"] * bool(init) + ["        f = g = None"] * (r.random() < 0.8)
        body += self.block(r.randint(2, 4), False, "        ", r.randint(3, 7))
        hmode = r.choice(["fixed", "fixed", "stored", "maybe"])
        kmode = r.choice(["fixed", "fixed", "bumped", "late", "gen"])
        head = {
            "fixed": [],
            "stored": [f"    h = e({self.K()}, h)"],
            "maybe": [f"    if c({self.K()}):", "        del h"],
        }[hmode]
        bump = (
            ["    def bump():"]
            + ["        nonlocal k", f"        k = e({self.K()}, k)"] * (kmode == "bumped")
            + [f"        return e({self.K()})"]
        )
        tail = {
            "gen": ["    yield inner", "    while True:", f"        k = e({self.K()}, k)", "        yield k"],
            "late": [f"    k = e({self.K()}, k)", "    return inner"],
        }.get(kmode, ["    return inner"])
        drive = (
            ["def unit(p, q):", "    GEN.clear()", "    made = outer(p, q)"]
            + ["    GEN.append(made)", "    made = next(made)"] * (kmode == "gen")
            + ["    return made(p, q)"]
        )
        return (
            PRELUDE
            + "\n".join(
                [
                    "def outer(h, k):",
                    *head,
                    *bump,
                    DEF.rstrip("\n"),
                    *body,
                    f"        return e({self.K()}, a, b)",
                    *tail,
                    *drive,
                ]
            )
            + "\n"
        )


def owner_mutants(a: str, b: str, v: str) -> list[tuple[str, str, str]]:
    """(operator, a', b'): the same edit of outer's own code on both sides of an accepted step that passes outer's v."""
    out = []
    after = next(line for line in ("    return inner\n", "    yield inner\n") if line in a)

    def both(op: str, at: str, new: str) -> None:
        if a.count(at) == 1 == b.count(at):
            out.append((op, a.replace(at, new + at), b.replace(at, new + at)))

    both("rebind_after", after, f"    {v} = {v}\n")
    both("nonlocal_store", after, f"    def _late():\n        nonlocal {v}\n        {v} = {v}\n")
    if v != "inner":
        both("unbind_before", DEF, f"    if c(0):\n        del {v}\n")
    else:
        both("decorate", DEF, "    @keep\n")
    return out


def main() -> None:
    seed0, count = int(sys.argv[1]), int(sys.argv[2])
    stats: collections.Counter = collections.Counter()
    made, refused = collections.Counter(), collections.Counter()
    differ, survivors, errors = [], [], []
    for seed in range(seed0, seed0 + count):
        src = Nested(random.Random(seed)).program()
        try:
            reference = grammar.behaviour(src, BITS)
        except SyntaxError:
            stats["not a program"] += 1
            continue
        stats["programs"] += 1
        for threshold in (2, 3):
            analyser.THRESHOLD = threshold
            refactor._program.cache_clear()
            try:
                steps = mutants.chain({"m.py": src})
                stats["extractions"] += len(steps)
                if steps and grammar.behaviour(steps[-1][1]["m.py"], BITS) != reference:
                    differ.append((seed, threshold))
                if steps and mutants.chain(steps[-1][1]):
                    stats["not idempotent"] += 1
                for a, b, m in steps:
                    if not m.unit.startswith("outer."):
                        continue
                    passed = [p.arg for p in validator._top(ast.parse(b[m.path]), m.helper).args.args if p.arg in OWNED]
                    stats["by value"] += bool(passed)
                    for v in passed:
                        for op, a2, b2 in owner_mutants(a[m.path], b[m.path], v):
                            made[op] += 1
                            if validator.check({"m.py": a2}, {"m.py": b2}, m, {}) is None:
                                survivors.append((seed, threshold, m.helper, op, v))
                            else:
                                refused[op] += 1
            except Exception:
                errors.append((seed, threshold, traceback.format_exc()[-600:]))
    print(
        json.dumps(
            {
                "input": f"{seed0} {count}",
                **stats,
                "differ": differ,
                "errors": errors,
                "survivors": survivors,
                "mutants": {k: [made[k], refused[k]] for k in sorted(made)},
            }
        ),
        flush=True,
    )


# the validator compiles probe texts in which a tuple stands where a call stood
warnings.simplefilter("ignore", SyntaxWarning)
main()
