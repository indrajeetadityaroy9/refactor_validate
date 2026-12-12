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
Reported: the candidate extractions that would erase a warning (flagged_extract.erases_nothing false), that erase none
and confine none (flagged_extract.confines_finding false) and that confine one; the extractions selected and kept;
seconds."""

import ast
import collections
import hashlib
import json
import sys
import time
from pathlib import Path

import mutants
import yaml
from ast_grep_py import SgRoot
from scb_check.resources import rule_texts

from reval.core import analyser, flagged_extract, refactor, validator

NONE, PYTHON = frozenset(), sys.version_info[:2]  # no function excluded from refactoring; the target Python version
before = analyser.program(Path(sys.argv[2]))
calls, bases, tested = [], [], collections.Counter()
stage, select = refactor.extract_for_flagged, refactor._flagged_extractions
erases_nothing, confines_finding = flagged_extract.erases_nothing, flagged_extract.confines_finding
RULES = [
    (d["id"], {k: d[k] for k in ("rule", "constraints", "utils", "transform") if k in d})
    for _, t in rule_texts()
    for d in yaml.safe_load_all(t)
    if d
]


def matches(text, first=1, last=None):
    """rule id -> the number of its matches touching the lines first..last of text."""
    root = SgRoot(text, "python").root()
    return collections.Counter(
        i
        for i, r in RULES
        for m in root.find_all(r)
        if m.range().start.line + 1 <= (last or 1 << 30) and first <= m.range().end.line + 1
    )


def flagged_lines(text):
    """The number of source lines of text that a rule match covers."""
    return len(
        {
            i
            for _, r in RULES
            for m in SgRoot(text, "python").root().find_all(r)
            for i in range(m.range().start.line + 1, m.range().end.line + 2)
        }
        & analyser.sloc_line_numbers(text, analyser.parse_source(text))
    )


def counted(name, f):
    def g(*a):
        tested[name, r := f(*a)] += 1
        return r

    return g


def recording_select(f, want, frozen, context):
    r = select(f, want, frozen, context)
    if want is None:
        bases.append((f, list(r[1])))
    return r


def recording_stage(files, context, frozen, python):
    t0, k = time.monotonic(), len(bases)
    y, kept = stage(files, context, frozen, python)
    calls.append((files, y, kept, time.monotonic() - t0, bases[k:]))
    return y, kept


def counting(f, p):
    flagged_extract.erases_nothing = counted("erases_nothing", erases_nothing)
    flagged_extract.confines_finding = counted("confines_finding", confines_finding)
    try:
        return f(p)
    finally:
        flagged_extract.erases_nothing, flagged_extract.confines_finding = erases_nothing, confines_finding


refactor._flagged_extractions = recording_select
candidates = refactor.Program.flagged_extractions.func
refactor.Program.flagged_extractions = property(
    lambda self: self.__dict__.setdefault("_counted", counting(candidates, self))
)
refactor.STAGES = tuple(recording_stage if s is stage else s for s in refactor.STAGES)
t0 = time.monotonic()
after, transformations = refactor.fixpoint(before, {}, NONE, PYTHON)
secs = time.monotonic() - t0
again, more = refactor.fixpoint(after, {}, NONE, PYTHON)
refactor._flagged_extractions = select
extracted = refactor.extract_for_complexity(before, {}, NONE, PYTHON)[0]
key = lambda m: (m.kind, m.path, m.unit, m.lines)
fail, steps, made, survivors, equivalent, selected = [], 0, 0, [], 0, 0
for files, y, kept, _, passes in calls:
    cur, left = files, list(kept)
    for base, props in passes:
        selected += len(props)
        if base != cur:
            fail.append("a pass did not start at the last pass's output")
        mine = left[: next((i for i, m in enumerate(left) if m not in props), len(left))]
        for j, m in enumerate(mine):
            nxt = select(base, {key(k) for k in mine[: j + 1]}, NONE, {})[0]
            steps += 1
            if m.kind != "outline" or validator.check(cur, nxt, m, {}) is not None:
                fail.append(f"kept transformation refused: {m.unit} {m.helper}")
            else:
                for op, text in mutants.mutants(nxt[m.path], m.helper):
                    made += 1
                    if validator.check(cur, nxt | {m.path: text}, m, {}) is None:
                        if op == mutants.EQUIVALENT:
                            equivalent += 1
                        else:
                            survivors.append([m.helper, op])
            if matches(cur[m.path]) - matches(nxt[m.path]):
                fail.append(f"a warning is erased at {m.helper}: {dict(matches(cur[m.path]) - matches(nxt[m.path]))}")
            if not flagged_lines(nxt[m.path]) < flagged_lines(cur[m.path]):
                fail.append(f"the flagged lines did not fall at {m.helper}")
            new = next(n for n in ast.parse(nxt[m.path]).body if isinstance(n, ast.FunctionDef) and n.name == m.helper)
            origin = next(
                d
                for (q, _), d in refactor._defs(ast.parse(base[m.path])).items()
                if q == m.unit and refactor.start(d)[0] <= m.lines[0] <= d.end_lineno
            )
            if (
                not matches(nxt[m.path], new.lineno, new.end_lineno).keys()
                & matches(base[m.path], refactor.start(origin)[0], origin.end_lineno).keys()
            ):
                fail.append(f"no warning of the function is confined to {m.helper}")
            if refactor.excess_and_size(nxt)[0] > refactor.excess_and_size(cur)[0]:
                fail.append(f"the excess complexity rose at {m.helper}")
            cur = nxt
        left = left[len(mine) :]
        if mine and not analyser.flagged(cur) < analyser.flagged(base):
            fail.append("the flagged lines did not fall over a pass")
    if left or cur != y:
        fail.append("the stage's chain does not end at its output")
cost = {k: refactor.cost(v) for k, v in (("before", before), ("extracted", extracted), ("after", after))}
flagged_functions = warnings = 0
if calls:
    first = calls[0][0]
    analysis = analyser.analyse(first)
    by_file = analyser.flags(analysis, first)
    flagged_functions = sum(bool(u.lines & frozenset().union(*by_file[u.path].values())) for u in analysis.functions)
    warnings = sum(sum(matches(t).values()) for t in first.values())
created = sum(len(c[2]) for c in calls)
if created > min(flagged_functions, warnings):
    fail.append(
        f"created {created} > functions flagged before the stage {flagged_functions} or warnings then {warnings}"
    )
if cost["after"][0] > cost["extracted"][0]:
    fail.append(
        f"the excess complexity rose: {cost['extracted'][0]} after the complexity extraction stage -> "
        f"{cost['after'][0]}"
    )
if calls and calls[0][0] != extracted:
    fail.append("the stage's first input is not the output of the complexity extraction stage")
if again != after or more:
    fail.append(f"not idempotent: fixpoint(after) keeps {len(more)} transformations")
sha = lambda f: hashlib.sha1(json.dumps(sorted(f.items())).encode()).hexdigest()[:12]
print(
    json.dumps(
        {
            "input": sys.argv[1],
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
            "stage_secs": round(sum(c[3] for c in calls), 1),
            "kinds": sorted({m.kind for m in transformations}),
            "extracted_sha": sha(extracted),
            "after_sha": sha(after),
        }
    ),
    flush=True,
)
