"""A local directory as a ReVal workspace: the Interface (reval.core.interface) of the pipeline, with no container.

Files. ReVal may change the main Python files of the directory: those the analyser reads (outside the directories it
skips, no symbolic link), that are no test file, that the analyser and CPython both parse, and whose bytes are UTF-8
with "\\n" line ends, so that writing a text back changes nothing but what a transformation changed. Every other
Python file is context. With a starting git ref, the functions whose text is the one at that ref are frozen.

Candidate. The files a refactoring changed are written to a copy of the directory, never to the directory itself
before the regression test check has compared both versions (place); commit writes them into the directory.

Tests. A test command runs in a fresh copy of each version, from the copy's root. pytest writes a JUnit XML report
because PYTEST_ADDOPTS asks for one, whatever command starts it; the report gives each test's outcome and message. A
command that writes no report counts as one test, whose outcome is its exit status.

Every copy lives under one scratch directory that the caller creates and removes.
"""

from __future__ import annotations

import functools
import importlib.util
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

from scb_check.config import Config
from scb_check.walker import DEFAULT_EXCLUDED_DIRS, walk_python_files

from reval.core import analyser, regression
from reval.core.scope import frozen_functions, is_test, transformable

PYTEST = shlex.join([sys.executable, "-m", "pytest", "-q"])  # the default test command: the running interpreter's


@dataclass
class Workspace:
    """The directory root as the pipeline's Interface.

    scratch  an existing directory for the copies, removed by the caller
    since    the git ref the session started from (None: no function is frozen)
    tests    the test command, a shell command; None: PYTEST if the directory has test files; "": no test is run
    python   the (major, minor) version of the interpreter that runs the program
    changed  the files place wrote to the candidate copy (relative path -> text)"""

    root: Path
    scratch: Path
    since: str | None
    tests: str | None
    python: tuple[int, int]
    changed: dict[str, str] = field(default_factory=dict)

    def state(self) -> dict:
        """The state of the directory as it is now."""
        texts, main = {}, set()
        for f in sorted(walk_python_files(self.root, Config(exclude=(), base_dir=self.root))):
            rel, raw = f.relative_to(self.root).as_posix(), f.read_bytes()
            texts[rel] = text = raw.decode("utf-8", errors="replace")
            if text.encode() == raw and "\r" not in text and not is_test(rel) and analyser.parses(text):
                main.add(rel)
        files = transformable({f: t for f, t in texts.items() if f in main})
        context = {f: t for f, t in texts.items() if f not in files}
        frozen = frozen_functions(files, texts_at(self.root, self.since, list(files))) if self.since else frozenset()
        return {"run": str(self.root), "files": files, "context": context, "frozen": frozen, "python": self.python}

    def place(self, parent: dict, files: dict[str, str]) -> dict:
        """parent's state with files written over a copy of its directory; the directory itself is not written."""
        tree = self.scratch / "after" / self.root.name
        copy(Path(parent["run"]), tree)
        for f, text in files.items():
            (tree / f).write_bytes(text.encode())
        self.changed = files
        return {**parent, "run": str(tree), "files": {**parent["files"], **files}}

    def audit(self, b: dict, x: dict) -> dict:
        """The regression test check of state x against state b (regression.audit) with the test command."""
        command = self.tests
        if command is None:
            command = PYTEST if any(map(is_test, b["context"])) else ""
            if command and importlib.util.find_spec("pytest") is None:
                raise RuntimeError(
                    f"the workspace has tests and {sys.executable} has no pytest to run them: "
                    "pass --tests CMD (the command that runs them) or --no-tests"
                )
        return regression.audit(functools.partial(self.run_tests, command), Path(b["run"]), Path(x["run"]))

    def run_tests(self, command: str, snapshot: Path) -> tuple[dict[str, list], float]:
        """One run of the test command on a fresh copy of snapshot: ({test: [outcome, message]}, 0.0: no run waits
        for a slot). The copy keeps the directory's name and is removed after the run."""
        if not command:
            return {}, 0.0
        with tempfile.TemporaryDirectory(dir=self.scratch) as td:
            tree, report, output = Path(td) / self.root.name, Path(td) / "junit.xml", Path(td) / "output"
            copy(snapshot, tree)
            # The changed modules must be imported from the copy, also when the environment holds the workspace as
            # an editable install (which names the directory itself): their import roots come first on the path.
            path = [*import_roots(tree, self.changed), *filter(None, [os.environ.get("PYTHONPATH")])]
            addopts = f"{os.environ.get('PYTEST_ADDOPTS', '')} --junitxml={shlex.quote(str(report))}"
            with output.open("wb") as out:
                code = subprocess.run(
                    command,
                    shell=True,
                    cwd=tree,
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    env={**os.environ, "PYTEST_ADDOPTS": addopts.strip(), "PYTHONPATH": os.pathsep.join(path)},
                ).returncode
            if code in (126, 127):  # the shell found no such command, or could not execute it: no test was run
                raise RuntimeError(
                    f"the test command could not be run: {command}\n{output.read_text(errors='replace').strip()}"
                )
            if not report.exists():
                return {command: ["passed" if code == 0 else "failed", f"exit status {code}"]}, 0.0
            return junit(report), 0.0

    def commit(self, b: dict) -> bool:
        """Writes the candidate's changed files into the directory. Nothing is written, and the answer is False,
        when one of them no longer holds the text of state b: the directory was edited during the check."""
        if any((self.root / f).read_bytes() != b["files"][f].encode() for f in self.changed):
            return False
        for f, text in self.changed.items():
            (self.root / f).write_bytes(text.encode())
        return True


