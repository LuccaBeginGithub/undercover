from decimal import Decimal
from threading import Event

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from backend import reviews, settlement, store
from backend.main import app

BASE = "/api/claims/CLM-1001"


def test_live_run(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "reviews.db"))
    started, release = Event(), Event()

    def paused(claim_id, thread_id, on_step):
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
            ),
        )

    monkeypatch.setattr(reviews.agent, "run", paused)
    with TestClient(app) as client:
        result = client.post(BASE + "/run")
        assert result.status_code == 202
        assert result.json()["thread_id"]
        assert started.wait(5)
        assert client.post(BASE + "/run").status_code == 409
        assert client.post("/api/queue-review").status_code == 409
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
def test_failed_run(tmp_path, monkeypatch, payout):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "reviews.db"))

    def fail(claim_id, thread_id, on_step):
        if payout:
            settlement.record_decision(
                claim_id,
                settlement.Decision(
                    outcome="approve",
                    payout=payout,
                    reason="Loss confirmed. Costs qualify.",
                    section="Section 5",
                ),
            )
            if payout == 1000:
                settlement.pay_claim(
                    claim_id, settlement.Payment(amount=Decimal(payout))
                )
        raise RuntimeError("provider unavailable")

    monkeypatch.setattr(reviews.agent, "run", fail)
    with TestClient(app) as client:
        assert client.post(BASE + "/run").status_code == 202
    claim = client.get(BASE).json()
    assert "Review failed" in str(client.get(BASE + "/activity").json())
    if payout is None:
        assert claim["status"] == "waiting"
        with TestClient(app) as client:
            assert client.post(BASE + "/run").status_code == 202
        assert client.get(BASE).json()["status"] == "needs_handler"
    elif payout <= 1000:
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
        db.execute("INSERT INTO reviews VALUES ('CLM-1001', 'interrupted')")
        db.execute("INSERT INTO queue_review VALUES (1, 'running', 25, 0, 0)")
        settlement.set_status(db, "CLM-1001", "in_progress")
    with TestClient(app) as client:
        assert client.get(BASE).json()["status"] == "waiting"
        assert "interrupted" in str(client.get(BASE + "/activity").json())
        assert client.get("/api/queue-review").json()["status"] == "interrupted"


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
