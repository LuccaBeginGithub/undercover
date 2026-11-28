"""Accept dispatches, evaluations and individual claim resumes."""

from contextlib import asynccontextmanager
from http import HTTPStatus
from secrets import compare_digest
from threading import Thread

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from agent.checkpoints import resources
from agent.main import extract_memory
from agent.memory import CustomerMemory
from agent.worker import Worker
from undercover_core.invocations import (
    ClaimInvocation,
    Health,
    Invocation,
    ReviewInvocation,
    RoundInvocation,
    RunInvocation,
)
from undercover_core.service_auth import AGENT_KEY_ENV, agent_key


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
        try:
            yield
        finally:
            await run_in_threadpool(worker.close)
            if extractor:
                await run_in_threadpool(extractor.join)


app = FastAPI(title="UnderCover Agent", lifespan=lifespan)


def ready_worker(request: Request) -> Worker:
    worker = getattr(request.app.state, "worker", None)
    if worker is None or worker.stop.is_set():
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
        worker.wake_claim(
            task.claim_id, handler_answer=task.operation == "resume_claim"
        )
        return task.claim_id
    if isinstance(task, RunInvocation):
        worker.submit_registered(task.run_id)
        return task.run_id
    if isinstance(task, ReviewInvocation):
        worker.submit_round(task.round_id, task.operation, task.proposal_id)
    else:
        worker.submit_round(task.round_id, task.operation)
    return task.round_id
