from collections import Counter
from threading import Event, Lock

import pytest
from fastapi.testclient import TestClient
from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError

from agent import main
from agent.checkpoints import open_saver
from backend import evaluations, runs, store, worker_client
from backend.main import app
from backend.tests.test_durable import ScriptedModel, approval, call, call_count

DISPATCH = "/api/dispatches"
LATEST = DISPATCH + "/latest"
EVAL = "/api/evaluations"
CLAIM = "/api/claims/CLM-1001"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "swarm.sqlite3"))
    with TestClient(app) as client:
        yield client


def limit_queue(*claims):
    with store.database(write=True) as db:
        db.exec_driver_sql("UPDATE claims SET status='decided'")
        for claim_id in claims:
            db.exec_driver_sql(
                "UPDATE claims SET status='waiting' WHERE id=?", (claim_id,)
            )


def test_dashboard_start_without_service(client, monkeypatch):
    def offline(*args, **kwargs):
        raise worker_client.DeliveryError(
            503, "The agent service is unavailable.", True
        )

    monkeypatch.setattr(worker_client, "send", offline)
    assert client.post(DISPATCH, json={"concurrency": 26}).status_code == 422
    result = client.post(DISPATCH, json={"concurrency": 3})
    assert result.status_code == 503
    assert "unavailable" in result.json()["detail"]
    assert client.get(LATEST).json()["status"] == "stopped"


def test_parallel_dispatch_and_shared_run_guard(client, connected_agent, monkeypatch):
    ids = ["CLM-1001", "CLM-1002", "CLM-1003", "CLM-1004"]
    limit_queue(*ids)
    started = Event()
    release = Event()
    lock = Lock()
    running = 0
    peak = 0

    def paused(*_args, **kwargs):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
            if running == 2:
                started.set()
        try:
            assert release.wait(5)
        finally:
            with lock:
                running -= 1
        return run(*_args, **kwargs)

    run = main.run
    monkeypatch.setattr(main, "run", paused)
    monkeypatch.setattr(
        main, "model", lambda: ScriptedModel(messages=iter([approval(1100)]))
    )
    with connected_agent(client):
        assert client.post(DISPATCH, json={"concurrency": 2}).status_code == 202
        try:
            assert started.wait(5)
            assert client.post(DISPATCH, json={"concurrency": 3}).status_code == 409
            assert (
                client.post(
                    EVAL,
                    json={
                        "concurrency": 3,
                        "dataset": "evaluation",
                        "tiny": True,
                    },
                ).status_code
                == 409
            )
        finally:
            release.set()
    assert peak == 2
    result = client.get(LATEST).json()
    assert result["status"] == "finished"
    assert result["outcomes"] == {"approve": 4, "decline": 0, "refer": 0}
    assert all(row["status"] == "waiting_for_sign_off" for row in result["items"])
    order = {r["claim_id"]: r["submitted_on"] for r in client.get("/api/claims").json()}
    assert [r["claim_id"] for r in result["items"]] == sorted(
        ids, key=lambda k: (order[k], k)
    )


