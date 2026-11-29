"""Accept bounded Copilot work on a private FastAPI service."""

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from secrets import compare_digest
from threading import BoundedSemaphore, Event, Thread
from typing import Literal

import httpx
from fastapi import FastAPI, HTTPException, Request
from langchain_core.exceptions import ModelError
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from agent import checkpoints, copilot_graph, copilot_transport
from agent.copilot_client import TurnContext, signed_client
from agent.copilot_memory import HandlerMemory
from undercover_core.copilot import WorkerTurn
from undercover_core.mcp_client import ToolRefusal, backend_value

logger = logging.getLogger(__name__)
MAX_TURNS = 4


class Health(BaseModel):
    operation: Literal["health"]


class Copilot:
    def __init__(self, resources: checkpoints.Resources):
        self.resources = resources
        self.executor = ThreadPoolExecutor(max_workers=MAX_TURNS)
        self.slots = BoundedSemaphore(MAX_TURNS)
        self.memory = (
            HandlerMemory(resources.memory, resources.memory_transaction)
            if resources.memory is not None
            else None
        )

    def submit(self, work: WorkerTurn, authorization: str) -> None:
        if not self.slots.acquire(blocking=False):
            raise HTTPException(409, "Copilot is busy. Try again shortly.")
        client = signed_client(authorization)
        try:
            handler = backend_value(client.get("/api/session"))
            if handler["handler_id"] != work.handler_id:
                raise HTTPException(
                    403, "The signed-in handler does not own this turn."
                )
            turn = TurnContext(work, handler, client, self.memory)
            record = turn.callback("accept", {}, "POST")
            self.executor.submit(self.run, turn, record)
        except BaseException:
            client.close()
            self.slots.release()
            raise

    def run(self, turn: TurnContext, record: dict) -> None:
        try:
            copilot_graph.execute(turn, record, self.resources.saver())
        except Exception as exc:
            logger.warning(
                "Copilot turn %s failed (%s).", turn.work.turn_id, type(exc).__name__
            )
            error = (
                "Copilot's model service is temporarily unavailable. Try again shortly."
                if isinstance(exc, ModelError) and exc.is_retryable
                else "Copilot could not finish. Send a new message."
            )
            try:
                turn.callback(
                    "finish",
                    {"answer": None, "report": None, "error": error},
                )
            except (httpx.HTTPError, ToolRefusal):
                logger.warning("Could not report Copilot turn %s.", turn.work.turn_id)
        finally:
            turn.client.close()
            self.slots.release()


@asynccontextmanager
async def lifespan(app: FastAPI):
    memory_enabled = os.getenv("UNDERCOVER_COPILOT_MEMORY_ENABLED", "").lower() in (
        "1",
        "true",
        "yes",
    )
    with (
        checkpoints.resources(with_memory=memory_enabled) as resources,
        copilot_transport.connections(),
    ):
        worker = Copilot(resources)
        stop = Event()
        extractor = (
            Thread(target=worker.memory.work, args=(stop,)) if worker.memory else None
        )
        if extractor:
            extractor.start()
        app.state.copilot = worker
        try:
            yield
        finally:
            await run_in_threadpool(worker.executor.shutdown)
            stop.set()
            if extractor:
                await run_in_threadpool(extractor.join)


app = FastAPI(title="UnderCover Copilot", lifespan=lifespan)


@app.get("/health", operation_id="copilot_health")
def health() -> dict:
    """Report Copilot service readiness."""
    return {"healthy": True}


@app.post("/invocations", operation_id="invoke_copilot")
def invoke(work: Health | WorkerTurn, request: Request) -> dict:
    """Accept a saved Copilot turn or report readiness."""
    if isinstance(work, Health):
        return health()
    authorize(request)
    try:
        request.app.state.copilot.submit(work, request.headers["Authorization"])
    except ToolRefusal as error:
        raise HTTPException(int(error.code), error.reason) from error
    return {"accepted": True, "id": work.turn_id}


def authorize(request: Request) -> None:
    expected = os.getenv("UNDERCOVER_COPILOT_KEY", "")
    supplied = request.headers.get("X-Copilot-Key", "")
    local = request.client and request.client.host in {"127.0.0.1", "::1"}
    if (expected and not compare_digest(expected.encode(), supplied.encode())) or (
        not expected and not local
    ):
        raise HTTPException(401, "Copilot transport credentials are required.")
    if not request.headers.get("Authorization", "").startswith("Bearer "):
        raise HTTPException(401, "A handler session is required.")
