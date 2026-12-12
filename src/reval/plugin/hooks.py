"""Session-end hooks: how a harness tells ReVal that a session ended, and in which directory.

Codex CLI. The `notify` key of the user's ~/.codex/config.toml (a top-level key, an array of strings; Codex ignores
it in a project's .codex/config.toml) names a program that Codex runs whenever it emits a supported event, currently
only `agent-turn-complete`. The program receives a single JSON argument, after the configured ones, with the fields
`type`, `thread-id`, `turn-id`, `cwd` (the working directory), `input-messages` and `last-assistant-message`.
  https://developers.openai.com/codex/config-advanced#notifications
  https://developers.openai.com/codex/config-reference   (the `notify` key)

Claude Code. A hook is a handler of a hook event in a JSON settings file (~/.claude/settings.json for all projects,
.claude/settings.json for one): {"hooks": {<event>: [{"hooks": [{"type": "command", "command": <shell command>}]}]}}.
A command hook receives the event's JSON on stdin; among the common input fields is `cwd`, the working directory when
the hook is invoked. `Stop` runs when the main agent has finished responding, and takes no matcher; `SessionEnd` runs
when the session ends, under a budget of 1.5 seconds unless the handler sets a `timeout` (at most 60 seconds), so
`Stop` is the event configured here. A hook that exits 0 with one JSON object on stdout has its fields applied:
`systemMessage` is shown to the user; `decision: "block"` or exit status 2 would keep Claude working, and ReVal never
sends either. Claude never sees the stderr of a hook that exits 0.
  https://code.claude.com/docs/en/hooks   (Configuration, Common input fields, Exit code output, JSON output, Stop,
                                           SessionEnd)

Any other harness that can run a command when a session ends calls `reval apply "$WORKSPACE"`.
"""

from __future__ import annotations

import json
import shlex
from pathlib import Path

HARNESSES = ("codex", "claude-code")


def directory(harness: str, payload: str) -> Path | None:
    """The directory a harness's payload names: Codex's `notify` argument or Claude Code's hook input. None for a
    Codex event other than the end of a turn."""
    event = json.loads(payload)
    if harness == "codex" and event["type"] != "agent-turn-complete":
        return None
    return Path(event["cwd"])


def config(harness: str, command: list[str]) -> str:
    """The configuration that makes a harness run command (the program and its arguments) as its session-end hook:
    for Codex a line of ~/.codex/config.toml, placed before the first [table]; for Claude Code a settings file, to be
    merged with an existing one."""
    if harness == "codex":
        return f"notify = {json.dumps(command, ensure_ascii=False)}"
    return json.dumps({"hooks": {"Stop": [{"hooks": [{"type": "command", "command": shlex.join(command)}]}]}}, indent=2)


def claude_code_output(message: str) -> str:
    """What a Claude Code hook prints on stdout to show the user a message."""
    return json.dumps({"systemMessage": message})
