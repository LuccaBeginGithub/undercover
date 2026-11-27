"""Wake the agent service after durable work is committed."""

import logging
import os

import httpx

from undercover_core.service_auth import agent_headers

logger = logging.getLogger(__name__)
DEFAULT_AGENT_URL = "http://127.0.0.1:8002"


def agent_url() -> str:
    return os.getenv("UNDERCOVER_AGENT", DEFAULT_AGENT_URL).rstrip("/")


def post(path: str, payload: dict | None = None, *, timeout: int) -> httpx.Response:
    return httpx.post(
        f"{agent_url()}{path}", json=payload, headers=agent_headers(), timeout=timeout
    )


def notify(path: str) -> None:
    try:
        response = post(path, timeout=2)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.warning("Agent notification %s failed (%s).", path, type(exc).__name__)
