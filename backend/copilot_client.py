"""Hand an admitted turn to the private Copilot service."""

import os

import httpx

from undercover_core.copilot import WorkerTurn


def notify(work: WorkerTurn, authorization: str) -> bool:
    url = os.getenv("UNDERCOVER_COPILOT", "http://127.0.0.1:8081").rstrip("/")
    headers = {"Authorization": authorization}
    if key := os.getenv("UNDERCOVER_COPILOT_KEY"):
        headers["X-Copilot-Key"] = key
    try:
        response = httpx.post(
            url + "/invocations",
            json=work.model_dump(),
            headers=headers,
            timeout=httpx.Timeout(8, connect=2),
        )
    except (httpx.ConnectError, httpx.ConnectTimeout):
        return False
    except httpx.RequestError:
        return True
    return response.is_success or response.is_server_error
