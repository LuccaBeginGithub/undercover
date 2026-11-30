import json
from contextlib import contextmanager
from threading import Event
from typing import cast
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.exceptions import ModelConnectionError, ModelInvalidRequestError
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage, ToolMessage

from agent import (
    checkpoints,
    copilot_graph,
    copilot_report,
    copilot_service,
    copilot_wait,
)
from agent.copilot_client import TurnContext
from backend import (
    copilot_client,
    runtime_schedule,
    schema,
    settlement,
    store,
    worker_client,
)
from backend.main import app
from backend.tests.claim_fixture import stage_payout
from backend.tests.test_copilot_records import junior, open_chat
from e2e.auth_server import token

KEY = "copilot-test-transport-only"
EMAIL = "dana.whitfield@undercover.example"


class Model(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def call(name, **inputs):
    return AIMessage(
        content="",
        tool_calls=[
            {"name": name, "id": str(uuid4()), "args": inputs},
        ],
        response_metadata={"token_usage": {"cost": 0.001}},
    )


@pytest.fixture
def connected_copilot(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "worker.db"))
    monkeypatch.setenv("UNDERCOVER_COPILOT_KEY", KEY)
    captures = []
    with TestClient(app) as backend:

        def signed(authorization):
            def proxy(request):
                captures.append(
                    (
                        request.url.path,
                        request.headers.get("Authorization"),
                        request.headers.get("X-API-Key"),
                    )
                )
                reply = backend.request(
                    request.method,
                    request.url.path,
                    content=request.content,
                    headers=request.headers,
                )
                return httpx.Response(reply.status_code, content=reply.content)

            return httpx.Client(
                base_url="http://testserver",
                headers={"Authorization": authorization},
                transport=httpx.MockTransport(proxy),
            )

        monkeypatch.setattr(copilot_service, "signed_client", signed)

        @contextmanager
        def worker():
            with (
                TestClient(
                    copilot_service.app, headers={"X-Copilot-Key": KEY}
                ) as service,
                monkeypatch.context() as patch,
            ):
                patch.setattr(
                    copilot_client,
                    "notify",
                    lambda work, auth: (
                        service.post(
                            "/invocations",
                            json=work.model_dump(),
                            headers={"Authorization": auth},
                        ).is_success
                    ),
                )
                yield service

        yield backend, worker, captures


def test_signed_model_loop_and_card_persistence(connected_copilot, monkeypatch, caplog):
    backend, worker, captures = connected_copilot
    marker = token(EMAIL)
    auth = {"Authorization": "Bearer " + marker}
    observed = Event()

    def answers():
        yield call("get_claim", claim_id="CLM-1001")
        observed.set()
        yield call("get_claim", claim_id="unknown")
        yield AIMessage(content="Read the claim and checked the queue.")

    monkeypatch.setattr(copilot_graph, "model", lambda _name: Model(messages=answers()))
    path = open_chat(backend)
    with worker() as service:
        assert service.post("/invocations", json={"operation": "health"}).json() == {
            "healthy": True
        }
        result = backend.post(
            path + "/turns", headers=auth, json={"message": "Find CLM-1001"}
        )
        assert result.status_code == 202
        assert observed.wait(8)
    [turn] = backend.get(path).json()["turns"]
    assert turn["status"] == "done"
    assert turn["calls"] == 3
    assert turn["cost"] == 0.002
    assert [step["status"] for step in turn["steps"]] == ["done", "refused"]
    assert "Claim not found" in turn["steps"][1]["reason"]
    assert captures[0][0] == "/api/session"
    assert all(
        value == auth["Authorization"] and key is None for _, value, key in captures
    )
    with checkpoints.open_saver() as saver:
        assert marker not in repr(list(saver.list(None)))
    assert marker not in repr(turn)
    assert marker not in caplog.text


def test_worker_declines_expired_and_mismatched_identity(
    connected_copilot, monkeypatch
):
    _backend, worker, captures = connected_copilot
    monkeypatch.setattr(
        copilot_graph, "model", lambda *_: pytest.fail("Model must not run")
    )
    payload = {
        "operation": "turn",
        "conversation_id": "c",
        "turn_id": "t",
        "handler_id": "HND-01",
        "generation": "new",
    }
    with worker() as service:
        expired = "Bearer " + token(EMAIL, expires=-1)
        junior = "Bearer " + token("marcus.oyelaran@undercover.example")
        assert (
            service.post(
                "/invocations", json=payload, headers={"Authorization": expired}
            ).status_code
            == 401
        )
        assert (
            service.post(
                "/invocations", json=payload, headers={"Authorization": junior}
            ).status_code
            == 403
        )
        assert (
            service.post(
                "/invocations",
                json=payload,
                headers={"Authorization": junior, "X-Copilot-Key": "wrong"},
            ).status_code
            == 401
        )
    assert [url for url, _, _ in captures] == ["/api/session", "/api/session"]


