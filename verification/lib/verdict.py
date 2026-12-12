"""The verdict of the full verification run:
verdict.py <output directory> <snapshots> <elif programs> <closure programs>.

Reads the JSON lines the checks wrote (<check>.jsonl) and prints {"verdict": "PASS" | "FAIL", "fail": [...],
"info": [...]}, then one line per snapshot. The verdict is PASS iff every check reported every input and no failure:
  check_extraction_accounting   no accounting failure and the stage idempotent, on each of the <snapshots> snapshots
  check_validator               the seeded pairs decided as stated; the recorded transformations named s* refused;
                                on every snapshot every kept transformation accepted, each pass's chain ending at
                                its output, and no mutant accepted
  check_seeded_programs         its own verdict PASS
  check_syntax_transformations  the seeded pairs decided as stated; no failure and no surviving mutant on any snapshot
  check_flagged_extraction      no failure and no surviving mutant on any snapshot
  check_elif_chains             no failure on the seeded programs; <elif programs> generated programs, none differing
  check_closure_variables       at least <closure programs> generated programs, none differing, no error, no
                                surviving mutant, some extraction passing a variable by value, the last program
                                always a fixed point.
A check that stopped before it reported an input leaves a row out: the failure then quotes its standard error.
"info" holds the counts. Exit status 0 iff PASS."""

import dataclasses
import json
import sys
from pathlib import Path

CHAIN_OPERATORS = ("arm_test", "drop_else", "drop_arm", "swap_arms")  # the mutation operators of if/elif chains


@dataclasses.dataclass(frozen=True, slots=True)
class Run:
    """The output directory of a run and what it was to cover; fail and info are written by the checks' verdicts."""

    out: Path
    snapshots: int  # the snapshots every snapshot check must report
    elif_programs: int  # the generated programs check_elif_chains must report
    closure_programs: int  # the least number of generated programs check_closure_variables must report
    fail: list[str]
    info: list[str]

    def rows(self, check: str) -> list[dict]:
        """The JSON lines of a check's output."""
        with (self.out / f"{check}.jsonl").open() as f:
            return [json.loads(line) for line in f]

    def stderr(self, check: str) -> str:
        return (self.out / f"{check}.err").read_text()

    def split(self, check: str) -> tuple[dict | None, list[dict]]:
        """(the row of the input "seeded", None when the check did not report it; the other rows)."""
        rs = self.rows(check)
        seeded = [r for r in rs if r["input"] == "seeded"]
        return (seeded[0] if seeded else None), [r for r in rs if r["input"] != "seeded"]


def total(rs: list[dict], key: str) -> int:
    """The sum over the rows of a count, or of the length of a list."""
    return sum(len(r[key]) if isinstance(r[key], list) else r[key] for r in rs)


def accounting(run: Run) -> list[dict]:
    """The verdict on check_extraction_accounting; returns its rows."""
    rows = run.rows("check_extraction_accounting")
    not_idempotent = [r["snapshot"] for r in rows if not r["idempotent"]]
    if not_idempotent:
        run.fail.append(f"accounting: the complexity extraction stage is not idempotent on {not_idempotent}")
    if len(rows) != run.snapshots or any(r["fail"] for r in rows):
        run.fail.append(
            f"accounting: {[(r['snapshot'], r['fail']) for r in rows if r['fail']]} "
            f"({len(rows)} snapshots of {run.snapshots}; {run.stderr('check_extraction_accounting')})"
        )
    excess_before = sum(r["excess_size_before"][0] for r in rows)
    excess_after = sum(r["excess_size_after"][0] for r in rows)
    run.info.append(
        f"accounting: {total(rows, 'extractions')} functions created <= excess complexity removed "
        f"{excess_before - excess_after}; excess complexity {excess_before} -> {excess_after}, 0 after on "
        f"{sum(r['excess_size_after'][0] == 0 for r in rows)}/{run.snapshots}; passes to the fixed point "
        f"{[r['passes'] for r in rows]}"
    )
    return rows


