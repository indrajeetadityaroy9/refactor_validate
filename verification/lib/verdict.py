"""The verdict of the full verification run: verdict.py <output directory> <number of snapshots>.

Reads the JSON lines the checks wrote (<check>.jsonl) and prints {"verdict": "PASS" | "FAIL", "fail": [...],
"info": [...]}, then one line per snapshot. The verdict is PASS iff every check reported every input and no failure:
  check_extraction_accounting   no accounting failure and the stage idempotent, on every snapshot
  check_validator               the seeded pairs decided as stated; the recorded transformations named s* refused;
                                on every snapshot every kept transformation accepted, each pass's chain ending at
                                its output, and no mutant accepted
  check_seeded_programs         its own verdict PASS
  check_syntax_transformations  the seeded pairs decided as stated; no failure and no surviving mutant on any snapshot
  check_flagged_extraction      no failure and no surviving mutant on any snapshot
  check_elif_chains             no failure on the seeded programs; 2,000 generated programs, none differing
  check_closure_variables       at least 300 generated programs, none differing, no error, no surviving mutant, some
                                extraction passing a variable by value, the last program always a fixed point.
"info" holds the counts. Exit status 0 iff PASS."""

import json
import sys
from pathlib import Path

OUT, SNAPSHOTS = Path(sys.argv[1]), int(sys.argv[2])
fail, info = [], []


def rows(check):
    """The JSON lines of a check's output; a check that wrote no file fails the run."""
    f = OUT / f"{check}.jsonl"
    if not f.exists():
        fail.append(f"{check}: no output")
        return []
    return [json.loads(line) for line in f.open() if line.startswith("{")]


def stderr(check):
    return (OUT / f"{check}.err").read_text()[-400:]


def split(check):
    """(the row of the input "seeded" or None, the other rows)."""
    rs = rows(check)
    seeded = [r for r in rs if r["input"] == "seeded"]
    return (seeded[0] if seeded else None), [r for r in rs if r["input"] != "seeded"]


def total(rs, key):
    return sum(len(r[key]) if isinstance(r[key], list) else r[key] for r in rs)


accounting = rows("check_extraction_accounting")
if not_idempotent := [r["snapshot"] for r in accounting if not r["idempotent"]]:
    fail.append(f"accounting: the complexity extraction stage is not idempotent on {not_idempotent}")
if len(accounting) != SNAPSHOTS or any(r["fail"] for r in accounting):
    fail.append(
        f"accounting: {[(r['snapshot'], r['fail']) for r in accounting if r['fail']]} "
        f"({len(accounting)} snapshots of {SNAPSHOTS}; {stderr('check_extraction_accounting')})"
    )
excess_before = sum(r["excess_size_before"][0] for r in accounting)
excess_after = sum(r["excess_size_after"][0] for r in accounting)
info.append(
    f"accounting: {total(accounting, 'extractions')} functions created <= excess complexity removed "
    f"{excess_before - excess_after}; excess complexity {excess_before} -> {excess_after}, 0 after on "
    f"{sum(r['excess_size_after'][0] == 0 for r in accounting)}/{SNAPSHOTS}; passes to the fixed point "
    f"{[r['passes'] for r in accounting]}"
)

seeded, runs = split("check_validator")
if seeded is None or seeded["seeded_wrong"]:
    fail.append(f"validator, seeded pairs: {seeded['seeded_wrong'] if seeded else 'no result'}")
if seeded:
    recorded = seeded["recorded"]
    if accepted := [k for k, v in recorded.items() if k.startswith("s") and v["refused"] is None]:
        fail.append(f"validator, recorded unsound transformations accepted: {accepted}")
    info.append(
        "validator, recorded transformations reported: "
        + "; ".join(
            f"{k}: {'refused' if v['refused'] else 'ACCEPTED'}" for k, v in recorded.items() if k.startswith("a")
        )
    )
for r in runs:
    if r["kept_refused"] or not r["chain_ends_at_output"] or r["survivors"]:
        fail.append(
            f"validator {r['input']}: refused kept {r['kept_refused'][:2]}, chain ends at output "
            f"{r['chain_ends_at_output']}, survivors {r['survivors'][:4]}"
        )
if len(runs) != SNAPSHOTS:
    fail.append(f"validator: {len(runs)} snapshots of {SNAPSHOTS} reported ({stderr('check_validator')})")
info.append(
    f"validator: {total(runs, 'steps')} chain steps, {total(runs, 'mutants')} mutants, "
    f"{total(runs, 'survivors')} survivors, equivalent mutants accepted {total(runs, 'equivalent_accepted')}"
)

programs = rows("check_seeded_programs")
verdicts = [r for r in programs if "verdict" in r]
if not verdicts or verdicts[-1]["verdict"] != "PASS":
    fail.append(
        f"seeded programs: {verdicts[-1]['fail'] if verdicts else 'no result'} ({stderr('check_seeded_programs')})"
    )
generators = [r for r in programs if "generator" in r]
frozen = [r for r in programs if "frozen" in r]
info.append(
    "seeded programs: stack depth after/before: "
    + ", ".join(
        f"{r['recursion']}@{r['threshold']} d{r['call_depth']} {r['depth_after']}/{r['depth_before']}"
        for r in programs
        if "recursion" in r
    )
    + f"; generators: {total(generators, 'differing_drives')} differing drives, yield from written in "
    f"{total(generators, 'yield_from')}; frozen functions changed: {total(frozen, 'changed')}"
)

