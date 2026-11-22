import sqlite3
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from agent import graph, main
from backend import agent_client, queue_state, reviews, store
from backend.main import app

CLAIM = "/api/claims/CLM-1001"
NOTIFY = agent_client.notify


class ScriptedModel(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        assert "pay_claim" not in {tool.name for tool in tools}
        return self


def call(name, args=None):
    return AIMessage(
        content="",
        tool_calls=[{"name": name, "id": name, "args": args or {}}],
    )


def approval(amount):
    return call(
        "record_decision",
        {
            "decision": {
                "outcome": "approve",
                "payout": amount,
                "section": "Section 3",
                "reason": "The delay qualifies. Receipts support the claimed expenses.",
                "basis": {"manual_sections": [6], "calculation": "Covered expenses."},
            }
        },
    )


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "durable.db"))
    with TestClient(app) as client:
        yield client


def call_count(thread_id):
    with store.database() as db:
        return db.exec_driver_sql(
            "SELECT calls FROM model_calls WHERE thread_id=?",
            (thread_id,),
        ).scalar_one()


def test_signoff_survives_agent_downtime(client, connected_agent, monkeypatch):
    monkeypatch.setattr(
        main,
        "model",
        lambda: ScriptedModel(messages=iter([approval(1100)])),
    )
    with connected_agent(client):
        thread_id = client.post(CLAIM + "/run").json()["thread_id"]
    assert client.get(CLAIM).json()["status"] == "waiting_for_sign_off"
    assert call_count(thread_id) == 1

    def unavailable(*_args, **_kwargs):
        raise httpx.ConnectError("service offline")

    monkeypatch.setattr(agent_client, "notify", NOTIFY)
    monkeypatch.setattr(agent_client.httpx, "post", unavailable)
    pending = client.post(CLAIM + "/sign-off", json={"handler_id": "HND-01"}).json()
    assert pending["status"] == "in_progress"
    assert pending["payment"] is None

    with connected_agent(client) as agent:
        assert agent.post("/claims/CLM-1001/resume").status_code == 202
        assert agent.post("/claims/CLM-1001/resume").status_code == 202
    saved = client.get(CLAIM).json()
    assert saved["payment"]["handler_id"] == "HND-01"
    assert saved["payment"]["signed_off_at"] == pending["signoff"]["signed_off_at"]
    assert call_count(thread_id) == 1
    assert (
        sum(
            event["message"] == "Simulated payment recorded."
            for event in client.get(CLAIM + "/activity").json()
        )
        == 1
    )


class Stopped(BaseException):
    pass


def test_recover_capped_queue_with_saved_steps(client, connected_agent, monkeypatch):
    with store.database(write=True) as db:
        run_id, _ = queue_state.start(db, 2)
        queue_state.set_plan(db, run_id, ["CLM-1001", "CLM-1002"])
        queue_state.admit(db, run_id, "CLM-1001")
        thread_id = reviews.begin(db, "CLM-1001")

    def stopped_model():
        yield call("read_claim")
        raise Stopped

    monkeypatch.setattr(main, "backend", lambda: TestClient(app))
    with pytest.raises(Stopped):
        main.run("CLM-1001", thread_id, ScriptedModel(messages=stopped_model()))
    assert call_count(thread_id) == 2
    before = client.get("/api/queue-review").json()
    assert before["items"][0]["attempts"] == 1

    class ResumedModel(ScriptedModel):
        def _generate(self, messages, *args, **kwargs):
            assert any("POL-2001" in message.text for message in messages)
            return super()._generate(messages, *args, **kwargs)

    models = iter(
        [
            ResumedModel(messages=iter([approval(420)])),
            ScriptedModel(messages=iter([approval(500)])),
        ]
    )
    monkeypatch.setattr(main, "model", lambda: next(models))
    with connected_agent(client):
        pass
    after = client.get("/api/queue-review").json()
    assert after["status"] == "finished"
    assert after["run_id"] == run_id
    assert [row["claim_id"] for row in after["items"]] == ["CLM-1001", "CLM-1002"]
    assert [row["attempts"] for row in after["items"]] == [1, 1]
    assert call_count(thread_id) == 3
    assert client.get(CLAIM).json()["payment"]["amount"] == 420
    assert client.get("/api/claims/CLM-1003").json()["status"] == "waiting"


