from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from backend import configuration, reviews, store
from backend.main import app
from backend.tests.claim_fixture import stage_payout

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
    if outcome == "approve" and payout > 0 and round(payout, 2) == payout:
        stage_payout("CLM-1001", payout)
    return client.post(
        BASE + "/decision",
        json={
            "outcome": outcome,
            "payout": payout,
            "section": "Section 5",
            "reason": "The report confirms the loss. The item limit applies.",
            "manual_sections": [6],
            "decided_by": "UnderCover Agent v1",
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
    assert client.post(BASE + "/payment", json={"amount": 1000}).status_code == 409
    assert client.post(BASE + "/payment", json={"amount": 1000.01}).status_code == 403
    waiting = client.get(BASE).json()
    assert waiting["status"] == "waiting_for_sign_off"
    assert waiting["payment"] is None
    with store.database(write=True) as db:
        assert (
            db.exec_driver_sql(
                "SELECT approval_limit_cents FROM decisions"
            ).scalar_one()
            == 100000
        )
        configuration.put_setting(db, "limit_cents", 200000)
    assert client.post(BASE + "/payment", json={"amount": 1000.01}).status_code == 409

    def sign(_):
        return client.post(BASE + "/sign-off", json={"handler_id": "HND-02"})

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(sign, range(2)))
    assert sorted(r.status_code for r in results) == [200, 409]
    paid = next(result.json() for result in results if result.is_success)
    assert paid["payment"]["signed_off_at"] == paid["signoff"]["signed_off_at"]
    assert paid["payment"]["handler_id"] == "HND-01"
    assert paid["decision"]["signed_off_by"] == "HND-01"
    assert paid["decision"]["signed_off_at"] == paid["signoff"]["signed_off_at"]
    assert paid["payment"]["amount"] == 1000.01
    assert paid["status"] == "decided"
    with store.database() as db:
        assert db.exec_driver_sql("SELECT COUNT(*) FROM payments").scalar_one() == 1


def test_over_limit_refusal_precedes_claim_lookup(client):
    reasons = set()
    for path in (BASE, "/api/claims/unknown"):
        denied = client.post(path + "/payment", json={"amount": 1000.01})
        assert denied.status_code == 403
        reasons.add(denied.json()["detail"])
    assert len(reasons) == 1
    assert "$1,000.00" in reasons.pop()


@pytest.mark.parametrize("outcome", ["decline", "refer"])
def test_unpayable(client, outcome):
    assert decide(client, outcome, 100).status_code == 422
    saved = decide(client, outcome, 0).json()
    assert saved["status"] == "decided"
    assert saved["decision"]["calculation"] is None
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


DECISION = {
    "outcome": "approve",
    "payout": 420,
    "reason": "The covered delay required additional expenses.",
    "section": "Section 3",
    "manual_sections": [6],
    "decided_by": "UnderCover Agent v2",
}


@pytest.mark.parametrize(
    "invalid",
    [
        {"reason": ""},
        {"reason": None},
        {"section": " "},
        {"decided_by": " "},
        {"payout": 0},
        {"outcome": "decline"},
        {"outcome": "refer"},
    ],
)
def test_section_14_fields_precede_claim_lookup(client, invalid):
    invalid_record = DECISION | invalid
    invalid_record = {k: v for k, v in invalid_record.items() if v is not None}
    result = client.post(
        "/api/claims/unknown/decision/with-references", json=invalid_record
    )
    assert result.status_code == 422
    assert "section 14" in result.text


def test_approval_uses_latest_calculation_for_active_attempt(client):
    def quote(amount):
        response = client.post(
            BASE + "/calculate-payout",
            json={
                "benefit": "trip_delay",
                "lines": [
                    {"description": "Receipts", "amount": amount, "kind": "expense"}
                ],
                "paid_by_others": 0,
            },
        )
        assert response.status_code == 200
        return response.json()

    def submit(amount):
        return client.post(
            BASE + "/decision/with-references",
            json=DECISION | {"payout": amount, "calculation": "Model prose"},
        )

    with store.database(write=True) as db:
        reviews.begin(db, "CLM-1001")
    assert submit(420).status_code == 422
    first = quote(420)
    with store.database(write=True) as db:
        db.exec_driver_sql("DELETE FROM reviews WHERE claim_id='CLM-1001'")
        reviews.begin(db, "CLM-1001")
    assert "this attempt" in submit(first["payout"]).text
    quote(420)
    latest = quote(440)
    assert "match the calculation" in submit(first["payout"]).text
    result = submit(latest["payout"])
    assert result.status_code == 200
    saved = result.json()["decision"]
    assert saved["calculation"] == latest["calculation"]
    assert saved["payout"] == latest["payout"]
    assert saved["manual_version"] == "2026.2"
    assert saved["decided_by"] == "UnderCover Agent v2"
    assert saved["decided_at"].endswith("+00:00")
    quote(450)
    assert submit(latest["payout"]).json()["decision"] == saved
    assert submit(first["payout"]).status_code == 409
