from decimal import Decimal
from threading import Event

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from agent import main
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
            "check_remaining",
        }
        return self


def call(name, args, call_id=None):
    return AIMessage(
        content="", tool_calls=[{"id": call_id or name, "name": name, "args": args}]
    )


def queue_model(monkeypatch, client, claim_ids):
    messages = [
        call("list_waiting", {}),
        call("write_todos", {"claim_ids": list(dict.fromkeys(claim_ids))}),
        *[
            call("work_claim", {"claim_id": claim_id}, f"work-{n}")
            for n, claim_id in enumerate(claim_ids)
        ],
        call("check_remaining", {}),
        AIMessage(content="Queue review finished."),
    ]
    setup_model(monkeypatch, client, messages)


def setup_model(monkeypatch, client, messages):
    def proxy(request):
        response = client.request(
            request.method,
            request.url.path,
            content=request.content,
            headers=request.headers,
        )
        return httpx.Response(response.status_code, content=response.content)

    monkeypatch.setattr(
        main,
        "backend",
        lambda: httpx.Client(
            base_url="http://testserver", transport=httpx.MockTransport(proxy)
        ),
    )
    monkeypatch.setattr(main, "model", lambda: QueueModel(messages=iter(messages)))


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


def test_review_waiting_queue(tmp_path, monkeypatch, connected_agent):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "queue.db"))
    started, release = Event(), Event()
    visited = []

    def scripted(claim_id, thread_id, on_step, **_):
        visited.append(claim_id)
        if claim_id == FIRST:
            started.set()
            assert release.wait(5)
        if claim_id == RETRY and visited.count(RETRY) == 1:
            raise RuntimeError("provider unavailable for this review")
        save_decision(claim_id, 0)

    monkeypatch.setattr(main, "run", scripted)
    with TestClient(app) as client, connected_agent(client):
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
        queue_model(monkeypatch, client, [*waiting, RETRY])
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

    assert visited == [*waiting, RETRY]
    result = client.get(QUEUE).json()
    assert result["status"] == "finished"
    assert (result["total"], result["attempted"], result["needs_retry"]) == (23, 23, 0)
    assert result["run_id"] == started_run["run_id"]
    assert result["items"][1]["state"] == "done"
    assert client.get(f"/api/claims/{RETRY}").json()["status"] == "decided"
    held = client.get("/api/claims/CLM-1002").json()
    assert held["status"] == "waiting_for_sign_off"
    assert held["payment"] is None
    assert client.get("/api/claims/CLM-1001").json()["decision"]["outcome"] == "refer"


def test_queue_retry_and_empty(tmp_path, monkeypatch, connected_agent):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "queue.db"))
    visited = []

    def scripted(claim_id, thread_id, on_step, **_):
        visited.append(claim_id)
        save_decision(claim_id, 0)

    monkeypatch.setattr(main, "run", scripted)
    with TestClient(app), store.database(write=True) as db:
        db.exec_driver_sql("UPDATE claims SET status='decided' WHERE id <> ?", (RETRY,))
    with TestClient(app) as client, connected_agent(client):
        queue_model(monkeypatch, client, [RETRY])
        assert client.post(QUEUE).json()["total"] == 1
    assert visited == [RETRY]
    with TestClient(app) as client:
        assert client.post(QUEUE).status_code == 409


def test_capped_queue_plan(tmp_path, monkeypatch, connected_agent):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "capped.db"))
    started, release = Event(), Event()
    visited = []

    def scripted(claim_id, thread_id, on_step, **_):
        visited.append((claim_id, thread_id))
        started.set()
        assert release.wait(5)
        save_decision(claim_id, 0)

    monkeypatch.setattr(main, "run", scripted)
    with TestClient(app) as client, connected_agent(client):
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
            path = f"{QUEUE}/runs/{running['run_id']}/work"
            assert client.post(path, json={"claim_id": chosen[1]}).status_code == 409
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
        assert not db.exec_driver_sql("SELECT 1 FROM queue_items").fetchone()


