from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from backend import store
from backend.main import app

BASE = "/api/claims/CLM-1001"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "claims.db"))
    with TestClient(app) as client:
        with store.database(write=True) as db:
            db.exec_driver_sql(
                "UPDATE claims SET status='in_progress' WHERE id='CLM-1001'"
            )
        yield client


def decide(client, outcome, payout):
    return client.post(
        BASE + "/decision",
        json={
            "outcome": outcome,
            "payout": payout,
            "section": "Section 5",
            "reason": "The report confirms the loss. The item limit applies.",
        },
    )


def test_at_limit(client):
    assert client.post(BASE + "/payment", json={"amount": 1000}).status_code == 409
    assert decide(client, "approve", 1000).json()["status"] == "in_progress"
    assert client.post(BASE + "/payment", json={"amount": 900}).status_code == 409
    for _ in range(2):
        paid = client.post(BASE + "/payment", json={"amount": 1000}).json()
        assert paid["status"] == "decided"
        assert paid["payment"]["amount"] == 1000


def test_above_limit(client):
    assert decide(client, "approve", 1000.01).json()["status"] == "waiting_for_sign_off"
    assert decide(client, "approve", 1000).status_code == 409
    for value in [1000, 1000.01]:
        assert client.post(BASE + "/payment", json={"amount": value}).status_code == 409
    waiting = client.get(BASE).json()
    assert waiting["status"] == "waiting_for_sign_off"
    assert waiting["payment"] is None
    assert (
        client.post(BASE + "/sign-off", json={"handler_id": "bad"}).status_code == 422
    )

    def sign(handler_id):
        return client.post(BASE + "/sign-off", json={"handler_id": handler_id})

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(sign, ["HND-01", "HND-02"]))
    assert sorted(r.status_code for r in results) == [200, 409]
    pending = client.get(BASE).json()
    assert pending["status"] == "in_progress"
    assert pending["payment"] is None
    paid = client.post(BASE + "/payment", json={"amount": 1000.01}).json()
    assert paid["payment"]["signed_off_at"] == pending["signoff"]["signed_off_at"]
    assert paid["payment"]["handler_id"] in {"HND-01", "HND-02"}
    assert paid["payment"]["amount"] == 1000.01
    assert paid["status"] == "decided"
    with store.database() as db:
        assert db.exec_driver_sql("SELECT COUNT(*) FROM payments").scalar_one() == 1


@pytest.mark.parametrize("outcome", ["decline", "refer"])
def test_unpayable(client, outcome):
    assert decide(client, outcome, 100).status_code == 422
    assert decide(client, outcome, 0).json()["status"] == "decided"
    assert client.post(BASE + "/payment", json={"amount": 0}).status_code == 409


def test_invalid(client):
    assert client.post(BASE + "/decision", json={}).status_code == 422
    assert decide(client, "pending", 0).status_code == 422
    assert decide(client, "approve", 0.123).status_code == 422


def test_concurrent_decision_returns_the_existing_claim(client):
    def approve(_):
        return decide(client, "approve", 500)

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(approve, range(2)))
    assert [result.status_code for result in results] == [200, 200]
    assert results[0].json()["decision"] == results[1].json()["decision"]
    events = client.get(BASE + "/activity").json()
    assert [event["message"] for event in events] == ["Decision recorded: approve."]
