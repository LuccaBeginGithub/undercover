import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from itertools import combinations_with_replacement
from threading import Barrier
from uuid import uuid4

import psycopg
import pytest
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableConfig
from psycopg import sql
from sqlalchemy import select
from sqlalchemy.engine import make_url

from agent import checkpoints
from backend import runtime_schedule, schema, store, worker_client
from backend.main import app
from undercover_core.model_choice import DEFAULT_MODEL
from undercover_core.work_identity import WorkIdentity

STARTS = {
    "dispatch": ("/api/dispatches", {"concurrency": 1}),
    "evaluation": (
        "/api/evaluations",
        {"concurrency": 1, "dataset": "evaluation", "tiny": True},
    ),
    "round": ("/api/improvement", None),
}


@dataclass
class Clock:
    now: datetime

    def utc_now(self):
        return self.now.isoformat()


@pytest.fixture(params=("sqlite", "postgres"))
def runtime_api(request, tmp_path, monkeypatch):
    if request.param == "sqlite":
        monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "runtime.db"))
        with TestClient(app) as api:
            yield api
        return
    server = os.getenv("UNDERCOVER_RUNTIME_TEST_DATABASE_URL")
    if not server:
        pytest.skip("Set a disposable PostgreSQL server for Runtime integration tests.")
    database = "runtime_" + uuid4().hex
    with psycopg.connect(server, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(database)))
        database_url = make_url(server).set(database=database)
        monkeypatch.setenv(
            "DATABASE_URL", database_url.render_as_string(hide_password=False)
        )
        try:
            with TestClient(app) as api:
                yield api
        finally:
            store.close()
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(database)))


def start(api, kind):
    url, payload = STARTS[kind]
    return api.post(url, json=payload)


def simultaneously(*calls):
    barrier = Barrier(len(calls))

    def run(callback):
        barrier.wait(timeout=8)
        return callback()

    with ThreadPoolExecutor(len(calls)) as workers:
        return list(workers.map(run, calls))


@pytest.mark.parametrize(
    ("first", "second"), tuple(combinations_with_replacement(STARTS, 2))
)
def test_top_level_starts_are_serialized(runtime_api, monkeypatch, first, second):
    monkeypatch.setattr(worker_client, "send", lambda *_: None)
    results = simultaneously(
        lambda: start(runtime_api, first), lambda: start(runtime_api, second)
    )
    assert sorted(result.status_code for result in results) == [202, 409]
    winner = first if results[0].status_code == 202 else second
    refused = next(result for result in results if result.status_code == 409)
    assert runtime_schedule.TITLES[winner] in refused.json()["detail"]
    with store.database() as db:
        task = runtime_schedule.execution(db)
        assert task
        assert task["handler_id"] == "HND-01"
        assert task["kind"] == winner


def test_duplicate_acceptance_and_delivery_after_timeout(runtime_api, monkeypatch):
    acknowledgments = []

    def reply_lost(payload, identifier):
        path = f"/api/agent/runs/{identifier}/accept"
        results = simultaneously(
            lambda: runtime_api.post(path), lambda: runtime_api.post(path)
        )
        acknowledgments.extend(result.status_code for result in results)
        assert payload == {"operation": "work_run", "run_id": identifier}
        raise worker_client.uncertain()

    monkeypatch.setattr(worker_client, "send", reply_lost)
    assert start(runtime_api, "dispatch").status_code == 504
    assert sorted(acknowledgments) == [200, 409]
    run = runtime_api.get("/api/dispatches/latest").json()
    assert run["status"] == "running"
    with store.database() as db:
        accepted = runtime_schedule.execution(db)
        assert accepted
        assert accepted["accepted_at"]
    runtime_schedule.compensate(accepted["id"], "A competing worker refused.")
    assert runtime_api.get("/api/dispatches/latest").json()["status"] == "running"


def test_individual_review_races_with_claim_pickup_inside_a_dispatch(
    runtime_api, monkeypatch
):
    monkeypatch.setattr(worker_client, "send", lambda *_: None)
    run = start(runtime_api, "dispatch").json()["id"]
    execution = runtime_api.post(f"/api/agent/runs/{run}/accept").json()["execution_id"]
    claim_id = "CLM-1001"
    work = f"/api/agent/claims/{claim_id}/work"
    standalone = runtime_api.post(work, json={"run_id": None}).json()
    assert standalone["execution_id"] is None
    assert (
        runtime_api.post(
            work, json={"run_id": run}, headers=WorkIdentity(execution).headers()
        ).json()
        is None
    )
    independent = f"/api/agent/claims/{claim_id}/lease"
    runtime_api.post(
        independent, json={"work_id": standalone["work_id"]}
    ).raise_for_status()
    details = runtime_api.get("/api/dispatches/latest").json()
    assert details["status"] == "running"
    assert claim_id not in [item["claim_id"] for item in details["items"]]


