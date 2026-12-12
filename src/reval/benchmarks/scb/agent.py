"""A harness of this package as a SlopCodeBench agent (HarnessAgent), and one checkpoint of a problem run the way
SlopCodeBench's runner runs one (main):

  python -m reval.benchmarks.scb.agent <spec.json>

spec: {"problem", "t", "start" (a snapshot dir; None: the empty workspace), "out" (the checkpoint dir), "harness",
"observers" (observer URLs), "prompt" (the name of SlopCodeBench's prompt template), "cache_key" (the prompt-cache
key of the trajectory)}. The checkpoint dir holds what SlopCodeBench's runner leaves for a checkpoint (prompt.txt,
snapshot/, diff.json, agent/, inference_result.json, evaluation.json, evaluation/, quality_analysis/). It is made under
<out>.part and renamed to out once evaluated, so out exists if and only if the checkpoint is done. A limit of the
harness ends the session normally (as SlopCodeBench's own mini-swe-agent does); a failure raises out of the process:
it is an infrastructure failure and is never graded.
"""

from __future__ import annotations

import json
import shutil
import sys
from collections.abc import Sequence
from pathlib import Path
from types import SimpleNamespace

from slop_code.agent_runner import reporting
from slop_code.agent_runner.agent import Agent, AgentConfigBase
from slop_code.agent_runner.models import AgentCostLimits
from slop_code.agent_runner.runner import (
    AgentRunner,
    create_agent_session,
    evaluate_agent_snapshot,
    get_task_for_checkpoint,
)
from slop_code.common import SNAPSHOT_DIR_NAME
from slop_code.common.llms import TokenUsage
from slop_code.execution import Session

from reval.benchmarks.scb import runs
from reval.config import cfg
from reval.harness import base

SESSION = "s1"  # the one harness session of a checkpoint, under its agent/ dir
STATIC = Path("/static")  # where SlopCodeBench's runtimes mount static assets


class HarnessAgent(Agent):
    """SlopCodeBench's Agent over a harness of this package: its run is one fresh harness session in a sandbox built
    from SlopCodeBench's session, with its files in the session dir `out`."""

    def __init__(
        self, harness: base.Harness, problem: str, observers: Sequence[str], cache_key: str, out: Path
    ) -> None:
        limits = AgentCostLimits(**base.limits(harness.name)["cost_limits"])
        super().__init__(harness.name, problem, limits, None, False)
        self.harness, self.observers, self.cache_key = harness, observers, cache_key
        self.out = out
        self.failure: Exception | None = None  # an infrastructure failure; run_checkpoint would only record it

    @classmethod
    def _from_config(cls, config: AgentConfigBase, *args: object) -> Agent:
        raise TypeError("HarnessAgent is built by reval.benchmarks.scb.agent, not from an agent configuration")

    def setup(self, session: Session) -> None:
        self.session = session

    def run(self, task: str) -> None:
        # Rule of the experiment: a session that fails is an infrastructure failure and its checkpoint is never
        # graded. SlopCodeBench's run_checkpoint would record the exception as the agent's error and go on to
        # evaluate, so it is kept here and main raises it again.
        try:
            self.session_run(task)
        except Exception as e:
            self.failure = e
            raise

    def session_run(self, task: str) -> None:
        spec = self.session.spec
        extra = spec.docker.extra_mounts
        box = base.Sandbox(
            image=spec.get_base_image(),
            workspace=self.session.working_dir,
            workdir=spec.docker.workdir,
            user=spec.get_container_user(),
            network=spec.effective_network_mode(),
            env=dict(spec.environment.env),
            mounts={
                **{
                    h: c if isinstance(c, str) else c["bind"]
                    for h, c in extra.items()
                    if isinstance(c, str) or c["mode"] == "ro"
                },
                **{
                    str(a.absolute_path): str(STATIC / a.save_path) for a in (self.session.static_assets or {}).values()
                },
            },
            writable={h: c["bind"] for h, c in extra.items() if not isinstance(c, str) and c["mode"] != "ro"},
            setup=tuple(spec.get_setup_commands()),
        )
        r = self.harness.session(box, task, self.observers, self.out, self.cache_key)
        tokens = TokenUsage(input=r["uncached"], cache_read=r["cached"], output=r["output"])
        self.usage.steps += r["calls"]
        self.usage.net_tokens += tokens
        self.usage.current_tokens = tokens

    def reset(self) -> None:
        pass

    def save_artifacts(self, path: Path) -> None:
        shutil.copytree(self.out.parent, path, symlinks=True, dirs_exist_ok=True)

    def cleanup(self) -> None:
        pass


def main(spec: dict) -> None:
    """Runs the checkpoint spec describes and evaluates it (module docstring)."""
    p, t, out, start = spec["problem"], spec["t"], Path(spec["out"]), spec["start"]
    pc, env = runs.problem_config(p), runs.environment()
    checkpoint = pc.checkpoints[f"checkpoint_{t}"]
    stage = out.with_name(f"{out.name}.part")
    shutil.rmtree(stage, ignore_errors=True)
    save_dir = reporting.setup_checkpoint_output_directory(checkpoint, stage)
    harness = base.get(spec["harness"])
    runs.image()
    with create_agent_session(pc, env) as session:
        if start is None:
            session.materialize_assets()
        else:
            session.restore_from_snapshot_dir(Path(start))
            # the resume step of SlopCodeBench's runner (a failing command is logged and skipped), on this session
            AgentRunner._run_resume_commands(
                SimpleNamespace(run_spec=SimpleNamespace(environment=env), session=session)
            )
        agent = HarnessAgent(harness, p, spec["observers"], spec["cache_key"], stage / "sessions" / SESSION)
        agent.setup(session)
        task = get_task_for_checkpoint(
            checkpoint.name,
            pc.get_checkpoint_spec(checkpoint.name),
            runs.template(spec["prompt"]),
            pc.entry_file,
            env,
            is_first_checkpoint=start is None,
            output_path=save_dir,
            agent_type=harness.name,
            agent_version=harness.version,
            model_name=cfg()["endpoint"]["model"],
        )
        result = agent.run_checkpoint(task)
        if agent.failure:
            raise agent.failure
        diff = session.finish_checkpoint(save_dir / SNAPSHOT_DIR_NAME)
        reporting.save_agent_checkpoint_info(save_dir, diff, result, agent)
    evaluate_agent_snapshot(checkpoint, save_dir, save_dir / SNAPSHOT_DIR_NAME, pc, env)
    save_dir.rename(out)
    shutil.rmtree(stage)


if __name__ == "__main__":
    main(json.loads(Path(sys.argv[1]).read_text()))
