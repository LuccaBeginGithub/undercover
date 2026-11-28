from contextlib import contextmanager
from threading import Event
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage

from agent import checkpoints, copilot_graph, copilot_service
from backend import copilot_client
from backend.main import app
from backend.tests.test_copilot_records import open_chat
from e2e.auth_server import token

KEY = "copilot-test-transport-only"
EMAIL = "dana.whitfield@undercover.example"


class Model(GenericFakeChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


def call(name, **inputs):
    return AIMessage(
        content="",
        tool_calls=[
            {"name": name, "id": str(uuid4()), "args": inputs},
        ],
        response_metadata={"token_usage": {"cost": 0.001}},
    )


@pytest.fixture
def connected_copilot(tmp_path, monkeypatch):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "worker.db"))
    monkeypatch.setenv("UNDERCOVER_COPILOT_KEY", KEY)
    captures = []
    with TestClient(app) as backend:

        def signed(authorization):
            def proxy(request):
                captures.append(
                    (
                        request.url.path,
                        request.headers.get("Authorization"),
                        request.headers.get("X-API-Key"),
                    )
                )
                reply = backend.request(
                    request.method,
                    request.url.path,
                    content=request.content,
                    headers=request.headers,
                )
                return httpx.Response(reply.status_code, content=reply.content)

            return httpx.Client(
                base_url="http://testserver",
                headers={"Authorization": authorization},
                transport=httpx.MockTransport(proxy),
            )

        monkeypatch.setattr(copilot_service, "signed_client", signed)

        @contextmanager
        def worker():
            with (
                TestClient(
                    copilot_service.app, headers={"X-Copilot-Key": KEY}
                ) as service,
                monkeypatch.context() as patch,
            ):
                patch.setattr(
                    copilot_client,
                    "notify",
                    lambda work, auth: (
                        service.post(
                            "/invocations",
                            json=work.model_dump(),
                            headers={"Authorization": auth},
                        ).is_success
                    ),
                )
                yield service

        yield backend, worker, captures


def test_signed_model_loop_and_card_persistence(connected_copilot, monkeypatch, caplog):
    backend, worker, captures = connected_copilot
    marker = token(EMAIL)
    auth = {"Authorization": "Bearer " + marker}
    observed = Event()

    def answers():
        yield call("get_claim", claim_id="CLM-1001")
        observed.set()
        yield call("get_claim", claim_id="unknown")
        yield AIMessage(content="Read the claim and checked the queue.")

    monkeypatch.setattr(copilot_graph, "model", lambda _name: Model(messages=answers()))
    path = open_chat(backend)
    with worker() as service:
        assert service.post("/invocations", json={"operation": "health"}).json() == {
            "healthy": True
        }
        result = backend.post(
            path + "/turns", headers=auth, json={"message": "Find CLM-1001"}
        )
        assert result.status_code == 202
        assert observed.wait(8)
    [turn] = backend.get(path).json()["turns"]
    assert turn["status"] == "done"
    assert turn["calls"] == 3
    assert turn["cost"] == 0.002
    assert [step["status"] for step in turn["steps"]] == ["done", "refused"]
    assert "Claim not found" in turn["steps"][1]["reason"]
    assert captures[0][0] == "/api/session"
    assert all(
        value == auth["Authorization"] and key is None for _, value, key in captures
    )
    with checkpoints.open_saver() as saver:
        assert marker not in repr(list(saver.list(None)))
    assert marker not in repr(turn)
    assert marker not in caplog.text


def test_worker_declines_expired_and_mismatched_identity(
    connected_copilot, monkeypatch
):
    _backend, worker, captures = connected_copilot
    monkeypatch.setattr(
        copilot_graph, "model", lambda *_: pytest.fail("Model must not run")
    )
    payload = {
        "operation": "turn",
        "conversation_id": "c",
        "turn_id": "t",
        "handler_id": "HND-01",
        "generation": "new",
    }
    with worker() as service:
        expired = "Bearer " + token(EMAIL, expires=-1)
        junior = "Bearer " + token("marcus.oyelaran@undercover.example")
        assert (
            service.post(
                "/invocations", json=payload, headers={"Authorization": expired}
            ).status_code
            == 401
        )
        assert (
            service.post(
                "/invocations", json=payload, headers={"Authorization": junior}
            ).status_code
            == 403
        )
        assert (
            service.post(
                "/invocations",
                json=payload,
                headers={"Authorization": junior, "X-Copilot-Key": "wrong"},
            ).status_code
            == 401
        )
    assert [url for url, _, _ in captures] == ["/api/session", "/api/session"]


def test_model_limit_and_restart_history(connected_copilot, monkeypatch):
    backend, worker, _captures = connected_copilot
    path = open_chat(backend)
    monkeypatch.setattr(
        copilot_graph,
        "model",
        lambda _: Model(
            messages=(call("list_claims") for _ in range(copilot_graph.MAX_CALLS)),
        ),
    )
    with worker():
        backend.post(
            path + "/turns", json={"message": "Read the queue"}
        ).raise_for_status()
    [first] = backend.get(path).json()["turns"]
    assert first["status"] == "done"
    assert first["calls"] == 25

    class Continuation(Model):
        def _generate(self, messages, *args, **kwargs):
            assert messages[-3].text == "Read the queue"
            assert messages[-2].text == first["answer"]
            return super()._generate(messages, *args, **kwargs)

    monkeypatch.setattr(
        copilot_graph,
        "model",
        lambda _: Continuation(
            messages=iter([AIMessage(content="Continued.")]),
        ),
    )
    with worker():
        backend.post(
            path + "/turns", json={"message": "What did I ask?"}
        ).raise_for_status()
    assert backend.get(path).json()["turns"][1]["answer"] == "Continued."
