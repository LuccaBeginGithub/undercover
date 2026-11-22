import json
import sys

import httpx
import pytest

from agent import __main__ as cli


@pytest.mark.parametrize("recovering", [False, True])
def test_cli_starts_or_recovers_queue(monkeypatch, recovering):
    requests = []

    def backend(request):
        if request.url.path == "/api/agent/work":
            queue = {"run_id": "saved", "status": "running"} if recovering else None
            return httpx.Response(200, json={"claims": [], "queue": queue})
        requests.append((request.url.path, json.loads(request.content)))
        return httpx.Response(202, json={"run_id": "new"})

    def wake(url, *, timeout):
        requests.append((httpx.URL(url).path, None))
        return httpx.Response(202, json={"accepted": True})

    monkeypatch.setattr(sys, "argv", ["agent", "--max-claims", "5"])
    monkeypatch.setattr(
        cli,
        "backend",
        lambda: httpx.Client(
            base_url="http://testserver",
            transport=httpx.MockTransport(backend),
        ),
    )
    monkeypatch.setattr(cli.httpx, "post", wake)
    cli.main()
    assert requests == (
        [("/work", None)]
        if recovering
        else [("/api/queue-review/capped", {"max_claims": 5})]
    )
