"""Serve governance lookups through stateless FastMCP."""

import os
from collections.abc import Callable
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from mcp.types import CallToolResult
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from context.catalog import Catalog
from undercover_core.governance import GOVERNANCE
from undercover_core.mcp_client import ToolRefusal, refused, success
from undercover_core.mcp_server import bearer_matches, transport_security
from undercover_core.tool_contracts import Document, Plan, Record


class ContextAuth:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        key = os.getenv("UNDERCOVER_CONTEXT_KEY", "")
        if (
            scope["type"] == "http"
            and scope["path"] == "/mcp"
            and key
            and not bearer_matches(Request(scope), key)
        ):
            await JSONResponse({"detail": "Context credentials required."}, 401)(
                scope,
                receive,
                send,
            )
            return
        await self.app(scope, receive, send)


def answer(lookup: Callable, *arguments) -> CallToolResult:
    try:
        return success(lookup(*arguments))
    except ToolRefusal as error:
        return refused(error)


def create_app(directory: Path = GOVERNANCE) -> Starlette:
    catalog = Catalog(directory)
    mcp = FastMCP(
        "UnderCover context",
        stateless_http=True,
        json_response=True,
        transport_security=transport_security("context"),
    )

    @mcp.tool(structured_output=False)
    def lookup_term(term: str) -> CallToolResult:
        """Look up a term in the policy glossary."""
        return answer(catalog.lookup_term, term)

    @mcp.tool(structured_output=False)
    def describe_fields(record: Record) -> CallToolResult:
        """Describe fields in a business record."""
        return answer(catalog.describe_fields, record)

    @mcp.tool(structured_output=False)
    def get_plan(plan: Plan) -> CallToolResult:
        """Read a plan's benefits, limits and add-ons."""
        return answer(catalog.get_plan, plan)

    @mcp.tool(structured_output=False)
    def get_claim_rules() -> CallToolResult:
        """Read the rules claims operations applies."""
        return answer(catalog.get_claim_rules)

    @mcp.tool(structured_output=False)
    def search_reference_data(query: str) -> CallToolResult:
        """Find facts containing every query word."""
        return answer(catalog.search_reference_data, query)

    @mcp.tool(structured_output=False)
    def search_documents(query: str) -> CallToolResult:
        """Find numbered reference sections by text."""
        return answer(catalog.search_documents, query)

    @mcp.tool(structured_output=False)
    def read_section(document: Document, number: int) -> CallToolResult:
        """Read one numbered wording or manual section."""
        return answer(catalog.read_section, document, number)

    @mcp.custom_route("/health", methods=["GET"])
    async def health(_request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok"})

    app = mcp.streamable_http_app()
    app.add_middleware(ContextAuth)
    return app


app = create_app()
