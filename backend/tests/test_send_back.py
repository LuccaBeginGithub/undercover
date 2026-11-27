from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier

import pytest
from fastapi.testclient import TestClient

from agent import main
from backend import schema, store
from backend.main import app
from backend.tests.test_durable import CLAIM, ScriptedModel, approval, call
from e2e.auth_server import token

CLAIM_ID = "CLM-1001"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "send-back.db"))
    with TestClient(app) as client:
        yield client


def hold(client, connected_agent, monkeypatch):
    monkeypatch.setattr(
        main, "model", lambda: ScriptedModel(messages=iter([approval(1100)]))
    )
    with connected_agent(client):
        return client.post(CLAIM + "/run").json()["thread_id"]


def test_send_back_validation_and_signoff_race(client, connected_agent, monkeypatch):
    assert client.post(CLAIM + "/send-back", json={"note": "Review"}).status_code == 409
    hold(client, connected_agent, monkeypatch)
    for note in ("   ", "x" * 1001):
        assert client.post(CLAIM + "/send-back", json={"note": note}).status_code == 422
    junior = {"Authorization": "Bearer " + token("marcus.oyelaran@undercover.example")}
    assert (
        client.post(
            CLAIM + "/send-back", json={"note": "Review"}, headers=junior
        ).status_code
        == 403
    )
    barrier = Barrier(2)

    def submit(action):
        barrier.wait(timeout=5)
        return client.post(CLAIM + "/" + action, json={"note": " Review cover. "})

    with ThreadPoolExecutor(2) as tasks:
        results = list(tasks.map(submit, ["sign-off", "send-back"]))
    assert sorted(r.status_code for r in results) == [200, 409]
    claim = client.get(CLAIM).json()
    if claim["status"] == "sent_back":
        assert claim["decision"] is None
        assert claim["payment"] is None
        assert claim["returned_decisions"][0]["note"] == "Review cover."
    else:
        assert claim["payment"]["amount"] == 1100
        assert claim["returned_decisions"] == []


@pytest.mark.parametrize("next_amount", [700, 1200, None])
def test_send_back_revisits_same_checkpoint(
    client, connected_agent, monkeypatch, next_amount
):
    thread_id = hold(client, connected_agent, monkeypatch)
    note = "Check the original receipts."

    class Reviewing(ScriptedModel):
        def _generate(self, messages, *args, **kwargs):
            assert any(
                note in message.text and "Dana Whitfield" in message.text
                for message in messages
            )
            return super()._generate(messages, *args, **kwargs)

    draft = (
        approval(next_amount)
        if next_amount
        else call(
            "record_decision",
            {
                "decision": {
                    "outcome": "refer",
                    "payout": 0,
                    "reason": "The wording does not support this request.",
                    "section": "3",
                    "basis": {"manual_sections": [6]},
                },
            },
        )
    )
    monkeypatch.setattr(main, "model", lambda: Reviewing(messages=iter([draft])))
    with store.database(write=True) as db:
        db.execute(
            schema.model_calls.update()
            .where(schema.model_calls.c.thread_id == thread_id)
            .values(calls=30)
        )
    sent = client.post(CLAIM + "/send-back", json={"note": note}).json()
    assert sent["status"] == "sent_back"
    assert sent["returned_decisions"][0]["decision"]["payout"] == 1100
    with store.database(write=True) as db:
        db.exec_driver_sql("UPDATE claims SET status='decided' WHERE id<>'CLM-1001'")
    with connected_agent(client):
        client.post("/api/dispatches", json={"concurrency": 1}).raise_for_status()
    after = client.get(CLAIM).json()
    assert after["decision"]["payout"] == (next_amount or 0)
    with store.database() as db:
        keys = db.scalars(
            schema.model_calls.select().with_only_columns(
                schema.model_calls.c.thread_id
            )
        ).all()
    assert set(keys) == {
        thread_id,
        f"{thread_id}:{sent['returned_decisions'][0]['id']}",
    }
    if next_amount == 1200:
        assert after["status"] == "waiting_for_sign_off"
        again = client.post(CLAIM + "/send-back", json={"note": "Look again."}).json()
        assert [
            record["decision"]["payout"] for record in again["returned_decisions"]
        ] == [1100, 1200]
    elif next_amount:
        assert after["payment"]["amount"] == next_amount
    else:
        assert after["decision"]["outcome"] == "refer"


def test_returned_claim_can_be_acquired_once_until_lease_expires(
    client, connected_agent, monkeypatch
):
    thread = hold(client, connected_agent, monkeypatch)
    client.post(
        CLAIM + "/send-back", json={"note": "Check evidence."}
    ).raise_for_status()
    path = f"/api/agent/claims/{CLAIM_ID}/work"
    with ThreadPoolExecutor(2) as tasks:
        results = list(
            tasks.map(
                lambda _: client.post(path, json={"run_id": None}).json(), range(2)
            )
        )
    tickets = [result for result in results if result is not None]
    assert len(tickets) == 1
    assert tickets[0]["thread_id"] == thread
    assert client.post(CLAIM + "/payment", json={"amount": 1100}).status_code == 403
    future = (datetime.now(UTC) + timedelta(minutes=5, seconds=1)).isoformat()
    monkeypatch.setattr(store, "utc_now", lambda: future)
    refreshed = client.post(path, json={"run_id": None}).json()
    assert refreshed["thread_id"] == thread
    assert refreshed["work_id"] != tickets[0]["work_id"]
