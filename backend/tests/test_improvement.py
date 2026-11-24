import json
from importlib import import_module
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from openrouter.components import DecisionsResponse

from agent import improver, main, model_choice, service
from backend import judge, round_api, round_store, schema, store, version_scores
from backend.main import app

LAB = import_module("e2e.auth_server")
SCRIPT = import_module("e2e.pilot_server")
ROUND = "/api/improver/round-test"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "improvement.db"))
    with TestClient(app) as api:
        yield api


def open_round(client):
    result = client.post(ROUND + "/open", json={"handler_id": "HND-01"})
    assert result.status_code == 200
    return result.json()


def change():
    return {
        "model": model_choice.DEFAULT_MODEL,
        "reasoning_effort": "low",
        "instructions": "Check receipts against the applicable claim limits.",
        "reason": "Clearer instructions.",
    }


def test_settings_apply_to_future_decisions_and_audit(client):
    def decision(claim):
        return client.post(
            f"/api/claims/{claim}/decision",
            json={
                "outcome": "approve",
                "payout": 800,
                "section": "Section 3",
                "reason": "Covered.",
            },
        ).json()

    before = client.get("/api/settings").json()["values"]
    assert before["approval_limit_cents"] == 100000
    assert before["concurrency"] == 25
    assert open_round(client)["settings"] == before
    with store.database(write=True) as db:
        db.exec_driver_sql("UPDATE claims SET status='in_progress'")
    assert decision("CLM-1001")["status"] == "in_progress"
    updated = before | {"approval_limit_cents": 70000, "budget": 0.01}
    assert client.put("/api/settings", json=updated).status_code == 200
    assert (
        client.put("/api/settings", json=updated | {"concurrency": 26}).status_code
        == 422
    )
    assert client.get("/api/settings").json()["last_change"]["handler_id"] == "HND-01"
    assert client.get(ROUND + "/status").json()["settings"] == before
    assert (
        client.post("/api/claims/CLM-1001/payment", json={"amount": 800}).status_code
        == 200
    )
    assert decision("CLM-1002")["status"] == "waiting_for_sign_off"


def test_approval_routes_enforce_handler_permissions(client):
    actions = [
        ("POST", "/api/improvement", None),
        ("POST", "/api/improvement/round-test/stop", None),
        (
            "POST",
            "/api/improvement/round-test/review",
            {"approved": False, "reason": "Example"},
        ),
        ("PUT", "/api/settings", client.get("/api/settings").json()["values"]),
    ]
    for name in ("marcus.oyelaran", "priya.raman"):
        headers = {"Authorization": "Bearer " + LAB.token(name + "@undercover.example")}
        for method, path, payload in actions:
            assert (
                client.request(method, path, json=payload, headers=headers).status_code
                == 403
            )
            assert (
                client.request(
                    method, path, json=payload, headers={"Authorization": ""}
                ).status_code
                == 401
            )
    assert client.get("/api/improvement").json()["rounds"] == []


def test_budget_and_before_verdict_stop(client):
    open_round(client)
    assert client.post(ROUND + "/reserve-call").json()["model_calls"] == 1
    with store.database(write=True) as db:
        record = round_store.read(db, "round-test")
        record["model_calls"] = round_api.MODEL_CALL_LIMIT
        round_store.save(db, record)
    assert client.post(ROUND + "/reserve-call").status_code == 409
    assert (
        client.post(
            ROUND + "/check-budget", json={"version": 1, "dataset": "evaluation"}
        ).status_code
        == 200
    )
    assert client.post(ROUND + "/cost", json={"cost": "0.49"}).status_code == 200
    assert (
        client.post(
            ROUND + "/check-budget", json={"version": 1, "dataset": "evaluation"}
        ).status_code
        == 409
    )
    assert (
        client.post(ROUND + "/change", json=change() | {"model": "other"}).status_code
        == 422
    )
    proposed = client.post(ROUND + "/change", json=change()).json()
    assert "+Check receipts" in proposed["diff"]
    assert client.get("/api/configuration").json()["current"] == 1
    client.post("/api/improver/recover")
    assert client.get(ROUND + "/status").json()["status"] == "waiting_change"
    assert (
        client.post(
            ROUND + "/resolve",
            json={"approved": True, "reason": "", "handler_id": "HND-01"},
        ).json()["candidate"]
        == 2
    )
    assert client.get("/api/configuration").json()["current"] == 1
    assert client.post("/api/improvement/round-test/stop").status_code == 200
    assert client.post(ROUND + "/reserve-call").status_code == 409
    assert client.post(ROUND + "/verdict", json={"complete": True}).status_code == 409
    assert client.get("/api/configuration").json()["current"] == 1


