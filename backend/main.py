"""The UnderCover backend."""

import os
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from starlette.concurrency import run_in_threadpool

from backend import (
    agent_api,
    auth,
    claim_work,
    configuration,
    configuration_api,
    copilot_api,
    dashboard,
    metrics,
    payout_api,
    references,
    reviews,
    round_api,
    runs,
    runtime_schedule,
    settlement,
    store,
    worker_client,
)
from backend.setup_db import prepare_database
from undercover_core.service_auth import AGENT_KEY_HEADER
from undercover_core.work_identity import (
    CLAIM_WORK_HEADER,
    EXECUTION_HEADER,
    WorkIdentity,
    identity,
)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if os.getenv("UNDERCOVER_SKIP_STARTUP_SETUP") != "1":
        await run_in_threadpool(prepare_database)
    with worker_client.connections():
        try:
            yield
        finally:
            await run_in_threadpool(store.close)


app = FastAPI(title="UnderCover", lifespan=lifespan)


@app.middleware("http")
async def worker_identity(request: Request, call_next):
    headers = request.headers
    position = identity.set(
        WorkIdentity(
            headers.get(EXECUTION_HEADER),
            headers.get(CLAIM_WORK_HEADER),
            AGENT_KEY_HEADER in headers,
        )
    )
    try:
        return await call_next(request)
    finally:
        identity.reset(position)


app.include_router(runtime_schedule.router)
app.include_router(auth.router)
app.include_router(copilot_api.router)
app.include_router(copilot_api.worker)
app.include_router(agent_api.router)
app.include_router(agent_api.tools)
app.include_router(round_api.router)
app.include_router(round_api.internal)
app.include_router(configuration_api.router)
app.include_router(settlement.router)
app.include_router(settlement.internal)
app.include_router(payout_api.router)
app.include_router(reviews.router)
app.include_router(reviews.agent_router)
app.include_router(runs.router)
app.include_router(runs.agent_router)
app.include_router(metrics.router)


@app.get("/api/health", operation_id="health")
def health() -> dict[str, str]:
    """Check that the backend is running."""
    return {"status": "ok"}


@app.get(
    "/api/claims",
    operation_id="list_claims",
    dependencies=[Depends(auth.handler_or_agent)],
)
def list_claims() -> list[dict]:
    """List the claims in queue order."""
    with store.database() as db:
        active = claim_work.active_ids(db)
        return [
            row | {"review_active": row["claim_id"] in active}
            for row in store.queue(db, include_summary=True)
        ]


@app.get(
    "/api/claims/{claim_id}",
    operation_id="read_claim",
    dependencies=[Depends(auth.handler_or_agent)],
)
def read_claim(claim_id: str) -> dict:
    """Read the claim, supporting evidence and policy terms."""
    with store.database() as db:
        return store.detail(db, claim_id) | {
            "returned_decisions": claim_work.history(db, claim_id)
        }


@app.get(
    "/api/policy-wording",
    operation_id="read_wording",
    dependencies=[Depends(auth.current_handler)],
)
def read_wording() -> str:
    """Read the full policy wording."""
    with store.database() as db:
        return references.get(db, "wording")["content"]


@app.get(
    "/api/instructions",
    operation_id="read_instructions",
    dependencies=[Depends(auth.handler_or_agent)],
)
def read_instructions() -> str:
    """Read the claim agent's instructions."""
    with store.database() as db:
        return configuration.for_run(db, None)["instructions"]


@app.get(
    "/api/handlers",
    operation_id="list_handlers",
    dependencies=[Depends(auth.current_handler)],
)
def list_handlers() -> list[dict]:
    """List the claims handlers."""
    with store.database() as db:
        return store.setting(db, "handlers")


app.include_router(dashboard.router)
