"""Notify the worker after a task is saved and classify its acknowledgment."""

import logging
import os
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass

import httpx
from fastapi import HTTPException

from undercover_core.service_auth import agent_key

logger = logging.getLogger(__name__)


@dataclass
class AgentConnection:
    client: httpx.Client | None = None


connection = AgentConnection()


def http_client() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(10, connect=3))


def agent_url() -> str:
    return os.getenv("UNDERCOVER_AGENT", "http://127.0.0.1:8002").rstrip("/")


@contextmanager
def connections():
    with http_client() as selected:
        connection.client = selected
        try:
            yield
        finally:
            connection.client = None


@dataclass
class DeliveryError(Exception):
    status: int
    reason: str
    definite: bool

    def http_error(self) -> HTTPException:
        return HTTPException(self.status, self.reason)


def send(payload: dict, expected_id: str) -> None:
    context = nullcontext(connection.client) if connection.client else http_client()
    try:
        with context as client:
            response = client.post(
                agent_url() + "/invocations",
                json=payload,
                headers={"Authorization": "Bearer " + agent_key()},
            )
    except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
        raise DeliveryError(
            503, "The agent service is unavailable. Start it and try again.", True
        ) from exc
    except httpx.RequestError as exc:
        raise uncertain() from exc
    verify(response, expected_id)


def uncertain() -> DeliveryError:
    return DeliveryError(
        504,
        "The agent did not confirm the action. Reload to see if it went through.",
        False,
    )


def verify(response: httpx.Response, expected_id: str) -> None:
    try:
        body = response.json()
    except ValueError as exc:
        raise uncertain() from exc
    if not isinstance(body, dict):
        raise uncertain()
    if (
        response.is_success
        and body.get("accepted") is True
        and body.get("id") == expected_id
    ):
        return
    if isinstance(body.get("refused"), str) and body["refused"]:
        raise DeliveryError(409, body["refused"], True)
    if response.is_error and isinstance(body.get("detail"), str):
        raise DeliveryError(502, body["detail"], True)
    raise uncertain()


def claim_notice(claim_id: str, operation: str = "resume_claim") -> None:
    try:
        send({"operation": operation, "claim_id": claim_id}, claim_id)
    except DeliveryError as exc:
        logger.warning("Agent notification for %s failed (%s).", claim_id, exc.status)