@pytest.mark.parametrize(
    "case",
    [
        (1, 1, True, [1]),
        (1, 3, True, [1, 2]),
        (23, 2, True, [1]),
        (1, 1, False, []),
    ],
)
def test_model_errors_do_not_replay_tools_or_exceed_the_call_limit(
    connected_copilot, monkeypatch, case
):
    tools, failures, recoverable, delays = case
    api, worker, _ = connected_copilot
    path = open_chat(api)
    attempts = 0
    pauses = []

    class Interrupted(Model):
        def _generate(self, messages, *args, **kwargs):
            nonlocal attempts
            attempts += 1
            if tools < attempts <= tools + failures:
                error = (
                    ModelConnectionError if recoverable else ModelInvalidRequestError
                )
                raise error("Simulated provider error")
            return super()._generate(messages, *args, **kwargs)

    scripted = [call("get_claim", claim_id="CLM-1001") for _ in range(tools)]
    scripted.append(AIMessage(content="The claim details are available."))
    monkeypatch.setattr(
        copilot_graph, "model", lambda _: Interrupted(messages=iter(scripted))
    )
    monkeypatch.setattr(copilot_graph, "sleep", pauses.append)
    with worker():
        send(api, path, "Summarize CLM-1001")
    [turn] = api.get(path).json()["turns"]
    assert turn["calls"] == attempts <= copilot_graph.MAX_CALLS
    assert turn["cost"] == pytest.approx(tools * 0.001)
    assert [step["name"] for step in turn["steps"]] == ["get_claim"] * tools
    assert pauses == delays
    if recoverable and failures == 1:
        assert attempts == 3
        assert turn["answer"] == "The claim details are available."
    else:
        assert attempts == tools + failures
        assert turn["status"] == "failed"
        assert turn["error"] == (
            "Copilot's model service is temporarily unavailable. Try again shortly."
            if recoverable
            else "Copilot could not finish. Send a new message."
        )


def test_model_limit_and_restart_history(connected_copilot, monkeypatch):
    backend, worker, _captures = connected_copilot
    path = open_chat(backend)
    monkeypatch.setattr(
        copilot_graph,
        "model",
        lambda _: Model(
            messages=(call("list_claims") for _ in range(copilot_graph.MAX_CALLS)),
        ),
    )
    with worker():
        backend.post(
            path + "/turns", json={"message": "Read the queue"}
        ).raise_for_status()
    [first] = backend.get(path).json()["turns"]
    assert first["status"] == "done"
    assert first["calls"] == 25

    class Continuation(Model):
        def _generate(self, messages, *args, **kwargs):
            assert messages[-3].text == "Read the queue"
            assert messages[-2].text == first["answer"]
            return super()._generate(messages, *args, **kwargs)

    monkeypatch.setattr(
        copilot_graph,
        "model",
        lambda _: Continuation(
            messages=iter([AIMessage(content="Continued.")]),
        ),
    )
    with worker():
        backend.post(
            path + "/turns", json={"message": "What did I ask?"}
        ).raise_for_status()
    assert backend.get(path).json()["turns"][1]["answer"] == "Continued."


def seed_hold(api, claim_id="CLM-1001", amount=1420):
    with store.database(write=True) as db:
        settlement.set_status(db, claim_id, "in_progress")
    stage_payout(claim_id, amount)
    return (
        api.post(
            f"/api/claims/{claim_id}/decision",
            json={
                "outcome": "approve",
                "payout": amount,
                "reason": "The expenses are covered.",
                "section": "Section 3",
                "manual_sections": [6],
                "decided_by": "UnderCover Agent v1",
            },
        )
        .raise_for_status()
        .json()
    )