def validator(run: Run) -> None:
    """The verdict on check_validator."""
    seeded, runs = run.split("check_validator")
    if seeded is None or seeded["seeded_wrong"]:
        run.fail.append(f"validator, seeded pairs: {seeded['seeded_wrong'] if seeded else 'no result'}")
    if seeded:
        recorded = seeded["recorded"]
        accepted = [k for k, v in recorded.items() if k.startswith("s") and v["refused"] is None]
        if accepted:
            run.fail.append(f"validator, recorded unsound transformations accepted: {accepted}")
        run.info.append(
            "validator, recorded transformations reported: "
            + "; ".join(
                f"{k}: {'refused' if v['refused'] else 'ACCEPTED'}" for k, v in recorded.items() if k.startswith("a")
            )
        )
    for r in runs:
        if r["kept_refused"] or not r["chain_ends_at_output"] or r["survivors"]:
            run.fail.append(
                f"validator {r['input']}: refused kept {r['kept_refused']}, chain ends at output "
                f"{r['chain_ends_at_output']}, survivors {r['survivors']}"
            )
    if len(runs) != run.snapshots:
        run.fail.append(
            f"validator: {len(runs)} snapshots of {run.snapshots} reported ({run.stderr('check_validator')})"
        )
    run.info.append(
        f"validator: {total(runs, 'steps')} chain steps, {total(runs, 'mutants')} mutants, "
        f"{total(runs, 'survivors')} survivors, equivalent mutants accepted {total(runs, 'equivalent_accepted')}"
    )


def seeded_programs(run: Run) -> None:
    """The verdict on check_seeded_programs."""
    programs = run.rows("check_seeded_programs")
    verdicts = [r for r in programs if "verdict" in r]
    if not verdicts or verdicts[-1]["verdict"] != "PASS":
        run.fail.append(
            f"seeded programs: {verdicts[-1]['fail'] if verdicts else 'no result'} "
            f"({run.stderr('check_seeded_programs')})"
        )
    generators = [r for r in programs if "generator" in r]
    frozen = [r for r in programs if "frozen" in r]
    run.info.append(
        "seeded programs: stack depth after/before: "
        + ", ".join(
            f"{r['recursion']}@{r['threshold']} d{r['call_depth']} {r['depth_after']}/{r['depth_before']}"
            for r in programs
            if "recursion" in r
        )
        + f"; generators: {total(generators, 'differing_drives')} differing drives, yield from written in "
        f"{total(generators, 'yield_from')}; frozen functions changed: {total(frozen, 'changed')}"
    )


def syntax_transformations(run: Run) -> None:
    """The verdict on check_syntax_transformations."""
    seeded, runs = run.split("check_syntax_transformations")
    if seeded is None or seeded["wrong"]:
        run.fail.append(f"syntax, seeded pairs: {seeded['wrong'] if seeded else 'no result'}")
    for r in runs:
        if r["fail"] or r["survivors"]:
            run.fail.append(f"syntax {r['input']}: {r['fail']}, survivors {r['survivors']}")
    if len(runs) != run.snapshots:
        run.fail.append(
            f"syntax: {len(runs)} snapshots of {run.snapshots} reported ({run.stderr('check_syntax_transformations')})"
        )
    kept: dict[str, int] = {}
    for r in runs:
        for rule, n in r["kept"].items():
            kept[rule] = kept.get(rule, 0) + n
    run.info.append(
        f"syntax: seeded {seeded['cases'] if seeded else 0} pairs ({seeded['refused'] if seeded else 0} unsound, "
        f"refused); kept {kept}; flagged lines {sum(r['cost_extracted'][1] for r in runs)} after the complexity "
        f"extraction stage -> {sum(r['cost_after'][1] for r in runs)}; excess complexity "
        f"{sum(r['cost_extracted'][0] for r in runs)} -> {sum(r['cost_after'][0] for r in runs)}; "
        f"{total(runs, 'mutants')} mutants, {total(runs, 'survivors')} survivors"
    )


