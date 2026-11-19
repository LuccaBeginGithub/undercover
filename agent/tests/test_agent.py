import json

import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.tracers.context import collect_runs

from agent import main
from backend import store
from backend.main import app


class StubModel(GenericFakeChatModel):
    """Replay scripted tool calls without a provider."""

    def bind_tools(self, tools, **kwargs):
        assert {t.name for t in tools} == {
            "read_claim",
            "read_wording",
            "record_decision",
            "pay_claim",
        }
        return self


def call(name, args):
    return AIMessage(content="", tool_calls=[{"id": name, "name": name, "args": args}])


@pytest.mark.parametrize(
    "case",
    [
        (
            "approve",
            210,
            "decided",
            "The limit is $300. Less $40 recovered and $50 deductible, we pay $210.",
        ),
        (
            "approve",
            1001,
            "waiting_for_sign_off",
            "The documented expenses qualify. The payout awaits sign-off.",
        ),
        (
            "decline",
            0,
            "decided",
            "The item was left unattended. Section 5 excludes it.",
        ),
        (
            "refer",
            0,
            "decided",
            "The theft report is missing. A handler needs the police report.",
        ),
    ],
)
def test_run(tmp_path, monkeypatch, case):
    outcome, amount, status, reason = case
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "test.db"))
    store.initialize()
    claim_id = "TEST-01"
    with store.database(write=True) as db:
        record = store.detail(db, "CLM-1001")
        record.update(
            claim_id=claim_id,
            claim_type="baggage",
            amount_claimed=400,
            story="My bag was stolen. The carrier reimbursed $40.",
            items=[{"description": "Bag", "amount": 400}],
            documents=[{"name": "Police report", "content": "Theft confirmed."}],
        )
        db.execute(
            "INSERT INTO claims VALUES (?, ?, 'in_progress')",
            (claim_id, json.dumps(record)),
        )
    client = TestClient(app)
    monkeypatch.setattr(main, "backend", lambda: client)
    replies = [
        call("read_claim", {}),
        call("read_wording", {}),
        call(
            "record_decision",
            {
                "outcome": outcome,
                "payout": amount,
                "reason": reason,
                "section": "Sections 5 and 10",
            },
        ),
    ]
    if outcome == "approve":
        replies.append(call("pay_claim", {"amount": amount}))
    replies.append(
        AIMessage(
            content="Review complete.",
            response_metadata={"model_name": "test-provider/routed-model"},
        )
    )
    steps: list[str] = []
    with collect_runs() as trace:
        assert (
            main.run(
                claim_id,
                "test-thread",
                StubModel(messages=iter(replies)),
                on_step=steps.append,
            )
            == "Review complete."
        )
    assert steps == [
        "Requested model StubModel",
        "Read policy POL-2001 (UnderCover Premium), documents and history.",
        "Read the policy wording version 2026.1.",
        "Provider reported model test-provider/routed-model",
    ]
    run = next(r for r in trace.traced_runs if r.name == "LangGraph")
    assert run.extra["metadata"]["thread_id"] == "test-thread"
    assert run.outputs is not None
    messages = run.outputs["messages"]
    assert any(claim_id in str(m.content) for m in messages if m.type == "tool")
    assert any("How we work out your payment" in str(m.content) for m in messages)
    instructions = client.get("/api/instructions").json()
    prompt = next(
        r.inputs["prompts"][0] for r in trace.traced_runs if r.name == "StubModel"
    )
    assert instructions in prompt
    saved = client.get(f"/api/claims/{claim_id}").json()
    assert saved["status"] == status
    queue = client.get("/api/claims").json()
    summary = next(row for row in queue if row["claim_id"] == claim_id)
    assert summary["decision_outcome"] == outcome
    assert summary["payout"] == amount
    assert saved["decision"] == {
        "outcome": outcome,
        "payout": amount,
        "reason": reason,
        "section": "Sections 5 and 10",
    }
    if amount == 210:
        assert saved["payment"]["amount"] == 210
    else:
        assert saved["payment"] is None


def test_model_name(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.delenv("MODEL_NAME", raising=False)
    default = main.model()
    assert default.model_name == "deepseek/deepseek-v4.1-flash-1017"
    assert default.reasoning_effort is None
    assert default.openai_api_base == main.OPENROUTER_BASE_URL
    monkeypatch.setenv("MODEL_NAME", "")
    assert main.model().model_name == default.model_name
    monkeypatch.setenv("MODEL_NAME", "openrouter/free")
    assert main.model().model_name == "openrouter/free"
    assert main.model().reasoning_effort is None
