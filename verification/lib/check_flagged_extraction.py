"""The extraction stage for flagged lines: check_flagged_extraction.py <name> <dir>. Prints one JSON line.

On the snapshot in <dir> (before): `after` = refactor.fixpoint(before), with every call of
refactor.extract_for_flagged recorded (input, output, transformations, seconds) and every pass of it (the text it
selected its extractions on). Each exact:
  chain      per pass, each kept transformation, as the step from the pass's base with the first j kept to the base
             with the first j + 1: validator.check accepts it as an Extract Function refactoring; no analyser rule
             (by its id, read here from the analyser's own rule texts) has fewer matches in the file after the step
             (no warning is erased); the extracted function holds a match of a rule that matched in the function it
             was extracted from (a warning is confined to it); the file's flagged lines fall; the excess complexity
             does not rise; the pass ends at its output, whose flagged lines (analyser.flagged, the whole program)
             are fewer than its base's
  mutants    no mutant of an accepted extraction is accepted (mutants.mutants)
  bound      the stage creates at most as many functions as there were functions holding a flagged line at its
             first call, and at most as many as there were warnings then
  excess     the excess complexity after is at most that after the complexity extraction stage alone; the flagged
             lines before, after that stage and after the three are reported (an extraction for complexity is kept
             for the excess complexity, whatever it does to the flagged lines)
  order      the first input of the stage is the output of the complexity extraction stage
  idempotent refactor.fixpoint(after) is `after`, with no transformation.
Reported: the tests of candidate extractions that found one erasing a warning (flagged_extract.erases_nothing false),
erasing none and confining none (flagged_extract.confines_finding false) and confining one, counted every time the
stage reads its candidates; the extractions selected and kept; seconds."""

import ast
import collections
import dataclasses
import functools
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path

import mutants
import yaml
from ast_grep_py import SgRoot
from scb_check.analysis.loc import sloc_line_numbers
from scb_check.analysis.parse import parse_source
from scb_check.resources import rule_texts
from snapshots import NONE, PYTHON, THRESHOLD, Files, digest

from reval.core import analyser, flagged_extract, refactor, validator
from reval.core.refactor import Transformation

MATCHER_KEYS = ("rule", "constraints", "utils", "transform")  # the keys of a rule's text that make its matcher
Key = tuple[str, str, str, tuple[int, int]]  # what the stage's selection names a transformation by


@dataclasses.dataclass(frozen=True, slots=True)
class Selection:
    """One pass of the stage."""

    base: Files  # the text the pass selected its extractions on
    selected: list[Transformation]


@dataclasses.dataclass(frozen=True, slots=True)
class StageCall:
    """One call of refactor.extract_for_flagged."""

    before: Files
    after: Files
    kept: list[Transformation]
    seconds: float
    passes: list[Selection]


@functools.cache
def rules() -> list[tuple[str, dict]]:
    """(id, matcher) of every analyser rule, read from the analyser's own rule texts."""
    return [
        (d["id"], {k: d[k] for k in MATCHER_KEYS if k in d})
        for _, t in rule_texts()
        for d in yaml.safe_load_all(t)
        if d
    ]


def matches(text: str, lines: tuple[int, int] | None) -> collections.Counter:
    """rule id -> the number of its matches in text; with lines (first, last), of those that touch these lines."""
    root = SgRoot(text, "python").root()
    found: collections.Counter = collections.Counter()
    for rule_id, matcher in rules():
        for m in root.find_all(matcher):
            span = m.range()
            if lines is None or (span.start.line + 1 <= lines[1] and lines[0] <= span.end.line + 1):
                found[rule_id] += 1
    return found


def flagged_lines(text: str) -> int:
    """The number of source lines of text that a rule match covers."""
    root = SgRoot(text, "python").root()
    covered = {
        i
        for _, matcher in rules()
        for m in root.find_all(matcher)
        for i in range(m.range().start.line + 1, m.range().end.line + 2)
    }
    return len(covered & sloc_line_numbers(text, parse_source(text)))


def key(m: Transformation) -> Key:
    """What the stage's selection names a transformation by."""
    return m.kind, m.path, m.unit, m.lines