def flagged_extraction(run: Run) -> None:
    """The verdict on check_flagged_extraction."""
    flagged = run.rows("check_flagged_extraction")
    for r in flagged:
        if r["fail"] or r["survivors"]:
            run.fail.append(f"flagged {r['input']}: {r['fail']}, survivors {r['survivors']}")
    if len(flagged) != run.snapshots:
        run.fail.append(
            f"flagged: {len(flagged)} snapshots of {run.snapshots} reported ({run.stderr('check_flagged_extraction')})"
        )
    run.info.append(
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


def elif_chains(run: Run) -> None:
    """The verdict on check_elif_chains."""
    seeded, runs = run.split("check_elif_chains")
    if seeded is None or seeded["fail"]:
        run.fail.append(f"elif chains, seeded: {seeded['fail'] if seeded else 'no result'}")
    if any(r["differ"] for r in runs) or total(runs, "programs") < run.elif_programs:
        run.fail.append(
            f"elif chains, generated: differ {[(r['input'], r['differ']) for r in runs if r['differ']]}, "
            f"{total(runs, 'programs')} programs ({run.stderr('check_elif_chains')})"
        )
    run.info.append(
        f"elif chains: seeded extractions starting at an elif {seeded['tails'] if seeded else None}, mutants "
        f"{ {k: v for k, v in seeded['mutants'].items() if k in CHAIN_OPERATORS} if seeded else None }; "
        f"generated {total(runs, 'programs')} programs, {total(runs, 'extractions')} extractions "
        f"({total(runs, 'tails')} starting at an elif), excess complexity {total(runs, 'excess_before')} -> "
        f"{total(runs, 'excess_after')}, {total(runs, 'differ')} differing"
    )


def closure_variables(run: Run) -> None:
    """The verdict on check_closure_variables."""
    # a count that stayed 0 in a row is no key of it
    closures = run.rows("check_closure_variables")
    count, by_value = total(closures, "programs"), sum(r.get("by value", 0) for r in closures)
    bad = {
        k: [x for r in closures for x in r[k]] for k in ("differ", "errors", "survivors") if any(r[k] for r in closures)
    }
    if bad or count < run.closure_programs or not by_value or any(r.get("not idempotent") for r in closures):
        run.fail.append(
            f"closure variables: {bad}, {count} programs, {by_value} extractions by value, not idempotent "
            f"{sum(r.get('not idempotent', 0) for r in closures)} ({run.stderr('check_closure_variables')})"
        )
    owner: dict[str, list[int]] = {}
    for r in closures:
        for op, (made, refused) in r["mutants"].items():
            before = owner.get(op, [0, 0])
            owner[op] = [before[0] + made, before[1] + refused]
    run.info.append(
        f"closure variables: {count} generated programs, {sum(r.get('extractions', 0) for r in closures)} "
        f"extractions, {by_value} passing a variable of the enclosing function by value, "
        f"{total(closures, 'differ')} differing; mutants of the enclosing function (made, refused) {owner}, "
        f"survivors {total(closures, 'survivors')}"
    )


def main(out: Path, snapshots: int, elif_programs: int, closure_programs: int) -> None:
    """Prints the verdict of the run in `out` and one line per snapshot; exits 0 iff PASS."""
    run = Run(out, snapshots, elif_programs, closure_programs, [], [])
    snapshot_rows = accounting(run)
    validator(run)
    seeded_programs(run)
    syntax_transformations(run)
    flagged_extraction(run)
    elif_chains(run)
    closure_variables(run)
    print(json.dumps({"verdict": "FAIL" if run.fail else "PASS", "fail": run.fail, "info": run.info}, indent=1))
    for r in sorted(snapshot_rows, key=lambda r: r["snapshot"]):
        print(
            r["snapshot"],
            "excess complexity",
            r["excess_size_before"][0],
            "->",
            r["excess_size_after"][0],
            "extractions",
            r["extractions"],
        )
    sys.exit(bool(run.fail))


if __name__ == "__main__":
    main(Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]), int(sys.argv[4]))
