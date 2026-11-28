"""Authorize and proxy the allowlisted UnderCover tool calls."""

import logging
import os
from contextlib import asynccontextmanager
from dataclasses import dataclass
from decimal import Decimal
from typing import Literal

import httpx
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager
from mcp.types import CallToolResult, Tool
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from undercover_core.mcp_client import (
    TIMEOUT,
    McpRemote,
    ToolFailure,
    ToolRefusal,
    backend_value,
    failure,
    refused,
    success,
)
from undercover_core.mcp_server import CONTEXT_URL, bearer_matches, transport_security
from undercover_core.service_auth import agent_headers
from undercover_core.tool_contracts import (
    APP_PREFIX,
    APP_TOOLS,
    CONTEXT_PREFIX,
    CONTEXT_TOOLS,
    Pay,
)
from undercover_core.work_identity import CLAIM_WORK_HEADER, EXECUTION_HEADER

logger = logging.getLogger(__name__)
PAYMENT_LIMIT_CENTS = 100_000
Role = Literal["claim", "context"]


def role(request: Request) -> Role | None:
    claim_key = os.getenv("UNDERCOVER_GATEWAY_KEY", "")
    context_key = os.getenv("UNDERCOVER_GATEWAY_CONTEXT_KEY", "")
    if claim_key and claim_key != context_key and bearer_matches(request, claim_key):
        return "claim"
    if bearer_matches(request, context_key):
        return "context"
    return None


class Endpoint:
    def __init__(self, manager: StreamableHTTPSessionManager):
        self.manager = manager

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if not role(Request(scope)):
            response = JSONResponse({"detail": "Gateway credentials required."}, 401)
            await response(scope, receive, send)
            return
        await self.manager.handle_request(scope, receive, send)


def list_for(principal: Role | None) -> list[Tool]:
    contracts = {CONTEXT_PREFIX + name: spec for name, spec in CONTEXT_TOOLS.items()}
    if principal == "claim":
        contracts.update({APP_PREFIX + name: spec for name, spec in APP_TOOLS.items()})
    return [
        Tool(
            name=name,
            description=spec.description,
            inputSchema=spec.inputs.model_json_schema(),
        )
        for name, spec in contracts.items()
    ]


def enforce_payment(arguments: dict) -> None:
    cents = Pay.model_validate(arguments).amount * Decimal(100)
    if cents > PAYMENT_LIMIT_CENTS:
        raise ToolRefusal(
            "gateway",
            "Agent payment exceeds the gateway's $1,000.00 limit.",
            "payment_limit",
        )


@dataclass(frozen=True)
class Upstreams:
    backend: httpx.AsyncClient
    context_http: httpx.AsyncClient
    context: McpRemote


async def call_app(
    operation: str,
    arguments: dict,
    backend: httpx.AsyncClient,
    work_headers: dict[str, str],
) -> CallToolResult:
    if operation == "pay_claim":
        enforce_payment(arguments)
    spec = APP_TOOLS[operation]
    path, body = spec.request(arguments)
    response = await backend.request(
        spec.method, path, json=body or None, headers=agent_headers() | work_headers
    )
    return success(backend_value(response))


async def call_context(
    operation: str, arguments: dict, upstreams: Upstreams
) -> CallToolResult:
    values = CONTEXT_TOOLS[operation].inputs.model_validate(arguments)
    return await upstreams.context.result(
        operation, values.model_dump(mode="json"), client=upstreams.context_http
    )


async def route_tool(
    principal: Role | None,
    name: str,
    args: dict,
    upstreams: Upstreams,
    work_headers: dict[str, str],
) -> CallToolResult:
    if name.startswith(CONTEXT_PREFIX) and principal:
        operation = name.removeprefix(CONTEXT_PREFIX)
        if operation in CONTEXT_TOOLS:
            return await call_context(operation, args, upstreams)
    if name.startswith(APP_PREFIX) and principal == "claim":
        operation = name.removeprefix(APP_PREFIX)
        if operation in APP_TOOLS:
            return await call_app(operation, args, upstreams.backend, work_headers)
    raise ToolRefusal(
        "gateway", "This tool is outside the credential's scope.", "scope"
    )


async def health(_request: Request) -> Response:
    return JSONResponse({"status": "ok"})


def create_app() -> Starlette:
    server = Server("UnderCover tool gateway")

    def gateway_request() -> Request:
        request = server.request_context.request
        if not isinstance(request, Request):
            raise ToolRefusal("gateway", "Gateway credentials required.", "scope")
        return request

    @server.list_tools()
    async def list_tools() -> list[Tool]:
        return list_for(role(gateway_request()))

    @server.call_tool(validate_input=False)
    async def call_tool(name: str, arguments: dict) -> CallToolResult:
        try:
            request = gateway_request()
            work_headers = {
                key: request.headers[key]
                for key in (EXECUTION_HEADER, CLAIM_WORK_HEADER)
                if key in request.headers
            }
            return await route_tool(
                role(request),
                name,
                arguments,
                request.app.state.upstreams,
                work_headers,
            )
        except ToolRefusal as error:
            return refused(error)
        except ValidationError:
            return refused(
                ToolRefusal("gateway", "The tool inputs are invalid.", "input")
            )
        except (httpx.HTTPError, ToolFailure, ExceptionGroup, TimeoutError):
            logger.warning("A gateway upstream request failed.")
            return failure()

    manager = StreamableHTTPSessionManager(
        app=server,
        stateless=True,
        json_response=True,
        security_settings=transport_security("gateway"),
    )

    @asynccontextmanager
    async def lifespan(app: Starlette):
        api = os.getenv("UNDERCOVER_API_URL", "http://127.0.0.1:8000").rstrip("/")
        context = McpRemote(
            os.getenv("UNDERCOVER_CONTEXT", CONTEXT_URL),
            os.getenv("UNDERCOVER_CONTEXT_KEY", ""),
        )
        async with (
            httpx.AsyncClient(base_url=api, timeout=TIMEOUT) as backend,
            httpx.AsyncClient(
                headers=context.headers(), timeout=TIMEOUT
            ) as context_http,
            manager.run(),
        ):
            app.state.upstreams = Upstreams(backend, context_http, context)
            yield

    return Starlette(
        routes=[Route("/mcp", Endpoint(manager)), Route("/health", health)],
        lifespan=lifespan,
    )


app = create_app()
