import sqlite3
from threading import Event

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph

from agent import graph, main, service
from agent.checkpoints import open_saver
from backend import reviews, schema, store, worker_client
from backend.main import app
from backend.tests.claim_fixture import CalculatingModel, stage_payout
from undercover_core.service_auth import agent_key

CLAIM = "/api/claims/CLM-1001"
NOTIFY = worker_client.claim_notice


class ScriptedModel(CalculatingModel):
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
                "basis": {"manual_sections": [6]},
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


def test_signoff_pays_during_agent_downtime(client, connected_agent, monkeypatch):
    monkeypatch.setattr(
        main,
        "model",
        lambda: ScriptedModel(messages=iter([approval(1100)])),
    )
    with connected_agent(client):
        thread_id = client.post(CLAIM + "/run").json()["thread_id"]
    assert client.get(CLAIM).json()["status"] == "waiting_for_sign_off"
    assert call_count(thread_id) == 2
    with open_saver() as saver:
        saved = saver.get_tuple({"configurable": {"thread_id": thread_id}})
        assert saved
        assert any(write[1] == "__interrupt__" for write in saved.pending_writes or [])

    def unavailable(*_args, **_kwargs):
        raise worker_client.DeliveryError(503, "service offline", True)

    monkeypatch.setattr(worker_client, "claim_notice", NOTIFY)
    monkeypatch.setattr(worker_client, "send", unavailable)
    paid = client.post(CLAIM + "/sign-off", json={"handler_id": "HND-01"}).json()
    assert paid["status"] == "decided"
    saved = client.get(CLAIM).json()
    assert saved["payment"]["handler_id"] == "HND-01"
    assert saved["payment"]["signed_off_at"] == paid["signoff"]["signed_off_at"]
    assert call_count(thread_id) == 2
    assert (
        sum(
            event["message"] == "Simulated payment recorded."
            for event in client.get(CLAIM + "/activity").json()
        )
        == 1
    )


def test_paid_review_resumes_after_worker_restart(client, connected_agent, monkeypatch):
    monkeypatch.setattr(
        main, "model", lambda: ScriptedModel(messages=iter([approval(1100)]))
    )
    with connected_agent(client):
        thread = client.post(CLAIM + "/run").json()["thread_id"]
    remembered = []

    class Memory:
        def remember(self, claim):
            remembered.append(claim["payment"])
            return True

    with connected_agent(client) as worker:
        service.app.state.worker.memory = Memory()
        refused = worker.post(
            "/invocations",
            json={"operation": "resume_claim", "claim_id": "CLM-1001"},
            headers={"Authorization": f"Bearer {agent_key()}"},
        )
        assert "refused" in refused.json()
        assert client.post(CLAIM + "/sign-off").json()["payment"]["amount"] == 1100
    assert remembered[0]["handler_id"] == "HND-01"
    assert call_count(thread) == 2
    with store.database() as db:
        assert (
            db.scalar(
                schema.reviews.select().where(schema.reviews.c.claim_id == "CLM-1001")
            )
            is None
        )


def test_signoff_during_checkpoint_save(client, connected_agent, monkeypatch):
    pause = graph.wait_for_signoff
    paid = Event()

    def sign_before_interrupt(state):
        if client.get(CLAIM).json()["status"] == "waiting_for_sign_off":
            client.post(CLAIM + "/sign-off").raise_for_status()
            paid.set()
        return pause(state)

    monkeypatch.setattr(graph, "wait_for_signoff", sign_before_interrupt)
    monkeypatch.setattr(
        main, "model", lambda: ScriptedModel(messages=iter([approval(1100)]))
    )
    with connected_agent(client):
        client.post(CLAIM + "/run").raise_for_status()
        assert paid.wait(5)
    assert client.get(CLAIM).json()["payment"]["amount"] == 1100
    steps = client.get(CLAIM + "/activity").json()
    assert [step["message"] for step in steps].count("Review finished.") == 1


class Stopped(BaseException):
    pass


