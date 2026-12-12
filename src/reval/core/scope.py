"""What ReVal may transform in a workspace: which files, and which functions when a session starts from existing code.

Files. ReVal reads and measures a program on CPython's syntax tree, while the analyser's parser (tree-sitter) also
accepts forms that CPython rejects. A file CPython does not parse is therefore not transformed (transformable). Test
files are told apart by their path (is_test): the outcome measures read the other files, the main code.

Functions. A session that starts from an empty workspace wrote every function of its snapshot, and ReVal may
transform all of them. A session that starts from existing code (a library, a repository at some commit) is
answerable only for the functions it created or changed: the others are frozen (frozen_functions), and no
transformation extracts from them or changes their text.
"""

from __future__ import annotations

import ast

from reval.core import analyser


def is_test(rel: str) -> bool:
    """Whether the relative path rel is a test file: named as pytest names one, or under a test directory."""
    *dirs, name = rel.split("/")
    return (
        name.startswith("test_")
        or name.endswith("_test.py")
        or name == "conftest.py"
        or any(d in ("test", "tests") for d in dirs)
    )


def transformable(files: dict[str, str]) -> dict[str, str]:
    """The files of a program (path -> text) that ReVal can work on: those CPython parses. The analyser's parser
    accepts forms CPython rejects (Python 2's print statement, `except E, e`, backticks); such a file is no part of
    the program ReVal transforms and belongs to its context."""

    def parses(text: str) -> bool:
        """Whether CPython parses text. Its refusal is the answer: a SyntaxError, or the ValueError it raises for a
        text that cannot be encoded as source."""
        try:
            ast.parse(text)
        except (SyntaxError, ValueError):
            return False
        return True

    return {f: t for f, t in files.items() if parses(t)}


def source(files: dict[str, str]) -> dict[tuple[str, str], str]:
    """Each analyser function (path, qualname) of the files with its source text."""
    return {
        (u.path, u.qualname): "\n".join(files[u.path].splitlines()[u.start - 1 : u.end])
        for u in analyser.functions(files)
    }


def frozen_functions(files: dict[str, str], start: dict[str, str]) -> frozenset[tuple[str, str]]:
    """The functions (path, qualname) of files whose text equals the starting workspace's: the session neither
    created nor changed them. Every function of an unchanged file is one."""
    was = source(start)
    return frozenset(u for u, text in source(files).items() if was.get(u) == text)