def test_queue_recovers_failed_claims(tmp_path, monkeypatch, connected_agent):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "recovery.db"))
    flaky, broken, later = "CLM-1001", "CLM-1002", "CLM-1003"
    attempts = []
    failed_once = Event()
    retry = Event()

    def scripted(claim_id, thread_id, on_step, **_):
        if claim_id == later:
            failed_once.set()
            assert retry.wait(5)
        count = sum(previous == claim_id for previous, _ in attempts)
        attempts.append((claim_id, thread_id))
        if (claim_id == flaky and not count) or claim_id == broken:
            raise httpx.ReadTimeout("provider timeout")
        save_decision(claim_id, "1000.01" if claim_id == later else 0)

    monkeypatch.setattr(main, "run", scripted)
    with TestClient(app) as client, connected_agent(client):
        queue_model(monkeypatch, client, [flaky, broken, later, flaky, broken])
        try:
            assert (
                client.post(QUEUE + "/capped", json={"max_claims": 3}).status_code
                == 202
            )
            assert failed_once.wait(5)
            progress = client.get(QUEUE).json()
            assert [item["state"] for item in progress["items"]][:2] == ["todo", "todo"]
            assert client.get(f"/api/claims/{flaky}").json()["status"] == "waiting"
        finally:
            retry.set()
    progress = client.get(QUEUE).json()
    assert progress["status"] == "finished"
    assert [item["attempts"] for item in progress["items"]] == [2, 2, 1]
    assert [item["state"] for item in progress["items"]] == [
        "done",
        "needs_handler",
        "done",
    ]
    assert sorted(claim for claim, _ in attempts) == [
        flaky,
        flaky,
        broken,
        broken,
        later,
    ]
    assert len({thread_id for _, thread_id in attempts}) == 5
    assert "1 awaiting sign-off, 1 left for a handler" in progress["summary"]
    left = client.get(f"/api/claims/{broken}").json()
    assert (left["status"], left["decision"], left["payment"]) == (
        "needs_handler",
        None,
        None,
    )
    with TestClient(app) as client, store.database(write=True) as db:
        next_id, _ = queue_state.start(db, None)
        assert broken not in [
            x["claim_id"] for x in queue_state.eligible(db, next_id)["waiting"]
        ]


@pytest.mark.parametrize("continues", [True, False])
def test_queue_checks_missed_work(tmp_path, monkeypatch, connected_agent, continues):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "missed.db"))
    visited = []

    def scripted(claim_id, thread_id, on_step, **_):
        visited.append(claim_id)
        save_decision(claim_id, 0)

    monkeypatch.setattr(main, "run", scripted)
    messages = [
        call("list_waiting", {}),
        call("write_todos", {"claim_ids": [FIRST, RETRY]}),
        call("work_claim", {"claim_id": FIRST}),
        AIMessage(content="One claim complete."),
    ]
    if continues:
        messages += [
            call("work_claim", {"claim_id": RETRY}, "work-next"),
            call("check_remaining", {}),
        ]
    messages += [AIMessage(content="Done.")]
    with TestClient(app) as client, connected_agent(client):
        setup_model(monkeypatch, client, messages)
        assert client.post(QUEUE + "/capped", json={"max_claims": 2}).status_code == 202
    progress = client.get(QUEUE).json()
    assert progress["status"] == ("finished" if continues else "interrupted")
    assert visited == ([FIRST, RETRY] if continues else [FIRST])
    if not continues:
        assert progress["items"][1]["state"] == "todo"
        assert "1 still to review" in progress["summary"]


def test_harness_run_retains_todo_after_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "restart.db"))
    store.initialize()
    with store.database(write=True) as db:
        run_id, _ = queue_state.start(db, 2)
        queue_state.set_plan(db, run_id, [FIRST, RETRY])
        queue_state.admit(db, run_id, FIRST)
        reviews.begin(db, FIRST)
    with TestClient(app) as client:
        progress = client.get(QUEUE).json()
        assert progress["run_id"] == run_id
        assert progress["status"] == "running"
        assert [item["state"] for item in progress["items"]] == ["in_progress", "todo"]
        assert client.get(f"/api/claims/{FIRST}").json()["status"] == "in_progress"
