"""The validator on the complexity extraction stage: check_validator.py seeded | <name> <dir>. Prints one JSON line.

seeded: the hand-written pairs of seeds/extraction_pairs.py are decided as stated (mutants.seeded), and each recorded
transformation of seeds/recorded_transformations (a program before and after one transformation that changes what the
program prints, as an earlier version of the stage wrote it) is put to the validator: the files named s* must be
refused; the verdicts on the files named a*, whose difference lies outside assumptions A1 to A4 for some of them, are
reported.

A snapshot: along the fixed point of the stage (snapshots.stage_fixpoint), every kept transformation, as the step from
refactor.emit(base, kept[:j]) to refactor.emit(base, kept[:j + 1]), must be accepted by validator.check; each pass's
chain must end at the pass's output; and every mutant of an accepted extraction (mutants.mutants) must be refused."""

import collections
import dataclasses
import json
import sys
from pathlib import Path

import mutants
from snapshots import NONE, PYTHON, THRESHOLD, stage_fixpoint

from reval.core import analyser, refactor, validator
from reval.core.refactor import Transformation

RECORDED = Path(__file__).resolve().parent.parent / "seeds" / "recorded_transformations"


def seeded() -> dict:
    """The row of the seeded pairs and of the recorded transformations."""
    wrong, log = mutants.seeded()
    recorded = {}
    # a record of a kind the stage no longer writes keeps the fields a transformation still has
    fields = {f.name for f in dataclasses.fields(Transformation)}
    for f in sorted(RECORDED.glob("*.json")):
        d = json.loads(f.read_text())
        m = {k: tuple(v) if isinstance(v, list) else v for k, v in d["move"].items() if k in fields}
        refusal = validator.check(d["x"], d["y"], Transformation(**m), {})
        now = refactor.extract_for_complexity(d["x"], {}, NONE, PYTHON, d["ell"])[1]
        recorded[f.stem] = {"refused": refusal, "transformations_now": len(now)}
    return {"input": "seeded", "seeded_wrong": wrong, "seeded_log": log, "recorded": recorded}


def snapshot(name: str, directory: str) -> dict:
    """The row of the snapshot in directory."""
    fixpoint = stage_fixpoint(analyser.program(Path(directory)), THRESHOLD)
    steps, refused, chain_end, made, survivors, equivalent = 0, [], True, collections.Counter(), [], 0
    for p in fixpoint.passes:
        cur = p.base
        for j, m in enumerate(p.kept):
            nxt = refactor.emit(p.base, p.kept[: j + 1], NONE, {}, THRESHOLD)
            steps += 1
            refusal = validator.check(cur, nxt, m, {})
            if refusal is not None:
                refused.append([m.kind, m.unit, m.helper, refusal])
            elif m.kind == "outline":
                for mutant in mutants.mutants(nxt[m.path], m.helper):
                    made[mutant.operator] += 1
                    if validator.check(cur, nxt | {m.path: mutant.text}, m, {}) is None:
                        if mutant.operator == mutants.EQUIVALENT:
                            equivalent += 1
                        else:
                            survivors.append([m.helper, mutant.operator])
            cur = nxt
        chain_end &= cur == p.out
    return {
        "input": name,
        "steps": steps,
        "kept_refused": refused,
        "chain_ends_at_output": chain_end,
        "mutants": sum(made.values()),
        "by_operator": dict(made),
        "survivors": survivors,
        "equivalent_accepted": equivalent,
    }


if __name__ == "__main__":
    print(json.dumps(seeded() if sys.argv[1] == "seeded" else snapshot(sys.argv[1], sys.argv[2])))
