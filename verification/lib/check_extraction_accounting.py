"""The complexity extraction stage accounts for every change it makes: check_extraction_accounting.py <name> <dir>.

On the snapshot in <dir> (before), with `after` the stage's fixed point (snapshots.stage_calls), each exact:
  bound        the functions created are at most the excess complexity removed: every extraction lowers it
  functions    per pass, the analyser's functions are those of the pass's base plus one per extraction
  moved        a def or class of `before` that is absent from `after` stands whole inside an extracted function
  changed      a def whose text changed is the origin of an extraction, or encloses one
  outside      the statements outside function bodies (top level, class bodies) are equal up to the extracted
               functions and their sentinel statements (snapshots.sentinels)
  files        only the files of the listed transformations change
  idempotent   the stage applied to its own output returns it with no transformation.
Prints one JSON line."""

import hashlib
import json
import sys
import time
from pathlib import Path

from snapshots import definitions, skeleton, stage_calls

from reval.core import analyser, refactor

name, directory = sys.argv[1], Path(sys.argv[2])
t0 = time.monotonic()
before = analyser.program(directory)
after, passes, calls = stage_calls(before)
kept = [m for _, ms, _ in passes for m in ms]
excess_before, size_before = refactor.excess_and_size(before)
excess_after, size_after = refactor.excess_and_size(after)
fail = []
if len(kept) > excess_before - excess_after:
    fail.append(f"created {len(kept)} > excess complexity removed {excess_before - excess_after}")
changed = {f for f in before if before[f] != after.get(f)} | (after.keys() - before.keys())
if changed - {m.path for m in kept}:
    fail.append(f"files changed with no transformation: {sorted(changed - {m.path for m in kept})}")
extracted = {(m.path, m.helper) for m in kept}
for f in before:
    defs_before, defs_after = definitions(before[f]), definitions(after[f])
    origins = {m.unit for m in kept if m.path == f}
    for q in defs_before.keys() - defs_after.keys():
        last = q.rsplit(".", 1)[-1]
        # moved whole into an extracted function (and maybe the origin of a later extraction there)
        if not any(
            k.startswith(h + ".") and k.rsplit(".", 1)[-1] == last and (defs_after[k] == defs_before[q] or k in origins)
            for (g, h) in extracted
            if g == f
            for k in defs_after
        ):
            fail.append(f"{f}:{q} absent after with no listed transformation")
    touched = set(origins)
    touched |= {q.rsplit(".", k)[0] for q in set(touched) for k in range(1, q.count(".") + 1)}
    for q in defs_before.keys() & defs_after.keys():
        if defs_before[q] != defs_after[q] and q not in touched:
            fail.append(f"{f}:{q} changed with no listed transformation")
    if skeleton(before[f]) != skeleton(after[f], frozenset(h for g, h in extracted if g == f), original=before[f]):
        fail.append(f"{f}: statements outside function bodies differ beyond the listed transformations")
for base, ms, out in passes:
    n_base, n_out = len(analyser.functions(base)), len(analyser.functions(out))
    if n_out != n_base + len(ms):
        fail.append(f"functions {n_base} -> {n_out} != + {len(ms)} extractions")
first = calls[0][1]
if len(calls) > 1 and calls[1][0] == first:
    second, again = calls[1][1], calls[1][2]
else:
    second, again = refactor.extract_for_complexity(first, {}, frozenset(), sys.version_info[:2])
print(
    json.dumps(
        {
            "snapshot": name,
            "excess_size_before": [excess_before, size_before],
            "excess_size_after": [excess_after, size_after],
            "passes": len(passes),
            "extractions": len(kept),
            "functions": [len(analyser.functions(before)), len(analyser.functions(after))],
            "idempotent": second == first and not again,
            "second_call_transformations": len(again),
            "fail": fail,
            "secs": round(time.monotonic() - t0, 2),
            "after_sha": hashlib.sha1(json.dumps(sorted(after.items())).encode()).hexdigest()[:12],
        }
    ),
    flush=True,
)