@pytest.mark.parametrize("lost_step", ["decision/with-references", "payment"])
def test_recovers_lost_write_response(client, monkeypatch, lost_step):
    thread_id = client.post(CLAIM + "/run").json()["thread_id"]
    lost = False

    def proxy(request):
        nonlocal lost
        response = client.request(
            request.method,
            request.url.path,
            content=request.content,
            headers=request.headers,
        )
        if request.url.path == f"{CLAIM}/{lost_step}" and not lost:
            assert response.status_code == 200
            lost = True
            raise httpx.ReadError("connection lost after commit")
        return httpx.Response(response.status_code, content=response.content)

    monkeypatch.setattr(
        main,
        "backend",
        lambda: httpx.Client(
            base_url="http://testserver",
            transport=httpx.MockTransport(proxy),
        ),
    )
    with pytest.raises(httpx.ReadError):
        main.run("CLM-1001", thread_id, ScriptedModel(messages=iter([approval(420)])))
    main.run("CLM-1001", thread_id, ScriptedModel(messages=iter([])))
    assert call_count(thread_id) == 1
    assert client.get(CLAIM).json()["payment"]["amount"] == 420
    messages = [event["message"] for event in client.get(CLAIM + "/activity").json()]
    assert messages.count("Decision recorded: approve.") == 1
    assert messages.count("Simulated payment recorded.") == 1


def test_only_one_concurrent_queue_starts(client):
    def start(_):
        return client.post(
            "/api/queue-review/capped", json={"max_claims": 2}
        ).status_code

    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(start, range(2))) == [202, 409]


def test_existing_sqlite_history(tmp_path, monkeypatch):
    path = tmp_path / "existing.db"
    monkeypatch.setenv("UNDERCOVER_DB", str(path))
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE claims(id TEXT PRIMARY KEY, evidence TEXT NOT NULL,
                status TEXT);
            CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT);
            CREATE TABLE decisions(claim_id TEXT PRIMARY KEY, outcome TEXT,
                cents INTEGER, reason TEXT, section TEXT);
            CREATE TABLE payments(claim_id TEXT PRIMARY KEY, cents INTEGER,
                handler_id TEXT, paid_at TEXT);
            CREATE TABLE activity(id INTEGER PRIMARY KEY, claim_id TEXT, message TEXT,
                recorded_at TEXT);
            INSERT INTO claims VALUES ('CLM-0001', '{}', 'decided');
            INSERT INTO settings VALUES ('limit_cents', '100000');
            INSERT INTO decisions VALUES
                ('CLM-0001', 'approve', 110000, 'Approved.', '5');
            INSERT INTO payments VALUES ('CLM-0001', 110000, 'HND-01', '2026-04-01');
            INSERT INTO activity VALUES (1, 'CLM-0001', 'Paid.', '2026-04-01');
        """)
    with TestClient(app) as client:
        claim = client.get("/api/claims/CLM-0001").json()
        assert claim["decision"]["payout"] == 1100
        assert claim["payment"]["handler_id"] == "HND-01"
        assert (
            client.get("/api/claims/CLM-0001/activity").json()[0]["message"] == "Paid."
        )


def test_model_limit_survives_starting_a_new_runner(client, monkeypatch):
    monkeypatch.setattr(main, "backend", lambda: TestClient(app))
    thread = client.post(CLAIM + "/run").json()["thread_id"]
    model = ScriptedModel(messages=(call("list_reference_sections") for _ in range(31)))
    with pytest.raises(graph.ModelBudgetExceeded):
        main.run("CLM-1001", thread, model)
    assert call_count(thread) == 30
    with pytest.raises(graph.ModelBudgetExceeded):
        main.run("CLM-1001", thread, ScriptedModel(messages=iter([])))


def test_signoff_before_interrupt_is_checkpointed(client, connected_agent, monkeypatch):

    entering, release = Event(), Event()
    interrupt = graph.wait_for_signoff

    def paused(state):
        entering.set()
        assert release.wait(5)
        interrupt(state)

    monkeypatch.setattr(graph, "wait_for_signoff", paused)
    monkeypatch.setattr(
        main,
        "model",
        lambda: ScriptedModel(messages=iter([approval(1100)])),
    )
    with connected_agent(client):
        thread = client.post(CLAIM + "/run").json()["thread_id"]
        try:
            assert entering.wait(5)
            response = client.post(CLAIM + "/sign-off", json={"handler_id": "HND-01"})
            assert response.json()["status"] == "in_progress"
        finally:
            release.set()
    assert client.get(CLAIM).json()["payment"]["amount"] == 1100
    assert call_count(thread) == 1


def test_backend_refusals_reach_the_model(client, monkeypatch):
    class CorrectingModel(ScriptedModel):
        def _generate(self, messages, *args, **kwargs):
            text = messages[-1].text
            if messages[-1].type == "tool":
                assert "Reference section not found" in text
            if text.startswith("Decision refused"):
                assert "cited manual section" in text
            return super()._generate(messages, *args, **kwargs)

    monkeypatch.setattr(main, "backend", lambda: TestClient(app))
    thread = client.post(CLAIM + "/run").json()["thread_id"]
    invalid = approval(420)
    invalid.tool_calls[0]["args"]["decision"]["basis"]["manual_sections"] = [99]
    messages = iter(
        [
            call("read_sections", {"document": "manual", "numbers": [99]}),
            invalid,
            approval(420),
        ]
    )
    main.run("CLM-1001", thread, CorrectingModel(messages=messages))
    assert call_count(thread) == 3
    assert client.get(CLAIM).json()["payment"]["amount"] == 420