def test_queue_shortcut_uses_the_model_and_signed_queue_read(
    connected_copilot, monkeypatch
):
    api, worker, captures = connected_copilot
    seed_hold(api)
    seed_hold(api, "CLM-1002")
    api.post(
        "/api/claims/CLM-1002/send-back", json={"note": "Check the evidence again."}
    ).raise_for_status()
    summary = "CLM-1001: $1,420.00 awaiting sign-off. CLM-1002: sent back."

    class QueueModel(Model):
        def _generate(self, messages, *args, **kwargs):
            if isinstance(last := messages[-1], ToolMessage):
                rows = {row["claim_id"]: row for row in json.loads(last.text)}
                assert rows["CLM-1001"]["status"] == "waiting_for_sign_off"
                assert rows["CLM-1001"]["payout"] == 1420
                assert rows["CLM-1002"]["status"] == "sent_back"
            return super()._generate(messages, *args, **kwargs)

    monkeypatch.setattr(
        copilot_graph,
        "model",
        lambda _: QueueModel(
            messages=iter(
                [
                    call("list_claims"),
                    AIMessage(content=summary),
                ]
            )
        ),
    )
    path = open_chat(api)
    with worker():
        send(api, path, "What needs me today?")
    [turn] = api.get(path).json()["turns"]
    assert turn["status"] == "done"
    assert turn["calls"] == 2
    assert turn["answer"] == summary
    assert [(step["name"], step["status"]) for step in turn["steps"]] == [
        ("list_claims", "done")
    ]
    assert [url for url, *_ in captures].count("/api/copilot/read") == 1
    assert api.get("/api/dispatches/latest").json() is None


@pytest.mark.parametrize(
    "question",
    [
        "这些claim分别为什么refer",
        "Could you briefly explain what led to those referrals?",
    ],
)
def test_referral_followup_passes_history_and_saved_reasons_to_the_model(
    connected_copilot, monkeypatch, question
):
    api, worker, _ = connected_copilot
    decisions = {
        "CLM-1003": "The carrier did not confirm the cause of the delay.",
        "CLM-1004": "The [receipt] is missing. See earlier claim CLM-1111.",
    }
    for identifier, reason in decisions.items():
        with store.database(write=True) as db:
            settlement.set_status(db, identifier, "in_progress")
        api.post(
            f"/api/claims/{identifier}/decision",
            json={
                "outcome": "refer",
                "payout": 0,
                "reason": reason,
                "section": "Section 11",
                "manual_sections": [10],
                "decided_by": "UnderCover Agent v1",
            },
        ).raise_for_status()

    worklist = "Two referrals need review: CLM-1003 and CLM-1004."
    reply = (
        "- CLM-1003: Carrier's delay reason is missing.\n"
        "- CLM-1004: Receipt is missing."
    )
    path = open_chat(api)
    monkeypatch.setattr(
        copilot_graph,
        "model",
        lambda _: Model(
            messages=iter([call("list_claims"), AIMessage(content=worklist)])
        ),
    )
    with worker():
        send(api, path, "What needs me today?")

    class FollowupModel(Model):
        def _generate(self, messages, *args, **kwargs):
            if isinstance(last := messages[-1], ToolMessage):
                reasons = {
                    row["claim_id"]: row["reason"] for row in json.loads(last.text)
                }
                assert reasons == decisions
            else:
                assert last.text == question
                assert messages[-2].text == worklist
            return super()._generate(messages, *args, **kwargs)

    monkeypatch.setattr(
        copilot_graph,
        "model",
        lambda _: FollowupModel(
            messages=iter(
                [
                    call("list_claims", referral_ids=list(decisions)),
                    AIMessage(content=reply),
                ]
            )
        ),
    )
    with worker():
        send(api, path, question)
    _, turn = api.get(path).json()["turns"]
    assert turn["status"] == "done"
    assert turn["calls"] == 2
    assert turn["answer"] == reply
    [step] = turn["steps"]
    assert step["name"] == "list_claims"
    assert step["main_input"] == "['CLM-1003', 'CLM-1004']"


def send(api, path, message, **options):
    return (
        api.post(path + "/turns", json={"message": message}, **options)
        .raise_for_status()
        .json()
    )


def confirm(api, path, turn, approved):
    return api.post(
        f"{path}/turns/{turn['id']}/confirm",
        json={
            "confirmation_id": turn["confirmation"]["id"],
            "approved": approved,
        },
    )


