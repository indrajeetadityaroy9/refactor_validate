"""The relay between a harness session and its observers (reval.harness.observe). Standard library only: it runs in the
session's process (mini-swe-agent's venv) and in the service of monitor_cleanup.

post() sends one event to an observer URL in the name of a harness and names the session's log (the service appends
the observer's rows there itself); a failure (the error the service reports, or the request failing) is logged here
as an "error" row and raised. Attached is mini-swe-agent's DockerEnvironment on the running container of a session
(for both releases in use: the one of the mini harness and the one monitor_cleanup's released agent builds on).
"""

import json
import traceback
import urllib.request


def post(url: str, harness: str, event: dict, log: str) -> str | None:
    """The context the observer at url returns for event (None when it has nothing to say); log is the path of the
    session's observer log."""
    # Rule of the experiment: an observer that fails, or cannot be reached, is an infrastructure failure of the
    # session. It is recorded as an "error" row of the session's log and raised, so the session is never graded.
    try:
        request = urllib.request.Request(
            url,
            json.dumps({"harness": harness, "event": event, "log": log}).encode(),
            {"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request) as r:
            reply = json.loads(r.read().decode())
        error = reply["error"]
    except Exception:
        reply, error = None, traceback.format_exc()
    if error:
        with open(log, "a") as f:
            f.write(json.dumps({"event": "error", "error": error}) + "\n")
        raise RuntimeError("observer failed: " + error)
    return reply["context"]


class Attached:
    """A mixin placed before mini-swe-agent's DockerEnvironment: the session's running container
    (reval.harness.base.start; its caller removes it) is used, never started or removed. A container that is gone
    (removed under the run) is an infrastructure failure, never an observation: without this check the agent would
    keep calling the model after every failed command until its step limit."""

    def __init__(self, container: str, **kwargs: object) -> None:
        self.container = container
        super().__init__(**kwargs)

    def _start_container(self) -> None:
        self.container_id = self.container

    def cleanup(self) -> None:
        pass

    def execute(self, *args: object, **kwargs: object) -> dict:
        out = super().execute(*args, **kwargs)
        if "No such container: " + self.container in out.get("output", ""):
            raise RuntimeError("the session's container " + self.container + " is gone")
        return out
