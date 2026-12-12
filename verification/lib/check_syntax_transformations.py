"""The local syntax transformations: check_syntax_transformations.py seeded | <name> <dir>. Prints one JSON line.

seeded: every pair of seeds/syntax_pairs.py (a program before and after one transformation, each run in a process of
its own) is put to the validator: the outputs differ iff the pair says refused, and the validator refuses iff it says
so. Every program of its FROZEN is unchanged by refactor.fixpoint, with no transformation, when all its functions are
excluded from refactoring, and gets a syntax transformation when none is: a `match` statement when the target Python
version is 3.10, and none (with a text that parses by the grammar of 3.9) when it is 3.9.

A snapshot: `after` = refactor.fixpoint(before), with every call of the validator on a syntax transformation
recorded. Each exact:
  kept       every kept syntax transformation was accepted and lowers the cost (refactor.cost, on the whole program):
             fewer flagged lines, excess complexity not higher
  excess     the excess complexity after is at most that at the output of the complexity extraction stage alone
  grammar    every file after parses as Python 3.10 where the file before does
  idempotent refactor.fixpoint(after) is `after`, with no transformation
  mutants    no mutant of an accepted syntax transformation (kept or not) is accepted.
Mutants (of the program after, at the transformed statements; the program before is kept; each changes the tree):
  ladder       two cases' bodies swapped (swap_bodies), two cases' patterns swapped (swap_patterns), a case dropped
               (drop_case), the last case's pattern made a capture (capture), a value pattern made the singleton None
               (identity), a literal pattern changed (literal), a guard added (guard), another subject (subject), an
               alternative dropped (drop_alt)
  split        the last statement of the first statement's first arm dropped (fall: the arm no longer leaves), the
               first two statements swapped (swap_ifs)
  conjunction  the operands reversed (reverse), `or` for `and` (disjoin), the first operand dropped (drop_operand)
  swap         the arms swapped back under `is not None` (unswap), `is None` under the swapped arms (unnegate)
  default      the arms swapped (arms), `is None` for `is not None` (unnegate), the default dropped for None (none)
  return       the function's new last statement dropped too (drop_more), a `return 0` in the dropped one's place
               (value)
  any rule     a statement added at the head of the module (elsewhere: a second change)."""

import ast
import collections
import json
import subprocess
import sys
from pathlib import Path

import syntax_pairs

from reval.core import analyser, refactor, validator

NONE = frozenset()  # no function excluded from refactoring
PYTHON = sys.version_info[:2]  # the target Python version: the interpreter that runs the check's programs
MATCH = (3, 10)  # the first version whose grammar has `match` (PEP 634)


