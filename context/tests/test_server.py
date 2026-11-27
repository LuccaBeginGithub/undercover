import asyncio

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from context.server import create_app
from undercover_core.mcp_client import ToolRefusal, result_value
from undercover_core.tool_contracts import CONTEXT_TOOLS

EXAMPLES = {
    "lookup_term": ({"term": "caRRIer"}, "definition"),
    "describe_fields": ({"record": "previous_claim"}, "fields"),
    "get_plan": ({"plan": "premium"}, "add_ons"),
    "get_claim_rules": ({}, "rules"),
    "search_reference_data": ({"query": "tropical MARISOL"}, "matches"),
    "search_documents": ({"query": "meals RECEIPTS"}, "matches"),
    "read_section": ({"document": "manual", "number": 10}, "text"),
}


def test_all_context_tools_over_stateless_http(monkeypatch):
    monkeypatch.setenv("UNDERCOVER_CONTEXT_KEY", "fixture")
    monkeypatch.setenv("UNDERCOVER_CONTEXT_HOSTS", "testserver")

    async def verify():
        app = create_app()
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client,
        ):
            url = "http://testserver/mcp"
            assert (await client.post(url)).status_code == 401
            client.headers["Authorization"] = "Bearer fixture"
            async with (
                streamable_http_client(url, http_client=client) as (reader, writer, _),
                ClientSession(reader, writer) as mcp,
            ):
                await mcp.initialize()
                tools = (await mcp.list_tools()).tools
                assert {tool.name for tool in tools} == CONTEXT_TOOLS.keys()
                for tool in tools:
                    assert tool.description
                    assert len(tool.description.splitlines()) == 1
                    schema = tool.inputSchema
                    assert set(schema.get("required", [])) == set(schema["properties"])
                for name, (arguments, field) in EXAMPLES.items():
                    answer = result_value(
                        await mcp.call_tool(name, arguments), "context"
                    )
                    assert answer[field]
                    sources = answer.get("sources") or [answer["source"]]
                    for source in sources:
                        assert set(source) == {"file", "owner", "system", "reviewed"}
                    if name == "search_documents":
                        assert all("source" in hit for hit in answer["matches"])
                    if name == "read_section":
                        assert answer["version"] == "2026.2"
                        assert "---" not in answer["text"]
                unknown = await mcp.call_tool("lookup_term", {"term": "unknown"})
                assert "Carrier" in result_value(unknown, "context")["terms"]
                missing = await mcp.call_tool(
                    "read_section", {"document": "wording", "number": 999}
                )
                with pytest.raises(ToolRefusal, match="Reference section not found"):
                    result_value(missing, "context")

    asyncio.run(verify())
