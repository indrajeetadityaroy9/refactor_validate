"""One application of ReVal to the snapshot a coding-agent session wrote; every benchmark runs this one step.

  1. Refactor  refactor.fixpoint selects and applies transformations of the functions the session wrote or changed:
               Extract Function refactorings and local syntax transformations. It keeps a transformation only if the
               result parses in the language of the interpreter that runs the program and the validator accepts it
               from the source text before and after (validator.check). No program is run and no model is called.
  2. Cost      refactor.cost gives (excess, flagged, size), compared lexicographically: excess is the sum over the
               program's functions of the cyclomatic complexity above the threshold, flagged the number of lines the
               analyser flags, size the size of the functions. The threshold is the benchmark analyser's own
               (analyser.THRESHOLD), read here once and passed to the refactoring and to the cost.
  3. Validate  the workspace's own tests are run on the snapshot before and on the snapshot after
               (Interface.audit).

The snapshot after is committed if and only if its cost is lower and no test gives a different result; otherwise the
snapshot before is committed. A transformation the validator accepts preserves behaviour on every input for which
assumptions A1 to A4 hold."""

from __future__ import annotations

import time
from collections import Counter
from typing import TypedDict

from reval.core import analyser, refactor
from reval.core.interface import Interface, State
from reval.core.regression import Check


class Record(TypedDict):
    """The record of one application of ReVal (its keys are a frozen on-disk format):

    run     the directory of the committed state
    host    the committed transformations, counted by kind (a syntax transformation by its rule)
    d       the deepest nesting of calls between the committed extracted functions (assumption A3: the claim covers
            the inputs on which the state before uses at most 1/(1 + d) of the interpreter's stack limit)
    audit   the record of the regression test check (None when the refactoring did not lower the cost)
    secs    the seconds of the refactoring plus those the test check recorded
    wait    of those, the seconds the test containers waited for a core slot
    before, after  the cost of the state before and of the committed state, as {"X": excess, "W": flagged, "N": size}"""

    run: str
    host: Counter[str]
    d: int
    audit: Check | None
    secs: float
    wait: float
    before: dict[str, int]
    after: dict[str, int]


def apply(iface: Interface, b: State) -> Record:
    """Applies ReVal once to the state b the session left, and returns the record of the step."""
    t0 = time.monotonic()
    threshold = analyser.THRESHOLD
    files, transformations = refactor.fixpoint(b["files"], b["context"], b["frozen"], b["python"], threshold)
    cost_before, cost_after = refactor.cost(b["files"], threshold), refactor.cost(files, threshold)
    x, audit = b, None
    if cost_after < cost_before:
        x = iface.place(b, {f: text for f, text in files.items() if b["files"][f] != text})
    secs = time.monotonic() - t0
    if x is not b:
        audit = iface.audit(b, x)
        secs += audit["secs"]
        if audit["differ"]:
            x = b
    if x is b:
        files, cost_after, transformations = b["files"], cost_before, []
    return {
        "run": x["run"],
        "host": Counter(m.rule or m.kind for m in transformations),
        "d": max(refactor.nesting(files, transformations).values(), default=0),
        "audit": audit,
        "secs": secs,
        "wait": audit["wait"] if audit else 0.0,
        "before": dict(zip("XWN", cost_before, strict=True)),
        "after": dict(zip("XWN", cost_after, strict=True)),
    }
