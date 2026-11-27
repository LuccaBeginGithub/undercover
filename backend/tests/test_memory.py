import json
from threading import Event

import pytest
from fastapi.testclient import TestClient
from langgraph.store.memory import InMemoryStore

from agent import main, screening
from agent.checkpoints import open_saver
from agent.memory import PENDING, CustomerMemory, Notes
from backend import reviews, runs, store
from backend.main import app
from backend.tests.test_durable import ScriptedModel, call


def prior_claim():
    with store.database() as db:
        claim = store.detail(db, "CLM-1005")
    claim["decision"] = {
        "outcome": "approve",
        "payout": 193,
        "section": "Section 7",
        "reason": "The passport cost qualifies.",
        "decided_by": "UnderCover Agent v1",
        "decided_at": "2026-08-01T12:00:00+00:00",
    }
    return claim


def extract_notes(events):
    return Notes(summary=events[0]["summary"], facts=["Passport replaced in Nairobi."])


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "memory.sqlite3"))
    with TestClient(app) as client:
        monkeypatch.setattr(main, "backend", lambda: TestClient(app))
        yield client


def test_sources_pending_and_scoped_retrieval(client):
    db = InMemoryStore()
    memory = CustomerMemory(db, extract_notes)
    claim = prior_claim()
    assert memory.remember(claim)
    assert not memory.remember(claim)
    pending = db.search(PENDING)
    assert len(pending) == 1
    sources = db.search(("customers", "CUS-3005", "events", "CLM-1005"))
    assert len(sources) == 2
    messages = [item.value["message"] for item in sources]
    evidence = next(item for item in messages if "summary" in item)
    decision = next(item for item in messages if "payout" in item)
    assert set(evidence) == {"summary", "benefit", "incident_date", "place", "items"}
    assert set(decision) == {"decision", "payout", "section", "reason"}
    assert "Oliver Grant" not in json.dumps(messages)
    assert "Twiga House" not in json.dumps(messages)
    assert memory.search("CUS-3005", "CLM-1006", "travel document") == []

    restarted = CustomerMemory(db, extract_notes)
    restarted.process(pending[0])
    assert db.search(PENDING) == []
    assert not restarted.remember(claim)
    results = restarted.search("CUS-3005", "CLM-1006", "travel document")
    assert {item["kind"] for item in results} == {"facts", "claims"}
    assert {item["claim_id"] for item in results} == {"CLM-1005"}
    assert restarted.search("CUS-3005", "CLM-1006", "latest prior claims")
    assert restarted.search("CUS-3005", "CLM-1005", "passport") == []
    assert restarted.search("CUS-3020", "CLM-1006", "passport") == []


def test_sources_do_not_keep_medical_details(client):
    db = InMemoryStore()
    with store.database() as claims:
        claim = store.detail(claims, "CLM-1006")
    claim["decision"] = prior_claim()["decision"] | {
        "reason": "The clinic treated a shoulder injury and prescribed painkillers."
    }
    assert CustomerMemory(db, extract_notes).remember(claim)
    raw = json.dumps(
        [item.value for item in db.search(("customers", "CUS-3005", "events"))]
    )
    for fragment in ("shoulder", "prescribed", "Oliver", "painkillers", "coconut"):
        assert fragment not in raw


@pytest.mark.parametrize(
    "mode", ["ordinary", "screened", "evaluation", "disabled", "unavailable"]
)
def test_graph_limits_memory_to_eligible_reviews(client, monkeypatch, mode):
    db = InMemoryStore()
    memory = CustomerMemory(db, extract_notes)
    if mode == "unavailable":

        def unavailable(*args, **kwargs):
            raise TimeoutError("Memory unavailable")

        monkeypatch.setattr(InMemoryStore, "batch", unavailable)
    claim_id = "CLM-1005"
    if mode == "evaluation":
        with store.database(write=True) as database:
            claim_id, *_ = runs.create(
                database,
                runs.RegisterRun(
                    dataset="evaluation",
                    tiny=True,
                    concurrency=1,
                    run_id="memory-test",
                    model="fixture",
                    reasoning_effort="low",
                    skip_claims=[],
                    version=None,
                    round_id=None,
                ),
            )
            thread_id = reviews.begin(database, claim_id)
    else:
        thread_id = client.post(f"/api/claims/{claim_id}/run").json()["thread_id"]

    def check(_messages):
        return {
            "parsed": screening.Screening(
                instructions_found=mode == "screened", reason="Screening result."
            )
        }

    monkeypatch.setattr(main, "screening_model", lambda: check)

    class Model(ScriptedModel):
        def bind_tools(self, tools, **kwargs):
            assert ("search_memory" in {tool.name for tool in tools}) == (
                mode in {"ordinary", "screened", "unavailable"}
            )
            return self

    decision = call(
        "record_decision",
        {
            "decision": {
                "outcome": "refer",
                "payout": 0,
                "section": "Section 7",
                "reason": "Need proof of the replacement cost.",
                "basis": {"manual_sections": [6]},
            }
        },
    )
    replies = [call("search_memory", {"query": "earlier claims"}), decision]
    events = []
    with open_saver() as saver:
        main.run(
            claim_id,
            thread_id,
            Model(
                messages=iter(
                    replies if mode in {"ordinary", "unavailable"} else [decision]
                )
            ),
            saved=main.SavedReview(
                saver,
                None,
                memory=None if mode == "disabled" else memory,
                on_event=events.append,
            ),
        )
    if mode != "unavailable":
        assert len(db.search(PENDING)) == (1 if mode == "ordinary" else 0)
    assert client.get(f"/api/claims/{claim_id}").json()["status"] == "decided"
    if mode == "ordinary":
        assert [event.kind for event in events] == [
            "memory_search",
            "tool",
            "memory_save",
        ]
    elif mode == "unavailable":
        assert events[0].kind == "refusal"
        assert events[0].source == "memory"
        assert events[-1].kind == "memory_save"
        assert "decision was saved" in events[-1].message


def test_worker_handles_persisted_pending_event(client):
    db = InMemoryStore()
    assert CustomerMemory(db, extract_notes).remember(prior_claim())
    stop = Event()

    def extract_once(events):
        stop.set()
        return extract_notes(events)

    CustomerMemory(db, extract_once).work(stop)
    assert db.search(PENDING) == []
    assert db.search(("customers", "CUS-3005", "claims"))
