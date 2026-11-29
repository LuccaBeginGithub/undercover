from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from backend import configuration, copilot_client, copilot_store, runs, schema, store
from backend.main import app
from e2e.auth_server import token
from undercover_core.copilot import COPILOT_ACTIONS, COPILOT_READS
from undercover_core.model_choice import DEFAULT_MODEL

BASE = "/api/copilot"


@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "copilot.db"))
    monkeypatch.setattr(copilot_client, "notify", lambda *_: True)
    with TestClient(app) as client:
        yield client


def junior():
    return {"Authorization": f"Bearer {token('marcus.oyelaran@undercover.example')}"}


def open_chat(api):
    response = api.post(BASE + "/conversations").raise_for_status().json()
    return BASE + "/conversations/" + response["id"]


def read(api, name, inputs, **kwargs):
    return api.post(BASE + "/read", json={"name": name, "inputs": inputs}, **kwargs)


def test_conversation_scope_serial_admission_and_recovery(api):
    path = open_chat(api)
    assert api.get(path, headers=junior()).status_code == 404
    assert api.get(BASE + "/conversations", headers=junior()).json() == []
    assert (
        api.post(
            path + "/turns", headers=junior(), json={"message": "Open"}
        ).status_code
        == 404
    )
    with ThreadPoolExecutor(2) as pool:
        futures = [
            pool.submit(api.post, path + "/turns", json={"message": "Find Maya"})
            for _ in range(2)
        ]
        replies = [future.result() for future in futures]
    assert sorted(reply.status_code for reply in replies) == [202, 409]
    identifier = path.rsplit("/", 1)[-1]
    busy = api.get(path).json()
    assert busy["title"] == "Find Maya"
    assert "generation" not in busy["turns"][0]
    with store.database(write=True) as db:
        [record] = copilot_store.ordered(db, identifier)
        copilot_store.save(db, record, working_since="2000-01-01T00:00:00+00:00")
    assert api.get(path).json()["turns"][0]["status"] == "stopped"
    next_turn = api.post(
        path + "/turns", json={"message": "Try again"}
    ).raise_for_status()
    with store.database(write=True) as db:
        record = copilot_store.get_turn(db, identifier, next_turn.json()["turn_id"])
        copilot_store.save(db, record, status="failed")
    assert (
        api.post(path + "/turns", json={"message": "Another lookup"}).status_code == 202
    )


def test_confirmation_stays_after_reload_and_is_owned(api):
    path = open_chat(api)
    saved = api.post(path + "/turns", json={"message": "Sign off CLM-1001"}).json()
    turn_id = saved["turn_id"]
    with store.database(write=True) as db:
        record = copilot_store.get_turn(db, saved["conversation_id"], turn_id)
        copilot_store.save(
            db,
            record,
            status="waiting",
            confirmation='{"id":"hold-a"}',
            working_since="2000-01-01T00:00:00+00:00",
        )
    assert api.get(path).json()["turns"][0]["confirmation"] == {"id": "hold-a"}
    assert api.post(path + "/turns", json={"message": "Find Maya"}).status_code == 409
    action = f"{path}/turns/{turn_id}/confirm"
    data = {"confirmation_id": "hold-a", "approved": False}
    assert api.post(action, json=data, headers=junior()).status_code == 404
    assert api.post(action, json=data).status_code == 202
    assert api.post(action, json=data).status_code == 409


def test_model_manifest_and_evaluation_boundary(api):
    assert set(COPILOT_READS) == {
        "list_claims",
        "get_claim",
        "get_claim_activity",
        "get_policy",
        "find_customer",
        "latest_dispatch",
        "read_dispatch",
        "list_evaluations",
        "read_evaluation",
        "get_settings",
    }
    assert set(COPILOT_ACTIONS) == {
        "start_dispatch",
        "start_evaluation",
        "send_back_claim",
        "sign_off_claim",
    }
    with store.database(write=True) as db:
        copy_id = runs.create(
            db,
            runs.RegisterRun(
                run_id="sample",
                dataset="held_out",
                tiny=True,
                concurrency=1,
                model=DEFAULT_MODEL,
                reasoning_effort="low",
                skip_claims=[],
                version=1,
                round_id=None,
            ),
        )[0]
        db.execute(
            schema.claims.update()
            .where(schema.claims.c.id == copy_id)
            .values(
                status="decided",
            )
        )
        db.execute(
            schema.decisions.insert().values(
                claim_id=copy_id,
                outcome="refer",
                cents=0,
                reason="Private evaluation claim decision.",
                section="Section 11",
            )
        )
    for name in ("get_claim", "get_claim_activity"):
        assert read(api, name, {"claim_id": copy_id}).status_code == 404
    assert read(api, "list_claims", {"referral_ids": [copy_id]}).json() == []
    assert read(api, "list_claims", {"referral_ids": []}).status_code == 422
    summary = (
        read(api, "read_evaluation", {"run_id": "sample"}, headers=junior())
        .raise_for_status()
        .json()
    )
    assert "scores" in summary
    assert {"items", "handler_outcome", "source_id", "handler_reason"}.isdisjoint(
        summary
    )
    assert read(api, "get_claim", {}).status_code == 422
    assert read(api, "start_improvement", {}).status_code == 404


def test_customer_search_matches_names_and_ids(api):
    result = (
        read(api, "find_customer", {"query": " mAYa  PaTEL "}, headers=junior())
        .raise_for_status()
        .json()
    )
    chosen = result["customer"]
    assert chosen["customer_id"] == "CUS-3001"
    assert "CLM-1001" in [row["claim_id"] for row in result["queue_claims"]]
    assert all("summary" not in row for row in result["queue_claims"])
    assert (
        read(api, "get_policy", {"policy_id": "pol-2001"}).json()["policy_id"]
        == "POL-2001"
    )
    with store.database(write=True) as db:
        directory = store.setting(db, "copilot_directory")
        directory["customers"].append(chosen | {"customer_id": "CUS-FIXTURE"})
        configuration.put_setting(db, "copilot_directory", directory)
    matches = read(api, "find_customer", {"query": "Maya Patel"}).json()["matches"]
    assert {x["customer_id"] for x in matches} == {"CUS-3001", "CUS-FIXTURE"}
