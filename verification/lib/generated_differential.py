"""The three stages on generated programs:
generated_differential.py <seed0> <count> <out.jsonl> <bits> <threshold>... [--mutants] [--late]. Not part of run_all.sh.

Programs of seeds/program_grammar.py under its Parameters (--late: its late profile, where fragments leave names bound
on some paths only). Per seed (seed0 .. seed0 + count - 1) and threshold given (low ones, so that extractions are
selected wherever they can be): the program before and after refactor.fixpoint are run on every assignment of <bits>
condition bits and must agree on what `unit` returns or raises and on the trace (otherwise the row has "differ"); the
bound of the complexity extraction stage (functions created <= excess complexity removed) and idempotence are checked
on the way. An exception of the stages on a program is recorded in its row ("error") and counted. One JSON row per
(seed, threshold) is written to <out.jsonl>, with a digest of the program after, so that two versions of the code can
be compared; a summary is printed. With --mutants, every extraction accepted along the complexity extraction stage is
mutated (mutants.mutants): a mutant the validator accepts must behave as the original does (an equivalent mutant; one
that raises where it is run does not), else it is a survivor."""

import collections
import hashlib
import json
import random
import sys
import traceback

import mutants
import program_grammar as grammar
from snapshots import NONE, PYTHON, stage_fixpoint

from reval.core import refactor, validator

HEAD = len(grammar.PRELUDE)  # every program starts with the prelude: a row shows what follows it


def main(seed0: int, count: int, out: str, bits: int, thresholds: list[int], mutate: bool, late: bool) -> None:
    """The test of the module docstring; writes the rows to the file `out` and prints the summary."""
    parameters, inputs = grammar.Parameters(late=late), grammar.assignments(bits)
    stats: collections.Counter = collections.Counter()
    with open(out, "w") as rows:
        for seed in range(seed0, seed0 + count):
            src = grammar.Generator(random.Random(seed), parameters).program()
            try:
                reference = grammar.behaviour(src, inputs)
            except SyntaxError:  # the grammar draws texts that do not compile
                stats["not a program"] += 1
                continue
            for threshold in thresholds:
                row = {"seed": seed, "threshold": threshold}
                try:
                    after, kept = refactor.fixpoint({"m.py": src}, {}, NONE, PYTHON, threshold)
                    excess_before = refactor.excess_and_size({"m.py": src}, threshold)[0]
                    excess_after = refactor.excess_and_size(after, threshold)[0]
                    row |= {
                        "transformations": len(kept),
                        "excess": [excess_before, excess_after],
                        "sha": hashlib.sha1(after["m.py"].encode()).hexdigest()[:12],
                        "sentinels": after["m.py"].count(" = []\n") - src.count(" = []\n"),
                    }
                    extracted = stage_fixpoint({"m.py": src}, threshold)
                    created = sum(len(p.kept) for p in extracted.passes)
                    if created > excess_before - refactor.excess_and_size(extracted.after, threshold)[0]:
                        row["bound"] = False
                    if kept and refactor.fixpoint(after, {}, NONE, PYTHON, threshold) != (after, []):
                        row["idempotent"] = False
                    if kept:
                        got = grammar.behaviour(after["m.py"], inputs)
                        if got != reference:
                            i = next(i for i, (a, b) in enumerate(zip(reference, got, strict=True)) if a != b)
                            row["differ"] = {
                                "bits": inputs[i],
                                "before": repr(reference[i]),
                                "after": repr(got[i]),
                                "src": src[HEAD:],
                                "out": after["m.py"][HEAD:],
                            }
                    if mutate and kept:
                        for step in mutants.chain({"m.py": src}, threshold):
                            m = step.transformation
                            for mutant in mutants.mutants(step.after[m.path], m.helper):
                                stats["mutants"] += 1
                                if validator.check(step.before, step.after | {m.path: mutant.text}, m, {}) is not None:
                                    stats["mutants refused"] += 1
                                    continue
                                try:
                                    same = grammar.behaviour(mutant.text, inputs) == reference
                                except Exception:
                                    same = False
                                stats["mutants accepted, equivalent"] += same
                                if not same:
                                    row.setdefault("survivors", []).append(
                                        {
                                            "operator": mutant.operator,
                                            "extracted": m.helper,
                                            "mutant": mutant.text[HEAD:],
                                        }
                                    )
                except Exception:
                    row["error"] = traceback.format_exc() + src[HEAD:]
                stats["programs"] += 1
                stats["changed"] += bool(row.get("transformations"))
                stats["transformations"] += row.get("transformations", 0)
                stats["with a sentinel"] += bool(row.get("sentinels"))
                for k in ("differ", "error", "survivors"):
                    stats[k] += len(row[k]) if k == "survivors" and k in row else k in row
                stats["bound broken"] += row.get("bound") is False
                stats["not idempotent"] += row.get("idempotent") is False
                print(json.dumps(row), file=rows, flush=True)
    print(json.dumps({"summary": dict(stats)}))


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    main(
        int(args[0]),
        int(args[1]),
        args[2],
        int(args[3]),
        [int(a) for a in args[4:]],
        "--mutants" in sys.argv,
        "--late" in sys.argv,
    )