def test_budget_stops_a_run_and_prevents_claim_start(client):
    open_round(client)
    assert (
        client.post(
            "/api/agent/runs",
            json={
                "run_id": "cutoff",
                "dataset": "held_out",
                "tiny": False,
                "concurrency": 1,
                "model": model_choice.DEFAULT_MODEL,
                "reasoning_effort": "low",
                "version": 1,
                "round_id": "round-test",
                "skip_claims": [],
            },
        ).status_code
        == 200
    )
    claim_id = client.get("/api/evaluations/cutoff").json()["items"][0]["claim_id"]
    assert client.post(ROUND + "/cost", json={"cost": "0.50"}).status_code == 200
    assert (
        client.post(
            f"/api/agent/claims/{claim_id}/work", json={"run_id": "cutoff"}
        ).json()
        is None
    )
    assert client.post("/api/agent/runs/cutoff/finish", json={"stopped": False}).json()[
        "stopped"
    ]
    assert client.get("/api/evaluations/cutoff").json()["status"] == "stopped"
    assert client.get(ROUND + "/results").json()["held_out_scores"] == {}


def test_round_proposal_resume_and_service_guard(client, connected_agent, monkeypatch):
    monkeypatch.setattr(improver, "model", SCRIPT.ImproverModel)
    monkeypatch.setattr(improver, "evaluate_version", lambda *_args, **_kw: True)

    def forward(path, data):
        response = agent.post(f"/improvement{path}", json=data)
        assert response.is_success, response.text
        return response.json()

    with connected_agent(client) as agent:
        monkeypatch.setattr(round_api, "forward", forward)
        round_id = client.post("/api/improvement").json()["id"]
        worker = service.app.state.worker
        worker.run_worker.submit(lambda: None).result(timeout=6)
        view = client.get("/api/improvement").json()["rounds"][0]
        assert view["status"] == "waiting_change"
        worker.running = "A dispatch"
        denied = agent.post(
            f"/improvement/{round_id}/review",
            json={
                "approved": True,
                "reason": "",
                "handler_id": "HND-01",
            },
        )
        assert denied.status_code == 409
        assert client.get("/api/improvement").json()["rounds"][0]["reviews"] == []
        worker.running = None
    with connected_agent(client) as agent:
        worker = service.app.state.worker
        assert (
            client.get("/api/improvement").json()["rounds"][0]["status"]
            == "waiting_change"
        )
        assert (
            client.post(
                f"/api/improvement/{round_id}/review",
                json={
                    "approved": False,
                    "reason": "Use a general rule.",
                },
            ).status_code
            == 200
        )
        worker.run_worker.submit(lambda: None).result(timeout=6)
        view = client.get("/api/improvement").json()["rounds"][0]
        assert view["proposal"]["args"]["reason"] == "Revised general rule."
        assert not view["reviews"][0]["approved"]
        assert view["reviews"][0]["handler_id"] == "HND-01"


def test_scores_and_promotion_rule(client):
    settings = client.get("/api/settings").json()["values"]
    old = {
        "accuracy": 0.7,
        "grade": 1.5,
        "cost_per_claim": 0.02,
        "seconds_per_claim": 10,
    }
    assert version_scores.verdict(old | {"accuracy": 0.85}, old, settings)[0] == "kept"
    assert (
        version_scores.verdict(old | {"cost_per_claim": 0.015}, old, settings)[0]
        == "kept"
    )
    assert (
        version_scores.verdict(
            old | {"accuracy": 0.85, "seconds_per_claim": 14}, old, settings
        )[0]
        == "rolled_back"
    )
    assert (
        version_scores.verdict(old | {"grade": None}, old, settings)[0] == "rolled_back"
    )
    assert (
        version_scores.verdict(old | {"accuracy": 0.8}, old, settings)[0]
        == "rolled_back"
    )
    assert version_scores.verdict(old, old, settings)[0] == "rolled_back"
    assert (
        version_scores.average([{"scores": old}, {"scores": old | {"grade": None}}])
        == old
    )


