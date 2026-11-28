import json
from threading import Event

import httpx
import pytest
from fastapi.testclient import TestClient

from agent import main, service
from backend import runs, runtime_schedule, store, worker_client
from backend.main import app
from backend.tests.conftest import SEND
from undercover_core.service_auth import agent_key

INVOCATIONS = "/invocations"
WORK = {"operation": "work_run", "run_id": "demo-run"}


def test_private_worker_contract(tmp_path, monkeypatch, connected_agent):
    monkeypatch.setenv("UNDERCOVER_DB", str(tmp_path / "runtime-http.db"))
    executing, release = Event(), Event()

    def paused(*_args, **_kwargs):
        executing.set()
        assert release.wait(5)
        raise RuntimeError("stub failed")

    monkeypatch.setattr(main, "run", paused)
    with TestClient(app) as client, connected_agent(client) as worker:
        assert worker.post(INVOCATIONS, json={"operation": "health"}).json() == {
            "healthy": True
        }
        assert worker.get("/ping").json() == {"healthy": True, "busy": False}
        assert worker.post(INVOCATIONS, json=WORK).status_code == 401
        assert (
            worker.post(
                INVOCATIONS, json=WORK, headers={"Authorization": "Bearer wrong"}
            ).status_code
            == 401
        )
        headers = {"Authorization": f"Bearer {agent_key()}"}
        for invalid in (
            {"operation": "invalid"},
            {"operation": "work_run"},
            WORK | {"run_id": 2},
        ):
            assert (
                worker.post(INVOCATIONS, json=invalid, headers=headers).status_code
                == 400
            )
        with store.database(write=True) as db:
            db.exec_driver_sql(
                "UPDATE claims SET status='decided' WHERE id<>'CLM-1001'"
            )
        with store.database(write=True) as db:
            runs.create(
                db,
                runs.RegisterRun(
                    run_id="demo-run",
                    dataset="queue",
                    tiny=False,
                    concurrency=1,
                    model="test",
                    reasoning_effort="low",
                    round_id=None,
                    version=None,
                    skip_claims=[],
                ),
            )
            runtime_schedule.reserve(db, "demo-run", "dispatch", "work_run", "HND-01")
        response = worker.post(INVOCATIONS, json=WORK, headers=headers)
        assert response.json() == {"accepted": True, "id": "demo-run"}
        try:
            assert executing.wait(5)
            assert worker.get("/ping").json() == {"healthy": True, "busy": True}
            assert (
                "refused" in worker.post(INVOCATIONS, json=WORK, headers=headers).json()
            )
        finally:
            release.set()
        service.app.state.worker.run_worker.submit(lambda: None).result(timeout=10)
        assert worker.get("/ping").json() == {"healthy": True, "busy": False}


@pytest.mark.parametrize(
    ("result", "expected", "definite"),
    [
        (httpx.Response(200, json={"accepted": True, "id": "demo-run"}), None, None),
        (httpx.Response(200, json={"refused": "A dispatch is running."}), 409, True),
        (httpx.ConnectError("offline"), 503, True),
        (httpx.Response(401, json={"detail": "Invalid key."}), 502, True),
        (httpx.ReadTimeout("reply expired"), 504, False),
        (httpx.Response(200, content=b'{"accepted":'), 504, False),
        (httpx.Response(200, json={"accepted": True, "id": "other"}), 504, False),
    ],
)
def test_delivery_result(monkeypatch, result, expected, definite):
    requests = []

    def receive(request):
        requests.append(
            (
                request.url.path,
                request.headers["Authorization"],
                json.loads(request.content),
            )
        )
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(
        worker_client,
        "http_client",
        lambda: httpx.Client(transport=httpx.MockTransport(receive)),
    )
    monkeypatch.setattr(worker_client, "send", SEND)
    with worker_client.connections():
        if expected is None:
            worker_client.send(WORK, "demo-run")
        else:
            with pytest.raises(worker_client.DeliveryError) as error:
                worker_client.send(WORK, "demo-run")
            assert (error.value.status, error.value.definite) == (expected, definite)
    assert requests == [(INVOCATIONS, f"Bearer {agent_key()}", WORK)]