def copy(tree: Path, to: Path) -> None:
    """A copy of a directory tree without the directories the analyser skips (version control, environments, caches)."""
    shutil.copytree(tree, to, symlinks=True, ignore=shutil.ignore_patterns(*DEFAULT_EXCLUDED_DIRS))


def import_roots(tree: Path, files: dict[str, str]) -> list[str]:
    """The directories of tree from which the files are imported: for each, the nearest one above it that is no
    package."""
    roots = set()
    for f in files:
        d = (tree / f).parent
        while (d / "__init__.py").exists():
            d = d.parent
        roots.add(str(d))
    return sorted(roots)


def junit(report: Path) -> dict[str, list]:
    """The tests of a JUnit XML report: {test: [outcome, message]}, outcome "passed" or the element that reports
    otherwise ("failure", "error", "skipped") and message that element's."""
    tests = {}
    for case in ET.parse(report).iter("testcase"):
        result = next((r for r in case if r.tag in ("failure", "error", "skipped")), None)
        tests[f"{case.get('classname')}::{case.get('name')}"] = (
            ["passed", ""] if result is None else [result.tag, result.get("message", "")]
        )
    return tests


def git(root: Path, *args: str, stdin: bytes | None = None) -> bytes:
    r = subprocess.run(["git", "-C", str(root), *args], input=stdin, capture_output=True)
    if r.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {r.stderr.decode(errors='replace').strip()}")
    return r.stdout


def texts_at(root: Path, ref: str, files: list[str]) -> dict[str, str]:
    """The texts the files of root (relative paths) had at git ref `ref` of the repository holding root; a file the
    ref does not have is left out. One git process reads them all (cat-file --batch: per object a header line, then
    its bytes and a newline, or a line ending in "missing")."""
    tree = git(root, "rev-parse", "--verify", f"{ref}^{{tree}}").decode().strip()
    prefix = git(root, "rev-parse", "--show-prefix").decode().strip()
    out = git(root, "cat-file", "--batch", stdin="".join(f"{tree}:{prefix}{f}\n" for f in files).encode())
    texts, at = {}, 0
    for f in files:
        end = out.index(b"\n", at)
        header = out[at:end].split()
        at = end + 1
        if header[-1] != b"missing":
            size = int(header[2])
            texts[f] = out[at : at + size].decode("utf-8", errors="replace")
            at += size + 1
    return texts
