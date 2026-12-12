"""The evaluation's configuration (configs/reval.yaml), the split of SlopCodeBench's problems, and the helpers for
record files: files made once and then reused (once, cached) and append-only JSONL logs (append, last)."""

from __future__ import annotations

import csv
import fcntl
import functools
import hashlib
import json
import os
import shutil
import subprocess
from collections.abc import Callable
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
    bare name, with function calling and reasoning, at zero price: the cost limits of the harnesses then never bind,
    and the evaluation prices the tokens itself (cfg endpoint.price, reval.evaluate)."""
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


def splits() -> dict[str, str]:
    """Problem -> split (train, val or test), in the order of cfg split_file."""
    rows = csv.DictReader((ROOT / cfg()["split_file"]).read_text().splitlines(), delimiter="\t")
    return {r["problem"]: r["split"] for r in rows}


def test_sets() -> dict[str, list[str]]:
    """The two halves of the test split, each in the order of cfg split_file: "primary", the problems whose hidden
    test results were never seen during development, and "sensitivity", those listed in cfg inspected_file."""
    rows = csv.DictReader((ROOT / cfg()["inspected_file"]).read_text().splitlines(), delimiter="\t")
    seen, test = {r["problem"] for r in rows}, [p for p, s in splits().items() if s == "test"]
    return {"primary": [p for p in test if p not in seen], "sensitivity": [p for p in test if p in seen]}


def once(f: Path, make: Callable[[Path], None]) -> Path:
    """f (a file or a directory), made by make(tmp) the first time it is asked for. tmp becomes f only when make
    returns, so a crash never leaves a partial f. There is one maker per f across threads and processes (flock on a
    lock file under cache/locks, because a maker may rebuild f's directory); concurrent callers wait, then reuse f."""
    locks = path("cache") / "locks"
    locks.mkdir(parents=True, exist_ok=True)
    with open(locks / hashlib.sha1(os.path.abspath(f).encode()).hexdigest(), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if not f.exists():
            f.parent.mkdir(parents=True, exist_ok=True)
            tmp = f.with_name(f".{f.name}.tmp")
            shutil.rmtree(tmp) if tmp.is_dir() else tmp.unlink(missing_ok=True)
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