def test_transient_and_fresh_retries(client, connected_agent, monkeypatch):
    ids = ["CLM-1001", "CLM-1002", "CLM-1003", "CLM-1004"]
    limit_queue(*ids)
    threads: dict[str, list[str]] = {claim_id: [] for claim_id in ids}
    run = main.run
    reply = approval(420)
    reply.response_metadata["token_usage"] = {
        "prompt_tokens": 12,
        "completion_tokens": 3,
        "total_tokens": 15,
        "cost": 0.001,
    }

    def flaky(claim_id, thread_id, **kwargs):
        seen = threads[claim_id]
        seen.append(thread_id)
        if claim_id == "CLM-1001":

            def messages():
                if len(seen) == 1:
                    yield call("read_claim")
                    raise ModelRateLimitError("busy")
                yield reply

            llm = ScriptedModel(messages=messages())
        elif claim_id == "CLM-1002":
            raise ModelTimeoutError("slow")
        elif claim_id == "CLM-1004" or len(seen) == 1:
            raise ValueError("failed review")
        else:
            llm = ScriptedModel(messages=iter([reply]))
        return run(claim_id, thread_id, llm, **kwargs)

    monkeypatch.setattr(main, "run", flaky)
    with connected_agent(client):
        assert client.post(DISPATCH, json={"concurrency": 3}).status_code == 202
    assert Counter(map(len, threads.values())) == {2: 3, 3: 1}
    assert len(set(threads["CLM-1001"])) == len(set(threads["CLM-1002"])) == 1
    assert len(set(threads["CLM-1003"])) == 2
    assert call_count(threads["CLM-1001"][0]) == 4
    result = client.get(LATEST).json()
    assert result["status"] == "finished"
    assert result["outcomes"]["approve"] == 2
    assert result["cost"] == pytest.approx(0.002)
    assert result["missing_usage"] == 1
    statuses = {r["claim_id"]: r["status"] for r in result["items"]}
    assert statuses == {
        "CLM-1001": "decided",
        "CLM-1002": "in_progress",
        "CLM-1003": "decided",
        "CLM-1004": "needs_handler",
    }
    with store.database() as db:
        assert db.exec_driver_sql("SELECT COUNT(*) FROM payments").scalar_one() == 2
        assert (
            db.exec_driver_sql("SELECT COUNT(*) FROM claim_work_slices").scalar_one()
            == 9
        )
        assert (
            db.exec_driver_sql(
                "SELECT SUM(total_tokens) FROM claim_model_usage"
            ).scalar_one()
            == 30
        )


@pytest.mark.parametrize(
    "case",
    [
        ("evaluation", True, 5),
        ("held_out", True, 5),
        ("held_out", False, 25),
    ],
)
def test_evaluation_copies_and_scores(client, connected_agent, monkeypatch, case):
    dataset, tiny, size = case
    original = client.get("/api/claims").json()
    monkeypatch.setattr(
        main, "model", lambda: ScriptedModel(messages=iter([approval(1100)]))
    )
    with connected_agent(client):
        response = client.post(
            EVAL, json={"concurrency": 5, "dataset": dataset, "tiny": tiny}
        )
        assert response.status_code == 202
        run_id = response.json()["id"]
    assert client.get("/api/claims").json() == original
    summary = client.get(EVAL).json()[0]
    assert summary["id"] == run_id
    assert summary["status"] == "finished"
    assert (summary["concurrency"], summary["dataset"], summary["tiny"]) == (
        5,
        dataset,
        tiny,
    )
    assert summary["model"] == main.model_settings()[0]
    result = client.get(f"{EVAL}/{run_id}").json()
    items = result["items"]
    assert len(items) == size
    claim_id = items[0]["claim_id"]
    response = client.get(f"/api/claims/{claim_id}").json()
    assert response["claim_id"] == claim_id != items[0]["source_id"]
    assert response["evaluation_copy"]
    assert response["status"] == "waiting_for_sign_off"
    assert (
        not {"handler_outcome", "handler_payout", "source_id", "tiny"} & response.keys()
    )
    assert (
        client.post(
            f"/api/claims/{claim_id}/sign-off", json={"handler_id": "HND-01"}
        ).status_code
        == 409
    )
    assert client.post(f"/api/claims/{claim_id}/run").status_code == 409
    assert (
        client.post(
            f"/api/claims/{claim_id}/send-back", json={"note": "Check the receipt."}
        ).status_code
        == 409
    )
    with open_saver() as saver:
        assert not list(saver.list(None))
    assert result["scores"]["straight_through"] == 1
    assert (
        result["scores"]["decision_accuracy"]
        == sum(r["handler_outcome"] == "approve" for r in items) / size
    )
    assert result["scores"]["cost_of_mistakes"] == pytest.approx(
        sum(
            abs(1100 - r["handler_payout"])
            if r["handler_outcome"] == "approve"
            else 1100
            for r in items
        )
    )


