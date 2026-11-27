import json
from decimal import Decimal
from importlib import import_module
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Connection, event

from agent import improver, main, service
from agent.improver_client import ImproverClient
from backend import (
    evaluation_costs,
    evaluations,
    judge,
    regrade,
    round_api,
    round_store,
    runs,
    schema,
    store,
    version_scores,
)
from backend.main import app
from backend.tests.claim_fixture import stage_payout
from undercover_core import model_choice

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
        stage_payout(claim, 800)
        return client.post(
            f"/api/claims/{claim}/decision",
            json={
                "outcome": "approve",
                "payout": 800,
                "section": "Section 3",
                "reason": "Covered.",
                "manual_sections": [6],
                "decided_by": "UnderCover Agent v1",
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
        == 403
    )
    held = client.post("/api/agent/claims/CLM-1001/payment-hold").json()
    assert held["status"] == "waiting_for_sign_off"
    assert (
        client.post("/api/claims/CLM-1001/sign-off").json()["payment"]["amount"] == 800
    )
    assert decision("CLM-1002")["status"] == "waiting_for_sign_off"


def test_approval_routes_enforce_handler_permissions(client):
    actions = [
        ("POST", "/api/improvement", None),
        ("POST", "/api/improvement/round-test/stop", None),
        ("POST", "/api/improvement/round-test/resume", None),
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


def test_workspace_reads_require_a_handler_and_show_the_open_round(client):
    for section in ("overview", "history", "recipes"):
        assert (
            client.get(
                f"/api/improvement/{section}", headers={"Authorization": ""}
            ).status_code
            == 401
        )
    overview = "/api/improvement/overview"
    history = "/api/improvement/history"
    assert client.get(overview).json()["round"] is None
    assert client.get(overview).json()["current"]["id"] == 1
    assert client.get("/api/improvement/recipes").json()["current"] == 1
    open_round(client)
    client.post(ROUND + "/change", json=change()).raise_for_status()
    active = client.get(overview).json()["round"]
    assert active["status"] == "waiting_change"
    assert active["proposal"]["args"]["instructions"] == change()["instructions"]
    assert client.get(history).json()["rounds"] == []
    client.post("/api/improvement/round-test/stop").raise_for_status()
    assert client.get(overview).json()["round"] is None
    saved = client.get(history).json()["rounds"][0]
    assert saved["status"] == "stopped"
    assert saved["candidate"] is None


def test_workspace_batches_saved_scores_and_round_costs(client):
    open_round(client)
    client.post(
        "/api/agent/runs",
        json={
            "run_id": "full-held-out",
            "dataset": "held_out",
            "tiny": False,
            "concurrency": 1,
            "model": model_choice.DEFAULT_MODEL,
            "reasoning_effort": "low",
            "version": 1,
            "skip_claims": [],
            "round_id": "round-test",
        },
    ).raise_for_status()
    path = "/api/evaluations/full-held-out"
    claims = client.get(path).json()["items"]
    with store.database(write=True) as db:
        runs.finish(db, "full-held-out", "finished")
        db.execute(
            schema.grades.insert().values(
                claim_id=claims[0]["claim_id"], value=json.dumps(judge.empty(cost=0.01))
            )
        )
        db.execute(
            schema.regrades.insert().values(
                run_id="full-held-out",
                value=json.dumps(
                    {
                        "model": judge.DEFAULT_MODEL,
                        "cost": "0.03",
                        "complete": True,
                        "grades": {item["claim_id"]: {"grade": 2} for item in claims},
                    }
                ),
            )
        )
    original = client.get(path).json()["scores"]
    client.post("/api/improvement/round-test/stop").raise_for_status()
    statements: list[str] = []

    def count(_conn, _cursor, statement, *_args):
        if statement.strip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(Connection, "before_cursor_execute", count)
    try:
        value = client.get("/api/improvement/history").raise_for_status().json()
        count_with_one_round = len(statements)
        assert value["versions"][0]["held_out"] == {
            key: original[key] for key in ("accuracy", "grade")
        }
        assert original["grade"] == 2
        assert value["rounds"][0]["cost"] == 0.01

        for index in range(3):
            url = f"/api/improver/round-{index}"
            client.post(url + "/open", json={"handler_id": "HND-01"}).raise_for_status()
            client.post(url + "/change", json=change()).raise_for_status()
            client.post(
                url + "/resolve",
                json={"approved": True, "reason": "", "handler_id": "HND-01"},
            ).raise_for_status()
            client.post(f"/api/improvement/round-{index}/stop").raise_for_status()
        statements.clear()
        value = client.get("/api/improvement/history").raise_for_status().json()
        assert len(value["versions"]) == len(value["rounds"]) == 4
        assert len(statements) == count_with_one_round <= 9
    finally:
        event.remove(Connection, "before_cursor_execute", count)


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
    items = client.get("/api/evaluations/cutoff").json()["items"]
    first, claim_id = (item["claim_id"] for item in items[:2])
    ticket = client.post(
        f"/api/agent/claims/{first}/work", json={"run_id": "cutoff"}
    ).json()
    client.put(
        f"/api/agent/work-slices/{ticket['work_id']}/calls/1",
        json={
            "input_tokens": 200,
            "output_tokens": 10,
            "total_tokens": 210,
            "cost": "0.20",
        },
    ).raise_for_status()
    with store.database(write=True) as db:
        db.execute(
            schema.grades.insert().values(
                claim_id=first, value=json.dumps(judge.empty(cost=0.09))
            )
        )
    client.post(ROUND + "/cost", json={"cost": "0.21"}).raise_for_status()
    assert client.get(ROUND + "/status").json()["cost"] == 0.50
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
    with store.database(write=True) as db:
        assert evaluation_costs.high_costs(db) == {}
        db.execute(
            schema.runs.update()
            .where(schema.runs.c.id == "cutoff")
            .values(status="finished")
        )
        assert evaluation_costs.high_costs(db) == {
            model_choice.DEFAULT_MODEL: Decimal("0.29") / 25
        }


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
        worker.running = "An improvement round"
        for dataset in ("queue", "held_out"):
            response = agent.post(
                "/runs", json={"dataset": dataset, "concurrency": 1, "tiny": False}
            )
            assert response.status_code == 409
            assert "An improvement round" in response.json()["detail"]
        worker.running = None
        with monkeypatch.context() as patch:
            patch.setattr(worker, "execute", lambda *_args, **_kwargs: True)
            assert (
                agent.post(
                    "/runs", json={"dataset": "queue", "concurrency": 1, "tiny": False}
                ).status_code
                == 202
            )
            worker.run_worker.submit(lambda: None).result(timeout=6)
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
        client.post(f"/api/improvement/{round_id}/stop").raise_for_status()
        store.initialize(reset=True)
        fresh = client.post("/api/improvement")
        assert fresh.status_code == 202
        assert fresh.json()["id"] != round_id
        worker.run_worker.submit(lambda: None).result(timeout=6)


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
    baseline = [{"scores": old, "judge_models": ["example/previous-judge"]}]
    candidate = [
        {"scores": old | {"accuracy": 0.85}, "judge_models": [judge.DEFAULT_MODEL]}
    ]
    assert version_scores.compare(candidate, baseline, settings) == (
        "rolled_back",
        "Held-out scores used different explanation judges.",
    )
    assert (
        version_scores.average([{"scores": old}, {"scores": old | {"grade": None}}])
        == old
    )


def test_judge_uses_highest_probability_and_preserves_cost(monkeypatch):
    def post(url, *, headers, timeout, **kwargs):
        payload = kwargs["json"]
        assert url.endswith("/api/v1/chat/completions")
        assert headers["Authorization"] == "Bearer stub"
        assert timeout == 10
        assert payload["model"] == "example/judge"
        assert payload["response_format"]["type"] == "json_schema"
        assert payload["response_format"]["json_schema"]["strict"] is True
        state = json.loads(payload["messages"][1]["content"])
        assert state["handler"]["reference"] == "Section 3"
        assert state["agent"]["section"] == "Section 3"
        return httpx.Response(
            200, json=LAB.chat_completion(payload), request=httpx.Request("POST", url)
        )

    monkeypatch.setenv("OPENROUTER_API_KEY", "stub")
    monkeypatch.setenv("UNDERCOVER_JUDGE_MODEL", "example/judge")
    monkeypatch.setattr(judge.httpx, "post", post)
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
        "grade": pytest.approx(1.8),
        "letter": "C",
        "same_grounds": 0.7,
        "same_section": 0.3,
        "judge_cost": 0.00001,
        "judge_model": "example/judge",
    }
    assert missing["letter"] == "F"
    assert judge.grade_batch([example], "openrouter/free")[0]["grade"] is None


def test_malformed_judge_reply_keeps_usage_cost():
    response = LAB.chat_completion({"model": judge.DEFAULT_MODEL})
    content = response["choices"][0]["message"]
    assessment = json.loads(content["content"])
    assessment["grade_probabilities"]["A"] = 1
    content["content"] = json.dumps(assessment)
    assert judge.read_response(response, judge.DEFAULT_MODEL) == judge.empty(
        cost=0.00001
    )


def test_regrade_resumes_missing_items_and_preserves_original_grade(
    client, monkeypatch
):
    run_id = "saved-evaluation"
    client.post(
        "/api/agent/runs",
        json={
            "run_id": run_id,
            "dataset": "held_out",
            "tiny": True,
            "concurrency": 1,
            "model": model_choice.DEFAULT_MODEL,
            "reasoning_effort": "low",
            "version": 1,
            "skip_claims": [],
            "round_id": None,
        },
    ).raise_for_status()
    path = f"/api/evaluations/{run_id}"
    claim_id = client.get(path).json()["items"][0]["claim_id"]
    original = judge.empty(cost=0.01) | {"grade": 1, "letter": "C"}
    previous = {
        "model": "example/pilot-judge",
        "cost": "0.003",
        "complete": True,
        "grades": {claim_id: {"grade": 3}},
    }
    with store.database(write=True) as db:
        runs.finish(db, run_id, "finished")
        db.execute(
            schema.regrades.insert().values(run_id=run_id, value=json.dumps(previous))
        )
        db.execute(
            schema.grades.insert().values(claim_id=claim_id, value=json.dumps(original))
        )

    calls = []
    assessed = judge.empty(cost=0.001) | {
        "grade": 2,
        "letter": "B",
        "judge_model": judge.DEFAULT_MODEL,
    }

    def grade_batch(items, _model):
        calls.append([item["claim_id"] for item in items])
        return [
            judge.empty(cost=0.002)
            if len(calls) == 1 and item["claim_id"] == claim_id
            else assessed
            for item in items
        ]

    monkeypatch.setattr(judge, "grade_batch", grade_batch)
    assert not regrade.regrade(run_id)["complete"]
    assert client.get(path).json()["scores"]["grade"] == 1
    assert regrade.regrade(run_id)["complete"]
    result = client.get(path).json()
    assert result["scores"]["grade"] == 2
    assert result["judge_models"] == [judge.DEFAULT_MODEL]
    assert result["regrade_cost"] == pytest.approx(0.010)
    assert result["judge_cost"] == pytest.approx(0.020)
    assert regrade.regrade(run_id)["complete"]
    assert len(calls) == 2
    assert calls[1] == [claim_id]
    with store.database() as db:
        raw = db.scalar(schema.grades.select().with_only_columns(schema.grades.c.value))
        assert evaluations.regrade_records(db, run_id)[previous["model"]] == previous
    assert raw is not None
    assert json.loads(raw) == original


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
    assert client.get("/api/improvement/overview").json()["current"]["id"] == 2
    record = client.get("/api/improvement/history").json()["rounds"][0]
    assert record["verdict"] == "kept"
    assert record["before"]["accuracy"] == 0.6
    assert record["after"]["accuracy"] == 0.8


def test_judge_outage_leaves_decided_claim_ungraded(monkeypatch):
    def unavailable(_item, _model):
        raise httpx.ReadTimeout("Judge did not respond in time.")

    monkeypatch.setenv("OPENROUTER_API_KEY", "offline-test")
    monkeypatch.setattr(judge, "grade", unavailable)
    assert judge.grade_one({"outcome": "approve"}, judge.DEFAULT_MODEL) == judge.empty()


def test_start_timeout_tells_the_handler_to_check_the_round(client, monkeypatch):
    def delayed(*_args, **_kwargs):
        msg = "Response timed out"
        raise httpx.ReadTimeout(msg)

    monkeypatch.setattr(round_api.httpx, "post", delayed)
    result = client.post("/api/improvement")
    assert result.status_code == 504
    assert "Check the round" in result.json()["detail"]


def test_budget_preflight_retries_a_transport_timeout():
    calls = []

    def slow_first(request):
        calls.append(request.url.path)
        if len(calls) == 1:
            msg = "Budget preflight timed out"
            raise httpx.ReadTimeout(msg, request=request)
        return httpx.Response(200, json={"estimate": 0.05})

    with httpx.Client(
        base_url="http://improver", transport=httpx.MockTransport(slow_first)
    ) as client:
        assert ImproverClient(client, "round-test").allowed(
            "check-budget",
            {"version": 1, "dataset": "evaluation"},
        )
    assert calls == [ROUND + "/check-budget"] * 2


def test_retries_saved_candidate_tool_call_without_reapproval(
    client, connected_agent, monkeypatch
):
    monkeypatch.setattr(improver, "model", SCRIPT.ImproverModel)
    attempts = []

    def execute(_api, _worker, version, *, baseline):
        attempts.append((version, baseline))
        if baseline:
            return True
        if attempts.count((version, False)) == 1:
            msg = "evaluation preflight timed out"
            raise httpx.ReadTimeout(msg)
        return False

    def forward(path, data):
        response = agent.post(f"/improvement{path}", json=data)
        response.raise_for_status()
        return response.json()

    monkeypatch.setattr(improver, "evaluate_version", execute)
    with connected_agent(client) as agent:
        monkeypatch.setattr(round_api, "forward", forward)
        round_id = client.post("/api/improvement").raise_for_status().json()["id"]
        worker = service.app.state.worker
        worker.run_worker.submit(lambda: None).result(timeout=6)
        client.post(
            f"/api/improvement/{round_id}/review",
            json={"approved": True, "reason": ""},
        ).raise_for_status()
        worker.run_worker.submit(lambda: None).result(timeout=6)
        record = client.get("/api/improvement").json()["rounds"][0]
        assert record["status"] == "stopped"
        assert record["verdict"] is None
        assert improver.can_resume_evaluation(worker.saver(), round_id)

    with connected_agent(client) as agent:
        response = client.post(f"/api/improvement/{round_id}/resume")
        assert response.status_code == 202, response.text
        worker = service.app.state.worker
        worker.run_worker.submit(lambda: None).result(timeout=6)
        record = client.get("/api/improvement").json()["rounds"][0]
        assert record["id"] == round_id
        assert record["candidate"] == 2
        assert len(record["reviews"]) == 1
        assert record["recoveries"][0]["handler_id"] == "HND-01"
        assert record["verdict"] == "rolled_back"
        assert record["status"] == "waiting_recipe"
        assert attempts == [(1, True), (2, False), (2, False)]
        assert (
            agent.post(
                f"/improvement/{round_id}/resume", json={"handler_id": "HND-01"}
            ).status_code
            == 409
        )
