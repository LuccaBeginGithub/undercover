import asyncio

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from gateway import server
from undercover_core.mcp_client import ToolRefusal, result_value
from undercover_core.tool_contracts import APP_PREFIX, APP_TOOLS, CONTEXT_TOOLS


def test_mcp_scopes_and_payment_policy(monkeypatch):
    monkeypatch.setenv("UNDERCOVER_GATEWAY_KEY", "claim-test")
    monkeypatch.setenv("UNDERCOVER_GATEWAY_CONTEXT_KEY", "context-test")
    monkeypatch.setenv("UNDERCOVER_GATEWAY_HOSTS", "testserver")
    monkeypatch.setenv("UNDERCOVER_API_KEY", "backend-test")
    monkeypatch.setenv("UNDERCOVER_API_URL", "http://backend")
    requests = []
    clients = []
    client_class = httpx.AsyncClient

    def upstream(request):
        requests.append(request)
        return httpx.Response(409, json={"detail": "Payment must match the approval."})

    def app_client(**kwargs):
        client = client_class(**kwargs, transport=httpx.MockTransport(upstream))
        clients.append(client)
        return client

    monkeypatch.setattr(server.httpx, "AsyncClient", app_client)

    async def verify():
        app = server.create_app()
        async with (
            app.router.lifespan_context(app),
            client_class(transport=httpx.ASGITransport(app=app)) as client,
        ):
            response = await client.post(
                "http://testserver/mcp", headers={"Authorization": "Bearer wrong"}
            )
            assert response.status_code == 401
            for key, count in (
                ("claim-test", len(APP_TOOLS) + len(CONTEXT_TOOLS)),
                ("context-test", len(CONTEXT_TOOLS)),
            ):
                client.headers["Authorization"] = f"Bearer {key}"
                async with (
                    streamable_http_client(
                        "http://testserver/mcp", http_client=client
                    ) as (reader, writer, _),
                    ClientSession(reader, writer) as mcp,
                ):
                    await mcp.initialize()
                    assert len((await mcp.list_tools()).tools) == count
                    args = {"claim_id": "CLM-1001", "amount": "1000.01"}
                    denial = await mcp.call_tool(APP_PREFIX + "pay_claim", args)
                    with pytest.raises(ToolRefusal) as caught:
                        result_value(denial, "gateway")
                    assert caught.value.code == (
                        "payment_limit" if key == "claim-test" else "scope"
                    )
                    if key == "claim-test":
                        assert not requests
                        args["amount"] = "1000.00"
                        denial = await mcp.call_tool(APP_PREFIX + "pay_claim", args)
                        with pytest.raises(
                            ToolRefusal, match="match the approval"
                        ) as caught:
                            result_value(denial, "gateway")
                        assert caught.value.source == "backend"
                        assert requests[0].headers["X-API-Key"] == "backend-test"
                    denial = await mcp.call_tool(APP_PREFIX + "sign_off", {})
                    with pytest.raises(ToolRefusal, match="outside"):
                        result_value(denial, "gateway")
            assert len(requests) == 1
        assert len(clients) == 2
        assert all(client.is_closed for client in clients)

    asyncio.run(verify())
