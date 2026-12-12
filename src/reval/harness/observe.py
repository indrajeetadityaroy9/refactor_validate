"""Observers: how a baseline acts inside an agent session, independently of the harness.

An observer (the measurement of mitl_c, the monitor of monitor_cleanup) sees the events of an agent session and may
answer with context that the agent reads before its next model call. Observers live in the driver process behind one
HTTP service (url). A harness posts the events of its session there through reval.harness.relay, one at a time, naming
the session's LOG. The service calls the observer on the posted Event with a log(row) function that appends the row
to that LOG at once; it then logs the observer's seconds and replies with the context and the error (None, or the
traceback, which the relay logs and raises). A failure is an "error" row in the LOG, and rows() raises on it: it is an
infrastructure failure, never an outcome.

Event.history() gives the transcript of the session so far as turns, in order from its start:
  {"role": "user", "text"}                                     the prompt, and context that observers gave
  {"role": "assistant", "text", "calls": [{"id", "command"}]}  command: the shell command of the call
  {"role": "tool", "id", "output"}                             the output of a call
"""

from __future__ import annotations

import dataclasses
import functools
import http
import json
import threading
import time
import traceback
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Protocol

from reval.config import append, bridge
from reval.harness import base

LOG = "observer.jsonl"


@dataclasses.dataclass(frozen=True)
class Event:
    """kind is "start" (the prompt is submitted), "step" (a tool call ran) or "stop" (the session ends). Every event
    carries the session's harness, id and container, the workspace's path in the container (workdir) and on the host
    (root), and the path of the transcript (history). A start carries the prompt; a step the id of the call, its
    output and whether the harness accepted it."""

    kind: str
    harness: str
    session: str
    container: str
    workdir: str
    root: Path
    transcript: Path
    prompt: str | None = None
    call: str | None = None
    output: str | None = None
    ok: bool = True

    def history(self) -> list[dict]:
        return base.get(self.harness).history(self.transcript)


class Observer(Protocol):
    def __call__(self, event: Event, log: Callable[[dict], None]) -> str | None:
        """The context for the agent after event (None: nothing). log(row) appends a row to the session's LOG at once;
        a row with "usage" ({"prompt_tokens", "completion_tokens"}) counts toward the observer tokens of the
        session."""


OBSERVERS: list[Observer] = []
SERVICE: list[str] = []  # [the base URL of the service], once started
GUARD = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        raw, log = body["event"], functools.partial(append, Path(body["log"]))
        answer, error, t0 = None, None, time.monotonic()
        # Rule of the experiment: an observer that raises is an infrastructure failure of the session, recorded as an
        # "error" row of its LOG and reported to the relay, which raises it in the session's process.
        try:
            event = Event(
                harness=body["harness"], **raw | {"root": Path(raw["root"]), "transcript": Path(raw["transcript"])}
            )
            answer = OBSERVERS[int(self.path.strip("/"))](event, log)
        except Exception:
            error = traceback.format_exc()
            log({"event": "error", "error": error})
        log({"event": "observer", "secs": time.monotonic() - t0})
        data = json.dumps({"context": answer, "error": error}).encode()
        self.send_response(http.HTTPStatus.OK)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: object) -> None:
        pass


def url(observer: Observer) -> str:
    """The URL of the observer on this process's service, which is started on first use at the host's address on
    the docker bridge (config.bridge)."""
    with GUARD:
        if not SERVICE:
            srv = ThreadingHTTPServer((bridge(), 0), Handler)
            srv.daemon_threads = True
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            SERVICE.append(f"http://{srv.server_address[0]}:{srv.server_port}")
        if not any(o is observer for o in OBSERVERS):
            OBSERVERS.append(observer)
        return f"{SERVICE[0]}/{next(i for i, o in enumerate(OBSERVERS) if o is observer)}"


def rows(d: Path) -> list[dict]:
    """The rows of every LOG under d, the logs in the order of their paths. Raises on an error row."""
    out = [json.loads(line) for f in sorted(d.rglob(LOG)) for line in f.read_text().splitlines()]
    if errors := [r["error"] for r in out if r["event"] == "error"]:
        raise RuntimeError(f"{d}: an observer failed: {errors[0]}")
    return out


def usage(d: Path) -> dict:
    """The seconds and the model tokens (prompt, completion) of the observers over the sessions under d (rows()
    raises on a failure)."""
    rs = rows(d)
    return {
        "observer_secs": sum(r["secs"] for r in rs if "secs" in r),
        "observer_prompt": sum(r["usage"]["prompt_tokens"] for r in rs if "usage" in r),
        "observer_completion": sum(r["usage"]["completion_tokens"] for r in rs if "usage" in r),
    }
