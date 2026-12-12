"""Extractions that pass a variable of an enclosing function by value:
check_closure_variables.py <seed0> <count> <bits> <threshold>...

Generated programs (Nested under NestedParameters): the statements of seeds/program_grammar.py as the body of `inner`,
a function nested in `outer(h, k)` that reads outer's h and k, its own name and its sibling `bump`, directly and through
closures it makes. Per program, outer either binds h and k before the def only (the variables then never change while
`inner` runs, so a fragment that reads them can be extracted and they are passed by value), or leaves h bound on some
paths only, or rebinds k while a fragment runs: through `bump` (nonlocal), after the def, or as a generator that the
fragment resumes.

Per seed (seed0 .. seed0 + count - 1) and threshold given, along the accepted steps of the complexity extraction stage
(mutants.chain): the program before and the program after the last step must agree on what `unit` returns or raises and
on the trace, for every assignment of <bits> condition bits, and the last program must be a fixed point. Every accepted
step whose extracted function is given a variable v of outer is mutated on both sides alike, in outer's own code:
rebind_after (v = v after the def), nonlocal_store (a sibling that declares v nonlocal and stores it), unbind_before (a
`del` of v on some path before the def) and decorate (the def of `inner` under a decorator; v is then inner's own
name). The validator must refuse each. An exception of the stage or of the validator on a program is recorded with the
seed ("errors") and fails the check. Prints one JSON line."""

import ast
import collections
import dataclasses
import json
import random
import sys
import traceback
import warnings

import mutants
import program_grammar as grammar

from reval.core import validator

OWNED = ("h", "k", "inner", "bump")  # outer's locals that inner reads
PRELUDE = (
    grammar.PRELUDE + "GEN = []\ndef resume():\n    return next(GEN[0], None) if GEN else None\n"
    "def keep(f):\n    return f\n"
)
DEF = "    def inner(p, q):\n"
BODY = "        "  # the indent of inner's body


@dataclasses.dataclass(frozen=True, slots=True)
class NestedParameters(grammar.Parameters):
    """The distribution of the nested programs: that of the grammar's statements (not late), and what outer adds."""

    outer_read: float = 0.3  # probability, for each of h and k, that an assignment or an effect reads it
    outer_form: float = 0.4  # probability that a closure statement is one of the forms that reach outer's variables
    h_modes: tuple[str, ...] = ("fixed", "fixed", "stored", "maybe")  # what outer does to h before the def
    k_modes: tuple[str, ...] = ("fixed", "fixed", "bumped", "late", "gen")  # where outer rebinds k


class Nested(grammar.Generator):
    p: NestedParameters

    def reads(self) -> str:
        """The names an assignment or an effect reads: locals of inner, and maybe outer's h and k."""
        own = super().reads()
        outer = [n for n in "hk" if self.rng.random() < self.p.outer_read]
        return ", ".join([*filter(None, [own]), *outer])

    def closure(self, ind: str, sub: str) -> list[str]:
        """A closure statement: one of the grammar's, or one of the forms that reach outer's variables."""
        r, v = self.rng, self.rng.choice(grammar.VARS)
        if r.random() > self.p.outer_form:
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
        """PRELUDE, outer(h, k) with its nested `inner`, and `unit`, which calls what outer returns."""
        r = self.rng
        body = self.body(BODY)
        hmode = r.choice(self.p.h_modes)
        kmode = r.choice(self.p.k_modes)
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
                    f"{BODY}return e({self.K()}, a, b)",
                    *tail,
                    *drive,
                ]
            )
            + "\n"
        )


@dataclasses.dataclass(frozen=True, slots=True)
class OwnerMutant:
    """The same edit of outer's own code on both sides of an accepted step."""

    operator: str
    before: str
    after: str


def owner_mutants(a: str, b: str, v: str) -> list[OwnerMutant]:
    """The mutants of the step from the text a to the text b, which passes outer's variable v by value."""
    out = []
    after = next(line for line in ("    return inner\n", "    yield inner\n") if line in a)

    def both(op: str, at: str, new: str) -> None:
        if a.count(at) == 1 == b.count(at):
            out.append(OwnerMutant(op, a.replace(at, new + at), b.replace(at, new + at)))

    both("rebind_after", after, f"    {v} = {v}\n")
    both("nonlocal_store", after, f"    def _late():\n        nonlocal {v}\n        {v} = {v}\n")
    if v != "inner":
        both("unbind_before", DEF, f"    if c(0):\n        del {v}\n")
    else:
        both("decorate", DEF, "    @keep\n")
    return out


def main(seed0: int, count: int, bits: int, thresholds: list[int]) -> None:
    """The check of the module docstring on the seeds seed0 .. seed0 + count - 1; prints its JSON line."""
    # the validator compiles probe texts in which a tuple stands where a call stood
    warnings.simplefilter("ignore", SyntaxWarning)
    parameters, inputs = NestedParameters(), grammar.assignments(bits)
    stats: collections.Counter = collections.Counter()
    made, refused = collections.Counter(), collections.Counter()
    differ, survivors, errors = [], [], []
    for seed in range(seed0, seed0 + count):
        src = Nested(random.Random(seed), parameters).program()
        try:
            reference = grammar.behaviour(src, inputs)
        except SyntaxError:  # the grammar draws texts that do not compile (a `nonlocal` of a name bound nowhere)
            stats["not a program"] += 1
            continue
        stats["programs"] += 1
        for threshold in thresholds:
            try:
                steps = mutants.chain({"m.py": src}, threshold)
                stats["extractions"] += len(steps)
                if steps and grammar.behaviour(steps[-1].after["m.py"], inputs) != reference:
                    differ.append((seed, threshold))
                if steps and mutants.chain(steps[-1].after, threshold):
                    stats["not idempotent"] += 1
                for step in steps:
                    m = step.transformation
                    if not m.unit.startswith("outer."):
                        continue
                    a, b = step.before[m.path], step.after[m.path]
                    passed = [p.arg for p in validator._top(ast.parse(b), m.helper).args.args if p.arg in OWNED]
                    stats["by value"] += bool(passed)
                    for v in passed:
                        for mutant in owner_mutants(a, b, v):
                            made[mutant.operator] += 1
                            if validator.check({"m.py": mutant.before}, {"m.py": mutant.after}, m, {}) is None:
                                survivors.append((seed, threshold, m.helper, mutant.operator, v))
                            else:
                                refused[mutant.operator] += 1
            except Exception:
                errors.append((seed, threshold, traceback.format_exc()))
    row = {
        "input": f"{seed0} {count}",
        **stats,
        "differ": differ,
        "errors": errors,
        "survivors": survivors,
        "mutants": {k: [made[k], refused[k]] for k in sorted(made)},
    }
    print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), [int(a) for a in sys.argv[4:]])
