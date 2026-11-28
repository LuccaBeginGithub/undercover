from importlib import import_module

import pytest
from fastapi.testclient import TestClient

from agent.service import app as worker_app
from backend.main import app
from undercover_core.service_auth import AGENT_KEY_ENV, AGENT_KEY_HEADER, agent_headers

fixture = import_module("e2e.auth_server")


def dana_headers():
    return {
        "Authorization": "Bearer " + fixture.token("dana.whitfield@undercover.example")
    }


def test_agent_and_handler_route_matrix(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "matrix.db"))
    service_key, handler = agent_headers(), dana_headers()
    with TestClient(app, headers={}) as client:
        for method, path, expected in [
            ("POST", "/api/claims/CLM-1001/decision", 422),
            ("POST", "/api/claims/CLM-1001/payment", 422),
            ("POST", "/api/claims/CLM-1001/calculate-payout", 422),
            ("POST", "/api/agent/claims/CLM-1001/activity", 422),
            ("POST", "/api/agent/threads/thread/model-call", 200),
            ("PUT", "/api/agent/work-slices/work/calls/1", 422),
            ("POST", "/api/agent/runs", 422),
            ("POST", "/api/improver/round/accept", 422),
            ("GET", "/api/agent/configuration", 200),
        ]:
            assert client.request(method, path).status_code == 401, path
            assert client.request(method, path, headers=handler).status_code == 401
            assert (
                client.request(method, path, headers=service_key).status_code
                == expected
            )

        for path in ("/api/claims", "/api/claims/CLM-1001", "/api/instructions"):
            assert client.get(path).status_code == 401
            assert client.get(path, headers=handler).status_code == 200
            assert client.get(path, headers=service_key).status_code == 200
            assert (
                client.get(path, headers={AGENT_KEY_HEADER: "wrong"}).status_code == 401
            )

        assert client.get("/api/health").status_code == 200
        for method, path in [
            ("GET", "/api/claims/CLM-1001/activity"),
            ("GET", "/api/handlers"),
            ("GET", "/api/dispatches/latest"),
            ("GET", "/api/evaluations"),
            ("POST", "/api/dispatches"),
            ("POST", "/api/evaluations"),
            ("POST", "/api/claims/CLM-1001/run"),
            ("POST", "/api/claims/CLM-1001/sign-off"),
            ("POST", "/api/improvement"),
            ("POST", "/api/improvement/round/review"),
            ("PUT", "/api/settings"),
        ]:
            assert client.request(method, path, headers=service_key).status_code == 401
            mixed = service_key | handler
            assert client.request(method, path, headers=mixed).status_code == 401

        queued = client.post("/api/agent/claims/CLM-1001/review", headers=service_key)
        assert queued.status_code == 202
        resumed = client.post("/api/agent/claims/CLM-1001/review", headers=service_key)
        assert resumed.json() == queued.json()


def test_missing_agent_key_keeps_backend_available(tmp_path, monkeypatch):
    monkeypatch.delenv(AGENT_KEY_ENV)
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "no-key.db"))
    with TestClient(app, headers={}) as client:
        assert client.get("/api/health").status_code == 200
        assert client.get("/api/claims", headers=dana_headers()).status_code == 200
        assert client.get("/api/agent/configuration").status_code == 401
    with pytest.raises(RuntimeError, match=AGENT_KEY_ENV), TestClient(worker_app):
        pass


def test_worker_requires_agent_key_on_every_work_request(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "worker-auth.db"))
    with TestClient(worker_app, headers={}) as client:
        assert (
            client.post("/invocations", json={"operation": "health"}).status_code == 200
        )
        for payload in (
            {"operation": "work_run", "run_id": "r"},
            {"operation": "resume_claim", "claim_id": "CLM-1001"},
            {"operation": "work_round", "round_id": "r"},
            {"operation": "carry_round_on", "round_id": "r", "proposal_id": "p"},
        ):
            assert client.post("/invocations", json=payload).status_code == 401
            assert (
                client.post(
                    "/invocations",
                    json=payload,
                    headers={"Authorization": "Bearer wrong"},
                ).status_code
                == 401
            )


def test_requires_valid_handler(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "auth.db"))
    with TestClient(app, headers={}) as client:
        assert (
            client.post("/api/dispatches", json={"concurrency": 1}).status_code == 401
        )
        assert client.post("/api/evaluations", json={}).status_code == 401
        assert client.post("/api/claims/CLM-1001/sign-off").status_code == 401
        assert (
            client.get(
                "/api/session", headers={"Authorization": "Bearer bad"}
            ).status_code
            == 401
        )
        for email, expires, code in [
            ("dana.whitfield", -1, 401),
            ("unknown", 3600, 403),
            ("marcus.oyelaran", 3600, 200),
            ("priya.raman", 3600, 200),
        ]:
            headers = {
                "Authorization": "Bearer "
                + fixture.token(email + "@undercover.example", expires)
            }
            result = client.get("/api/session", headers=headers)
            assert result.status_code == code
            if code == 200:
                assert not result.json()["can_approve_over_limit"]
                assert (
                    client.post(
                        "/api/claims/CLM-1001/sign-off", headers=headers
                    ).status_code
                    == 403
                )


def test_recent_host_clock_skew_preserves_expiration_validation(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "clock.db"))
    with TestClient(app, headers={}) as client:
        for offset, expected in [(2, 200), (30, 401)]:
            token = fixture.token(
                "dana.whitfield@undercover.example", issued_offset=offset
            )
            result = client.get(
                "/api/session", headers={"Authorization": "Bearer " + token}
            )
            assert result.status_code == expected
