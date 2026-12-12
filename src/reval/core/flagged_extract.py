"""Extract Function for flagged lines: where to extract so that an analyser warning is confined to an extracted
function.

A finding is one match of one rule of the analyser's rule set, that is, one analyser warning. A rule is identified
by its index in the set and by nothing else; no rule is named here. A finding spans lines, and some rules flag a whole
function when it holds a pattern anywhere, so all the lines of a function can be flagged because of a few of its
statements. Extracting the statements the finding depends on moves the finding to the extracted function: the
flagged construct has moved, and the logic that stays behind is no longer flagged. The number of flagged lines falls
and every warning the analyser gave is still given. An extraction is kept only under three conditions, each measured
on the emitted text:
  nothing erased    no rule has fewer findings after the extraction than before it (erases_nothing). An extraction that
                    splits a conjunction over one function's statements, so that the rule matches neither part, is
                    refused however many flagged lines it removes.
  confined          the extracted function holds a finding of a rule that has fewer findings on what remains of the
                    original function than it had on that function outside the extracted fragment (confines_finding): a
                    finding that flagged the function's other lines has moved with its statements.
  nothing diluted   an extraction that only moves statements out from under a finding that stays (the bodies of the
                    arms of an if/elif chain, for instance) confines nothing and is refused: its extracted function
                    holds no finding.
Lines flagged as clones or as trivial wrappers are not findings an extraction can confine: an extraction must lower
the number of rule-flagged lines (rule_flagged_lines) and the number of flagged lines. One round of the stage creates
at most as many extracted functions as the program has findings before it.

The place to extract is not read from the analyser's rules. The function's text is analysed with a fragment of
sibling statements replaced by one `pass`, and the fragment's gain is the number of the function's lines outside
the fragment that are flagged in the function's text and not in the text with the fragment replaced (fragments). A gain
is a reason to build a candidate, never a prediction: flagged lines and findings are always measured on the emitted
text (refactor.Program.flagged_extractions, refactor.extract_for_flagged)."""

from __future__ import annotations

import functools
from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import NamedTuple

from ast_grep_py import SgRoot

from reval.core import analyser

Span = tuple[int, int]  # first and last line


class FragmentKey(NamedTuple):
    """A fragment of a function: the statements [start, stop) of its statement list number `block`."""

    block: int
    start: int
    stop: int


@dataclass(frozen=True, slots=True)
class Finding:
    """One match of one rule of the analyser's set: the rule's index in the set, the first and the last line."""

    rule: int
    first: int
    last: int


@functools.cache
def rule_flagged_lines(text: str) -> int:
    """The number of source lines of text that the analyser's rules flag: the part of the flagged-line count that
    depends on this text alone. Cached, because a function that one round left unchanged is analysed again in the next
    with the same text."""
    return len(analyser.ast_lines(text) & analyser.sloc_line_numbers(text, analyser.parse_source(text)))


@functools.cache
def findings(text: str, rules: tuple[int, ...] | None = None) -> tuple[Finding, ...]:
    """The findings in text of the given rules of the analyser's set (None: of all of them), in the order of the
    rules."""
    every = analyser.rules()
    if rules is None:
        rules = tuple(range(len(every)))
    root = SgRoot(text, "python").root()
    return tuple(Finding(k, first, last) for k in rules for first, last in analyser.match_lines(root, every[k]))


def fired(text: str) -> tuple[int, ...]:
    """The rules with a finding in text. A comparison against text only asks whether a rule of text has fewer findings
    in another text, so the other text needs to be analysed by these rules only."""
    return tuple(sorted({f.rule for f in findings(text)}))


def erases_nothing(before: str, after: str) -> bool:
    """Nothing erased: no rule has fewer findings in the text `after` than in the text `before`."""
    had = Counter(f.rule for f in findings(before))
    has = Counter(f.rule for f in findings(after, fired(before)))
    return not had - has


def _touching(found: Iterable[Finding], span: Span) -> list[Finding]:
    """The findings that share a line with the lines of span."""
    first, last = span
    return [f for f in found if f.first <= last and first <= f.last]


def confines_finding(before: str, function: Span, fragment: Span, after: str, extracted: Span, rest: Span) -> bool:
    """Confined: some rule has a finding on the extracted function (lines `extracted` of the text `after`) and fewer
    findings on what remains of the original function (lines `rest` of `after`) than it had on that function (lines
    `function` of the text `before`) outside the fragment (findings not within lines `fragment`)."""
    first, last = fragment
    had = Counter(f.rule for f in _touching(findings(before), function) if not (first <= f.first and f.last <= last))
    now = findings(after, fired(before))
    fewer = had - Counter(f.rule for f in _touching(now, rest))
    return bool(fewer.keys() & {f.rule for f in _touching(now, extracted)})


def fragments(
    text: str,
    function: analyser.Function,
    first: int,
    last: int,
    lists: list[list[Span]],
    accept: Callable[[FragmentKey], bool],
) -> list[FragmentKey]:
    """The candidate fragments of a function. Its own text is lines first..last of text; lists gives, per statement
    list of the function, the first and last line of each statement.

    Per list and start index i, the candidate is the shortest fragment from i that has a gain and that `accept`
    accepts; of these candidates, those that contain no other candidate are returned. The shortest fragment with a
    gain is found by bisection, on the assumption that a gain does not vanish as its fragment grows: a start whose
    fragment to the end of the list has no gain has no candidate.

    A gain is a line of the function outside the fragment that no rule flags once the fragment is replaced by `pass`.
    There is none when the function has no flagged line outside the fragment, or when the rules that have a finding
    on the function (a few of the set) still flag every such line; only otherwise is the changed text analysed by
    the whole rule set."""
    lines = text.split("\n")[first - 1 : last]
    col = len(lines[0]) - len(lines[0].lstrip())
    own = [s[col:] if not s[:col].strip() else s for s in lines]  # the def at column 0, as an extracted function is
    own_text = "\n".join(own)
    base = analyser.ast_lines(own_text) & {i - first + 1 for i in function.lines}
    if not base:
        return []
    rules = fired(own_text)

    def gain(spans: list[Span], i: int, j: int) -> int:
        """The gain of the fragment that the statements [i, j) of spans are."""
        a, z = spans[i][0] - first, spans[j - 1][1] - first  # the fragment is own[a : z + 1]
        rest = base - set(range(a + 1, z + 2))
        if not rest:
            return 0
        pad = own[a][: len(own[a]) - len(own[a].lstrip())]
        ablated = "\n".join([*own[:a], pad + "pass", *[""] * (z - a), *own[z + 1 :]])
        still = {line for f in findings(ablated, rules) for line in range(f.first, f.last + 1)}
        if rest <= still:
            return 0
        return len(rest - analyser.ast_lines(ablated))

    out: list[FragmentKey] = []
    for block, spans in enumerate(lists):
        m = len(spans)
        found: list[FragmentKey] = []
        for i in range(m):
            if not gain(spans, i, m):
                continue
            shortest = i + 1 + bisect_left(range(i + 1, m), True, key=lambda j: gain(spans, i, j) > 0)
            for j in range(shortest, m + 1):
                key = FragmentKey(block, i, j)
                if accept(key):
                    found.append(key)
                    break
        out += [r for r in found if not any(k is not r and r.start <= k.start and k.stop <= r.stop for k in found)]
    return out
