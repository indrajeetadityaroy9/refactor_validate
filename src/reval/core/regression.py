"""The regression test check: the workspace's own tests (never a benchmark's hidden tests), run on the snapshot the
session wrote and on the snapshot ReVal would commit, and compared. How a workspace's tests are run belongs to the
benchmark (the `suite` argument)."""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TypedDict

# One run of a snapshot's own tests: ({test: [outcome, message]}, the seconds it waited for a core slot).
Suite = Callable[[Path], tuple[dict[str, list[str]], float]]


class Check(TypedDict):
    """The record of a regression test check (its keys are a frozen on-disk format):

    tests     the number of tests on the snapshot before (0: no evidence)
    differ    the tests that refute the snapshot after
    volatile  the tests that differ by chance on either snapshot
    secs      the wall-clock seconds
    wait      of those, the seconds the test containers waited for a slot (the two suites run at the same time, so
              the longer wait of each pair counts)"""

    tests: int
    differ: list[str]
    volatile: list[str]
    secs: float
    wait: float


def audit(suite: Suite, b: Path, x: Path) -> Check:
    """Compares the workspace's tests on the snapshot after (x) with those on the snapshot before (b).

    A test differs when its outcome or message on x is not the one on b. When any test differs, both suites run once
    more: a test refutes x only if b's second run repeats b's first result and x's second run again differs from it.
    Any other differing test is volatile: it fails by chance on either snapshot and is no evidence."""
    snapshots = (b, x)
    t0 = time.monotonic()
    with ThreadPoolExecutor(len(snapshots)) as pool:
        (before, wait_b), (after, wait_x) = pool.map(suite, snapshots)
        differ = {t for t in before.keys() | after.keys() if before.get(t) != after.get(t)}
        again = pool.map(suite, snapshots) if differ else ((before, 0.0), (after, 0.0))
        (before_again, wait_b_again), (after_again, wait_x_again) = again
    real = {t for t in differ if before.get(t) == before_again.get(t) != after_again.get(t)}
    return {
        "tests": len(before),
        "differ": sorted(real),
        "volatile": sorted(differ - real),
        "secs": time.monotonic() - t0,
        "wait": max(wait_b, wait_x) + max(wait_b_again, wait_x_again),
    }