def mutants(x, y, rule):
    """(operator, text) per mutant of y, the program after the syntax transformation of rule `rule` applied to x."""
    out = []
    site = lambda t: validator._differ(ast.parse(x), t, [])

    def add(op, change):
        t = ast.parse(y)
        xs, ys, above, _ = site(t)
        fn = (
            next(
                n
                for n in ast.walk(t)
                if isinstance(n, type(above[-1]))
                and getattr(n, "name", None) == getattr(above[-1], "name", None)
                and n.lineno == above[-1].lineno
            )
            if rule == "return"
            else None
        )
        if change(ys, fn) is not False and ast.dump(t) != ast.dump(ast.parse(y)):
            out.append((op, ast.unparse(ast.fix_missing_locations(t))))

    name = lambda i: ast.Name(i, ast.Load())
    if rule == "ladder":

        def cases(f):
            return lambda ys, _: f(ys[0].cases)

        def swap_bodies(c):
            c[0].body, c[1].body = c[1].body, c[0].body

        def swap_patterns(c):
            c[0].pattern, c[1].pattern = c[1].pattern, c[0].pattern

        def capture(c):
            c[-1].pattern = ast.MatchAs(None, "captured")

        def identity(c):
            k = next((k for k in c if isinstance(k.pattern, ast.MatchValue)), None)
            if k is None:
                return False
            k.pattern = ast.MatchSingleton(None)

        def literal(c):
            k = next(
                (k for k in c if isinstance(k.pattern, ast.MatchValue) and isinstance(k.pattern.value, ast.Constant)),
                None,
            )
            if k is None:
                return False
            v = k.pattern.value.value
            k.pattern = ast.MatchValue(ast.Constant(v + v if isinstance(v, str | bytes) and v else "other"))

        def guard(c):
            c[0].guard = name("__debug__")

        def drop_alt(c):
            k = next((k for k in c if isinstance(k.pattern, ast.MatchOr)), None)
            if k is None:
                return False
            k.pattern = k.pattern.patterns[0] if len(k.pattern.patterns) == 2 else ast.MatchOr(k.pattern.patterns[:-1])

        for op, f in (
            ("swap_bodies", swap_bodies),
            ("swap_patterns", swap_patterns),
            ("drop_case", lambda c: c.pop() and None),
            ("capture", capture),
            ("identity", identity),
            ("literal", literal),
            ("guard", guard),
            ("drop_alt", drop_alt),
        ):
            add(op, cases(f))
        add("subject", lambda ys, _: setattr(ys[0], "subject", name("other_subject")))
    elif rule == "split":

        def fall(ys, _):
            if len(ys[0].body) < 2:
                ys[0].body = [ast.Pass()]
            else:
                ys[0].body.pop()

        def swap_ifs(ys, _):
            ys[0].test, ys[1].test = ys[1].test, ys[0].test
            ys[0].body, ys[1].body = ys[1].body, ys[0].body

        add("fall", fall)
        add("swap_ifs", swap_ifs)
    elif rule == "conjunction":
        add("reverse", lambda ys, _: ys[0].test.values.reverse())
        add("disjoin", lambda ys, _: setattr(ys[0].test, "op", ast.Or()))
        add(
            "drop_operand",
            lambda ys, _: setattr(
                ys[0],
                "test",
                ast.BoolOp(ast.And(), ys[0].test.values[1:]) if len(ys[0].test.values) > 2 else ys[0].test.values[1],
            ),
        )
    elif rule in ("swap", "default"):
        e = lambda ys: ys[0] if rule == "swap" else ys[0].value

        def arms(ys, _):
            e(ys).body, e(ys).orelse = e(ys).orelse, e(ys).body

        add("unswap" if rule == "swap" else "arms", arms)
        add("unnegate", lambda ys, _: setattr(e(ys).test, "ops", [ast.Is()]))
        if rule == "default":
            add("none", lambda ys, _: setattr(e(ys), "orelse", ast.Constant(None)))
    elif rule == "return":
        add("drop_more", lambda ys, fn: len(fn.body) > 1 and fn.body.pop() and None)
        add("value", lambda ys, fn: fn.body.append(ast.Return(ast.Constant(0))))
    t = ast.parse(y)
    t.body.insert(0, ast.Expr(ast.Constant("elsewhere")))
    out.append(("elsewhere", ast.unparse(ast.fix_missing_locations(t))))
    return out