def test_pause_releases_slot_and_refused_review_restores_proposal(
    runtime_api, monkeypatch
):
    monkeypatch.setattr(worker_client, "send", lambda *_: None)
    round_id = start(runtime_api, "round").json()["id"]
    path = f"/api/improver/{round_id}"
    execution = runtime_api.post(
        path + "/accept", json={"operation": "work_round", "proposal_id": None}
    ).json()["execution_id"]
    proposal = runtime_api.post(
        path + "/change",
        headers=WorkIdentity(execution).headers(),
        json={
            "instructions": "Check all receipts.",
            "model": DEFAULT_MODEL,
            "reasoning_effort": "low",
            "reason": "Apply a consistent rule.",
        },
    ).json()
    review = f"/api/improvement/{round_id}/review"
    decision = {"approved": True, "reason": "Applies across claims."}

    def refused(payload, identifier):
        assert identifier == round_id
        assert payload["proposal_id"] == proposal["id"]
        raise worker_client.DeliveryError(409, "Worker refused this review.", True)

    with monkeypatch.context() as patch:
        patch.setattr(worker_client, "send", refused)
        assert runtime_api.post(review, json=decision).status_code == 409
    round_view = runtime_api.get(path + "/status").json()
    assert round_view["status"] == "waiting_change"
    assert round_view["reviews"] == []
    assert round_view["candidate"] is None
    assert round_view["proposal"] == proposal
    results = simultaneously(
        lambda: start(runtime_api, "evaluation"),
        lambda: runtime_api.post(review, json=decision),
    )
    assert sorted(result.status_code for result in results) == [
        200 if results[1].is_success else 202,
        409,
    ]


def test_stale_round_and_child_stop_together_at_five_minutes(runtime_api, monkeypatch):
    clock = Clock(datetime.now(UTC))
    monkeypatch.setattr(store, "utc_now", clock.utc_now)
    monkeypatch.setattr(worker_client, "send", lambda *_: None)
    round_id = start(runtime_api, "round").json()["id"]
    path = f"/api/improver/{round_id}"
    execution = runtime_api.post(
        path + "/accept", json={"operation": "work_round", "proposal_id": None}
    ).json()["execution_id"]
    child = {
        "run_id": "child",
        "dataset": "held_out",
        "tiny": True,
        "concurrency": 1,
        "model": DEFAULT_MODEL,
        "reasoning_effort": "low",
        "version": 1,
        "skip_claims": [],
        "round_id": round_id,
    }
    headers = WorkIdentity(execution).headers()
    runtime_api.post("/api/agent/runs", json=child, headers=headers).raise_for_status()
    assert (
        runtime_api.post(
            "/api/agent/runs", json=child | {"run_id": "child2"}, headers=headers
        ).status_code
        == 409
    )
    clock.now += timedelta(minutes=4)
    runtime_api.post(f"/api/agent/executions/{execution}/heartbeat").raise_for_status()
    clock.now += timedelta(minutes=4, seconds=59)
    assert start(runtime_api, "dispatch").status_code == 409
    clock.now += timedelta(seconds=1)
    assert start(runtime_api, "dispatch").status_code == 202
    stopped = runtime_api.get(path + "/status").json()
    assert stopped["status"] == "stopped"
    assert stopped["stop_reason"] == runtime_schedule.EXPIRED_REASON
    child = runtime_api.get("/api/evaluations/child").json()
    assert child["status"] == "stopped"
    assert child["stop_reason"] == runtime_schedule.EXPIRED_REASON


def test_reassigned_worker_cannot_publish_checkpoints_or_business_writes(
    runtime_api, monkeypatch
):
    original_now = datetime.now(UTC)
    clock = Clock(original_now - timedelta(minutes=6))
    monkeypatch.setattr(store, "utc_now", clock.utc_now)
    monkeypatch.setattr(worker_client, "send", lambda *_: None)
    run = start(runtime_api, "dispatch").json()["id"]
    old = runtime_api.post(f"/api/agent/runs/{run}/accept").json()["execution_id"]
    claim_id = "CLM-1001"
    path = f"/api/agent/claims/{claim_id}"
    ticket = runtime_api.post(
        path + "/work", json={"run_id": run}, headers=WorkIdentity(old).headers()
    ).json()
    clock.now = original_now
    replacement = start(runtime_api, "dispatch").json()["id"]
    new = runtime_api.post(f"/api/agent/runs/{replacement}/accept").json()[
        "execution_id"
    ]
    receipt = runtime_api.post(
        path + "/work",
        json={"run_id": replacement},
        headers=WorkIdentity(new).headers(),
    ).json()
    assert receipt["thread_id"] == ticket["thread_id"]
    assert receipt["work_id"] != ticket["work_id"]
    stale = WorkIdentity(old, ticket["work_id"])
    with checkpoints.saver_factory() as saver:
        guarded = checkpoints.owned(saver(), stale)
        config: RunnableConfig = {
            "configurable": {
                "thread_id": ticket["thread_id"],
                "checkpoint_ns": "",
                "checkpoint_id": "old",
            }
        }
        with pytest.raises(RuntimeError, match="no longer owns"):
            guarded.put_writes(config, [("messages", "stale write")], "old")
    claim_url = f"/api/claims/{claim_id}"
    headers = stale.headers()
    result = runtime_api.post(
        claim_url + "/decision",
        headers=headers,
        json={
            "outcome": "refer",
            "payout": 0,
            "reason": "Evidence missing.",
            "section": "Section 11",
            "decided_by": "UnderCover Agent v1",
            "manual_sections": [6],
        },
    )
    assert result.status_code == 409
    assert (
        runtime_api.post(
            claim_url + "/payment", headers=headers, json={"amount": 0}
        ).status_code
        == 409
    )
    assert (
        runtime_api.post(
            f"/api/agent/runs/{run}/finish", headers=headers, json={"stopped": False}
        ).status_code
        == 409
    )
    assert (
        runtime_api.post(
            f"/api/agent/work-slices/{ticket['work_id']}/finish", headers=headers
        ).status_code
        == 409
    )
    with store.database() as db:
        assert (
            db.scalar(
                select(schema.decisions.c.claim_id).where(
                    schema.decisions.c.claim_id == claim_id
                )
            )
            is None
        )
    assert runtime_api.get("/api/dispatches/latest").json()["status"] == "running"
