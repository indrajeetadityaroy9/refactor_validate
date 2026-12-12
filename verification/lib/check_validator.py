"""The validator on the complexity extraction stage: check_validator.py seeded | <name> <dir>. Prints one JSON line.

seeded: the hand-written pairs of mutants.SEEDED are decided as stated (mutants.seeded), and each recorded
transformation of seeds/recorded_transformations (a program before and after one transformation that changes what the
program prints, as an earlier version of the stage wrote it) is put to the validator: the files named s* must be
refused; the verdicts on the files named a*, whose difference lies outside assumptions A1 to A4 for some of them, are
reported.

A snapshot: along the fixed point of the stage (snapshots.stage_fixpoint), every kept transformation, as the step from
refactor.emit(base, kept[:j]) to refactor.emit(base, kept[:j + 1]), must be accepted by validator.check; each pass's
chain must end at the pass's output; and every mutant of an accepted extraction (mutants.mutants) must be refused."""

import collections
import contextlib
import io
import json
import sys
from pathlib import Path

import mutants
from snapshots import stage_fixpoint

from reval.core import analyser, refactor, validator

RECORDED = Path(__file__).resolve().parent.parent / "seeds" / "recorded_transformations"

if sys.argv[1] == "seeded":
    log = io.StringIO()
    with contextlib.redirect_stdout(log):
        wrong = mutants.seeded()
    recorded = {}
    # a record of a kind the stage no longer writes keeps the fields a transformation still has
    fields = refactor.Transformation.__dataclass_fields__
    for f in sorted(RECORDED.glob("*.json")):
        d = json.loads(f.read_text())
        m = {k: tuple(v) if isinstance(v, list) else v for k, v in d["move"].items() if k in fields}
        refusal = validator.check(d["x"], d["y"], refactor.Transformation(**m), {})
        analyser.THRESHOLD = d["ell"]
        refactor._program.cache_clear()
        now = refactor.extract_for_complexity(d["x"], {}, frozenset(), sys.version_info[:2])[1]
        recorded[f.stem] = {"refused": refusal, "transformations_now": len(now)}
    print(json.dumps({"input": "seeded", "seeded_wrong": wrong, "seeded_log": log.getvalue(), "recorded": recorded}))
    sys.exit(0)
name, files = sys.argv[1], analyser.program(Path(sys.argv[2]))
after, passes = stage_fixpoint(files)
steps, refused, chain_end, made, survivors, equivalent = 0, [], True, collections.Counter(), [], 0
for base, kept, out in passes:
    cur = base
    for j, m in enumerate(kept):
        nxt = refactor.emit(base, kept[: j + 1], frozenset(), {})
        steps += 1
        if (refusal := validator.check(cur, nxt, m, {})) is not None:
            refused.append([m.kind, m.unit, m.helper, refusal[:200]])
        elif m.kind == "outline":
            for op, text in mutants.mutants(nxt[m.path], m.helper):
                made[op] += 1
                if validator.check(cur, nxt | {m.path: text}, m, {}) is None:
                    if op == mutants.EQUIVALENT:
                        equivalent += 1
                    else:
                        survivors.append([m.helper, op])
        cur = nxt
    chain_end &= cur == out
print(
    json.dumps(
        {
            "input": name,
            "steps": steps,
            "kept_refused": refused,
            "chain_ends_at_output": chain_end,
            "mutants": sum(made.values()),
            "by_operator": dict(made),
            "survivors": survivors,
            "equivalent_accepted": equivalent,
        }
    )
)
