"""The three stages on generated programs: generated_differential.py <seed0> <count> <out.jsonl> [threshold ...]
[--mutants] [--late]. Not part of run_all.sh.

Programs of seeds/program_grammar.py (--late: its late profile, where fragments leave names bound on some paths only).
Per seed and threshold (default 2 and 3, so that extractions are selected wherever they can be): the program before and
after refactor.fixpoint are run on every assignment of the conditions' bits and must agree on what `unit` returns or
raises and on the trace (otherwise the row has "differ"); the bound of the complexity extraction stage (functions
created <= excess complexity removed) and idempotence are checked on the way. One JSON row per (seed, threshold) is
written to <out.jsonl>, with a digest of the program after, so that two versions of the code can be compared; a summary
is printed. With --mutants, every extraction accepted along the complexity extraction stage is mutated
(mutants.mutants): a mutant the validator accepts must behave as the original does (an equivalent mutant), else it is a
survivor."""

import collections
import hashlib
import itertools
import json
import random
import sys
import traceback

import mutants
import program_grammar as grammar
from snapshots import stage_fixpoint

from reval.core import analyser, refactor, validator

BITS = list(itertools.product([False, True], repeat=4))
NONE = frozenset()  # no function excluded from refactoring


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    mutate, late = "--mutants" in sys.argv, "--late" in sys.argv
    seed0, count, out = int(args[0]), int(args[1]), open(args[2], "w")
    thresholds = [int(a) for a in args[3:]] or [2, 3]
    stats: collections.Counter = collections.Counter()
    for seed in range(seed0, seed0 + count):
        src = grammar.Generator(random.Random(seed), late).program()
        try:
            reference = grammar.behaviour(src, BITS)
        except SyntaxError:
            stats["not a program"] += 1
            continue
        for threshold in thresholds:
            analyser.THRESHOLD = threshold
            refactor._program.cache_clear()
            row = {"seed": seed, "threshold": threshold}
            try:
                after, kept = refactor.fixpoint({"m.py": src}, {}, NONE, sys.version_info[:2])
                excess_before = refactor.excess_and_size({"m.py": src})[0]
                excess_after = refactor.excess_and_size(after)[0]
                row |= {
                    "transformations": len(kept),
                    "excess": [excess_before, excess_after],
                    "sha": hashlib.sha1(after["m.py"].encode()).hexdigest()[:12],
                    "sentinels": after["m.py"].count(" = []\n") - src.count(" = []\n"),
                }
                extracted, passes = stage_fixpoint({"m.py": src})
                if sum(len(ms) for _, ms, _ in passes) > excess_before - refactor.excess_and_size(extracted)[0]:
                    row["bound"] = False
                if kept and refactor.fixpoint(after, {}, NONE, sys.version_info[:2]) != (after, []):
                    row["idempotent"] = False
                if kept and (got := grammar.behaviour(after["m.py"], BITS)) != reference:
                    i = next(i for i, (a, b) in enumerate(zip(reference, got, strict=True)) if a != b)
                    row["differ"] = {
                        "bits": BITS[i],
                        "before": repr(reference[i])[:600],
                        "after": repr(got[i])[:600],
                        "src": src[len(grammar.PRELUDE) :],
                        "out": after["m.py"][len(grammar.PRELUDE) :],
                    }
                if mutate and kept:
                    for a, b, m in mutants.chain({"m.py": src}):
                        for op, mut in mutants.mutants(b[m.path], m.helper):
                            stats["mutants"] += 1
                            if validator.check(a, b | {m.path: mut}, m, {}) is not None:
                                stats["mutants refused"] += 1
                                continue
                            try:
                                same = grammar.behaviour(mut, BITS) == reference
                            except Exception:
                                same = False
                            stats["mutants accepted, equivalent"] += same
                            if not same:
                                row.setdefault("survivors", []).append(
                                    {"operator": op, "extracted": m.helper, "mutant": mut[len(grammar.PRELUDE) :]}
                                )
            except Exception:
                row["error"] = traceback.format_exc()[-1500:] + src[len(grammar.PRELUDE) :]
            stats["programs"] += 1
            stats["changed"] += bool(row.get("transformations"))
            stats["transformations"] += row.get("transformations", 0)
            stats["with a sentinel"] += bool(row.get("sentinels"))
            for k in ("differ", "error", "survivors"):
                stats[k] += len(row[k]) if k == "survivors" and k in row else k in row
            stats["bound broken"] += row.get("bound") is False
            stats["not idempotent"] += row.get("idempotent") is False
            print(json.dumps(row), file=out, flush=True)
    print(json.dumps({"summary": dict(stats)}))


main()
