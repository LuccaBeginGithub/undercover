"""Accept dispatches, evaluations and individual claim resumes."""

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from starlette.concurrency import run_in_threadpool

from agent.checkpoints import saver_factory
from agent.worker import Worker
from backend.round_api import Actor, Resolve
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


@app.post("/improvement", operation_id="start_improver_service", status_code=202)
def start_improvement(actor: Actor, request: Request) -> dict:
    """Accept an improvement round when the service is available."""
    return {"id": request.app.state.worker.improvement(actor.handler_id)}


@app.post("/improvement/{round_id}/review", operation_id="resolve_improver_service")
def review_improvement(round_id: str, action: Resolve, request: Request) -> dict:
    """Accept a handler's decision and resume the saved round."""
    return {
        "id": request.app.state.worker.improvement(
            action.handler_id, round_id, action.model_dump(exclude={"handler_id"})
        )
    }


@app.post(
    "/improvement/{round_id}/resume",
    operation_id="resume_improver_service",
    status_code=202,
)
def resume_improvement(round_id: str, actor: Actor, request: Request) -> dict:
    """Retry a saved evaluation tool call under the worker's normal lock."""
    return {
        "id": request.app.state.worker.resume_improvement(round_id, actor.handler_id)
    }
