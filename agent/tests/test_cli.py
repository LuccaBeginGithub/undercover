import sys

import httpx

from agent import __main__ as cli
from undercover_core.service_auth import (
    AGENT_KEY_ENV,
    AGENT_KEY_HEADER,
    attach_agent_key,
)


def test_cli_loads_agent_key_before_sending_review_request(monkeypatch):
    requests = []

    def handle(request):
        requests.append(
            (request.method, request.url.path, request.headers.get(AGENT_KEY_HEADER))
        )
        return httpx.Response(202, json={"accepted": True})

    client = httpx.Client(
        base_url="http://test",
        transport=httpx.MockTransport(handle),
        event_hooks={"request": [attach_agent_key]},
    )
    monkeypatch.delenv(AGENT_KEY_ENV)
    monkeypatch.setattr(
        cli, "load_dotenv", lambda: monkeypatch.setenv(AGENT_KEY_ENV, "loaded")
    )
    monkeypatch.setattr(cli, "backend", lambda: client)
    monkeypatch.setattr(sys, "argv", ["agent", "CLM-1001"])
    cli.main()
    assert requests == [("POST", "/api/agent/claims/CLM-1001/review", "loaded")]
