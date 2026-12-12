"""Session-end hooks: how a harness tells ReVal that a session ended, and in which directory.

ReVal is applied between sessions: after the last edit of one session and before the next session starts with a fresh
context. A hook that runs at the end of every turn of an interactive session changes files while the agent's context
still holds their old text.

Codex CLI. The `notify` key of the user's ~/.codex/config.toml (a top-level key, an array of strings; Codex ignores
it in a project's .codex/config.toml) names a program that Codex runs whenever it emits a supported event, currently
only `agent-turn-complete`: `notify` has no session-end event. With `codex exec`, which takes one prompt and exits
when its turn is complete, the event is the end of the session; in an interactive session ReVal runs after every
turn. The program receives a single JSON argument, after the configured ones, with the fields `type`, `thread-id`,
`turn-id`, `cwd` (the working directory), `input-messages` and `last-assistant-message`.
  https://developers.openai.com/codex/config-advanced#notifications
  https://developers.openai.com/codex/config-reference   (the `notify` key)
  https://developers.openai.com/codex/noninteractive     (`codex exec`)

Claude Code. A hook is a handler of a hook event in a JSON settings file (~/.claude/settings.json for all projects,
.claude/settings.json for one): {"hooks": {<event>: [{"hooks": [{"type": "command", "command": <shell command>}]}]}}.
A command hook receives the event's JSON on stdin; among the input fields common to every event is `cwd`, the working
directory when the hook is invoked, so one entry point serves both events below. Exit status 2 or `decision: "block"`
would keep Claude working, and ReVal sends neither. Claude never sees the stderr of a hook that exits 0.
  `SessionEnd` runs when a session ends (exit, /clear, a switch with /resume): the event configured by default. Its
  hooks share a budget of 1.5 seconds; a handler's `timeout` raises the budget to its value, up to 60 seconds, the
  timeout configured here (the environment variable CLAUDE_CODE_SESSIONEND_HOOKS_TIMEOUT_MS overrides the budget).
  60 seconds do not hold a test suite that runs on both versions, and twice when a result differs, so the configured
  command has --no-tests unless a test command is given: a result is then committed for its lower cost and the
  validator's acceptance alone, without the regression test check. Claude Code discards a SessionEnd hook's JSON
  output.
  `Stop` runs every turn, when the main agent has finished responding, and a command hook may take 600 seconds: the
  tests run, but the files change under a live context, which the user learns from the `systemMessage` the hook
  prints (one JSON object on stdout with exit status 0; Claude Code shows the field to the user).
  https://code.claude.com/docs/en/hooks   (Configuration, Common input fields, Exit code output, Timeouts, JSON
                                           output, Stop, SessionEnd)

Any other harness: call `reval apply "$WORKSPACE"` after the harness process exits, which is the between-session
placement the method assumes.
"""

from __future__ import annotations

import json
import shlex
from pathlib import Path

HARNESSES = ("codex", "claude-code")
SESSION_END_TIMEOUT = 60  # seconds: the most a handler's `timeout` raises the budget of Claude Code's SessionEnd to


def directory(harness: str, payload: str) -> Path | None:
    """The directory a harness's payload names: Codex's `notify` argument or Claude Code's hook input (of SessionEnd
    or Stop). None for a Codex event other than the end of a turn."""
    event = json.loads(payload)
    if harness == "codex" and event["type"] != "agent-turn-complete":
        return None
    return Path(event["cwd"])


def config(harness: str, command: list[str], tests: str | None, every_turn: bool) -> str:
    """The configuration that makes a harness run command (the program and its arguments) as its hook. tests is the
    test command among those arguments (None: they name none).

    Codex: the `notify` line of ~/.codex/config.toml under comment lines that say where it goes and when it runs.
    Claude Code: a settings file, to be merged with an existing one. It configures SessionEnd with the largest
    timeout the event allows, and --no-tests added to a command that names no test command; with every_turn it
    configures Stop."""
    if harness == "codex":
        return (
            "# In ~/.codex/config.toml, above the first [table].\n"
            "# Codex's notify has one event, the end of a turn: with `codex exec` (one turn per run) that is the end\n"
            "# of the session; in an interactive session ReVal runs after every turn.\n"
            f"notify = {json.dumps(command, ensure_ascii=False)}"
        )
    if every_turn:
        event, handler = "Stop", {"command": shlex.join(command)}
    else:
        command = command if tests is not None else [*command, "--no-tests"]
        event, handler = "SessionEnd", {"command": shlex.join(command), "timeout": SESSION_END_TIMEOUT}
    return json.dumps({"hooks": {event: [{"hooks": [{"type": "command", **handler}]}]}}, indent=2)


def claude_code_output(message: str) -> str:
    """What a Claude Code hook prints on stdout to show the user a message."""
    return json.dumps({"systemMessage": message})
