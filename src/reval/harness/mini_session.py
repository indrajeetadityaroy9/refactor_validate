"""One mini-swe-agent session (reval.harness.mini), run by the Python of mini-swe-agent's venv with the spec of the
session (JSON) on stdin: mini-swe-agent's shipped tool-calling configuration (config/mini.yaml: agent templates,
environment, model templates and arguments) with SlopCodeBench's limits, the model at the endpoint the spec names
(litellm), acting in the session's running container. The trajectory is saved to the path the spec names after every
step and before every observer event. An uncaught exception exits non-zero. Imports only minisweagent and
reval.harness.relay.
"""

import json
import sys
import uuid
from pathlib import Path

from minisweagent.agents.default import DefaultAgent
from minisweagent.config import get_config_from_spec
from minisweagent.environments.docker import DockerEnvironment
from minisweagent.exceptions import FormatError
from minisweagent.models.litellm_model import LitellmModel

from reval.harness import relay

HARNESS = "mini"
CONFIG = "mini.yaml"  # the default configuration of mini-swe-agent (tool calling)


class Container(relay.Attached, DockerEnvironment):
    """mini-swe-agent's docker environment, attached to the session's running container."""


class Agent(DefaultAgent):
    """mini-swe-agent's default agent, posting the events of its session to the observers (reval.harness.observe)
    through the relay: start before its first model call, a step per executed tool call (its observation as output)
    and per FormatError (ok False, the error as output), stop at the end of the run. The contexts the observers return
    become user messages: the start's after the task, a step's after its observations (a FormatError's after the
    agent's error message)."""

    def __init__(self, model: LitellmModel, env: Container, spec: dict, **kwargs: object) -> None:
        super().__init__(model, env, **kwargs)
        self.spec, self.session = spec, uuid.uuid4().hex

    def post(self, kind: str, **fields: object) -> list[dict]:
        """Posts event kind (with fields) and returns the contexts of the observers as user messages. The transcript is
        saved first."""
        s = self.spec
        self.save(self.config.output_path)
        event = {
            "kind": kind,
            "session": self.session,
            "container": s["container"],
            "workdir": s["workdir"],
            "root": s["root"],
            "transcript": s["trajectory"],
            **fields,
        }
        contexts = [relay.post(url, HARNESS, event, s["log"]) for url in s["observers"]]
        return [self.model.format_message(role="user", content=c) for c in contexts if c]

    def run(self, task: str = "", **kwargs: object) -> dict:
        result = super().run(task, **kwargs)
        self.post("stop")
        return result

    def query(self) -> dict:
        if not self.n_calls:
            self.add_messages(*self.post("start", prompt=self.spec["prompt"]))
        return super().query()

    def step(self) -> list[dict]:
        # Rule of the experiment: a response the harness rejects is a step of the session too (ok False), so the
        # observers see it; the harness then handles its FormatError as it always does.
        try:
            return super().step()
        except FormatError as e:  # run() adds e.messages after the step
            e.messages = (
                *e.messages,
                *self.post("step", call=f"format-error-{self.n_calls}", output=e.messages[0]["content"], ok=False),
            )
            raise

    def execute_actions(self, message: dict) -> list[dict]:
        observations = super().execute_actions(message)
        return observations + self.add_messages(
            *(c for o in observations for c in self.post("step", call=o["tool_call_id"], output=o["content"]))
        )


def main() -> None:
    spec = json.load(sys.stdin)
    config = get_config_from_spec(CONFIG)
    model = LitellmModel(
        **config["model"]
        | {
            "model_name": f"openai/{spec['model']}",
            "litellm_model_registry": spec["registry"],
            "model_kwargs": config["model"]["model_kwargs"]
            | {
                "api_base": spec["api"],  # the key is OPENAI_API_KEY (reval.harness.mini) and is never serialised
                # sent in the body: litellm's openai provider drops the reasoning_effort argument (drop_params is set in
                # the shipped configuration) for a model name it does not know as a reasoning model, whatever the registry
                # says
                # prompt_cache_key: the trajectory's key, so that the endpoint keeps one prompt cache per trajectory
                "extra_body": {"reasoning_effort": spec["effort"], "prompt_cache_key": spec["cache_key"]},
            },
            # the registry's price of the model is zero, which the cost check would reject as missing cost information
            "cost_tracking": "ignore_errors",
        }
    )
    env = Container(spec["container"], image=spec["image"], cwd=spec["workdir"], **config["environment"])
    Agent(
        model,
        env,
        spec,
        **config["agent"]
        | {"step_limit": spec["step_limit"], "cost_limit": spec["cost_limit"], "output_path": Path(spec["trajectory"])},
    ).run(spec["prompt"])


if __name__ == "__main__":
    main()