def test_dispatch_recovers_saved_steps(client, connected_agent, monkeypatch):
    with store.database(write=True) as db:
        db.exec_driver_sql("UPDATE claims SET status='decided' WHERE id<>'CLM-1001'")
        thread_id = reviews.begin(db, "CLM-1001")

    def stopped_model():
        yield call("read_claim")
        raise Stopped

    monkeypatch.setattr(main, "backend", lambda: TestClient(app))
    with pytest.raises(Stopped):
        main.run("CLM-1001", thread_id, ScriptedModel(messages=stopped_model()))
    assert call_count(thread_id) == 3

    class ResumedModel(ScriptedModel):
        def _generate(self, messages, *args, **kwargs):
            assert any("POL-2001" in message.text for message in messages)
            return super()._generate(messages, *args, **kwargs)

    monkeypatch.setattr(
        main, "model", lambda: ResumedModel(messages=iter([approval(420)]))
    )
    with connected_agent(client):
        assert (
            client.post("/api/dispatches", json={"concurrency": 3}).status_code == 202
        )
    after = client.get("/api/dispatches/latest").json()
    assert after["status"] == "finished"
    assert [row["claim_id"] for row in after["items"]] == ["CLM-1001"]
    assert call_count(thread_id) == 4
    assert client.get(CLAIM).json()["payment"]["amount"] == 420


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
    assert call_count(thread_id) == 2
    assert client.get(CLAIM).json()["payment"]["amount"] == 420
    messages = [event["message"] for event in client.get(CLAIM + "/activity").json()]
    assert messages.count("Decision recorded: approve.") == 1
    assert messages.count("Simulated payment recorded.") == 1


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
            CREATE TABLE decision_references(claim_id TEXT PRIMARY KEY,
                manual_version TEXT, manual_sections TEXT, calculation TEXT,
                decided_by TEXT, decided_at TEXT);
            CREATE TABLE payments(claim_id TEXT PRIMARY KEY, cents INTEGER,
                handler_id TEXT, paid_at TEXT);
            CREATE TABLE signoffs(claim_id TEXT PRIMARY KEY, handler_id TEXT,
                signed_off_at TEXT);
            CREATE TABLE activity(id INTEGER PRIMARY KEY, claim_id TEXT, message TEXT,
                recorded_at TEXT);
            INSERT INTO claims VALUES ('CLM-0001', '{}', 'decided');
            INSERT INTO settings VALUES ('limit_cents', '100000');
            INSERT INTO decisions VALUES
                ('CLM-0001', 'approve', 110000, 'Approved.', '5');
            INSERT INTO decision_references VALUES
                ('CLM-0001', '2025.4', '[6]', 'Earlier calculation.',
                    'UnderCover Agent', '2026-04-01');
            INSERT INTO payments VALUES ('CLM-0001', 110000, 'HND-01', '2026-04-01');
            INSERT INTO activity VALUES (1, 'CLM-0001', 'Paid.', '2026-04-01');
            INSERT INTO claims VALUES ('CLM-0002', '{}', 'in_progress');
            INSERT INTO decisions VALUES
                ('CLM-0002', 'approve', 120000, 'Approved.', '5');
            INSERT INTO signoffs VALUES ('CLM-0002', 'HND-01', '2026-04-02');
        """)
    with TestClient(app) as client:
        claim = client.get("/api/claims/CLM-0001").json()
        assert claim["decision"]["payout"] == 1100
        assert claim["decision"]["manual_version"] == "2025.4"
        assert claim["decision"]["calculation"] == "Earlier calculation."
        assert claim["payment"]["handler_id"] == "HND-01"
        assert (
            client.get("/api/claims/CLM-0001/activity").json()[0]["message"] == "Paid."
        )
        settled = client.get("/api/claims/CLM-0002").json()
        assert settled["status"] == "decided"
        assert settled["payment"]["amount"] == 1200
        assert settled["payment"]["handler_id"] == "HND-01"
        assert settled["payment"]["signed_off_at"] == "2026-04-02"
    with TestClient(app) as client:
        steps = client.get("/api/claims/CLM-0002/activity").json()
        assert sum(v["message"] == "Simulated payment recorded." for v in steps) == 1


def test_model_limit_survives_starting_a_new_runner(client, monkeypatch):
    monkeypatch.setattr(main, "backend", lambda: TestClient(app))
    thread = client.post(CLAIM + "/run").json()["thread_id"]
    model = ScriptedModel(messages=(call("list_reference_sections") for _ in range(31)))
    with pytest.raises(graph.ModelBudgetExceeded):
        main.run("CLM-1001", thread, model)
    assert call_count(thread) == 30
    with pytest.raises(graph.ModelBudgetExceeded):
        main.run("CLM-1001", thread, ScriptedModel(messages=iter([])))


def test_resume_legacy_approval_never_calls_agent_payment(client, monkeypatch):
    claim_id = "CLM-1001"
    thread_id = client.post(CLAIM + "/run").json()["thread_id"]
    stage_payout(claim_id, 1100)
    old_record = client.post(
        CLAIM + "/decision",
        json={
            "outcome": "approve",
            "payout": 1100,
            "reason": "Covered.",
            "section": "3",
            "manual_sections": [6],
            "decided_by": "UnderCover Agent",
        },
    ).json()
    config = RunnableConfig(configurable={"thread_id": thread_id})
    legacy = StateGraph(graph.ClaimState)
    legacy.add_node("approval", graph.wait_for_signoff)
    legacy.add_node("pay", lambda state: {})
    legacy.add_edge(START, "approval")
    legacy.add_edge("approval", "pay")
    legacy.add_edge("pay", END)
    requests = []

    def observed_client():
        observed = TestClient(app)
        observed.event_hooks["request"].append(
            lambda request: requests.append(request.url.path)
        )
        return observed

    monkeypatch.setattr(main, "backend", observed_client)
    with open_saver() as saver:
        old_graph = legacy.compile(checkpointer=saver)
        old_graph.invoke(
            graph.ClaimState(
                claim_id=claim_id,
                thread_id=thread_id,
                messages=[HumanMessage(content="Original review")],
                draft=None,
                recorded=graph.settlement_fields(old_record),
            ),
            config,
        )
        assert old_graph.get_state(config).interrupts
        paid = client.post(CLAIM + "/sign-off").json()
        result = main.run(
            claim_id,
            thread_id,
            ScriptedModel(messages=iter([])),
            saved=main.SavedReview(saver, paid["signoff"]),
        )
    assert result == "Original review"
    assert requests == ["/api/agent/claims/CLM-1001"]
    assert paid["payment"]["amount"] == 1100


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
    assert call_count(thread) == 4
    assert client.get(CLAIM).json()["payment"]["amount"] == 420