def main(name: str, directory: str) -> None:
    """The check of the module docstring on the snapshot in directory; prints its JSON line. The stage's selection,
    its candidates and the stage itself are replaced in refactor by functions that record what they are given."""
    before = analyser.program(Path(directory))
    calls: list[StageCall] = []
    selections: list[Selection] = []
    tested: collections.Counter = collections.Counter()  # (test, its answer) -> the times a candidate got it
    stage, select = refactor.extract_for_flagged, refactor._flagged_extractions
    erases_nothing, confines_finding = flagged_extract.erases_nothing, flagged_extract.confines_finding
    candidates = refactor.Program.flagged_extractions.func

    def counted(test: str, f: Callable[..., bool]) -> Callable[..., bool]:
        def g(*a: object) -> bool:
            answer = f(*a)
            tested[test, answer] += 1
            return answer

        return g

    def recording_select(
        f: Files, want: set[Key] | None, frozen: frozenset[tuple[str, str]], context: Files, threshold: int
    ) -> tuple[Files, list[Transformation]]:
        r = select(f, want, frozen, context, threshold)
        if want is None:
            selections.append(Selection(f, list(r[1])))
        return r

    def recording_stage(
        files: Files, context: Files, frozen: frozenset[tuple[str, str]], python: tuple[int, int], threshold: int
    ) -> tuple[Files, list[Transformation]]:
        t0, k = time.monotonic(), len(selections)
        y, kept = stage(files, context, frozen, python, threshold)
        calls.append(StageCall(files, y, kept, time.monotonic() - t0, selections[k:]))
        return y, kept

    def counted_candidates(p: refactor.Program) -> list:
        """The candidates of the program as the stage first found them. Every read finds and tests them again, and
        its tests are counted again."""
        flagged_extract.erases_nothing = counted("erases_nothing", erases_nothing)
        flagged_extract.confines_finding = counted("confines_finding", confines_finding)
        found = candidates(p)
        flagged_extract.erases_nothing, flagged_extract.confines_finding = erases_nothing, confines_finding
        return p.__dict__.setdefault("_counted", found)

    refactor._flagged_extractions = recording_select
    refactor.Program.flagged_extractions = property(counted_candidates)
    refactor.STAGES = tuple(recording_stage if s is stage else s for s in refactor.STAGES)
    t0 = time.monotonic()
    after, transformations = refactor.fixpoint(before, {}, NONE, PYTHON, THRESHOLD)
    secs = time.monotonic() - t0
    again, more = refactor.fixpoint(after, {}, NONE, PYTHON, THRESHOLD)
    refactor._flagged_extractions = select
    extracted = refactor.extract_for_complexity(before, {}, NONE, PYTHON, THRESHOLD)[0]
    fail, steps, made, survivors, equivalent, selected = [], 0, 0, [], 0, 0
    for call in calls:
        cur, left = call.before, list(call.kept)
        for selection in call.passes:
            base = selection.base
            selected += len(selection.selected)
            if base != cur:
                fail.append("a pass did not start at the last pass's output")
            mine = left[: next((i for i, m in enumerate(left) if m not in selection.selected), len(left))]
            for j, m in enumerate(mine):
                nxt = select(base, {key(k) for k in mine[: j + 1]}, NONE, {}, THRESHOLD)[0]
                steps += 1
                if m.kind != "outline" or validator.check(cur, nxt, m, {}) is not None:
                    fail.append(f"kept transformation refused: {m.unit} {m.helper}")
                else:
                    for mutant in mutants.mutants(nxt[m.path], m.helper):
                        made += 1
                        if validator.check(cur, nxt | {m.path: mutant.text}, m, {}) is None:
                            if mutant.operator == mutants.EQUIVALENT:
                                equivalent += 1
                            else:
                                survivors.append([m.helper, mutant.operator])
                erased = matches(cur[m.path], None) - matches(nxt[m.path], None)
                if erased:
                    fail.append(f"a warning is erased at {m.helper}: {dict(erased)}")
                if not flagged_lines(nxt[m.path]) < flagged_lines(cur[m.path]):
                    fail.append(f"the flagged lines did not fall at {m.helper}")
                new = next(
                    n for n in ast.parse(nxt[m.path]).body if isinstance(n, ast.FunctionDef) and n.name == m.helper
                )
                origin = next(
                    d
                    for (q, _), d in refactor._defs(ast.parse(base[m.path])).items()
                    if q == m.unit and refactor.start(d)[0] <= m.lines[0] <= d.end_lineno
                )
                in_new = matches(nxt[m.path], (new.lineno, new.end_lineno))
                in_origin = matches(base[m.path], (refactor.start(origin)[0], origin.end_lineno))
                if not in_new.keys() & in_origin.keys():
                    fail.append(f"no warning of the function is confined to {m.helper}")
                if refactor.excess_and_size(nxt, THRESHOLD)[0] > refactor.excess_and_size(cur, THRESHOLD)[0]:
                    fail.append(f"the excess complexity rose at {m.helper}")
                cur = nxt
            left = left[len(mine) :]
            if mine and not analyser.flagged(cur) < analyser.flagged(base):
                fail.append("the flagged lines did not fall over a pass")
        if left or cur != call.after:
            fail.append("the stage's chain does not end at its output")
    cost = {k: refactor.cost(v, THRESHOLD) for k, v in (("before", before), ("extracted", extracted), ("after", after))}
    flagged_functions = warnings = 0
    if calls:
        first = calls[0].before
        analysis = analyser.analyse(first)
        by_file = analyser.flags(analysis, first)
        flagged_functions = sum(
            bool(u.lines & frozenset().union(*by_file[u.path].values())) for u in analysis.functions
        )
        warnings = sum(sum(matches(t, None).values()) for t in first.values())
    created = sum(len(c.kept) for c in calls)
    if created > min(flagged_functions, warnings):
        fail.append(
            f"created {created} > functions flagged before the stage {flagged_functions} or warnings then {warnings}"
        )
    if cost["after"][0] > cost["extracted"][0]:
        fail.append(
            f"the excess complexity rose: {cost['extracted'][0]} after the complexity extraction stage -> "
            f"{cost['after'][0]}"
        )
    if calls and calls[0].before != extracted:
        fail.append("the stage's first input is not the output of the complexity extraction stage")
    if again != after or more:
        fail.append(f"not idempotent: fixpoint(after) keeps {len(more)} transformations")
    row = {
        "input": name,
        "fail": fail,
        "cost_before": cost["before"],
        "cost_extracted": cost["extracted"],
        "cost_after": cost["after"],
        "flagged_functions": flagged_functions,
        "created": created,
        "selected": selected,
        "warnings": warnings,
        "erasing": tested["erases_nothing", False],
        "thinning": tested["confines_finding", False],
        "confining": tested["confines_finding", True],
        "steps": steps,
        "mutants": made,
        "survivors": survivors,
        "equivalent_accepted": equivalent,
        "secs": round(secs, 1),
        "stage_secs": round(sum(c.seconds for c in calls), 1),
        "kinds": sorted({m.kind for m in transformations}),
        "extracted_sha": digest(extracted),
        "after_sha": digest(after),
    }
    print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
