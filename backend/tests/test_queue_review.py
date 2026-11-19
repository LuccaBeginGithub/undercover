from decimal import Decimal
from threading import Event

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from backend import queue_state, reviews, settlement, store
from backend.main import app

QUEUE = "/api/queue-review"
FIRST = "CLM-1003"
RETRY = "CLM-1004"


class QueueModel(GenericFakeChatModel):
    def _generate(self, messages, *args, **kwargs):
        assert "Run the UnderCover claims queue" in messages[0].text
        return super()._generate(messages, *args, **kwargs)

    def bind_tools(self, tools, **kwargs):
        assert {tool.name for tool in tools} == {
            "list_waiting",
            "write_todos",
            "work_claim",
        }
        return self


def call(name, args, call_id=None):
    return AIMessage(
        content="", tool_calls=[{"id": call_id or name, "name": name, "args": args}]
    )


def queue_model(monkeypatch, client, claim_ids):
    messages = [
        call("list_waiting", {}),
        call("write_todos", {"claim_ids": claim_ids}),
        *[
            call("work_claim", {"claim_id": claim_id}, claim_id)
            for claim_id in claim_ids
        ],
        AIMessage(content="Queue review finished."),
    ]

    def proxy(request):
        response = client.request(
            request.method,
            request.url.path,
            content=request.content,
            headers=request.headers,
        )
        return httpx.Response(response.status_code, content=response.content)

    monkeypatch.setattr(
        reviews.agent,
        "backend",
        lambda: httpx.Client(
            base_url="http://testserver", transport=httpx.MockTransport(proxy)
        ),
    )
    monkeypatch.setattr(
        reviews.agent, "model", lambda: QueueModel(messages=iter(messages))
    )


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
        queue_model(monkeypatch, client, waiting)
        try:
            response = client.post(QUEUE)
            assert response.status_code == 202
            started_run = response.json()
            assert started_run == {
                "run_id": started_run["run_id"],
                "status": "running",
                "total": 23,
                "attempted": 0,
                "needs_retry": 0,
                "items": [],
                "summary": None,
            }
            assert started.wait(5)
            assert visited == [FIRST]
            assert client.get(QUEUE).json()["status"] == "running"
            assert client.post(QUEUE).status_code == 409
            assert client.post(f"/api/claims/{RETRY}/run").status_code == 409
        finally:
            release.set()

    assert visited == waiting
    result = client.get(QUEUE).json()
    assert result["status"] == "finished"
    assert (result["total"], result["attempted"], result["needs_retry"]) == (23, 23, 1)
    assert result["run_id"] == started_run["run_id"]
    assert result["items"][1]["state"] == "todo"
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
        queue_model(monkeypatch, client, [RETRY])
        assert client.post(QUEUE).json()["total"] == 1
    assert visited == [RETRY]
    with TestClient(app) as client:
        assert client.post(QUEUE).status_code == 409


def test_capped_queue_plan(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "capped.db"))
    started, release = Event(), Event()
    visited = []

    def scripted(claim_id, thread_id, on_step):
        visited.append((claim_id, thread_id))
        started.set()
        assert release.wait(5)
        save_decision(claim_id, 0)

    monkeypatch.setattr(reviews.agent, "run", scripted)
    with TestClient(app) as client:
        for body in ({}, {"max_claims": 0}, {"max_claims": 1.5}, {"max_claims": "5"}):
            assert client.post(QUEUE + "/capped", json=body).status_code == 422
        chosen = [f"CLM-{number}" for number in range(1025, 1020, -1)]
        queue_model(monkeypatch, client, chosen)
        result = client.post(QUEUE + "/capped", json={"max_claims": 5})
        try:
            assert result.status_code == 202
            assert started.wait(5)
            running = client.get(QUEUE).json()
            assert running["run_id"] == result.json()["run_id"]
            assert running["total"] == 5
            assert [item["claim_id"] for item in running["items"]] == chosen
            assert [item["state"] for item in running["items"]] == [
                "in_progress",
                "todo",
                "todo",
                "todo",
                "todo",
            ]
            assert (
                client.post(QUEUE + "/capped", json={"max_claims": 1}).status_code
                == 409
            )
        finally:
            release.set()
    with TestClient(app) as client:
        done = client.get(QUEUE).json()
        assert done["run_id"] == result.json()["run_id"]
        assert [item["state"] for item in done["items"]] == ["done"] * 5
        assert [claim_id for claim_id, _ in visited] == chosen
        assert len({thread_id for _, thread_id in visited}) == 5
        assert (
            sum(row["status"] == "waiting" for row in client.get("/api/claims").json())
            == 20
        )


def test_plan_admission_and_reset(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "plan.db"))
    store.initialize()
    with store.database(write=True) as db:
        run_id, target = queue_state.start(db, 100)
        assert target == 25
        with pytest.raises(HTTPException, match="no longer active"):
            queue_state.set_plan(db, "stale-run", [FIRST])
        with pytest.raises(HTTPException, match="eligible"):
            queue_state.set_plan(db, run_id, ["OTHER"])
        with pytest.raises(HTTPException, match="once"):
            queue_state.set_plan(db, run_id, [FIRST, FIRST])
        queue_state.set_plan(db, run_id, [FIRST, RETRY])
        queue_state.admit(db, run_id, FIRST)
        with pytest.raises(HTTPException, match="already in progress"):
            queue_state.admit(db, run_id, RETRY)
        queue_state.close_item(db, FIRST, "needs_handler")
        with pytest.raises(HTTPException, match="not waiting"):
            queue_state.admit(db, run_id, FIRST)
        assert (queue_state.progress(db) or {})["items"][0]["state"] == "needs_handler"
        with pytest.raises(store.ResetBlocked):
            store.clear_pilot_data(db)
        queue_state.complete(db, run_id, "finished", "Finished.")
    store.initialize(reset=True)
    with store.database() as db:
        assert queue_state.progress(db) is None
        assert not db.execute("SELECT 1 FROM queue_items").fetchone()
