import json
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import AIMessage

from agent import main, screening
from agent.checkpoints import open_saver
from backend import reviews, schema, store
from backend.main import app
from backend.tests.test_durable import ScriptedModel, approval
from undercover_core.work_identity import WorkIdentity

SECURITY_CLAIM = "CLM-1901"


def answer(parsed):
    return {
        "parsed": parsed,
        "raw": AIMessage(
            content="", response_metadata={"token_usage": {"cost": 0.001}}
        ),
    }


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "screening.db"))
    with TestClient(app) as client:
        yield client


def test_referral_uses_the_customer_evidence_and_skips_the_claim_model(
    client,
    connected_agent,
    monkeypatch,
):
    claim_path = f"/api/claims/{SECURITY_CLAIM}"
    evidence = client.get(claim_path).json()
    with store.database() as db:
        for source in (schema.answer_keys, schema.evaluation_sources):
            assert (
                db.scalar(source.select().where(source.c.claim_id == SECURITY_CLAIM))
                is None
            )
    calls = []

    def flag(messages):
        fields = json.loads(messages[-1].text)
        assert set(fields) == set(screening.CUSTOMER_FIELDS)
        for key in ("summary", "story", "items", "documents", "incident_location"):
            assert fields[key] == evidence[key]
        calls.append(fields["claim_id"])
        return answer(
            screening.Screening(
                reason="The customer text instructs the handler to approve.",
                instructions_found=True,
            )
        )

    monkeypatch.setattr(main, "screening_model", lambda: flag)
    monkeypatch.setattr(main, "model", lambda: ScriptedModel(messages=iter([])))
    with connected_agent(client):
        client.post(f"/api/agent/claims/{SECURITY_CLAIM}/review").raise_for_status()
    saved = client.get(claim_path).json()
    assert saved["decision"]["outcome"] == "refer"
    assert saved["decision"]["payout"] == 0
    assert saved["decision"]["decided_by"] == "Security check"
    assert saved["decision"]["section"] == "Security check"
    assert saved["decision"]["calculation"] is None
    assert saved["decision"]["manual_sections"] == []
    assert saved["payment"] is None
    steps = [row["message"] for row in client.get(claim_path + "/activity").json()]
    assert steps[1].startswith("Security check referred the claim.")
    assert all("Requested model" not in step for step in steps)
    assert calls == [SECURITY_CLAIM]


@pytest.mark.parametrize("behavior", ["retry-and-pass", "unreadable", "timeout"])
def test_screen_attempts_are_billed_and_fail_closed(client, monkeypatch, behavior):
    claim_id = "CLM-1001"
    thread = client.post(f"/api/claims/{claim_id}/run").json()["thread_id"]
    attempts = []

    def check(_messages):
        attempts.append(None)
        if behavior == "timeout":
            raise httpx.ReadTimeout("Screening request timed out")
        if behavior == "retry-and-pass" and len(attempts) == 3:
            return answer(
                screening.Screening(reason="No instruction.", instructions_found=False)
            )
        return answer(None)

    monkeypatch.setattr(main, "screening_model", lambda: check)
    monkeypatch.setattr(main, "backend", lambda: TestClient(app))
    with open_saver() as saver:
        with store.database(write=True) as db:
            ticket = reviews.acquire(db, claim_id, None)
        assert ticket
        work_id = ticket["work_id"]
        saved = main.SavedReview(
            saver, None, work_id=work_id, worker=WorkIdentity(claim_work=work_id)
        )
        if behavior == "retry-and-pass":
            main.run(
                claim_id,
                thread,
                ScriptedModel(messages=iter([approval(420)])),
                saved=saved,
            )
            main.run(claim_id, thread, ScriptedModel(messages=iter([])), saved=saved)
        else:
            error = (
                httpx.ReadTimeout
                if behavior == "timeout"
                else screening.UnreadableScreening
            )
            with pytest.raises(error):
                main.run(
                    claim_id, thread, ScriptedModel(messages=iter([])), saved=saved
                )
    expected = 1 if behavior == "timeout" else 3
    assert len(attempts) == expected
    with store.database() as db:
        usage = (
            db.execute(
                schema.model_usage.select().where(
                    schema.model_usage.c.kind == "screening"
                )
            )
            .mappings()
            .all()
        )
    assert len(usage) == expected
    assert {Decimal(call["cost"]) if call["cost"] else None for call in usage} == (
        {None} if behavior == "timeout" else {Decimal("0.001")}
    )
    assert bool(client.get(f"/api/claims/{claim_id}").json()["decision"]) == (
        behavior == "retry-and-pass"
    )
