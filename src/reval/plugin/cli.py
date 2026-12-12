"""The command line of ReVal: one application to a workspace directory, for any coding-agent harness.

  reval apply <workspace> [--since GIT-REF] [--tests CMD | --no-tests] [--python X.Y] [--dry-run] [--json]
  reval hook codex|claude-code [--since GIT-REF] [--tests CMD | --no-tests] [--python X.Y]
  reval hook --print-config codex|claude-code [--every-turn] [the options the hook is to run with]

`apply` refactors the main Python files of the directory, compares the workspace's own tests on the version before
and the version after, and writes the result into the directory only if its cost is lower and no test gives a
different result (reval.core.pipeline). It prints the cost before and after, the transformations by kind, the tests
compared, and whether the result was committed. Its exit status is 0 whether or not anything changed; only an error
makes it non-zero. CMD is a program and its arguments, written as on a command line; it is run without a shell.

`hook` is `apply` on the directory that a harness's hook payload names (reval.plugin.hooks): Claude Code's at the end
of a session, or of every turn when configured with --every-turn; Codex's at the end of every turn, the one event it
has. Any other harness calls `reval apply "$WORKSPACE"` after its process exits. A hook never fails its harness: it
reports on stderr, also an error, and its exit status is 0.
"""

from __future__ import annotations

import argparse
import difflib
import json
import signal
import sys
import tempfile
from pathlib import Path
from types import FrameType

from reval.core import pipeline
from reval.plugin import hooks
from reval.plugin.workspace import PYTEST, Workspace

COST = {"X": "excess_complexity", "W": "flagged_lines", "N": "size"}  # the pipeline's record keys, in the paper's terms


def apply(root: Path, since: str | None, tests: str | None, python: tuple[int, int], dry_run: bool) -> dict:
    """Applies ReVal once to the directory root (the arguments: reval.plugin.workspace.Workspace) and returns the
    report: the costs before and after, the transformations by kind, the regression test check, the changed files,
    and whether they were written (if not, the reason). dry_run: nothing is written, and the report has the diff.
    The copies are made beside the directory, where the configuration files above it apply to them as they do to
    it; none outlives the call."""
    root = root.resolve(strict=True)
    if not root.is_dir():
        raise NotADirectoryError(root)
    with tempfile.TemporaryDirectory(dir=root.parent, prefix=".reval-") as scratch:
        workspace = Workspace(root, Path(scratch), since, tests, python)
        b = workspace.state()
        record = pipeline.apply(workspace, b)
        check = record["audit"]
        accepted = check is not None and not check["differ"]
        if check is None:
            reason = "no transformation lowers the cost"
        elif check["differ"]:
            reason = f"tests give a different result: {', '.join(check['differ'])}"
        elif dry_run:
            reason = "dry run"
        else:
            reason = None if workspace.commit(b) else "the workspace was edited during the check"
    changed = workspace.changed if accepted else {}
    tested = None
    if check is not None:
        tested = {"compared": check["tests"], "differing": check["differ"], "volatile": check["volatile"]}
    report = {
        "workspace": str(root),
        "committed": reason is None,
        "reason": reason,
        "before": {COST[k]: v for k, v in record["before"].items()},
        "after": {COST[k]: v for k, v in record["after"].items()},
        "transformations": {
            "extract function" if kind == "outline" else f"syntax: {kind}": n for kind, n in record["host"].items()
        },
        "tests": tested,
        "files": sorted(changed),
        "seconds": record["secs"],
    }
    if dry_run:
        report["diff"] = "\n".join(
            line
            for f in sorted(changed)
            for line in difflib.unified_diff(
                b["files"][f].splitlines(), changed[f].splitlines(), f"a/{f}", f"b/{f}", lineterm=""
            )
        )
    return report


def cost_change(report: dict) -> str:
    return ", ".join(
        f"{name.replace('_', ' ')} {report['before'][name]} -> {report['after'][name]}" for name in COST.values()
    )


def render(report: dict) -> str:
    """A report as text: one line per item, then the diff of a dry run."""
    tests = report["tests"]
    return "\n".join(
        [
            f"workspace        {report['workspace']}",
            f"cost             {cost_change(report)}",
            "transformations  " + (", ".join(f"{n} {kind}" for kind, n in report["transformations"].items()) or "none"),
            "tests            "
            + (
                "not run"
                if tests is None
                else f"{tests['compared']} compared, "
                f"{len(tests['differing'])} differing, {len(tests['volatile'])} volatile"
            ),
            "committed        " + ("yes" if report["committed"] else f"no: {report['reason']}"),
            *report.get("diff", "").splitlines(),
        ]
    )


