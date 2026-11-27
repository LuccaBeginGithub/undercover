"""Accept dispatches, evaluations and individual claim resumes."""

from contextlib import asynccontextmanager
from http import HTTPStatus
from secrets import compare_digest
from threading import Thread

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from agent.checkpoints import resources
from agent.main import extract_memory
from agent.memory import CustomerMemory
from agent.worker import Worker
from undercover_core.contracts import Actor, Resolve, RunStart
from undercover_core.invocations import (
    ClaimInvocation,
    Health,
    Invocation,
    ReviewInvocation,
    RoundInvocation,
    RunInvocation,
)
from undercover_core.service_auth import AGENT_KEY_ENV, agent_key, require_agent


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not agent_key():
        raise RuntimeError(f"{AGENT_KEY_ENV} is required to start the agent service.")
    with resources() as selected:
        memory = (
            CustomerMemory(selected.memory, extract_memory, selected.memory_transaction)
            if selected.memory is not None
            else None
        )
        worker = Worker(selected.saver, memory)
        extractor = Thread(target=memory.work, args=(worker.stop,)) if memory else None
        if extractor:
            extractor.start()
        app.state.worker = worker
        worker.run_worker.submit(worker.recover_on_startup)
        try:
            yield
        finally:
            await run_in_threadpool(worker.close)
            if extractor:
                await run_in_threadpool(extractor.join)


app = FastAPI(title="UnderCover Agent", lifespan=lifespan)
work = APIRouter(dependencies=[Depends(require_agent)])


@app.get("/health", operation_id="agent_health")
def health() -> dict:
    """Check that the agent service is running."""
    return {"status": "ok"}


def ready_worker(request: Request) -> Worker:
    worker = getattr(request.app.state, "worker", None)
    if worker is None or not worker.ready.is_set():
        raise HTTPException(503, "The agent service is starting.")
    return worker


@app.exception_handler(RequestValidationError)
async def invalid_invocation(request: Request, error: RequestValidationError):
    if request.url.path == "/invocations":
        return JSONResponse({"detail": "Invalid agent operation or inputs."}, 400)
    return await request_validation_exception_handler(request, error)


@app.get("/ping", operation_id="agent_ping")
def ping(request: Request) -> dict:
    """Report worker readiness and whether any work is active."""
    return {"healthy": True, "busy": ready_worker(request).busy()}


@app.post("/invocations", operation_id="invoke_agent")
def invoke(task: Invocation, request: Request) -> dict:
    """Accept a saved work assignment or report worker readiness."""
    if isinstance(task, Health):
        ready_worker(request)
        return {"healthy": True}
    key = agent_key()
    if not key or not compare_digest(
        request.headers.get("Authorization", "").encode(), f"Bearer {key}".encode()
    ):
        raise HTTPException(401, "A valid agent service credential is required.")
    worker = ready_worker(request)
    try:
        identifier = admit(worker, task)
    except HTTPException as exc:
        if exc.status_code == HTTPStatus.CONFLICT:
            return {"refused": exc.detail}
        raise
    return {"accepted": True, "id": identifier}


def admit(
    worker: Worker,
    task: ClaimInvocation | RunInvocation | ReviewInvocation | RoundInvocation,
) -> str:
    if isinstance(task, ClaimInvocation):
        if task.operation == "resume_claim":
            worker.resume_claim(task.claim_id)
        else:
            worker.wake_claim(task.claim_id)
        return task.claim_id
    if isinstance(task, RunInvocation):
        worker.submit_registered(task.run_id)
        return task.run_id
    if isinstance(task, ReviewInvocation):
        worker.submit_round(task.round_id, task.proposal_id)
    else:
        worker.submit_round(task.round_id, recover=task.operation == "recover_round")
    return task.round_id


@work.post("/runs", operation_id="start_swarm_run", status_code=202)
def start_run(spec: RunStart, request: Request) -> dict:
    """Accept a dispatch or evaluation for background execution."""
    return {"id": request.app.state.worker.start(spec)}


@work.post("/claims/{claim_id}/resume", operation_id="wake_claim", status_code=202)
def wake_claim(claim_id: str, request: Request) -> dict:
    """Schedule a claim's saved thread for starting or resuming."""
    request.app.state.worker.wake_claim(claim_id)
    return {"accepted": True}


@work.post(
    "/claims/{claim_id}/handler-resume", operation_id="resume_claim", status_code=202
)
def resume_claim(claim_id: str, request: Request) -> dict:
    """Resume a claim with its saved handler answer."""
    request.app.state.worker.resume_claim(claim_id)
    return {"accepted": True}


@work.post("/improvement", operation_id="start_improver_service", status_code=202)
def start_improvement(actor: Actor, request: Request) -> dict:
    """Accept an improvement round when the service is available."""
    return {"id": request.app.state.worker.improvement(actor.handler_id)}


@work.post("/improvement/{round_id}/review", operation_id="resolve_improver_service")
def review_improvement(round_id: str, action: Resolve, request: Request) -> dict:
    """Accept a handler's decision and resume the saved round."""
    return {
        "id": request.app.state.worker.improvement(
            action.handler_id, round_id, action.model_dump(exclude={"handler_id"})
        )
    }


@work.post(
    "/improvement/{round_id}/resume",
    operation_id="resume_improver_service",
    status_code=202,
)
def resume_improvement(round_id: str, actor: Actor, request: Request) -> dict:
    """Retry a saved evaluation tool call under the worker's normal lock."""
    return {
        "id": request.app.state.worker.resume_improvement(round_id, actor.handler_id)
    }


app.include_router(work)
