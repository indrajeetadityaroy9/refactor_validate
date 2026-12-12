"""Extractions that start at an `elif`: check_elif_chains.py seeded | <seed0> <count>. Prints one JSON line.

The complexity extraction stage may extract the tail of an if/elif chain: the function keeps the tests before the
fragment and the extracted function holds the rest (seeds/elif_chains.py).

seeded: per seeded program, after refactor.extract_for_complexity: some kept extraction starts at an `elif` line, the
excess complexity is 0, the text needs no newer grammar than the program's own (elif_chains.GRAMMAR), the program
prints the same before and after, the stage is idempotent, and every mutant of every accepted step (mutants.mutants;
those of CHAIN_OPERATORS must all occur) is refused.
<seed0> <count>: generated programs of the seeds seed0 .. seed0 + count - 1 (elif_chains.Generator under
elif_chains.Parameters, at the analyser's threshold); each must behave the same before and after on a grid of inputs
(elif_chains.behaviour)."""

import ast
import collections
import json
import random
import sys

import elif_chains
import mutants
from snapshots import NONE, PYTHON, THRESHOLD, Pass, stage_call

from reval.core import refactor, validator

CHAIN_OPERATORS = ("arm_test", "drop_else", "drop_arm", "swap_arms")


def tails(passes: list[Pass]) -> int:
    """The kept extractions whose fragment starts at an `elif` line of their pass's text."""
    return sum(p.base[m.path].split("\n")[m.lines[0] - 1].lstrip().startswith("elif") for p in passes for m in p.kept)


def seeded() -> dict:
    """The row of the seeded programs."""
    fail, made, tailed = [], collections.Counter(), {}
    for name, src in elif_chains.seeds(THRESHOLD).items():
        before = {"m.py": src}
        call = stage_call(before, THRESHOLD)
        after = call.after
        tailed[name] = tails(call.passes)
        if not tailed[name]:
            fail.append(f"{name}: no extraction starts at an elif")
        if refactor.excess_and_size(after, THRESHOLD)[0]:
            fail.append(f"{name}: excess complexity after = {refactor.excess_and_size(after, THRESHOLD)[0]}")
        ast.parse(after["m.py"], feature_version=elif_chains.GRAMMAR)
        ran = mutants.printed(src)
        if ran != mutants.printed(after["m.py"]) or ran.status:
            fail.append(f"{name}: prints differently before and after")
        if refactor.extract_for_complexity(after, {}, NONE, PYTHON, THRESHOLD) != (after, []):
            fail.append(f"{name}: not idempotent")
        for step in mutants.chain(before, THRESHOLD):
            m = step.transformation
            for mutant in mutants.mutants(step.after[m.path], m.helper):
                made[mutant.operator] += 1
                accepted = validator.check(step.before, step.after | {m.path: mutant.text}, m, {}) is None
                if accepted and mutant.operator != mutants.EQUIVALENT:
                    fail.append(f"{name}: survivor {mutant.operator} of {m.helper}")
    if not all(made[op] for op in CHAIN_OPERATORS):
        fail.append(f"not every mutation operator of if/elif chains occurred: {dict(made)}")
    return {"input": "seeded", "fail": fail, "tails": tailed, "mutants": dict(made)}


def generated(seed0: int, count: int) -> dict:
    """The row of the generated programs of the seeds seed0 .. seed0 + count - 1."""
    parameters = elif_chains.Parameters()
    most = parameters.most_arms(THRESHOLD)
    differ, stats = [], collections.Counter()
    for seed in range(seed0, seed0 + count):
        src = elif_chains.Generator(random.Random(seed), parameters, THRESHOLD).program()
        reference = elif_chains.behaviour(src, most, parameters)
        call = stage_call({"m.py": src}, THRESHOLD)
        stats["programs"] += 1
        stats["changed"] += bool(call.kept)
        stats["extractions"] += len(call.kept)
        stats["tails"] += tails(call.passes)
        stats["excess_before"] += refactor.excess_and_size({"m.py": src}, THRESHOLD)[0]
        stats["excess_after"] += refactor.excess_and_size(call.after, THRESHOLD)[0]
        ast.parse(call.after["m.py"], feature_version=elif_chains.GRAMMAR)
        if elif_chains.behaviour(call.after["m.py"], most, parameters) != reference:
            differ.append(seed)
    return {"input": f"{seed0}+{count}", "differ": differ, **stats}


if __name__ == "__main__":
    print(json.dumps(seeded() if sys.argv[1] == "seeded" else generated(int(sys.argv[1]), int(sys.argv[2]))))
