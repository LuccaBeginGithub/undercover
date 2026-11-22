"""HTTP entry point for durable claim and queue work."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool

from agent.checkpoints import open_saver
from agent.worker import Worker


@asynccontextmanager
async def lifespan(app: FastAPI):
    with open_saver() as saver:
        worker = Worker(saver)
        app.state.worker = worker
        worker.queue_worker.submit(worker.recover_on_startup)
        try:
            yield
        finally:
            await run_in_threadpool(worker.close)


app = FastAPI(title="UnderCover Agent", lifespan=lifespan)


@app.get("/health", operation_id="agent_health")
def health() -> dict:
    """Check that the agent service is running."""
    return {"status": "ok"}


@app.post("/work", operation_id="wake_agent", status_code=202)
def wake(request: Request) -> dict:
    """Schedule the saved reviews and queue run for execution."""
    request.app.state.worker.wake()
    return {"accepted": True}


@app.post("/claims/{claim_id}/resume", operation_id="wake_claim", status_code=202)
def wake_claim(claim_id: str, request: Request) -> dict:
    """Schedule a claim's saved thread for starting or resuming."""
    request.app.state.worker.wake_claim(claim_id)
    return {"accepted": True}
