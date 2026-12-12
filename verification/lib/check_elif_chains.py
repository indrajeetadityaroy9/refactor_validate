"""Extractions that start at an `elif`: check_elif_chains.py seeded | <seed0> <count>. Prints one JSON line.

The complexity extraction stage may extract the tail of an if/elif chain: the function keeps the tests before the
fragment and the extracted function holds the rest (seeds/elif_chains.py).

seeded: per seeded program, after refactor.extract_for_complexity: some kept extraction starts at an `elif` line, the
excess complexity is 0, the text is Python 3.8 syntax, the program prints the same before and after, the stage is
idempotent, and every mutant of every accepted step (mutants.mutants; those of CHAIN_OPERATORS must all occur) is
refused.
<seed0> <count>: generated programs of the seeds seed0 .. seed0 + count - 1; each must behave the same before and
after on a grid of inputs (elif_chains.behaviour)."""

import ast
import collections
import json
import random
import sys

import elif_chains
import mutants
from snapshots import stage_passes

from reval.core import analyser, refactor, validator

CHAIN_OPERATORS = ("arm_test", "drop_else", "drop_arm", "swap_arms")
PYTHON = sys.version_info[:2]


def tails(passes: list) -> int:
    """The kept extractions whose fragment starts at an `elif` line of their pass's text."""
    return sum(
        base[m.path].split("\n")[m.lines[0] - 1].lstrip().startswith("elif") for base, kept, _ in passes for m in kept
    )


if sys.argv[1] == "seeded":
    fail, made, tailed = [], collections.Counter(), {}
    for name, src in elif_chains.seeds(2 * analyser.THRESHOLD + 3):
        before = {"m.py": src}
        after, kept, passes = stage_passes(before)
        tailed[name] = tails(passes)
        if not tailed[name]:
            fail.append(f"{name}: no extraction starts at an elif")
        if refactor.excess_and_size(after)[0]:
            fail.append(f"{name}: excess complexity after = {refactor.excess_and_size(after)[0]}")
        ast.parse(after["m.py"], feature_version=(3, 8))
        if mutants.printed(src) != mutants.printed(after["m.py"]) or mutants.printed(src)[0]:
            fail.append(f"{name}: prints differently before and after")
        if refactor.extract_for_complexity(after, {}, frozenset(), PYTHON) != (after, []):
            fail.append(f"{name}: not idempotent")
        for cur, nxt, m in mutants.chain(before):
            for op, text in mutants.mutants(nxt[m.path], m.helper):
                made[op] += 1
                if validator.check(cur, nxt | {m.path: text}, m, {}) is None and op != mutants.EQUIVALENT:
                    fail.append(f"{name}: survivor {op} of {m.helper}")
    if not all(made[op] for op in CHAIN_OPERATORS):
        fail.append(f"not every mutation operator of if/elif chains occurred: {dict(made)}")
    print(json.dumps({"input": "seeded", "fail": fail, "tails": tailed, "mutants": dict(made)}))
else:
    seed0, count = int(sys.argv[1]), int(sys.argv[2])
    lo, hi = analyser.THRESHOLD + 1, 3 * analyser.THRESHOLD
    differ, stats = [], collections.Counter()
    for seed in range(seed0, seed0 + count):
        src = elif_chains.Generator(random.Random(seed), lo, hi).program()
        reference = elif_chains.behaviour(src, hi)
        after, kept, passes = stage_passes({"m.py": src})
        stats["programs"] += 1
        stats["changed"] += bool(kept)
        stats["extractions"] += len(kept)
        stats["tails"] += tails(passes)
        stats["excess_before"] += refactor.excess_and_size({"m.py": src})[0]
        stats["excess_after"] += refactor.excess_and_size(after)[0]
        ast.parse(after["m.py"], feature_version=(3, 8))
        if elif_chains.behaviour(after["m.py"], hi) != reference:
            differ.append(seed)
    print(json.dumps({"input": f"{seed0}+{count}", "differ": differ, **stats}))