def version(text: str) -> tuple[int, int]:
    major, minor = map(int, text.split("."))
    return major, minor


def parser() -> argparse.ArgumentParser:
    options = argparse.ArgumentParser(add_help=False)
    options.add_argument(
        "--since",
        metavar="GIT-REF",
        help="the commit the session started from: ReVal leaves the "
        "functions unchanged since then as they are (default: it may transform every function)",
    )
    tests = options.add_mutually_exclusive_group()
    tests.add_argument(
        "--tests",
        metavar="CMD",
        help="the command that runs the workspace's tests, from the workspace root: a program and its arguments, "
        f"run without a shell (default, when the workspace has test files: {PYTEST})",
    )
    tests.add_argument("--no-tests", dest="tests", action="store_const", const="", help="run no test")
    options.add_argument(
        "--python",
        metavar="X.Y",
        type=version,
        default=sys.version_info[:2],
        help="the version of the interpreter that runs the workspace's code (default: this one's)",
    )
    top = argparse.ArgumentParser(
        prog="reval",
        description="ReVal (Refactor, then Validate): validated refactoring "
        "of a coding agent's workspace after a session, with no model call.",
    )
    commands = top.add_subparsers(dest="command", required=True)
    a = commands.add_parser("apply", parents=[options], help="apply ReVal to a workspace directory")
    a.add_argument("workspace", type=Path)
    a.add_argument("--dry-run", action="store_true", help="write nothing; print the diff")
    a.add_argument("--json", action="store_true", help="print the report as JSON")
    h = commands.add_parser(
        "hook",
        parents=[options],
        help="apply ReVal as a harness's session-end hook",
        description="Applies ReVal to the directory that a harness's hook payload names: Claude Code's SessionEnd or "
        'Stop input on stdin, or Codex\'s notify argument. Any other harness: call `reval apply "$WORKSPACE"` after '
        "the harness process exits, which is the between-session placement the method assumes.",
    )
    h.add_argument("harness", choices=hooks.HARNESSES)
    h.add_argument("payload", nargs="?", help="Codex's notify argument (Claude Code's payload is read from stdin)")
    h.add_argument(
        "--print-config",
        action="store_true",
        help="print the harness configuration that installs the hook with the given options, and do nothing else. "
        f"Claude Code: the SessionEnd event, whose hooks get at most {hooks.SESSION_END_TIMEOUT} seconds, so the "
        "hook runs with --no-tests (a result is committed without the regression test check) unless --tests is "
        "given. Codex: notify, which runs at the end of every turn",
    )
    h.add_argument(
        "--every-turn",
        action="store_true",
        help="with --print-config claude-code: configure the Stop event instead, which runs the hook, with the "
        "tests, at the end of every turn: files then change under the session's live context, and the user is "
        "shown a message",
    )
    return top


def run(argv: list[str]) -> None:
    args = parser().parse_args(argv)
    if args.command == "apply":
        report = apply(args.workspace, args.since, args.tests, args.python, args.dry_run)
        print(json.dumps(report, indent=2) if args.json else render(report))
    elif args.print_config:
        command = [sys.executable, "-m", "reval", *(a for a in argv if a not in ("--print-config", "--every-turn"))]
        print(hooks.config(args.harness, command, args.tests, args.every_turn))
    else:
        root = hooks.directory(args.harness, args.payload if args.harness == "codex" else sys.stdin.read())
        if root is None:
            return
        report = apply(root, args.since, args.tests, args.python, dry_run=False)
        print(render(report), file=sys.stderr)
        if args.harness == "claude-code" and report["committed"]:
            print(hooks.claude_code_output(f"ReVal refactored {', '.join(report['files'])}: {cost_change(report)}"))


def terminate(signum: int, frame: FrameType | None) -> None:
    """The handler of a termination signal: the run ends as an exit that names the signal, so that the copies are
    removed on the way out."""
    sys.exit(signal.strsignal(signum))


def main() -> int:
    """Runs `reval` with the command line's arguments; the exit status of a run that raised nothing."""
    argv = sys.argv[1:]
    hook = argv[:1] == ["hook"]
    signal.signal(signal.SIGTERM, terminate)
    try:
        run(argv)
    except Exception as e:
        if not hook:
            raise
        print(f"reval hook: {type(e).__name__}: {e}", file=sys.stderr)
    except SystemExit:  # argparse has reported the error on stderr, or the run was terminated
        if not hook:
            raise
    return 0