seeded, runs = split("check_syntax_transformations")
if seeded is None or seeded["wrong"]:
    fail.append(f"syntax, seeded pairs: {seeded['wrong'] if seeded else 'no result'}")
for r in runs:
    if r["fail"] or r["survivors"]:
        fail.append(f"syntax {r['input']}: {r['fail']}, survivors {r['survivors'][:4]}")
if len(runs) != SNAPSHOTS:
    fail.append(f"syntax: {len(runs)} snapshots of {SNAPSHOTS} reported ({stderr('check_syntax_transformations')})")
kept = {}
for r in runs:
    for rule, n in r["kept"].items():
        kept[rule] = kept.get(rule, 0) + n
info.append(
    f"syntax: seeded {seeded['cases'] if seeded else 0} pairs ({seeded['refused'] if seeded else 0} unsound, "
    f"refused); kept {kept}; flagged lines {sum(r['cost_extracted'][1] for r in runs)} after the complexity "
    f"extraction stage -> {sum(r['cost_after'][1] for r in runs)}; excess complexity "
    f"{sum(r['cost_extracted'][0] for r in runs)} -> {sum(r['cost_after'][0] for r in runs)}; "
    f"{total(runs, 'mutants')} mutants, {total(runs, 'survivors')} survivors"
)

flagged = rows("check_flagged_extraction")
for r in flagged:
    if r["fail"] or r["survivors"]:
        fail.append(f"flagged {r['input']}: {r['fail']}, survivors {r['survivors'][:4]}")
if len(flagged) != SNAPSHOTS:
    fail.append(f"flagged: {len(flagged)} snapshots of {SNAPSHOTS} reported ({stderr('check_flagged_extraction')})")
info.append(
    f"flagged: candidate extractions erasing a warning {total(flagged, 'erasing')}, thinning one "
    f"{total(flagged, 'thinning')}, confining one {total(flagged, 'confining')}; selected "
    f"{total(flagged, 'selected')}, created {total(flagged, 'created')} <= flagged functions "
    f"{total(flagged, 'flagged_functions')}, warnings {total(flagged, 'warnings')}; "
    f"{total(flagged, 'mutants')} mutants, {total(flagged, 'survivors')} survivors; flagged lines "
    f"{sum(r['cost_before'][1] for r in flagged)} before, {sum(r['cost_extracted'][1] for r in flagged)} after "
    f"the complexity extraction stage, {sum(r['cost_after'][1] for r in flagged)} after; more flagged lines "
    f"after than before on {[r['input'] for r in flagged if r['cost_after'][1] > r['cost_before'][1]]}; "
    f"seconds of the stage {[r['stage_secs'] for r in flagged]}"
)

seeded, runs = split("check_elif_chains")
if seeded is None or seeded["fail"]:
    fail.append(f"elif chains, seeded: {seeded['fail'] if seeded else 'no result'}")
if any(r["differ"] for r in runs) or total(runs, "programs") < 2000:
    fail.append(
        f"elif chains, generated: differ {[(r['input'], r['differ']) for r in runs if r['differ']]}, "
        f"{total(runs, 'programs')} programs ({stderr('check_elif_chains')})"
    )
chain_operators = ("arm_test", "drop_else", "drop_arm", "swap_arms")
info.append(
    f"elif chains: seeded extractions starting at an elif {seeded['tails'] if seeded else None}, mutants "
    f"{ {k: v for k, v in seeded['mutants'].items() if k in chain_operators} if seeded else None }; "
    f"generated {total(runs, 'programs')} programs, {total(runs, 'extractions')} extractions "
    f"({total(runs, 'tails')} starting at an elif), excess complexity {total(runs, 'excess_before')} -> "
    f"{total(runs, 'excess_after')}, {total(runs, 'differ')} differing"
)

closures = rows("check_closure_variables")
count, by_value = total(closures, "programs"), sum(r.get("by value", 0) for r in closures)
bad = {
    k: [x for r in closures for x in r[k]][:4] for k in ("differ", "errors", "survivors") if any(r[k] for r in closures)
}
if bad or count < 300 or not by_value or any(r.get("not idempotent") for r in closures):
    fail.append(
        f"closure variables: {bad}, {count} programs, {by_value} extractions by value, not idempotent "
        f"{sum(r.get('not idempotent', 0) for r in closures)} ({stderr('check_closure_variables')})"
    )
owner = {}
for r in closures:
    for op, (made, refused) in r["mutants"].items():
        owner[op] = [owner.get(op, [0, 0])[0] + made, owner.get(op, [0, 0])[1] + refused]
info.append(
    f"closure variables: {count} generated programs, {sum(r.get('extractions', 0) for r in closures)} "
    f"extractions, {by_value} passing a variable of the enclosing function by value, "
    f"{total(closures, 'differ')} differing; mutants of the enclosing function (made, refused) {owner}, "
    f"survivors {total(closures, 'survivors')}"
)

print(json.dumps({"verdict": "FAIL" if fail else "PASS", "fail": fail, "info": info}, indent=1))
for r in sorted(accounting, key=lambda r: r["snapshot"]):
    print(
        r["snapshot"],
        "excess complexity",
        r["excess_size_before"][0],
        "->",
        r["excess_size_after"][0],
        "extractions",
        r["extractions"],
    )
sys.exit(bool(fail))
