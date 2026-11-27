"""Authenticate calls made by UnderCover services."""

import os
from secrets import compare_digest

import httpx
from fastapi import HTTPException, Request

AGENT_KEY_ENV = "UNDERCOVER_API_KEY"
AGENT_KEY_HEADER = "X-API-Key"


def agent_key() -> str:
    return os.getenv(AGENT_KEY_ENV, "").strip()


def agent_headers() -> dict[str, str]:
    key = agent_key()
    return {AGENT_KEY_HEADER: key} if key else {}


def attach_agent_key(request: httpx.Request) -> None:
    request.headers.update(agent_headers())


def require_agent(request: Request) -> None:
    expected = agent_key()
    supplied = request.headers.getlist(AGENT_KEY_HEADER)
    if (
        not expected
        or len(supplied) != 1
        or not compare_digest(supplied[0].encode(), expected.encode())
    ):
        raise HTTPException(401, "A valid agent API key is required.")
