"""Forward run starts to the agent service."""

from http import HTTPStatus

import httpx
from fastapi import HTTPException

from backend.agent_client import agent_url


def start(payload: dict) -> dict:
    try:
        response = httpx.post(f"{agent_url()}/runs", json=payload, timeout=3)
    except httpx.RequestError as exc:
        raise HTTPException(
            503, "The agent service is unavailable. Start it and try again."
        ) from exc
    if response.status_code in {HTTPStatus.CONFLICT, HTTPStatus.UNPROCESSABLE_ENTITY}:
        raise HTTPException(response.status_code, response.json()["detail"])
    if response.is_error:
        raise HTTPException(502, "The agent service could not start the run.")
    return response.json()
