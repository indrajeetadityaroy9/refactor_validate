"""ReVal for any coding-agent harness: one command applied to a workspace directory after a session ends.

ReVal runs outside the harness and calls no model, so it needs nothing from the harness but the directory the session
worked in:

  workspace  a local directory as the pipeline's Interface: which files ReVal may change, where the candidate result
             is written, how the workspace's own tests are run on both versions
  cli        `reval apply <workspace>` (also `python -m reval`), and `reval hook <harness>`
  hooks      the session-end interfaces of Codex CLI and Claude Code: their payloads and configuration
"""
