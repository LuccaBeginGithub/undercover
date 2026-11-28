import sys

import pytest
from fastapi.testclient import TestClient

from backend import reset, store
from backend.main import app
from backend.tests.claim_fixture import stage_payout

CLAIM = "/api/claims/CLM-1001"


def test_reset_reseeds_claims(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "pilot.sqlite3"))
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setattr(sys, "argv", ["reset"])
    with TestClient(app) as client:
        with store.database(write=True) as db:
            db.exec_driver_sql(
                "UPDATE claims SET status='in_progress' WHERE id='CLM-1001'"
            )
            db.exec_driver_sql("CREATE TABLE queue_items (claim_id TEXT)")
        stage_payout("CLM-1001", 420)
        decision = client.post(
            CLAIM + "/decision",
            json={
                "outcome": "approve",
                "payout": 420,
                "reason": "The delay is covered. The receipts support the expenses.",
                "section": "Section 3",
                "manual_sections": [6],
                "decided_by": "UnderCover Agent v1",
            },
        )
        assert decision.status_code == 200
        assert client.post(CLAIM + "/payment", json={"amount": 420}).status_code == 200
        assert client.get(CLAIM + "/activity").json()

        with pytest.raises(FileNotFoundError):
            store.initialize(tmp_path / "missing_seed", reset=True)
        assert client.get(CLAIM).json()["payment"]["amount"] == 420

        reset.main()
        assert "Claims database reset" in capsys.readouterr().out
        claims = client.get("/api/claims").json()
        assert len(claims) == 26
        assert all(
            c["status"] == "waiting"
            and c["decision_outcome"] is None
            and c["payout"] is None
            for c in claims
        )
        assert client.get(CLAIM + "/activity").json() == []
        claim = client.get(CLAIM).json()
        assert claim["payment"] is None
        assert claim["policy"]["policy_id"] == "POL-2001"
        assert client.get("/api/evaluations").json() == []
        with store.database() as db:
            assert (
                db.exec_driver_sql(
                    "SELECT 1 FROM sqlite_master WHERE name='queue_items'"
                ).first()
                is None
            )


@pytest.mark.parametrize(
    "active_review",
    [
        """INSERT INTO swarm_runs
        (id, dataset, tiny, concurrency, model, reasoning_effort, status, started_at,
         finished_at)
        VALUES ('run', 'queue', 0, 3, 'stub', 'low', 'running', '2026-01-01', NULL)""",
        "INSERT INTO reviews VALUES ('CLM-1001', 'active')",
    ],
)
def test_reset_refuses_active_review(tmp_path, monkeypatch, capsys, active_review):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "pilot.sqlite3"))
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setattr(sys, "argv", ["reset"])
    store.initialize()
    with store.database(write=True) as db:
        db.exec_driver_sql(active_review)
        db.exec_driver_sql("UPDATE claims SET status='in_progress' WHERE id='CLM-1001'")
        store.event(db, "CLM-1001", "Review started.")
    with pytest.raises(SystemExit) as exited:
        reset.main()
    assert exited.value.code == 1
    assert "A review is active" in capsys.readouterr().err
    with store.database() as db:
        assert db.exec_driver_sql("SELECT COUNT(*) FROM activity").scalar_one() == 1
