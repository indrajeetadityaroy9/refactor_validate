"""The interface a benchmark adapter implements for the pipeline (reval.core.pipeline.apply). Types only, no behaviour."""

from __future__ import annotations

from typing import Protocol, TypedDict

from reval.core.regression import Check


class State(TypedDict):
    """One version of a workspace:

    run      the directory of the snapshot
    files    the Python files ReVal may change (relative path -> text)
    context  the program's other Python files (path -> text); the validator reads them for the names they hold only
             (assumption A2)
    frozen   the functions of `files`, as (path, qualname), that the session did not create or change; no
             transformation extracts from them or changes their text
    python   the (major, minor) version of the interpreter that runs the program; every file a transformation emits
             parses by that version's grammar"""

    run: str
    files: dict[str, str]
    context: dict[str, str]
    frozen: frozenset[tuple[str, str]]
    python: tuple[int, int]


class Interface(Protocol):
    def place(self, parent: State, files: dict[str, str]) -> State:
        """parent's state with files written over it."""
        ...

    def audit(self, b: State, x: State) -> Check:
        """The regression test check: the workspace's own tests run on the state before (b) and the state after (x),
        as reval.core.regression.audit reports them."""
        ...
