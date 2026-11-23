import sys

import httpx
import pytest

from agent import __main__ as cli


@pytest.mark.parametrize("status", ["waiting", "in_progress"])
def test_cli_starts_or_resumes_named_claim(monkeypatch, status):
    requests = []

    def handle(request):
        requests.append((request.method, request.url.path))
        if request.method == "GET":
            return httpx.Response(
                200, json={"status": status, "evaluation_copy": False}
            )
        return httpx.Response(202, json={"accepted": True})

    def client():
        return httpx.Client(
            base_url="http://test", transport=httpx.MockTransport(handle)
        )

    def notify(url, *, timeout):
        with client() as api:
            return api.post(url)

    monkeypatch.setattr(cli, "backend", client)
    monkeypatch.setattr(cli.httpx, "post", notify)
    monkeypatch.setattr(sys, "argv", ["agent", "CLM-1001"])
    cli.main()
    assert requests == [
        ("GET", "/api/claims/CLM-1001"),
        (
            "POST",
            "/api/claims/CLM-1001/run"
            if status == "waiting"
            else "/claims/CLM-1001/resume",
        ),
    ]
