from contextlib import contextmanager
from importlib import import_module

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from jwt import PyJWKClient

from agent import main, service
from backend import agent_client, agent_service, auth
from undercover_core.service_auth import agent_headers, attach_agent_key


class FixtureAuth:
    def __init__(self, token):
        self.token = token

    def __call__(self, request):
        path = request.url.path
        if path.startswith(("/api/agent/", "/api/improver/")) or path.endswith(
            ("/decision", "/decision/with-references", "/payment", "/calculate-payout")
        ):
            attach_agent_key(request)
        else:
            request.headers.setdefault("Authorization", "Bearer " + self.token)
        return request


@pytest.fixture
def connected_agent(monkeypatch):
    @contextmanager
    def connect(client):
        def proxy(request):
            response = client.request(
                request.method,
                request.url.path,
                content=request.content,
                headers=request.headers,
            )
            return httpx.Response(response.status_code, content=response.content)

        monkeypatch.setattr(
            main,
            "backend",
            lambda: httpx.Client(
                base_url="http://testserver",
                transport=httpx.MockTransport(proxy),
                event_hooks={"request": [attach_agent_key]},
            ),
        )
        with (
            TestClient(service.app, headers=agent_headers()) as agent,
            monkeypatch.context() as patch,
        ):
            patch.setattr(agent_client, "notify", agent.post)

            def start(payload):
                response = agent.post("/runs", json=payload)
                if response.is_error:
                    raise HTTPException(response.status_code, response.json()["detail"])
                return response.json()

            patch.setattr(agent_service, "start", start)
            worker = service.app.state.worker
            worker.run_worker.submit(lambda: None).result(timeout=5)
            try:
                yield agent
            finally:
                worker.run_worker.submit(lambda: None).result(timeout=15)
                worker.claim_workers.shutdown()

    return connect


@pytest.fixture(autouse=True)
def offline_notifications(monkeypatch):
    monkeypatch.setattr(agent_client, "notify", lambda _path: None)


@pytest.fixture(autouse=True)
def local_auth(monkeypatch):

    fixture = import_module("e2e.auth_server")
    keys = PyJWKClient(fixture.ISSUER)
    monkeypatch.setattr(keys, "fetch_data", fixture.jwks)
    monkeypatch.setattr(auth, "signing_keys", lambda: (fixture.ISSUER, keys))
    initialize = TestClient.__init__

    def signed_client(self, *args, **kwargs):
        initialize(self, *args, **kwargs)
        if "headers" not in kwargs:
            self.auth = FixtureAuth(fixture.token("dana.whitfield@undercover.example"))

    monkeypatch.setattr(TestClient, "__init__", signed_client)
