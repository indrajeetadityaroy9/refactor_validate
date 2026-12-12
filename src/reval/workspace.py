"""The rules about workspace files that every part of the evaluation shares, read from SlopCodeBench and scb-check.

ignore()   SlopCodeBench's snapshot ignore globs (its environment's get_ignore_globs: the snapshot defaults plus
           tests/assets), with a directory glob "d/*" written "d/"
exclude()  the same globs as gitignore lines (a directory entry is anchored at the root)
SKIP_DIRS  the directories scb-check's walker excludes (scb_check.walker.DEFAULT_EXCLUDED_DIRS): the analyser never
           reads them
"""

from __future__ import annotations

import functools
import os
from collections.abc import Iterator

from scb_check.walker import DEFAULT_EXCLUDED_DIRS as SKIP_DIRS
from slop_code.entrypoints.config.loader import resolve_environment

from reval.config import cfg


@functools.cache
def ignore() -> tuple[str, ...]:
    """SlopCodeBench's snapshot ignore globs, sorted."""
    globs = resolve_environment(cfg()["scb"]["environment"]).get_ignore_globs()
    return tuple(sorted(g.removesuffix("*") if g.endswith("/*") else g for g in globs))


def exclude() -> tuple[str, ...]:
    """ignore() as gitignore lines."""
    return tuple("/" + g if g.endswith("/") else g for g in ignore())


def python_files(top: str) -> Iterator[str]:
    """The paths of the Python files under top, outside SKIP_DIRS, in sorted order (directory by directory)."""
    for d, dirs, files in os.walk(top):
        dirs[:] = sorted(x for x in dirs if x not in SKIP_DIRS)
        yield from (os.path.join(d, f) for f in sorted(files) if f.endswith(".py"))
