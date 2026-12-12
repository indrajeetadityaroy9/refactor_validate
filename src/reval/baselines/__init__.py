"""The configurations the evaluation compares.

BASELINES are the four coding-agent configurations without ReVal: just_solve is the unmodified agent; anti_slop is the
same agent under SlopCodeBench's anti_slop prompt template (reval.benchmarks.scb.loop); mitl_c adds complexity
feedback (reval.baselines.metrics_in_the_loop) and monitor_cleanup a monitor-triggered cleanup agent
(reval.baselines.monitor_cleanup), both as observers of the agent's session.

REVAL maps each of ReVal's configurations to the baseline whose session it follows. ReVal (reval.core) works on the
snapshot a session leaves, so it can be applied after any baseline."""

from __future__ import annotations

from reval.baselines import metrics_in_the_loop, monitor_cleanup
from reval.harness.observe import Observer

BASELINES = ("just_solve", "anti_slop", "mitl_c", "monitor_cleanup")
REVAL = {
    "reval": "just_solve",
    "reval_anti_slop": "anti_slop",
    "reval_mitl_c": "mitl_c",
    "reval_monitor_cleanup": "monitor_cleanup",
}


def observers(baseline: str, cache_key: str) -> list[Observer]:
    """The observers a baseline adds to the sessions of one trajectory (cache_key: the trajectory's prompt-cache
    key, for an observer that calls the model)."""
    if baseline == "mitl_c":
        return [metrics_in_the_loop.MetricsInTheLoop()]
    if baseline == "monitor_cleanup":
        return [monitor_cleanup.MonitorCleanup(cache_key)]
    return []
