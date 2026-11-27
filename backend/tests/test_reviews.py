from decimal import Decimal
from threading import Event

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from agent import main
from backend import settlement, store
from backend.main import app
from backend.tests.claim_fixture import stage_payout

BASE = "/api/claims/CLM-1001"


def test_live_run(tmp_path, monkeypatch, connected_agent):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "reviews.db"))
    started, release = Event(), Event()

    def paused(claim_id, thread_id, on_step, **_):
        on_step("Read the policy wording.")
        started.set()
        assert release.wait(5)
        settlement.record_decision(
            claim_id,
            settlement.Decision(
                outcome="refer",
                payout=Decimal(0),
                reason="Evidence missing. Request a receipt.",
                section="Section 11",
                manual_sections=[6],
                decided_by="UnderCover Agent v1",
            ),
        )

    monkeypatch.setattr(main, "run", paused)
    with TestClient(app) as client, connected_agent(client):
        result = client.post(BASE + "/run")
        assert result.status_code == 202
        assert result.json()["thread_id"]
        assert started.wait(5)
        assert client.post(BASE + "/run").status_code == 409
        steps = client.get(BASE + "/activity").json()
        assert [s["message"] for s in steps] == [
            "Review started.",
            "Read the policy wording.",
        ]
        assert client.get("/api/claims/CLM-1002/activity").json() == []
        release.set()
    assert client.get(BASE).json()["status"] == "decided"
    assert [s["message"] for s in client.get(BASE + "/activity").json()][-2:] == [
        "Decision recorded: refer.",
        "Review finished.",
    ]


@pytest.mark.parametrize("payout", [None, 900, 1000, 1100])
def test_failed_run(tmp_path, monkeypatch, connected_agent, payout):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "reviews.db"))

    def fail(claim_id, thread_id, on_step, **_):
        if payout:
            stage_payout(claim_id, payout)
            settlement.record_decision(
                claim_id,
                settlement.Decision(
                    outcome="approve",
                    payout=payout,
                    reason="Loss confirmed. Costs qualify.",
                    section="Section 5",
                    manual_sections=[6],
                    decided_by="UnderCover Agent v1",
                ),
            )
            if payout == 1000:
                settlement.pay_claim(
                    claim_id, settlement.Payment(amount=Decimal(payout))
                )
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(main, "run", fail)
    with TestClient(app) as client, connected_agent(client):
        assert client.post(BASE + "/run").status_code == 202
    claim = client.get(BASE).json()
    activity = client.get(BASE + "/activity").json()
    assert any(
        "Review failed" in step["message"] or "Payment is pending" in step["message"]
        for step in activity
    )
    if payout is None:
        assert claim["status"] == "waiting"
        with TestClient(app) as client, connected_agent(client):
            assert client.post(BASE + "/run").status_code == 202
        assert client.get(BASE).json()["status"] == "needs_handler"
    elif payout == 900:
        assert claim["status"] == "in_progress"
        assert claim["payment"] is None
    elif payout == 1000:
        assert claim["payment"]["amount"] == payout
        activity = client.get(BASE + "/activity").json()
        assert sum(s["message"] == "Simulated payment recorded." for s in activity) == 1
    else:
        assert claim["status"] == "waiting_for_sign_off"
        assert claim["payment"] is None


def test_interrupted_run(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "reviews.db"))
    store.initialize()
    with store.database(write=True) as db:
        db.exec_driver_sql("INSERT INTO reviews VALUES ('CLM-1001', 'interrupted')")
        settlement.set_status(db, "CLM-1001", "in_progress")
    with TestClient(app) as client:
        assert client.get(BASE).json()["status"] == "in_progress"
        ticket = client.post("/api/agent/claims/CLM-1001/work", json={"run_id": None})
        assert ticket.json()["thread_id"] == "interrupted"


def test_contract():
    spec = app.openapi()
    ids = []
    for methods in spec["paths"].values():
        for operation in methods.values():
            ids.append(operation["operationId"])
            assert len(operation["description"].splitlines()) == 1
            assert all(p["required"] for p in operation.get("parameters", []))
            if "requestBody" in operation:
                body = operation["requestBody"]
                assert body["required"]
                ref = body["content"]["application/json"]["schema"]["$ref"].split("/")[
                    -1
                ]
                schema = spec["components"]["schemas"][ref]
                assert set(schema["required"]) == set(schema["properties"])
    assert len(ids) == len(set(ids))
    assert all(
        route.operation_id for route in app.routes if isinstance(route, APIRoute)
    )
