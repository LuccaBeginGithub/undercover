import json
from shutil import copyfile

from fastapi.testclient import TestClient

from backend import schema, store
from backend.main import app


def test_seed_and_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "queue.db"))
    names = [
        "claims.json",
        "policies.json",
        "customers.json",
        "plans.json",
        "handlers.json",
        "company.json",
        "policy_wording.md",
    ]
    for name in names:
        copyfile(store.DATA / name, tmp_path / name)
    store.initialize(tmp_path)
    with TestClient(app) as client:
        claims = client.get("/api/claims").json()
        seeds = json.loads((tmp_path / "claims.json").read_text(encoding="utf-8"))
        assert len(claims) == len(seeds) + 1 == 26
        expected_ids = {c["claim_id"] for c in seeds} | {"CLM-1901"}
        assert [c["claim_id"] for c in claims] == sorted(expected_ids)
        assert {c["status"] for c in claims} == {"waiting"}
        assert all(c["decision_outcome"] is None for c in claims)
        assert all(c["payout"] is None for c in claims)
        record = client.get("/api/claims/CLM-1001").json()
        queue_record = next(row for row in claims if row["claim_id"] == "CLM-1001")
        assert queue_record["summary"] == record["summary"] == seeds[0]["summary"]
        assert {"story", "items", "documents"}.isdisjoint(queue_record)
        assert record["customer"]["name"] == "Maya Patel"
        assert record["customer"]["previous_claims"]
        assert record["policy"]["policy_id"] == "POL-2001"
        assert record["plan"]["plan"] == "premium"
        assert record["amount_claimed"] == 420
        for key in ("story", "items", "documents"):
            assert record[key] == seeds[0][key]
        assert client.get("/api/claims/unknown").status_code == 404
        assert client.get("/api/policy-wording").json() == (
            tmp_path / "policy_wording.md"
        ).read_text(encoding="utf-8")
        assert "policy wording" in client.get("/api/instructions").json()
        assert len(client.get("/api/handlers").json()) == 3
    with store.database(write=True) as db:
        db.exec_driver_sql("UPDATE claims SET status='decided' WHERE id='CLM-1001'")
    with TestClient(app) as client:
        assert client.get("/api/claims/CLM-1001").json()["status"] == "decided"
        assert len(client.get("/api/claims").json()) == 26


def test_queue_distinguishes_live_reviews_from_saved_status(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "queue.db"))
    with TestClient(app) as client:
        active, stale = "CLM-1001", "CLM-1002"
        with store.database(write=True) as db:
            db.execute(
                schema.claims.update()
                .where(schema.claims.c.id.in_([active, stale]))
                .values(status="in_progress")
            )
            for claim_id, heartbeat in (
                (active, store.utc_now()),
                (stale, "2000-01-01T00:00:00+00:00"),
            ):
                db.execute(
                    schema.work_slices.insert().values(
                        id=claim_id,
                        thread_id=claim_id,
                        claim_id=claim_id,
                        started_at=heartbeat,
                        last_seen_at=heartbeat,
                    )
                )
                db.execute(
                    schema.claim_leases.insert().values(
                        claim_id=claim_id, work_id=claim_id, heartbeat_at=heartbeat
                    )
                )

        queue = {row["claim_id"]: row for row in client.get("/api/claims").json()}
        assert queue[active]["status"] == queue[stale]["status"] == "in_progress"
        assert queue[active]["review_active"] is True
        assert queue[stale]["review_active"] is False