def test_stopped_runs_remain_visible(client, connected_agent):
    spec = {
        "run_id": "interrupted",
        "dataset": "evaluation",
        "tiny": True,
        "concurrency": 3,
        "model": "stub",
        "reasoning_effort": "low",
        "skip_claims": [],
        "version": None,
        "round_id": None,
    }
    with store.database(write=True) as db:
        runs.create(db, runs.RegisterRun(**spec))
        db.exec_driver_sql(
            "UPDATE swarm_runs SET started_at='2000-01-01T00:00:00+00:00' "
            "WHERE id='interrupted'"
        )
    assert client.get(f"{EVAL}/interrupted").json()["status"] == "running"
    with connected_agent(client):
        assert client.get(f"{EVAL}/interrupted").json()["status"] == "running"
        limit_queue()
        client.post(DISPATCH, json={"concurrency": 1}).raise_for_status()
    result = client.get(f"{EVAL}/interrupted").json()
    assert result["status"] == "stopped"
    assert result["scores"]["straight_through"] == 0
    assert all(r["agent_outcome"] == "refer" for r in result["items"])


def test_work_time_excludes_handler_wait(client, connected_agent, monkeypatch):
    limit_queue("CLM-1001")
    monkeypatch.setattr(
        main, "model", lambda: ScriptedModel(messages=iter([approval(1100)]))
    )
    with connected_agent(client):
        assert client.post(DISPATCH, json={"concurrency": 3}).status_code == 202
    result = client.get(LATEST).json()
    with store.database(write=True) as db:
        db.exec_driver_sql("""UPDATE claim_work_slices
        SET started_at='2026-01-01T00:00:00+00:00',
            finished_at='2026-01-01T00:00:09+00:00'""")
    with connected_agent(client):
        assert (
            client.post(CLAIM + "/sign-off", json={"handler_id": "HND-01"}).status_code
            == 200
        )
    finished = client.get(LATEST).json()
    assert finished["id"] == result["id"]
    assert finished["claim_seconds"] == 9
    assert finished["items"][0]["status"] == "waiting_for_sign_off"
    assert client.get(CLAIM).json()["payment"]["amount"] == 1100
    with store.database() as db:
        assert (
            db.exec_driver_sql(
                "SELECT COUNT(*) FROM claim_work_slices WHERE run_id IS NULL"
            ).scalar_one()
            == 1
        )


def test_dispatch_skips_claim_already_paid_by_signoff(
    client, connected_agent, monkeypatch
):
    limit_queue("CLM-1001", "CLM-1002")
    monkeypatch.setattr(
        main, "model", lambda: ScriptedModel(messages=iter([approval(1100)]))
    )
    with connected_agent(client):
        assert client.post(CLAIM + "/run").status_code == 202
    assert client.get(CLAIM).json()["status"] == "waiting_for_sign_off"

    assert client.post(CLAIM + "/sign-off").status_code == 200
    with connected_agent(client):
        assert client.post(DISPATCH, json={"concurrency": 1}).status_code == 202
    assert [row["claim_id"] for row in client.get(LATEST).json()["items"]] == [
        "CLM-1002"
    ]
    assert client.get(CLAIM).json()["payment"]["amount"] == 1100


@pytest.mark.parametrize(
    "case",
    [
        ("approve", 10_000, "approve", 10_100, True, 1),
        ("approve", 10_000, "approve", 10_101, False, 1.01),
        ("decline", 0, "approve", 10_000, False, 1_500),
        ("approve", 10_000, "decline", 0, False, 100),
        (None, 0, "approve", 10_000, False, 50),
        (None, 0, "refer", 0, True, 0),
    ],
)
def test_scoring_payout_boundary_and_each_mistake(case):
    outcome, cents, expected, expected_cents, match, cost = case
    row = evaluations.compare(
        {"outcome": outcome, "cents": cents},
        {"source_id": "fixture", "outcome": expected, "cents": expected_cents},
    )
    assert row["match"] is match
    assert row["mistake_cost"] == cost
    assert row["decision_match"] is ((outcome or "refer") == expected)
