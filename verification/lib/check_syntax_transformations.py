"""The local syntax transformations: check_syntax_transformations.py seeded | <name> <dir>. Prints one JSON line.

seeded: every pair of seeds/syntax_pairs.py (a program before and after one transformation, each run in a process of
its own) is put to the validator: the outputs differ iff the pair says refused, and the validator refuses iff it says
so. Every program of its FROZEN is unchanged by refactor.fixpoint, with no transformation, when all its functions are
excluded from refactoring, and gets a syntax transformation when none is: a `match` statement when the target Python
version is the first that has it (MATCH), and none (with a text that parses by the older grammar) for the version
before.

A snapshot: `after` = refactor.fixpoint(before), with every call of the validator on a syntax transformation
recorded. Each exact:
  kept       every kept syntax transformation was accepted and lowers the cost (refactor.cost, on the whole program):
             fewer flagged lines, excess complexity not higher
  excess     the excess complexity after is at most that at the output of the complexity extraction stage alone
  grammar    every file after parses by the grammar of MATCH where the file before does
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
from collections.abc import Callable
from pathlib import Path

import syntax_pairs
from mutants import Mutant
from snapshots import NONE, PYTHON, THRESHOLD, Files

from reval.core import analyser, refactor, validator
from reval.core.refactor import Transformation

MATCH = (3, 10)  # the first Python version whose grammar has `match` (PEP 634)
BEFORE_MATCH = (MATCH[0], MATCH[1] - 1)
# A mutation: given the statements of the program after that the transformation wrote and, for the rule `return`, the
# function it changed, it edits them in place. It returns False where it does not apply to them.
Change = Callable[[list, ast.AST | None], object]


def grammar_error(text: str, version: tuple[int, int]) -> str | None:
    """Why text does not parse by the grammar of the Python version; None when it does."""
    try:
        ast.parse(text, feature_version=version)
    except SyntaxError as e:
        return e.msg
    return None


def mutants(x: str, y: str, rule: str) -> list[Mutant]:
    """The mutants of y, the program after the syntax transformation of rule `rule` applied to x."""
    out = []

    def add(op: str, change: Change) -> None:
        t = ast.parse(y)
        _, ys, above, _ = validator._differ(ast.parse(x), t, [])
        fn = None
        if rule == "return":
            fn = next(
                n
                for n in ast.walk(t)
                if isinstance(n, type(above[-1]))
                and getattr(n, "name", None) == getattr(above[-1], "name", None)
                and n.lineno == above[-1].lineno
            )
        if change(ys, fn) is not False and ast.dump(t) != ast.dump(ast.parse(y)):
            out.append(Mutant(op, ast.unparse(ast.fix_missing_locations(t))))

    def name(i: str) -> ast.Name:
        return ast.Name(i, ast.Load())

    if rule == "ladder":

        def cases(f: Callable[[list[ast.match_case]], object]) -> Change:
            return lambda ys, _: f(ys[0].cases)

        def swap_bodies(c: list[ast.match_case]) -> None:
            c[0].body, c[1].body = c[1].body, c[0].body

        def swap_patterns(c: list[ast.match_case]) -> None:
            c[0].pattern, c[1].pattern = c[1].pattern, c[0].pattern

        def drop_case(c: list[ast.match_case]) -> None:
            c.pop()

        def capture(c: list[ast.match_case]) -> None:
            c[-1].pattern = ast.MatchAs(None, "captured")

        def identity(c: list[ast.match_case]) -> bool:
            valued = [k for k in c if isinstance(k.pattern, ast.MatchValue)]
            if valued:
                valued[0].pattern = ast.MatchSingleton(None)
            return bool(valued)

        def literal(c: list[ast.match_case]) -> bool:
            constant = [
                k for k in c if isinstance(k.pattern, ast.MatchValue) and isinstance(k.pattern.value, ast.Constant)
            ]
            if constant:
                v = constant[0].pattern.value.value
                other = v + v if isinstance(v, str | bytes) and v else "other"
                constant[0].pattern = ast.MatchValue(ast.Constant(other))
            return bool(constant)

        def guard(c: list[ast.match_case]) -> None:
            c[0].guard = name("__debug__")

        def drop_alt(c: list[ast.match_case]) -> bool:
            alternatives = [k for k in c if isinstance(k.pattern, ast.MatchOr)]
            if alternatives:
                patterns = alternatives[0].pattern.patterns
                alternatives[0].pattern = patterns[0] if len(patterns) == 2 else ast.MatchOr(patterns[:-1])
            return bool(alternatives)

        def subject(ys: list, _: ast.AST | None) -> None:
            ys[0].subject = name("other_subject")

        for f in (swap_bodies, swap_patterns, drop_case, capture, identity, literal, guard, drop_alt):
            add(f.__name__, cases(f))
        add("subject", subject)
    elif rule == "split":

        def fall(ys: list, _: ast.AST | None) -> None:
            if len(ys[0].body) < 2:
                ys[0].body = [ast.Pass()]
            else:
                ys[0].body.pop()

        def swap_ifs(ys: list, _: ast.AST | None) -> None:
            ys[0].test, ys[1].test = ys[1].test, ys[0].test
            ys[0].body, ys[1].body = ys[1].body, ys[0].body

        add("fall", fall)
        add("swap_ifs", swap_ifs)
    elif rule == "conjunction":

        def reverse(ys: list, _: ast.AST | None) -> None:
            ys[0].test.values.reverse()

        def disjoin(ys: list, _: ast.AST | None) -> None:
            ys[0].test.op = ast.Or()

        def drop_operand(ys: list, _: ast.AST | None) -> None:
            rest = ys[0].test.values[1:]
            ys[0].test = ast.BoolOp(ast.And(), rest) if len(rest) > 1 else rest[0]

        add("reverse", reverse)
        add("disjoin", disjoin)
        add("drop_operand", drop_operand)
    elif rule in ("swap", "default"):

        def conditional(ys: list) -> ast.IfExp:
            return ys[0] if rule == "swap" else ys[0].value

        def arms(ys: list, _: ast.AST | None) -> None:
            e = conditional(ys)
            e.body, e.orelse = e.orelse, e.body

        def unnegate(ys: list, _: ast.AST | None) -> None:
            conditional(ys).test.ops = [ast.Is()]

        def none(ys: list, _: ast.AST | None) -> None:
            conditional(ys).orelse = ast.Constant(None)

        add("unswap" if rule == "swap" else "arms", arms)
        add("unnegate", unnegate)
        if rule == "default":
            add("none", none)
    elif rule == "return":

        def drop_more(_: list, fn: ast.AST | None) -> bool:
            if len(fn.body) > 1:
                fn.body.pop()
                return True
            return False

        def value(_: list, fn: ast.AST | None) -> None:
            fn.body.append(ast.Return(ast.Constant(0)))

        add("drop_more", drop_more)
        add("value", value)
    t = ast.parse(y)
    t.body.insert(0, ast.Expr(ast.Constant("elsewhere")))
    out.append(Mutant("elsewhere", ast.unparse(ast.fix_missing_locations(t))))
    return out


def matches(files: Files) -> int:
    """The `match` statements of files."""
    return sum(isinstance(n, ast.Match) for t in files.values() for n in ast.walk(ast.parse(t)))


def seeded() -> dict:
    """The row of the seeded pairs and of the programs of syntax_pairs.FROZEN."""
    wrong = []
    for pair in syntax_pairs.SEEDED:
        ran = [
            subprocess.run([sys.executable, "-c", t], capture_output=True, text=True) for t in (pair.before, pair.after)
        ]
        ox, oy = ran
        m = Transformation("notation", "m.py", pair.function, (1, 1), rule=pair.rule)
        refusal = validator.check({"m.py": pair.before}, {"m.py": pair.after}, m, {})
        differ = ox.stdout != oy.stdout
        if ox.returncode or oy.returncode or differ != pair.refused or (refusal is not None) != pair.refused:
            wrong.append([pair.name, refusal, differ, ox.stderr, oy.stderr])
    for name, text in syntax_pairs.FROZEN.items():
        before = {"main.py": text}
        every = frozenset(("main.py", u.qualname) for u in analyser.functions(before))
        after, kept = refactor.fixpoint(before, {}, every, PYTHON, THRESHOLD)
        free = [m for m in refactor.fixpoint(before, {}, NONE, PYTHON, THRESHOLD)[1] if m.kind == "notation"]
        if after != before or kept or not free:
            wrong.append(
                [
                    name,
                    f"all functions excluded: {len(kept)} transformations, text changed {after != before}; "
                    f"none excluded: {len(free)} syntax transformations",
                ]
            )
        old, kept = refactor.fixpoint(before, {}, NONE, BEFORE_MATCH, THRESHOLD)
        errors = [e for e in (grammar_error(t, BEFORE_MATCH) for t in old.values()) if e is not None]
        if errors:
            wrong.append(
                [name, f"the fixed point for Python {BEFORE_MATCH} does not parse by its grammar: {errors[0]}"]
            )
        newer = refactor.fixpoint(before, {}, NONE, MATCH, THRESHOLD)[0]
        if matches(old) or any(m.rule == "ladder" for m in kept) or not matches(newer):
            wrong.append([name, f"a match for Python {BEFORE_MATCH}, or none for {MATCH}"])
    return {
        "input": "seeded",
        "cases": len(syntax_pairs.SEEDED),
        "refused": sum(p.refused for p in syntax_pairs.SEEDED),
        "frozen": len(syntax_pairs.FROZEN),
        "wrong": wrong,
    }


def snapshot(name: str, directory: str) -> dict:
    """The row of the snapshot in directory. validator.check is replaced, while the fixed point is computed, by a
    function that records its calls on syntax transformations."""
    before = analyser.program(Path(directory))
    calls: list[tuple[Files, Files, Transformation, str | None]] = []
    check = validator.check

    def recording(x: Files, y: Files, m: Transformation, context: Files) -> str | None:
        refusal = check(x, y, m, context)
        if m.kind == "notation":
            calls.append((x, y, m, refusal))
        return refusal

    validator.check = recording
    after, transformations = refactor.fixpoint(before, {}, NONE, PYTHON, THRESHOLD)
    validator.check = check
    extracted, _ = refactor.extract_for_complexity(before, {}, NONE, PYTHON, THRESHOLD)
    kept = [m for m in transformations if m.kind == "notation"]
    fail, made, survivors, todo = [], collections.Counter(), [], list(kept)
    refusals = collections.Counter()
    for cx, cy, m, refusal in calls:
        if refusal is not None:
            refusals[refusal] += 1
            continue
        if todo and m == todo[0] and cy[m.path] != cx[m.path]:  # the next kept one, at the state it was kept on
            cost_x, cost_y = refactor.cost(cx, THRESHOLD), refactor.cost(cy, THRESHOLD)
            if cost_y[1] < cost_x[1] and cost_y[0] <= cost_x[0]:
                todo.pop(0)
        for mutant in mutants(cx[m.path], cy[m.path], m.rule):
            made[f"{m.rule}.{mutant.operator}"] += 1
            if validator.check(cx, cy | {m.path: mutant.text}, m, {}) is None:
                survivors.append([m.rule, m.unit, mutant.operator])
    if todo:
        fail.append(
            "kept syntax transformations not accepted in order, or not lowering the flagged lines with the "
            f"excess complexity not higher: {len(todo)}"
        )
    if refactor.excess_and_size(after, THRESHOLD)[0] > refactor.excess_and_size(extracted, THRESHOLD)[0]:
        fail.append("the excess complexity after is above that after the complexity extraction stage")
    for f in after:
        if grammar_error(before[f], MATCH) is None:
            error = grammar_error(after[f], MATCH)
            if error is not None:
                fail.append(f"{f} is not Python {MATCH[0]}.{MATCH[1]}: {error}")
    again, more = refactor.fixpoint(after, {}, NONE, PYTHON, THRESHOLD)
    if again != after or more:
        fail.append(f"not idempotent: fixpoint(after) keeps {len(more)} transformations")
    return {
        "input": name,
        "cost_before": refactor.cost(before, THRESHOLD),
        "cost_extracted": refactor.cost(extracted, THRESHOLD),
        "cost_after": refactor.cost(after, THRESHOLD),
        "kept": collections.Counter(m.rule for m in kept),
        "accepted": len(calls) - sum(refusals.values()),
        "refused": refusals,
        "mutants": sum(made.values()),
        "by_operator": made,
        "survivors": survivors,
        "fail": fail,
    }


if __name__ == "__main__":
    print(json.dumps(seeded() if sys.argv[1] == "seeded" else snapshot(sys.argv[1], sys.argv[2])), flush=True)
