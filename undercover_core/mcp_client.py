"""Send an authenticated MCP request over Streamable HTTP."""

import asyncio
import json
from dataclasses import dataclass
from typing import Literal

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult, TextContent

Source = Literal["backend", "gateway", "context", "memory"]
TIMEOUT = 12


@dataclass
class ToolRefusal(Exception):
    source: Source
    reason: str
    code: str = "refused"

    def __str__(self) -> str:
        return self.reason


class ToolFailure(RuntimeError):
    """The tool service could not complete the request."""


def success(value: object) -> CallToolResult:
    return CallToolResult(
        structuredContent={"value": value},
        content=[TextContent(type="text", text=json.dumps(value))],
    )


def refused(error: ToolRefusal) -> CallToolResult:
    return CallToolResult(
        isError=True,
        structuredContent={
            "source": error.source,
            "reason": error.reason,
            "code": error.code,
        },
        content=[TextContent(type="text", text=error.reason)],
    )


def failure() -> CallToolResult:
    return CallToolResult(
        isError=True,
        structuredContent={"failure": True},
        content=[TextContent(type="text", text="The tool's upstream service failed.")],
    )


def result_value(result: CallToolResult, source: Source):
    details = result.structuredContent or {}
    if details.get("failure"):
        raise ToolFailure("The tool's upstream service failed.")
    if result.isError:
        message = " ".join(
            item.text for item in result.content if isinstance(item, TextContent)
        )
        raise ToolRefusal(
            details.get("source", source),
            details.get("reason", message or "The tool refused the request."),
            details.get("code", "refused"),
        )
    if "value" not in details:
        raise ToolFailure("The tool returned an unreadable result.")
    return details["value"]


@dataclass(frozen=True)
class McpRemote:
    url: str
    key: str = ""
    source: Source = "context"

    async def result(self, tool: str, arguments: dict) -> CallToolResult:
        headers = {"Authorization": f"Bearer {self.key}"} if self.key else {}
        async with (
            asyncio.timeout(TIMEOUT),
            httpx.AsyncClient(headers=headers, timeout=TIMEOUT) as http,
            streamable_http_client(self.url, http_client=http) as (reader, writer, _),
            ClientSession(reader, writer) as session,
        ):
            await session.initialize()
            return await session.call_tool(tool, arguments)

    def call(self, tool: str, arguments: dict):
        with asyncio.Runner(loop_factory=asyncio.new_event_loop) as runner:
            result = runner.run(self.result(tool, arguments))
        return result_value(result, self.source)


def backend_value(response: httpx.Response):
    if response.is_client_error:
        try:
            detail = response.json().get("detail", response.reason_phrase)
        except (ValueError, AttributeError):
            detail = response.reason_phrase
        reason = detail if isinstance(detail, str) else json.dumps(detail)
        raise ToolRefusal("backend", reason, str(response.status_code))
    response.raise_for_status()
    return response.json()
