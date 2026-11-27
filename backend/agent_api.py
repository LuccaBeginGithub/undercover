"""Describe only the operations available to the claim agent's tools."""

from functools import cache

from fastapi import APIRouter, Depends
from fastapi.openapi.utils import get_openapi
from fastapi.routing import APIRoute

from backend import payout_api, references, settlement, store
from backend.auth import handler_or_agent
from undercover_core.service_auth import require_agent

router = APIRouter(prefix="/api/agent")
tools = APIRouter(
    prefix="/api/agent/claims/{claim_id}", dependencies=[Depends(require_agent)]
)
OPERATIONS = {
    "get_claim",
    "get_policy",
    "get_claim_history",
    "search_documents",
    "read_section",
    "calculate_payout",
    "record_decision",
    "pay_claim",
}


@tools.get("", operation_id="get_claim")
def get_claim(claim_id: str) -> dict:
    """Read the evidence submitted for the assigned claim."""
    with store.database() as db:
        return store.detail(db, claim_id)


@tools.get("/policy", operation_id="get_policy")
def get_policy(claim_id: str) -> dict:
    """Read the policy and plan attached to the assigned claim."""
    with store.database() as db:
        claim = store.detail(db, claim_id)
    return {"policy": claim["policy"], "plan": claim["plan"]}


@tools.get("/history", operation_id="get_claim_history")
def get_claim_history(claim_id: str) -> list[dict]:
    """Read the customer history for the assigned claim."""
    with store.database() as db:
        return store.detail(db, claim_id)["customer"]["previous_claims"]


@cache
def tool_document() -> dict:
    routes = [
        route
        for group in (tools, references.router, payout_api.router, settlement.router)
        for route in group.routes
        if isinstance(route, APIRoute) and route.operation_id in OPERATIONS
    ]
    return get_openapi(title="UnderCover claim tools", version="1.0.0", routes=routes)


@router.get(
    "/openapi.json",
    operation_id="read_claim_tool_schema",
    dependencies=[Depends(handler_or_agent)],
)
def read_agent_openapi() -> dict:
    """Read the OpenAPI contract for the claim agent's eight tools."""
    return tool_document()
