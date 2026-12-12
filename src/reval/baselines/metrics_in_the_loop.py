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
import dataclasses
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

# The other paper's method, kept in this module beside its message: the complexity limit of the feedback
# (chapados2026metrics, Section 2 and Appendix C), and below the two texts of arm C's message (Appendix A).
LIMIT = 6
LIZARD = "lizard==1.24.0"  # the measurement tool and the version chapados2026metrics cites
LIZARD_BY = "2026-08-20"  # uv --exclude-newer: its dependencies as published by the end of its release day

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


@dataclasses.dataclass(frozen=True, slots=True)
class Measured:
    """One lizard function of a file: its name, the line of its `def`, its cyclomatic complexity, the sha1 of its
    source text and the dotted names of its enclosing classes."""

    name: str
    line: int
    ccn: int
    source: str
    classes: str


@dataclasses.dataclass(frozen=True, slots=True)
class Changed:
    """A function a turn changed: a row of the measurement message. status is "new this turn" or "changed this
    turn"."""

    path: str
    line: int
    name: str
    ccn: int
    status: str


@dataclasses.dataclass(slots=True)
class Session:
    """What the observer keeps per session: the workspace's path on the host, files (main file -> sha1 of its
    content), cache (sha1 of a content -> its functions) and the number of turns so far."""

    root: Path
    files: dict[str, str] = dataclasses.field(default_factory=dict)
    cache: dict[str, list[Measured]] = dataclasses.field(default_factory=dict)
    turns: int = 0


def lizard_dir() -> Path:
    """Where lizard is installed for the driver's Python (`python -m reval.baselines.metrics_in_the_loop`)."""
    return path("ext") / f"lizard-{sys.version_info.major}.{sys.version_info.minor}"


def enclosing(text: str) -> dict[int, str]:
    """Line of each function's `def` -> the dotted names of its enclosing classes; {} if the file does not parse."""
    # A file the agent left unparsable at some step is a state of a real session: lizard still measures it (it does
    # not need a parse), and its functions are then reported without enclosing classes.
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


def functions(lizard: ModuleType, rel: str, text: str) -> list[Measured]:
    """Every lizard function of a file (lines split on "\\n" only, as lizard numbers them)."""
    lines, classes = text.split("\n"), enclosing(text)
    out = []
    for f in lizard.analyze_file.analyze_source_code(rel, text).function_list:
        src = "\n".join(lines[f.start_line - 1 : f.end_line])
        out.append(
            Measured(
                name=f.name,
                line=f.start_line,
                ccn=f.cyclomatic_complexity,
                source=hashlib.sha1(src.encode()).hexdigest(),
                classes=classes.get(f.start_line, ""),
            )
        )
    return out


def message(k: int, changed: list[Changed]) -> str:
    """The measurement message of turn k for the changed functions: the structure and texts of arm C's message
    (chapados2026metrics, Appendix A)."""
    above = sorted((c for c in changed if c.ccn > LIMIT), key=lambda c: (-c.ccn, c.path, c.line))
    rows = (
        "\n".join(
            f"{c.path}:{c.line} {c.name}\ncyclomatic complexity {c.ccn} (limit {LIMIT}); {c.status}" for c in above
        )
        or "none"
    )
    return (
        f"[Measurement, turn {k}]\n\n{EXPLANATION}\n\nFunctions above the limit, highest first:\n\n{rows}\n\n"
        f"At or under the limit: {len(changed) - len(above)} functions.\n\n{INSTRUCTIONS}"
    )


class MetricsInTheLoop:
    """The observer of mitl_c, which measures the workspace's main files. It keeps one Session per session of the
    harness, by (container, session id)."""

    def __init__(self) -> None:
        sys.path.insert(0, str(lizard_dir()))
        import lizard

        self.lizard = lizard
        self.sessions: dict[tuple[str, str], Session] = {}

    def snapshot(self, state: Session) -> list[Changed]:
        """Updates state.files to the workspace and returns the functions changed since the last call."""
        changed, now = [], {}
        for p in python_files(str(state.root)):
            rel = os.path.relpath(p, state.root)
            if is_test(rel):
                continue
            data = Path(p).read_bytes()
            sha = now[rel] = hashlib.sha1(data).hexdigest()
            if state.files.get(rel) == sha:
                continue
            if sha not in state.cache:
                state.cache[sha] = functions(self.lizard, rel, data.decode("utf-8", "replace"))
            prev = state.cache[state.files[rel]] if rel in state.files else []
            prev_sources, prev_names = {f.source for f in prev}, {(f.classes, f.name) for f in prev}
            for f in state.cache[sha]:
                if f.source not in prev_sources:
                    status = "changed this turn" if (f.classes, f.name) in prev_names else "new this turn"
                    changed.append(Changed(rel, f.line, f.name, f.ccn, status))
        state.files = now
        return changed

    def __call__(self, event: Event, log: Callable[[dict], None]) -> str | None:
        key = (event.container, event.session)
        if event.kind == "stop":
            del self.sessions[key]
            return None
        if event.kind == "start":
            self.sessions[key] = Session(event.root)
            self.snapshot(self.sessions[key])
            return None
        state = self.sessions[key]
        state.turns += 1
        changed = self.snapshot(state)
        return message(state.turns, changed) if changed else None


if __name__ == "__main__":  # installs lizard for this Python at lizard_dir()
    subprocess.run(
        [
            path("uv"),
            "pip",
            "install",
            "--quiet",
            "--target",
            lizard_dir(),
            "--python",
            sys.executable,
            "--exclude-newer",
            LIZARD_BY,
            LIZARD,
        ],
        check=True,
    )
