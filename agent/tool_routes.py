"""Bind the model's tool calls to the assigned claim and selected route."""

import os
from collections.abc import Callable

import httpx

from undercover_core.activity import Lookup, ToolEvent
from undercover_core.mcp_client import McpRemote, ToolRefusal, backend_value
from undercover_core.mcp_server import CONTEXT_URL
from undercover_core.tool_contracts import APP_PREFIX, APP_TOOLS, CONTEXT_PREFIX
from undercover_core.work_identity import CLAIM_WORK_HEADER, EXECUTION_HEADER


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
            McpRemote(
                url,
                os.getenv("UNDERCOVER_GATEWAY_KEY", ""),
                "gateway",
                {
                    key: client.headers[key]
                    for key in (EXECUTION_HEADER, CLAIM_WORK_HEADER)
                    if key in client.headers
                },
            )
            if url
            else None
        )
        self.context_service = McpRemote(
            os.getenv("UNDERCOVER_CONTEXT", CONTEXT_URL),
            os.getenv("UNDERCOVER_CONTEXT_KEY", ""),
        )

    def direct(self, name: str, arguments: dict):
        spec = APP_TOOLS[name]
        path, body = spec.request(arguments | {"claim_id": self.claim_id})
        return backend_value(self.client.request(spec.method, path, json=body or None))

    def app(self, name: str, arguments: dict):
        return self.call(APP_PREFIX, name, arguments, self.direct)

    def context(self, name: str, arguments: dict):
        result = self.call(CONTEXT_PREFIX, name, arguments, self.context_service.call)
        visible = CONTEXT_PREFIX + name if self.gateway else name
        query = " ".join(map(str, arguments.values()))
        entries = context_entries(name, query, result)
        self.emit(
            ToolEvent(
                kind="lookup",
                name=visible,
                main_input=query,
                source="context",
                message=f"Looked up {query or name.replace('_', ' ')}.",
                lookups=entries,
            )
        )
        return result

    def call(
        self,
        prefix: str,
        name: str,
        arguments: dict,
        fallback: Callable,
    ):
        visible = prefix + name if self.gateway else name
        target = (
            self.claim_input(arguments)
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

    def claim_input(self, arguments: dict) -> str:
        details = [self.claim_id]
        details.extend(
            str(arguments[key]) for key in ("benefit", "outcome") if key in arguments
        )
        details.extend(
            f"USD {arguments[key]}" for key in ("payout", "amount") if key in arguments
        )
        return " · ".join(details)


def context_entries(name: str, query: str, result: dict) -> list[Lookup]:
    if name == "search_documents":
        hits = result["matches"]
        if hits:
            return [
                Lookup(
                    **hit["source"], item=f"Section {hit['number']} · {hit['title']}"
                )
                for hit in hits
            ]
        return [Lookup(**source, item=query) for source in result["sources"]]
    item = (
        f"Section {result['number']} · {result['title']}"
        if name == "read_section"
        else result.get("term") or query or "Claim rules"
    )
    return [Lookup(**result["source"], item=item)]
