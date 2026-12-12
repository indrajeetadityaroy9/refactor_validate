"""The rules about workspace files that every part of the evaluation shares, read from SlopCodeBench and scb-check.

IGNORE     SlopCodeBench's snapshot ignore globs (its environment's get_ignore_globs: the snapshot defaults plus
           tests/assets), with a directory glob "d/*" written "d/"
EXCLUDE    the same globs as gitignore lines (a directory entry is anchored at the root)
SKIP_DIRS  the directories scb-check's walker excludes (scb_check.walker.DEFAULT_EXCLUDED_DIRS): the analyser never
           reads them
"""

from __future__ import annotations

import os
from collections.abc import Iterator

from scb_check.walker import DEFAULT_EXCLUDED_DIRS as SKIP_DIRS
from slop_code.entrypoints.config.loader import resolve_environment

from reval.config import cfg

IGNORE = sorted(
    g.removesuffix("*") if g.endswith("/*") else g
    for g in resolve_environment(cfg()["scb"]["environment"]).get_ignore_globs()
)
EXCLUDE = ["/" + g if g.endswith("/") else g for g in IGNORE]


def python_files(top: str) -> Iterator[str]:
    """The paths of the Python files under top, outside SKIP_DIRS."""
    for d, dirs, files in os.walk(top):
        dirs[:] = [x for x in dirs if x not in SKIP_DIRS]
        yield from (os.path.join(d, f) for f in files if f.endswith(".py"))
