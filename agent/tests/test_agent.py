import json

import pytest
from fastapi.testclient import TestClient
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.messages import AIMessage
from langchain_core.tracers.context import collect_runs

from agent import main, tracing
from backend import store
from backend.main import app
from backend.tests.claim_fixture import CalculatingModel
from undercover_core.service_auth import agent_headers
from undercover_core.tool_contracts import APP_TOOLS, CONTEXT_TOOLS


def test_tracing_is_optional_and_keeps_claim_and_run_identity(monkeypatch):
    monkeypatch.delenv("LANGFUSE_PUBLIC_KEY", raising=False)
    monkeypatch.delenv("LANGFUSE_SECRET_KEY", raising=False)
    untraced = tracing.claim_config("CLM-1005", "review-1", "dispatch-1")
    assert "callbacks" not in untraced
    assert untraced.get("configurable") == {"thread_id": "review-1"}

    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "test-tracing-public")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "test-tracing-secret")
    callback = BaseCallbackHandler()
    monkeypatch.setattr(tracing, "CallbackHandler", lambda: callback)
    traced = tracing.claim_config("CLM-1005", "review-1", "dispatch-1")
    assert traced.get("callbacks") == [callback]
    assert traced.get("metadata") == {
        "langfuse_session_id": "CLM-1005-review-1",
        "langfuse_tags": ["dispatch-1"],
    }
    assert tracing.claim_config("CLM-1006", "review-2").get("metadata") == {
        "langfuse_session_id": "CLM-1006-review-2",
    }


class StubModel(CalculatingModel):
    """Replay scripted tool calls without a provider."""

    def bind_tools(self, tools, **kwargs):
        assert {t.name for t in tools} == (set(APP_TOOLS) - {"pay_claim"}) | set(
            CONTEXT_TOOLS
        )
        return self


def call(name, args):
    return AIMessage(
        content="",
        tool_calls=[
            {
                "id": name,
                "name": name,
                "args": {"decision": args} if name == "record_decision" else args,
            }
        ],
    )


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
        db.exec_driver_sql(
            "INSERT INTO claims VALUES (?, ?, 'in_progress')",
            (claim_id, json.dumps(record)),
        )
        db.exec_driver_sql("INSERT INTO reviews VALUES (?, 'test-thread')", (claim_id,))
    client = TestClient(app, headers=agent_headers())
    monkeypatch.setattr(main, "backend", lambda: client)
    replies = [
        call("read_claim", {}),
        call("list_reference_sections", {}),
        call("read_sections", {"document": "wording", "numbers": [10]}),
        call("read_sections", {"document": "manual", "numbers": [6]}),
        call(
            "record_decision",
            {
                "outcome": outcome,
                "payout": amount,
                "reason": reason,
                "section": "Sections 5 and 10",
                "basis": {"manual_sections": [6], "calculation": reason},
            },
        ),
    ]
    if amount == 210:
        replies.insert(
            -1,
            call(
                "calculate_payout",
                {
                    "benefit": "baggage",
                    "lines": [{"description": "Bag", "amount": 400, "kind": "item"}],
                    "paid_by_others": 40,
                },
            ),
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
            == "Decision submitted."
        )
    assert "Requested model StubModel" in steps
    assert "Read policy POL-2001 (UnderCover Premium), documents and history." in steps
    assert any("How we work out your payment" in step for step in steps)
    assert any("Working out the payout" in step for step in steps)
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
    assert saved["decision"].pop("decided_at")
    calculation = saved["decision"].pop("calculation")
    assert (calculation is not None) == (outcome == "approve")
    assert saved["decision"] == {
        "outcome": outcome,
        "decision": outcome,
        "payout": amount,
        "reason": reason,
        "section": "Sections 5 and 10",
        "manual_version": "2026.2",
        "manual_sections": [6],
        "decided_by": "UnderCover Agent v1",
        "signed_off_by": None,
        "signed_off_at": None,
    }
    if outcome == "approve" and status == "decided":
        assert saved["payment"]["amount"] == 210
    else:
        assert saved["payment"] is None


def test_model_name(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("MODEL_NAME", "shell-model")
    monkeypatch.delenv("PYTHON_DOTENV_DISABLED")
    model_env = tmp_path / ".env"
    monkeypatch.setattr(main, "MODEL_ENV_PATH", model_env)
    assert main.model().model_name == "shell-model"
    monkeypatch.delenv("MODEL_NAME")
    default = main.model()
    assert default.model_name == "deepseek/deepseek-v4.1-flash-1017"
    assert default.reasoning_effort == "low"
    assert default.openai_api_base == main.OPENROUTER_BASE_URL
    model_env.write_text('MODEL_NAME="  "\n', encoding="utf-8")
    assert main.model().model_name == default.model_name
    monkeypatch.setenv("MODEL_NAME", "shell-model")
    model_env.write_text("MODEL_NAME=example/explicit:free\n", encoding="utf-8")
    assert main.model().model_name == "example/explicit:free"
    assert main.model().reasoning_effort is None
    for disallowed in ("openai/gpt-6-luna", "openrouter/free", "openrouter/auto"):
        model_env.write_text(f"MODEL_NAME={disallowed}\n", encoding="utf-8")
        with pytest.raises(ValueError, match="explicit non-GPT"):
            main.model()
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    assert main.model().model_name == default.model_name


@pytest.mark.parametrize(
    "case",
    [
        (
            9,
            3,
            "refer",
            0,
            "Third claim within 12 months.",
            "Refer to Special Investigations. The documented expenses would pay $140.",
        ),
        (
            7,
            5,
            "approve",
            150,
            "A gull took my hat. The tour operator saw it.",
            "The operator confirmed accidental loss. The $200 loss less $50 pays $150.",
        ),
        (
            10,
            3,
            "approve",
            140,
            "Two travelers had a 30-hour covered delay.",
            "The delay qualifies. Two travelers each receive two $35 allowances.",
        ),
    ],
)
def test_use_manual(tmp_path, monkeypatch, case):
    manual, wording, outcome, payout, story, reason = case
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "manual.db"))
    with TestClient(app, headers=agent_headers()) as client:
        monkeypatch.setattr(main, "backend", lambda: client)
        claim_id = "CLM-1001"
        with store.database(write=True) as db:
            db.exec_driver_sql(
                "UPDATE claims SET status='in_progress', evidence=json_set(evidence, "
                "'$.story', ?) WHERE id=?",
                (story, claim_id),
            )
        replies = [
            call("read_claim", {}),
            call("read_sections", {"document": "wording", "numbers": [wording]}),
            call("read_sections", {"document": "manual", "numbers": [manual]}),
            call(
                "record_decision",
                {
                    "outcome": outcome,
                    "payout": payout,
                    "reason": reason,
                    "section": f"Section {wording}",
                    "basis": {"manual_sections": [manual], "calculation": reason},
                },
            ),
        ]

        def log(message):
            with store.database(write=True) as db:
                store.event(db, claim_id, message)

        main.run(
            claim_id, "manual-thread", StubModel(messages=iter(replies)), on_step=log
        )
        decision = client.get(f"/api/claims/{claim_id}").json()["decision"]
        assert (decision["outcome"], decision["payout"]) == (outcome, payout)
        assert decision["manual_sections"] == [manual]
        with store.database() as db:
            activity = (
                db.exec_driver_sql(
                    "SELECT message FROM activity WHERE claim_id=?", (claim_id,)
                )
                .mappings()
                .all()
            )
        assert any(
            f"Read claims manual 2026.2, section {manual}:" in s["message"]
            for s in activity
        )
