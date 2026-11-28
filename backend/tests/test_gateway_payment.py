import httpx
from fastapi.testclient import TestClient

from agent import main
from backend import configuration, store
from backend.main import app
from backend.tests.test_durable import ScriptedModel, approval, call
from undercover_core.mcp_client import McpRemote, ToolRefusal, backend_value
from undercover_core.tool_contracts import APP_PREFIX, APP_TOOLS


def test_graph_gateway_refusal_holds_for_a_handler(
    tmp_path, monkeypatch, connected_agent
):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "gateway.db"))
    monkeypatch.setenv("UNDERCOVER_GATEWAY_URL", "http://gateway/mcp")
    path = "/api/claims/CLM-1001"

    with TestClient(app) as client:
        with store.database(write=True) as db:
            configuration.put_setting(db, "limit_cents", 150_000)
        seen = []

        def gateway(_remote, name, arguments):
            seen.append((name, arguments["claim_id"]))
            if name == APP_PREFIX + "pay_claim":
                raise ToolRefusal(
                    "gateway", "The gateway refused payment.", "payment_limit"
                )
            spec = APP_TOOLS[name.removeprefix(APP_PREFIX)]
            target, data = spec.request(arguments)
            response = client.request(
                spec.method, target, json=data or None, headers=_remote.work_headers
            )
            return backend_value(
                httpx.Response(
                    response.status_code,
                    content=response.content,
                    request=httpx.Request(spec.method, f"http://testserver{target}"),
                )
            )

        monkeypatch.setattr(McpRemote, "call", gateway)
        monkeypatch.setattr(
            main,
            "model",
            lambda: ScriptedModel(messages=iter([call("read_claim"), approval(1100)])),
        )
        with connected_agent(client):
            client.post(path + "/run").raise_for_status()

        held = client.get(path).json()
        assert held["status"] == "waiting_for_sign_off"
        assert held["decision"]["hold_reason"] == "The gateway refused this payment."
        assert held["payment"] is None
        assert seen == [
            (APP_PREFIX + name, "CLM-1001")
            for name in ("get_claim", "record_decision", "pay_claim")
        ]
        steps = client.get(path + "/activity").json()
        assert any(
            entry.get("detail", {}).get("source") == "gateway" for entry in steps
        )
        assert client.post(path + "/sign-off").json()["payment"]["amount"] == 1100