def test_judge_uses_highest_probability_and_preserves_cost(monkeypatch):
    def create(**kwargs):
        assert kwargs["timeout_ms"] == 10000
        assert kwargs["retries"] is None
        state = kwargs["state"]
        assert state["handler"]["reference"] == "Section 3"
        assert state["agent"]["section"] == "Section 3"
        return DecisionsResponse.model_validate(LAB.decisions())

    class FakeRouter:
        def __init__(self, **_kwargs):
            self.alpha = SimpleNamespace(decisions=SimpleNamespace(create=create))

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    monkeypatch.setenv("OPENROUTER_API_KEY", "stub")
    monkeypatch.setattr(judge, "OpenRouter", FakeRouter)
    example = {
        "outcome": "approve",
        "reason": "Evidence.",
        "section": "Section 3",
        "handler_outcome": "approve",
        "handler_reason": "Receipt.",
        "handler_reference": "Section 3",
    }
    graded, missing = judge.grade_batch(
        [example, example | {"outcome": None}], model_choice.DEFAULT_MODEL
    )
    assert graded == {
        "grade": 1.7,
        "letter": "C",
        "same_grounds": 0.7,
        "same_section": 0.3,
        "judge_cost": 0.00001,
    }
    assert missing["letter"] == "F"
    assert judge.grade_batch([example], "openrouter/free")[0]["grade"] is None


def test_model_override_wins_over_version(client, monkeypatch, tmp_path: Path):
    file = tmp_path / ".env"
    file.write_text("MODEL_NAME=example/override\n", encoding="utf-8")
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "0")
    monkeypatch.setenv("MODEL_NAME", "example/shell")
    monkeypatch.setenv("OPENROUTER_API_KEY", "stub")
    monkeypatch.setattr(main, "MODEL_ENV_PATH", file)
    assert improver.model().model_name == "example/override"
    assert improver.model().model_kwargs["parallel_tool_calls"] is False
    saved = client.get("/api/agent/configuration").json()
    assert "held_out" not in saved
    assert saved["model"] == model_choice.DEFAULT_MODEL
    assert main.model(saved["reasoning_effort"]).model_name == "example/override"
    with store.database() as db:
        label = db.execute(schema.answer_references.select().limit(1)).mappings().one()
    assert label["reason"]
    assert label["reference"]
    assert "handler_reason" not in json.dumps(client.get("/api/claims/CLM-1001").json())


def test_version_scores_exclude_small_independent_or_stopped_runs(client, monkeypatch):
    open_round(client)
    client.post(ROUND + "/change", json=change()).raise_for_status()
    client.post(
        ROUND + "/resolve",
        json={"approved": True, "reason": "", "handler_id": "HND-01"},
    ).raise_for_status()
    with store.database(write=True) as db:
        for run_id, version, round_id, dataset, tiny, status in [
            ("full", 1, "round-test", "held_out", 0, "finished"),
            ("tiny", 1, "round-test", "held_out", 1, "finished"),
            ("independent", 1, None, "held_out", 0, "finished"),
            ("stopped", 1, "round-test", "held_out", 0, "stopped"),
            ("evaluation", 1, "round-test", "evaluation", 0, "finished"),
            ("candidate", 2, "round-test", "held_out", 0, "finished"),
            ("candidate-again", 2, "round-test", "held_out", 0, "finished"),
            ("candidate-evaluation", 2, "round-test", "evaluation", 0, "finished"),
        ]:
            db.execute(
                schema.runs.insert().values(
                    id=run_id,
                    dataset=dataset,
                    tiny=tiny,
                    status=status,
                    concurrency=25,
                    model=model_choice.DEFAULT_MODEL,
                    reasoning_effort="low",
                    started_at="2026-11-24",
                )
            )
            db.execute(
                schema.run_versions.insert().values(
                    run_id=run_id,
                    version=version,
                    round_id=round_id,
                )
            )

    def scored(_db, row, *, include_items):
        assert include_items
        return {
            **row,
            "items": [{"secret": "held-out reason"}]
            if row["dataset"] == "held_out"
            else [],
            "scores": {
                "accuracy": 0.8 if row["id"].startswith("candidate") else 0.6,
                "grade": 1.5,
                "cost_per_claim": 0.01,
                "seconds_per_claim": 10,
            },
        }

    monkeypatch.setattr(version_scores.runs, "evaluation_result", scored)
    with store.database() as db:
        assert [row["id"] for row in version_scores.evaluations(db, 1, "held_out")] == [
            "full"
        ]
    response = client.get(ROUND + "/results")
    assert response.json()["held_out_scores"]["accuracy"] == 0.6
    assert "held-out reason" not in response.text
    result = client.post(ROUND + "/verdict", json={"complete": True}).json()
    assert result["verdict"] == "kept"
    assert client.post("/api/improvement/round-test/stop").status_code == 200
    assert client.get("/api/configuration").json()["current"] == 2


def test_judge_outage_leaves_decided_claim_ungraded(monkeypatch):
    def unavailable(_item):
        msg = "Judge went offline"
        raise judge.OpenRouterError(msg, httpx.Response(503, text=msg))

    monkeypatch.setenv("OPENROUTER_API_KEY", "offline-test")
    monkeypatch.setattr(judge, "grade", unavailable)
    assert judge.grade_one({"outcome": "approve"}) == judge.empty()
