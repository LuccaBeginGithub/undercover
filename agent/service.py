"""Accept dispatches, evaluations and individual claim resumes."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool

from agent.checkpoints import saver_factory
from agent.worker import Worker
from backend.runs import RunStart


@asynccontextmanager
async def lifespan(app: FastAPI):
    with saver_factory() as create_saver:
        worker = Worker(create_saver)
        app.state.worker = worker
        worker.run_worker.submit(worker.recover_on_startup)
        try:
            yield
        finally:
            await run_in_threadpool(worker.close)


app = FastAPI(title="UnderCover Agent", lifespan=lifespan)


@app.get("/health", operation_id="agent_health")
def health() -> dict:
    """Check that the agent service is running."""
    return {"status": "ok"}


@app.post("/runs", operation_id="start_swarm_run", status_code=202)
def start_run(spec: RunStart, request: Request) -> dict:
    """Accept a dispatch or evaluation for background execution."""
    return {"id": request.app.state.worker.start(spec)}


@app.post("/claims/{claim_id}/resume", operation_id="wake_claim", status_code=202)
def wake_claim(claim_id: str, request: Request) -> dict:
    """Schedule a claim's saved thread for starting or resuming."""
    request.app.state.worker.wake_claim(claim_id)
    return {"accepted": True}
