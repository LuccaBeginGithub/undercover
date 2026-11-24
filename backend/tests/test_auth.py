from importlib import import_module

from fastapi.testclient import TestClient

from backend.main import app

fixture = import_module("e2e.auth_server")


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
