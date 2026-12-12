"""The mitl_c baseline: arm C of Metrics-in-the-Loop (chapados2026metrics, Section 2 and Appendix A) as an observer
(MetricsInTheLoop). After every step that changes code, the changed functions are measured with lizard's cyclomatic
complexity, and one "[Measurement, turn k]" message (the complexity table and the feedback instructions) enters the
agent's context before its next model call. This is a reimplementation from the paper's text (its tool is not
released). It runs on the host over the workspace (Event.root), with lizard installed for the driver's Python by
`python -m reval.baselines.metrics_in_the_loop`.

Kept verbatim from the paper: the structure and the texts of arm C's message, the limit of 6, the measurement by
lizard 1.24.0 cached by file content (a step hashes the main files again and parses only the changed contents), and
one message per turn that changes measurable code.

Choices where the paper is silent or ambiguous:
  * A turn is one step (one tool call of the harness): a response with several calls that change code gets one
    message per call. k counts the session's steps.
  * A changed function is a lizard function whose source text is absent from the previous version of its file. It is
    "new this turn" unless a function of the same name with the same enclosing classes existed. Deleted functions are
    not reported.
  * The baseline for "changed" is the workspace at the session's start.
  * The main codebase is the `*.py` files of the workspace that the outcome measures read, without the test files
    (reval.core.scope.is_test), as in the paper's main-codebase outcome; the walk skips workspace.SKIP_DIRS.
  * Every row is listed (no truncation), and "none" when no function is above the limit.
  * The paper's prompt paragraph that defines the metric is not published, so mitl_c keeps just_solve's prompt.
"""

from __future__ import annotations

import ast
import hashlib
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

from reval.config import path
from reval.core.scope import is_test
from reval.harness.observe import Event
from reval.workspace import python_files

LIMIT = 6  # the complexity limit of the feedback (chapados2026metrics, Section 2 and Appendix C)
LIZARD = "lizard==1.24.0"  # the measurement tool and the version chapados2026metrics cites
LIZARD_BY = "2026-08-20"  # uv --exclude-newer: its dependencies as published by the end of its release day
LIZARD_DIR = path("ext") / f"lizard-{sys.version_info[0]}.{sys.version_info[1]}"  # for the driver's Python

EXPLANATION = (
    "Cyclomatic complexity estimates how many independent execution paths a function contains. Higher "
    "complexity usually means the function is harder to understand, test, and modify safely. The target "
    f"is {LIMIT} or lower for every function."
)

INSTRUCTIONS = """Review the functions you changed this turn for readability, testability and maintainability.

For each function you changed:

1. Read the complete function and identify the distinct responsibilities it performs.
2. Simplify nested control flow using guard clauses or early returns where appropriate.
3. Extract coherent responsibilities into clearly named helper functions with explicit inputs and outputs.
4. Consolidate repeated branches or special cases using shared logic, lookup tables, or dispatch functions when appropriate.
5. Make sure the tests exercise the function's behavior, including its error paths and edge cases, and assert on results or effects.
6. Preserve the function's public behavior and interfaces, and run the relevant tests after any change, followed by the broader test suite when practical.

Do not create arbitrary one-line wrappers, scatter closely related logic across meaningless helpers, delete required behavior, or weaken tests. The goal is understandable and maintainable code.

Do not interrupt correct task completion for unnecessary refactoring. Correctness and passing the tests remain the first priority."""


def enclosing(text: str) -> dict[int, str]:
    """Line of each function's `def` -> the dotted names of its enclosing classes; {} if the file does not parse."""
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return {}
    out = {}

    def walk(node: ast.AST, classes: tuple[str, ...]) -> None:
        for c in ast.iter_child_nodes(node):
            if isinstance(c, (ast.FunctionDef, ast.AsyncFunctionDef)):
                out[c.lineno] = ".".join(classes)
            walk(c, classes + (c.name,) if isinstance(c, ast.ClassDef) else classes)

    walk(tree, ())
    return out


def functions(lizard: ModuleType, rel: str, text: str) -> list[list]:
    """[name, line, ccn, source sha, enclosing classes] of every lizard function of a file (lines split on
    "\\n" only, as lizard numbers them)."""
    lines, classes = text.split("\n"), enclosing(text)
    out = []
    for f in lizard.analyze_file.analyze_source_code(rel, text).function_list:
        src = "\n".join(lines[f.start_line - 1 : f.end_line])
        out.append(
            [
                f.name,
                f.start_line,
                f.cyclomatic_complexity,
                hashlib.sha1(src.encode()).hexdigest(),
                classes.get(f.start_line, ""),
            ]
        )
    return out


def message(k: int, changed: list[list]) -> str:
    """The measurement message of turn k for the changed functions, each [path, line, name, ccn, status]."""
    above = sorted((c for c in changed if c[3] > LIMIT), key=lambda c: (-c[3], c[0], c[1]))
    rows = (
        "\n".join(
            f"{p}:{line} {name}\ncyclomatic complexity {ccn} (limit {LIMIT}); {status}"
            for p, line, name, ccn, status in above
        )
        or "none"
    )
    return (
        f"[Measurement, turn {k}]\n\n{EXPLANATION}\n\nFunctions above the limit, highest first:\n\n{rows}\n\n"
        f"At or under the limit: {len(changed) - len(above)} functions.\n\n{INSTRUCTIONS}"
    )


class MetricsInTheLoop:
    """The observer of mitl_c, which measures the workspace's main files. It keeps per session: files (main file ->
    sha1 of its content), cache (sha1 -> functions) and turns."""

    def __init__(self):
        sys.path.insert(0, str(LIZARD_DIR))
        import lizard

        self.lizard, self.sessions = lizard, {}

    def snapshot(self, root: Path, state: dict) -> list[list]:
        """Updates state["files"] to the workspace and returns the functions changed since the last call, each
        [path, line, name, ccn, status]."""
        files, cache, changed, now = state["files"], state["cache"], [], {}
        for p in python_files(str(root)):
            rel = os.path.relpath(p, root)
            if is_test(rel):
                continue
            data = Path(p).read_bytes()
            sha = now[rel] = hashlib.sha1(data).hexdigest()
            if files.get(rel) == sha:
                continue
            if sha not in cache:
                cache[sha] = functions(self.lizard, rel, data.decode("utf-8", "replace"))
            prev = cache[files[rel]] if rel in files else []
            prev_src, prev_names = {f[3] for f in prev}, {(f[4], f[0]) for f in prev}
            changed += [
                [rel, line, name, ccn, "changed this turn" if (cls, name) in prev_names else "new this turn"]
                for name, line, ccn, src, cls in cache[sha]
                if src not in prev_src
            ]
        state["files"] = now
        return changed

    def __call__(self, event: Event, log: Callable[[dict], None]) -> str | None:
        key = (event.container, event.session)
        if event.kind == "stop":
            del self.sessions[key]
            return None
        if event.kind == "start":
            self.sessions[key] = state = {"root": event.root, "files": {}, "cache": {}, "turns": 0}
            self.snapshot(event.root, state)
            return None
        state = self.sessions[key]
        state["turns"] += 1
        changed = self.snapshot(state["root"], state)
        return message(state["turns"], changed) if changed else None


if __name__ == "__main__":  # installs lizard for this Python at LIZARD_DIR
    subprocess.run(
        [
            path("uv"),
            "pip",
            "install",
            "--quiet",
            "--target",
            LIZARD_DIR,
            "--python",
            sys.executable,
            "--exclude-newer",
            LIZARD_BY,
            LIZARD,
        ],
        check=True,
    )
