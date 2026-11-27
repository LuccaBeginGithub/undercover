"""Bind the model's tool calls to the assigned claim and selected route."""

import os
from collections.abc import Callable

import httpx

from undercover_core.activity import ToolEvent
from undercover_core.mcp_client import McpRemote, ToolRefusal, backend_value
from undercover_core.tool_contracts import APP_PREFIX, APP_TOOLS, CONTEXT_PREFIX


def ignore_event(_event: ToolEvent) -> None:
    pass


class ClaimRoute:
    def __init__(
        self,
        client: httpx.Client,
        claim_id: str,
        emit: Callable[[ToolEvent], None] = ignore_event,
    ):
        self.client = client
        self.claim_id = claim_id
        self.emit = emit
        url = os.getenv("UNDERCOVER_GATEWAY_URL", "").strip()
        self.gateway = (
            McpRemote(url, os.getenv("UNDERCOVER_GATEWAY_KEY", ""), "gateway")
            if url
            else None
        )

    def direct(self, name: str, arguments: dict):
        spec = APP_TOOLS[name]
        path, body = spec.request(arguments | {"claim_id": self.claim_id})
        return backend_value(self.client.request(spec.method, path, json=body or None))

    def app(self, name: str, arguments: dict):
        return self.call(APP_PREFIX, name, arguments, self.direct)

    def context(self, name: str, arguments: dict):
        return self.call(CONTEXT_PREFIX, name, arguments, self.local_document)

    def local_document(self, name: str, arguments: dict):
        if name == "read_section":
            path = "/api/reference-sections/{document}/{number}".format(**arguments)
            return backend_value(self.client.get(path))
        return backend_value(self.client.get("/api/reference-sections"))

    def call(
        self,
        prefix: str,
        name: str,
        arguments: dict,
        fallback: Callable,
    ):
        visible = prefix + name if self.gateway else name
        target = (
            self.claim_id
            if prefix == APP_PREFIX
            else " ".join(map(str, arguments.values()))
        )
        self.emit(
            ToolEvent(
                kind="tool",
                message=f"Called {visible}.",
                name=visible,
                main_input=target,
                source=None,
                lookups=[],
            )
        )
        try:
            if self.gateway:
                values = (
                    arguments | {"claim_id": self.claim_id}
                    if prefix == APP_PREFIX
                    else arguments
                )
                return self.gateway.call(visible, values)
            return fallback(name, arguments)
        except ToolRefusal as error:
            self.emit(
                ToolEvent(
                    kind="refusal",
                    source=error.source,
                    name=visible,
                    main_input=target,
                    message=error.reason,
                    lookups=[],
                )
            )
            raise