def seeded():
    wrong = []
    for name, rule, function, x, y, refused in syntax_pairs.SEEDED:
        ox, oy = (subprocess.run([sys.executable, "-c", t], capture_output=True, text=True) for t in (x, y))
        m = refactor.Transformation("notation", "m.py", function, (1, 1), rule=rule)
        refusal = validator.check({"m.py": x}, {"m.py": y}, m, {})
        if ox.returncode or oy.returncode or (ox.stdout != oy.stdout) != refused or (refusal is not None) != refused:
            wrong.append([name, refusal, ox.stdout != oy.stdout, ox.stderr[-200:], oy.stderr[-200:]])
    for name, text in syntax_pairs.FROZEN:
        before = {"main.py": text}
        every = frozenset(("main.py", u.qualname) for u in analyser.functions(before))
        after, kept = refactor.fixpoint(before, {}, every, PYTHON)
        free = [m for m in refactor.fixpoint(before, {}, NONE, PYTHON)[1] if m.kind == "notation"]
        if after != before or kept or not free:
            wrong.append(
                [
                    name,
                    f"all functions excluded: {len(kept)} transformations, text changed {after != before}; "
                    f"none excluded: {len(free)} syntax transformations",
                ]
            )
        older = (MATCH[0], MATCH[1] - 1)
        old, kept = refactor.fixpoint(before, {}, NONE, older)
        matches = lambda files: sum(isinstance(n, ast.Match) for t in files.values() for n in ast.walk(ast.parse(t)))
        try:
            for t in old.values():
                ast.parse(t, feature_version=older)
        except SyntaxError as e:
            wrong.append([name, f"the fixed point for Python {older} does not parse by its grammar: {e.msg}"])
        newer = refactor.fixpoint(before, {}, NONE, MATCH)[0]
        if matches(old) or any(m.rule == "ladder" for m in kept) or not matches(newer):
            wrong.append([name, f"a match for Python {older}, or none for {MATCH}"])
    return {
        "input": "seeded",
        "cases": len(syntax_pairs.SEEDED),
        "refused": sum(c[-1] for c in syntax_pairs.SEEDED),
        "frozen": len(syntax_pairs.FROZEN),
        "wrong": wrong,
    }


def snapshot(name, directory):
    before = analyser.program(Path(directory))
    calls, check = [], validator.check

    def recording(x, y, m, context):
        refusal = check(x, y, m, context)
        if m.kind == "notation":
            calls.append((x, y, m, refusal))
        return refusal

    validator.check = recording
    try:
        after, transformations = refactor.fixpoint(before, {}, NONE, PYTHON)
    finally:
        validator.check = check
    extracted, _ = refactor.extract_for_complexity(before, {}, NONE, PYTHON)
    kept = [m for m in transformations if m.kind == "notation"]
    fail, made, survivors, todo = [], collections.Counter(), [], list(kept)
    for cx, cy, m, refusal in calls:
        if refusal is not None:
            continue
        if todo and m == todo[0] and cy[m.path] != cx[m.path]:  # the next kept one, at the state it was kept on
            cost_x, cost_y = refactor.cost(cx), refactor.cost(cy)
            if cost_y[1] < cost_x[1] and cost_y[0] <= cost_x[0]:
                todo.pop(0)
        for op, text in mutants(cx[m.path], cy[m.path], m.rule):
            made[f"{m.rule}.{op}"] += 1
            if validator.check(cx, cy | {m.path: text}, m, {}) is None:
                survivors.append([m.rule, m.unit, op])
    if todo:
        fail.append(
            "kept syntax transformations not accepted in order, or not lowering the flagged lines with the "
            f"excess complexity not higher: {len(todo)}"
        )
    if refactor.excess_and_size(after)[0] > refactor.excess_and_size(extracted)[0]:
        fail.append("the excess complexity after is above that after the complexity extraction stage")
    for f in after:
        try:
            ast.parse(before[f], feature_version=(3, 10))
        except SyntaxError:
            continue
        try:
            ast.parse(after[f], feature_version=(3, 10))
        except SyntaxError as e:
            fail.append(f"{f} is not Python 3.10: {e.msg}")
    again, more = refactor.fixpoint(after, {}, NONE, PYTHON)
    if again != after or more:
        fail.append(f"not idempotent: fixpoint(after) keeps {len(more)} transformations")
    return {
        "input": name,
        "cost_before": refactor.cost(before),
        "cost_extracted": refactor.cost(extracted),
        "cost_after": refactor.cost(after),
        "kept": collections.Counter(m.rule for m in kept),
        "accepted": sum(c[3] is None for c in calls),
        "refused": collections.Counter(c[3] for c in calls if c[3] is not None),
        "mutants": sum(made.values()),
        "by_operator": made,
        "survivors": survivors,
        "fail": fail,
    }


if __name__ == "__main__":
    print(json.dumps(seeded() if sys.argv[1] == "seeded" else snapshot(*sys.argv[1:3])), flush=True)
