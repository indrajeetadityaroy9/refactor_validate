"""The regression test check: the workspace's own tests (never a benchmark's hidden tests), run on the snapshot the
session wrote and on the snapshot ReVal would commit, and compared. How a workspace's tests are run belongs to the
benchmark (the `suite` argument)."""

from __future__ import annotations

import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path


def audit(suite: Callable[[Path], tuple[dict[str, list], float]], b: Path, x: Path) -> dict:
    """Compares the workspace's tests on the snapshot after (x) with those on the snapshot before (b).

    suite runs one snapshot's own tests and returns ({test: [outcome, message]}, the seconds it waited for a core
    slot). A test differs when its outcome or message on x is not the one on b. When any test differs, both suites
    run once more: a test refutes x only if b's second run repeats b's first result and x's second run again differs
    from it. Any other differing test is volatile: it fails by chance on either snapshot and is no evidence.

    Returns {"tests": the number of tests on b (0: no evidence), "differ": the tests refuting x, "volatile": the
    volatile tests, "secs": the wall-clock seconds, "wait": of those, the seconds the test containers waited for a
    slot (the two suites run at the same time, so the longer wait of each pair counts)}."""
    t0 = time.monotonic()
    with ThreadPoolExecutor(2) as pool:
        (sb, wb), (sx, wx) = pool.map(suite, (b, x))
        differ = {t for t in sb.keys() | sx.keys() if sb.get(t) != sx.get(t)}
        (sb2, wb2), (sx2, wx2) = pool.map(suite, (b, x)) if differ else ((sb, 0.0), (sx, 0.0))
    real = {t for t in differ if sb.get(t) == sb2.get(t) != sx2.get(t)}
    return {
        "tests": len(sb),
        "differ": sorted(real),
        "volatile": sorted(differ - real),
        "secs": time.monotonic() - t0,
        "wait": max(wb, wx) + max(wb2, wx2),
    }
