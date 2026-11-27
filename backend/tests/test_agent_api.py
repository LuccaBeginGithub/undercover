from fastapi.testclient import TestClient

from backend.main import app
from backend.tests.test_auth import dana_headers
from undercover_core.service_auth import agent_headers

SPEC = "/api/agent/openapi.json"
CLAIM = "/api/agent/claims/CLM-1001"


def test_agent_schema_only_exposes_eight_tools(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "agent-api.db"))
    with TestClient(app, headers={}) as client:
        assert client.get(SPEC).status_code == 401
        schema = client.get(SPEC, headers=agent_headers()).json()
        assert client.get(SPEC, headers=dana_headers()).json() == schema

    assert "servers" not in schema
    operations = {
        spec["operationId"]: spec
        for methods in schema["paths"].values()
        for spec in methods.values()
    }
    assert set(operations) == {
        "get_claim",
        "get_policy",
        "get_claim_history",
        "search_documents",
        "read_section",
        "calculate_payout",
        "record_decision",
        "pay_claim",
    }
    assert len(schema["paths"]) == len(operations)
    for operation in operations.values():
        assert len(operation["description"].splitlines()) == 1
        assert all(
            param["required"] and param["in"] in {"path", "query"}
            for param in operation.get("parameters", [])
        )
    payment = operations["pay_claim"]["requestBody"]
    assert payment["required"]
    ref = payment["content"]["application/json"]["schema"]["$ref"]
    assert schema["components"]["schemas"][ref.split("/")[-1]]["required"] == ["amount"]


def test_claim_tools_match_the_assigned_claim(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "claim-tools.db"))
    with TestClient(app, headers=agent_headers()) as client:
        claim = client.get(CLAIM).json()
        assert client.get(CLAIM + "/policy").json() == {
            "policy": claim["policy"],
            "plan": claim["plan"],
        }
        assert (
            client.get(CLAIM + "/history").json()
            == claim["customer"]["previous_claims"]
        )
        found = client.get(
            "/api/reference-sections/search", params={"query": "meals receipts"}
        ).json()
        assert any(
            match["document"] == "manual" and match["number"] == 10 for match in found
        )
        assert client.get("/api/reference-sections/manual/10").json()["number"] == 10
