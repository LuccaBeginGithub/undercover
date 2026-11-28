"""Handler-authenticated backend calls for a single Copilot invocation."""

import json
import os
from dataclasses import dataclass, field
from uuid import uuid4

import httpx

from agent.copilot_memory import HandlerMemory
from agent.tool_routes import context_entries
from undercover_core.copilot import ToolKind, WorkerTurn
from undercover_core.mcp_client import ToolRefusal, backend_value
from undercover_core.tool_contracts import CONTEXT_PREFIX


def signed_client(authorization: str) -> httpx.Client:
    return httpx.Client(
        base_url=os.getenv("UNDERCOVER_API_URL", "http://127.0.0.1:8000"),
        headers={"Authorization": authorization},
        timeout=20,
    )


@dataclass(frozen=True)
class TurnContext:
    work: WorkerTurn
    handler: dict
    client: httpx.Client = field(repr=False)
    memory: HandlerMemory | None = None

    @property
    def path(self) -> str:
        return (
            f"/api/copilot/conversations/{self.work.conversation_id}"
            f"/turns/{self.work.turn_id}/worker"
        )

    def callback(self, action: str, fields: dict, method: str = "PUT"):
        body = fields | {"generation": self.work.generation}
        return backend_value(
            self.client.request(method, self.path + "/" + action, json=body)
        )

    def read(self, name: str, inputs: dict):
        return backend_value(
            self.client.post("/api/copilot/read", json={"name": name, "inputs": inputs})
        )

    def card(self, kind: ToolKind, name: str, inputs: dict, call):
        rendered = json.dumps(inputs, ensure_ascii=False)
        step = {
            "step_id": str(uuid4()),
            "kind": kind,
            "name": name,
            "main_input": " · ".join(str(value) for value in inputs.values())[:300],
            "inputs": rendered[:2500],
            "result": None,
            "reason": None,
        }
        self.callback("step", step | {"status": "working"})
        try:
            value = call()
        except ToolRefusal as error:
            self.callback(
                "step", step | {"status": "refused", "reason": error.reason[:1000]}
            )
            return {"refused": error.reason}
        except (httpx.HTTPError, TimeoutError, RuntimeError, ExceptionGroup):
            reason = "The service could not complete this tool."
            self.callback("step", step | {"status": "failed", "reason": reason})
            return {"failed": reason}
        preview = json.dumps(value, ensure_ascii=False)
        if kind == "context":
            sources = context_entries(
                name.removeprefix(CONTEXT_PREFIX), step["main_input"], value
            )
            provenance = dict.fromkeys(
                f"{source.file} · {source.owner}" for source in sources
            )
            preview = "\n".join(provenance) + "\n" + preview
        self.callback("step", step | {"status": "done", "result": preview[:6000]})
        return value