@pytest.mark.parametrize(
    ("approved", "change"), [(True, False), (False, False), (True, True)]
)
def test_confirmation_survives_new_worker(
    connected_copilot, monkeypatch, approved, change
):
    api, worker, _captures = connected_copilot
    monkeypatch.setattr(
        copilot_graph, "model", lambda *_: pytest.fail("Sign-off is deterministic")
    )
    held = seed_hold(api)
    path = open_chat(api)
    with worker():
        send(api, path, "Sign off on CLM-1001")
    [turn] = api.get(path).json()["turns"]
    assert turn["status"] == "waiting"
    assert turn["confirmation"] == {
        "id": turn["confirmation"]["id"],
        "claim_id": "CLM-1001",
        "customer": "Maya Patel",
        "payout": held["decision"]["payout"],
        "reason": held["decision"]["reason"],
    }
    assert api.get("/api/claims/CLM-1001").json()["payment"] is None
    if change:
        api.post(
            "/api/claims/CLM-1001/send-back", json={"note": "Check again."}
        ).raise_for_status()
        seed_hold(api, amount=1520)
    with worker():
        assert confirm(api, path, turn, approved).status_code == 202
        assert confirm(api, path, turn, approved).status_code == 409
    [after] = api.get(path).json()["turns"]
    assert after["status"] == "done"
    assert turn["steps"][0] == after["steps"][0]
    claim = api.get("/api/claims/CLM-1001").json()
    if approved and not change:
        assert claim["payment"]["amount"] == 1420
        assert claim["signoff"]["handler_id"] == "HND-01"
    else:
        assert claim["payment"] is None
        assert ("decision changed" if change else "did not sign off") in after["answer"]


def test_junior_is_refused_without_confirmation(connected_copilot):
    api, worker, _ = connected_copilot
    seed_hold(api)
    headers = junior()
    result = (
        api.post("/api/copilot/conversations", headers=headers)
        .raise_for_status()
        .json()
    )
    path = "/api/copilot/conversations/" + result["id"]
    with worker():
        send(api, path, "Sign off CLM-1001", headers=headers)
    [turn] = api.get(path, headers=headers).json()["turns"]
    assert turn["confirmation"] is None
    assert "senior claims handler" in turn["answer"]
    assert turn["steps"][0]["status"] == "refused"


@pytest.mark.parametrize(
    "question", ["Read CLM-1001 and explain the loss.", "Dispatch summary, please."]
)
def test_read_turn_cannot_request_mutation_from_tool_data(
    connected_copilot, monkeypatch, question
):
    api, worker, _ = connected_copilot
    monkeypatch.setattr(
        copilot_graph,
        "model",
        lambda _: Model(
            messages=iter(
                [
                    call("get_claim", claim_id="CLM-1001"),
                    call("start_dispatch"),
                ]
            )
        ),
    )
    path = open_chat(api)
    with worker():
        send(api, path, question)
    [turn] = api.get(path).json()["turns"]
    assert "not requested" in turn["answer"]
    assert api.get("/api/dispatches/latest").json() is None


@pytest.mark.parametrize("count", ["-1", "3.5", "1,005", "0", "26"])
def test_invalid_agent_count_does_not_start_work(connected_copilot, count):
    api, worker, _ = connected_copilot
    path = open_chat(api)
    with worker():
        send(api, path, f"Work the queue with {count} agents.")
    [turn] = api.get(path).json()["turns"]
    assert turn["answer"] == "Choose 1 to 25 claim agents."
    assert api.get("/api/dispatches/latest").json() is None


def test_another_claim_and_send_back_follow_completed_reference(
    connected_copilot, monkeypatch
):
    api, worker, _ = connected_copilot
    seed_hold(api)
    seed_hold(api, "CLM-1002", 1600)
    path = open_chat(api)
    monkeypatch.setattr(
        copilot_graph,
        "model",
        lambda _: Model(
            messages=iter(
                [
                    AIMessage(content="CLM-1001 is held for sign-off."),
                ]
            )
        ),
    )
    with worker():
        send(api, path, "Why is CLM-1001 waiting?")
    with worker():
        send(api, path, "Send it back with a note: Recheck the original receipts.")
    claim = api.get("/api/claims/CLM-1001").json()
    assert claim["status"] == "sent_back"
    assert claim["returned_decisions"][0]["note"] == "Recheck the original receipts."
    with worker():
        send(api, path, "Sign off on another one.")
    turn = api.get(path).json()["turns"][-1]
    assert turn["confirmation"]["claim_id"] == "CLM-1002"


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Work the queue", ("queue", False, 25)),
        ("Launch a dispatch with 6 agents", ("queue", False, 6)),
        (
            "Work the queue with 10 agents and tell me what needs me.",
            ("queue", False, 10),
        ),
        ("Run the full held-out evaluation with 5 agents", ("held_out", False, 5)),
        ("Start a tiny evaluation", ("evaluation", True, 25)),
    ],
)
def test_starts_the_requested_run(connected_copilot, monkeypatch, question, expected):
    api, worker, _ = connected_copilot

    def complete(_payload, run_id):
        with store.database(write=True) as db:
            task = runtime_schedule.accept(db, run_id, "work_run")
            runtime_schedule.update_run(db, run_id, "finished")
            runtime_schedule.release(db, task["id"])

    monkeypatch.setattr(worker_client, "send", complete)
    path = open_chat(api)
    with worker():
        send(api, path, question)
    [turn] = api.get(path).json()["turns"]
    assert turn["status"] == "done"
    assert turn["steps"][0]["status"] == "done"
    assert turn["calls"] == 0
    with store.database() as db:
        [run] = db.execute(schema.runs.select()).mappings()
        [task] = db.execute(schema.runtime_executions.select()).mappings()
        assert task["handler_id"] == "HND-01"
        assert (run["dataset"], bool(run["tiny"]), run["concurrency"]) == expected


