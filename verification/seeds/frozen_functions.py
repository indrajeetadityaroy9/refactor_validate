"""Functions excluded from refactoring (lib/check_seeded_programs.py). PROGRAMS: name -> Program. At its threshold
the complexity extraction stage extracts from `outer` around the def of `inner`; with `inner` excluded, its text must
be neither moved nor changed."""

import dataclasses


@dataclasses.dataclass(frozen=True, slots=True)
class Program:
    source: str
    frozen: tuple[str, ...]  # the qualified names of the functions excluded from refactoring
    threshold: int  # the analyser's threshold the program is refactored at


PROGRAMS = {
    "nested_unit_in_region": Program(
        'def outer(xs, flag):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += x\n            elif x:\n                total -= 1\n    def inner(s):\n        if s > 1:\n            return "big"\n        return "small"\n    label = inner(total)\n    return total, label\n\n\nprint(outer([1, 2, 3], True), outer([], False))\n',
        ("outer.inner",),
        2,
    ),
    "relocated_then_cut": Program(
        'def outer(xs, flag):\n    total = 0\n    if flag:\n        for x in xs:\n            if x > 2:\n                total += x\n            elif x:\n                total -= 1\n    def inner(s):\n        out = []\n        for v in s:\n            if v > 3:\n                out.append("big")\n            elif v > 1:\n                out.append("mid")\n            else:\n                out.append("small")\n        return out\n    label = inner(xs)\n    return total, label\n\n\nprint(outer([1, 2, 3, 5], True), outer([], False))\n',
        ("outer.inner",),
        2,
    ),
}
