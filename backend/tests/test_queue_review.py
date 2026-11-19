from decimal import Decimal
from threading import Event

from fastapi.testclient import TestClient

from backend import reviews, settlement, store
from backend.main import app

QUEUE = "/api/queue-review"
FIRST = "CLM-1003"
RETRY = "CLM-1004"


def save_decision(claim_id, payout):
    settlement.record_decision(
        claim_id,
        settlement.Decision(
            outcome="approve" if payout else "refer",
            payout=Decimal(payout),
            reason="The available evidence has been reviewed. See the cited section.",
            section="Section 11",
        ),
    )


def test_review_waiting_queue(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "queue.db"))
    started, release = Event(), Event()
    visited = []

    def scripted(claim_id, thread_id, on_step):
        visited.append(claim_id)
        if claim_id == FIRST:
            started.set()
            assert release.wait(5)
        if claim_id == RETRY:
            raise RuntimeError("provider unavailable for this review")
        save_decision(claim_id, 0)

    monkeypatch.setattr(reviews.agent, "run", scripted)
    with TestClient(app) as client:
        assert client.get(QUEUE).json() is None
        for claim_id, payout in [("CLM-1001", 0), ("CLM-1002", 1100)]:
            with store.database(write=True) as db:
                settlement.set_status(db, claim_id, "in_progress")
            save_decision(claim_id, payout)
        waiting = [
            c["claim_id"]
            for c in client.get("/api/claims").json()
            if c["status"] == "waiting"
        ]
        try:
            response = client.post(QUEUE)
            assert response.status_code == 202
            assert response.json() == {
                "status": "running",
                "total": 23,
                "attempted": 0,
                "needs_retry": 0,
            }
            assert started.wait(5)
            assert visited == [FIRST]
            assert client.get(QUEUE).json()["status"] == "running"
            assert client.post(QUEUE).status_code == 409
            assert client.post(f"/api/claims/{RETRY}/run").status_code == 409
        finally:
            release.set()

    assert visited == waiting
    assert client.get(QUEUE).json() == {
        "status": "finished",
        "total": 23,
        "attempted": 23,
        "needs_retry": 1,
    }
    assert client.get(f"/api/claims/{RETRY}").json()["status"] == "waiting"
    held = client.get("/api/claims/CLM-1002").json()
    assert held["status"] == "waiting_for_sign_off"
    assert held["payment"] is None
    assert client.get("/api/claims/CLM-1001").json()["decision"]["outcome"] == "refer"


def test_queue_retry_and_empty(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "queue.db"))
    visited = []

    def scripted(claim_id, thread_id, on_step):
        visited.append(claim_id)
        save_decision(claim_id, 0)

    monkeypatch.setattr(reviews.agent, "run", scripted)
    with TestClient(app), store.database(write=True) as db:
        db.execute("UPDATE claims SET status='decided' WHERE id <> ?", (RETRY,))
        db.execute("INSERT INTO queue_review VALUES (1, 'running', 25, 24, 0)")
        reviews.begin(db, RETRY)
    with TestClient(app) as client:
        assert client.get(QUEUE).json()["status"] == "interrupted"
        assert client.post(QUEUE).json()["total"] == 1
    assert visited == [RETRY]
    with TestClient(app) as client:
        assert client.post(QUEUE).status_code == 409