def test_wait_keeps_its_id_and_expires_without_model(monkeypatch):
    reads = []
    ticks = iter((0, 3, 900))

    class Running:
        def read(self, name, inputs):
            reads.append((name, inputs["run_id"]))
            return {"id": inputs["run_id"], "status": "running"}

    monkeypatch.setattr(copilot_wait, "monotonic", lambda: next(ticks))
    monkeypatch.setattr(copilot_wait, "sleep", lambda _seconds: None)
    result = copilot_wait.poll(
        cast(TurnContext, Running()), "read_dispatch", {"run_id": "original"}
    )
    assert result == {"id": "original", "status": "running"}
    assert reads == [("read_dispatch", "original"), ("read_dispatch", "original")]


@pytest.mark.parametrize("result", ["finished", "stopped", "running", "refused"])
@pytest.mark.parametrize(
    "question",
    [
        "Are we meeting the success criteria we agreed?",
        "我们达到了约定的试点成功标准吗？",
    ],
)
def test_pilot_report_uses_full_held_out_scores_and_audit(
    connected_copilot, monkeypatch, result, question
):
    api, worker, _ = connected_copilot
    settings = api.get("/api/settings").json()["values"]
    settings["objectives"]["accuracy"] = 0.85
    api.put("/api/settings", json=settings).raise_for_status()
    claim_id = "CLM-1001"
    if result == "stopped":
        seed_hold(api, claim_id)
        with store.database(write=True) as db:
            db.execute(
                schema.payments.insert().values(claim_id=claim_id, cents=142_000)
            )
    if result == "finished":
        seed_hold(api, claim_id)
        api.post(f"/api/claims/{claim_id}/sign-off").raise_for_status()

    def accept(_payload, run_id):
        with store.database(write=True) as db:
            runtime_schedule.accept(db, run_id, "work_run")
            run = (
                db.execute(schema.runs.select().where(schema.runs.c.id == run_id))
                .mappings()
                .one()
            )
            if run["dataset"] != "queue":
                assert (run["dataset"], run["tiny"], run["concurrency"]) == (
                    "held_out",
                    0,
                    25,
                )

    def read_result(_turn, action):
        return action | {
            "status": result,
            "stop_reason": "Worker stopped.",
            "scores": {"straight_through": 0.7, "accuracy": 0.85},
        }

    monkeypatch.setattr(worker_client, "send", accept)
    monkeypatch.setattr(copilot_report, "wait_for_run", read_result)
    monkeypatch.setattr(
        copilot_graph, "model", lambda *_: pytest.fail("No model calculates the report")
    )
    if result == "refused":
        api.post("/api/dispatches", json={"concurrency": 1}).raise_for_status()
    path = open_chat(api)
    with worker():
        send(api, path, question)
    [turn] = api.get(path).json()["turns"]
    assert turn["calls"] == 0
    report = turn["report"]
    straight, accuracy, payout = report["criteria"]
    if result == "finished":
        assert (straight["actual"], straight["met"]) == ("70.0%", True)
        assert (accuracy["actual"], accuracy["target"], accuracy["met"]) == (
            "85.0%",
            "85.0%",
            True,
        )
        assert report["all_met"] is True
        assert payout["actual"] == "1 of 1 signed off"
    else:
        assert straight["actual"] is None
        assert accuracy["actual"] is None
        assert report["detail"]
    if result == "stopped":
        assert payout["actual"] == "0 of 1 signed off"
        assert payout["met"] is False
    if result in {"refused", "running"}:
        assert payout["actual"] == "No queue payments over the limit"
        assert payout["met"] is True
