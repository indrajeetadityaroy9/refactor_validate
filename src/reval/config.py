"""The evaluation's configuration (configs/reval.yaml), the splits of SlopCodeBench's problems (split), host-wide
locks (lock), and the helpers for record files: files made once and then reused (once, cached) and append-only JSONL
logs (append, last)."""

from __future__ import annotations

import contextlib
import csv
import fcntl
import functools
import hashlib
import json
import os
import shutil
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path

import yaml

SRC = Path(__file__).resolve().parents[1]  # the directory holding this package: a subprocess's PYTHONPATH entry
ROOT = SRC.parent  # the checkout, which holds the split files (data/)


@functools.cache
def cfg() -> dict:
    return yaml.safe_load((Path(__file__).parent / "configs/reval.yaml").read_text())


def path(*keys: str) -> Path:
    """The host path configured at keys: its value under the configured root (cfg root)."""
    v = cfg()
    for k in keys:
        v = v[k]
    return Path(os.path.expanduser(cfg()["root"])) / v


@functools.cache
def bridge() -> str:
    """The address of the host on Docker's default bridge network, where the observers' service listens
    (reval.harness.observe)."""
    return subprocess.run(
        ["docker", "network", "inspect", "bridge", "-f", "{{range .IPAM.Config}}{{.Gateway}}{{end}}"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()


def api_key() -> str:
    """The API key of the model endpoint, from the environment variable cfg endpoint.key_env names."""
    return os.environ[cfg()["endpoint"]["key_env"]]


def registry() -> Path:
    """A litellm model registry (the JSON litellm.register_model reads, under cfg cache) for the litellm clients of
    the model (mini-swe-agent's model, monitor_cleanup's monitor). It lists the model as f"openai/{model}" and by its
    bare name, with function calling and reasoning, at zero price: the cost limits of the harnesses then never bind
    (the evaluation reports tokens, not cost)."""
    model = cfg()["endpoint"]["model"]
    entry = {
        "litellm_provider": "openai",
        "mode": "chat",
        "input_cost_per_token": 0.0,
        "output_cost_per_token": 0.0,
        "supports_function_calling": True,
        "supports_reasoning": True,
    }
    return once(
        path("cache") / "litellm" / f"{model}.json",
        lambda tmp: tmp.write_text(json.dumps({f"openai/{model}": entry, model: entry})),
    )


def table(key: str) -> list[dict[str, str]]:
    """The rows of the tab-separated file of the checkout that cfg names at key."""
    return list(csv.DictReader((ROOT / cfg()[key]).read_text().splitlines(), delimiter="\t"))


def split(name: str, inspected: bool) -> list[str]:
    """The problems of split `name` in the order of cfg split_file; with inspected False, without the problems of cfg
    inspected_file (those whose hidden test results were seen during development)."""
    seen = set() if inspected else {r["problem"] for r in table("inspected_file")}
    return [r["problem"] for r in table("split_file") if r["split"] == name and r["problem"] not in seen]


@contextlib.contextmanager
def lock(name: str) -> Iterator[None]:
    """Holds the host-wide lock `name` across threads and processes (flock on the file of that name under
    cache/locks)."""
    locks = path("cache") / "locks"
    locks.mkdir(parents=True, exist_ok=True)
    with open(locks / name, "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def once(f: Path, make: Callable[[Path], None]) -> Path:
    """f (a file or a directory), made by make(tmp) the first time it is asked for. tmp becomes f only when make
    returns, so a crash never leaves a partial f. There is one maker per f across threads and processes (lock, on a
    file outside f's directory because a maker may rebuild that directory); concurrent callers wait, then reuse f."""
    with lock(hashlib.sha1(os.path.abspath(f).encode()).hexdigest()):
        if not f.exists():
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_name(f".{f.name}.tmp")
            if tmp.is_dir():
                shutil.rmtree(tmp)
            else:
                tmp.unlink(missing_ok=True)
            make(tmp)
            tmp.replace(f)
    return f


def cached(f: Path, make: Callable[[], dict]) -> dict:
    """The JSON record at f, made by make() the first time (once); always the record as read from f."""
    return json.loads(once(f, lambda tmp: tmp.write_text(json.dumps(make()))).read_text())


def append(f: Path, row: dict) -> None:
    """Appends one JSON row to f (each file has a single writer)."""
    with f.open("a") as fh:
        fh.write(json.dumps(row) + "\n")


def last(f: Path, key: Callable[[dict], object]) -> dict:
    """The last row per key of a JSONL file ({} before its first row)."""
    return {key(r): r for r in map(json.loads, f.read_text().splitlines())} if f.exists() else {}
