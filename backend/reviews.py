"""Run a review in the background and retain its observable steps."""

import logging
import sqlite3
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from agent import main as agent
from backend import queue_state, settlement, store

router = APIRouter(prefix="/api/claims/{claim_id}")
queue_router = APIRouter(prefix="/api/queue-review")
logger = logging.getLogger(__name__)


class CappedReview(BaseModel):
    max_claims: Annotated[int, Field(strict=True, gt=0)]


def finish(db: sqlite3.Connection, claim_id: str, message: str) -> bool:
    store.event(db, claim_id, message)
    record = store.detail(db, claim_id)
    if record["decision"] is None:
        settlement.set_status(db, claim_id, "waiting")
        store.event(db, claim_id, "No decision saved. Ready to retry.")
    elif record["status"] == "in_progress":
        cents = db.execute(
            "SELECT cents FROM decisions WHERE claim_id=?", (claim_id,)
        ).fetchone()[0]
        settlement.pay(db, claim_id, cents, None)
    db.execute("DELETE FROM reviews WHERE claim_id=?", (claim_id,))
    queue_state.close_item(db, claim_id, str(store.claim_row(db, claim_id)["status"]))
    return record["decision"] is not None


def recover_interrupted():
    with store.database(write=True) as db:
        for row in db.execute("SELECT claim_id FROM reviews").fetchall():
            finish(db, row[0], "Review interrupted by backend restart.")
        db.execute(
            "UPDATE queue_review SET status='interrupted' WHERE status='running'"
        )


def review(claim_id: str, thread_id: str):
    def report(message: str):
        with store.database(write=True) as db:
            store.event(db, claim_id, message)

    try:
        agent.run(claim_id, thread_id, on_step=report)
        message = "Review finished."
    except Exception as exc:
        logger.warning("Review %s stopped (%s)", thread_id, type(exc).__name__)
        message = "Review failed. Check the model configuration and backend connection."
    with store.database(write=True) as db:
        finish(db, claim_id, message)


def begin(db: sqlite3.Connection, claim_id: str) -> str:
    thread_id = str(uuid4())
    db.execute("INSERT INTO reviews VALUES (?, ?)", (claim_id, thread_id))
    settlement.set_status(db, claim_id, "in_progress")
    store.event(db, claim_id, "Review started.")
    return thread_id


def queue_progress(db: sqlite3.Connection) -> dict | None:
    return queue_state.progress(db)


def queue_running(db: sqlite3.Connection) -> bool:
    progress = queue_progress(db)
    return progress is not None and progress["status"] == "running"


def review_queue(run_id: str):
    status = "interrupted"
    try:
        with store.database(write=True) as db:
            candidates = queue_state.eligible(db, run_id)
            claim_ids = [
                row["claim_id"] for row in candidates["waiting"][: candidates["target"]]
            ]
            queue_state.set_plan(db, run_id, claim_ids)
        for claim_id in claim_ids:
            with store.database(write=True) as db:
                queue_state.admit(db, run_id, claim_id)
                thread_id = begin(db, claim_id)
            review(claim_id, thread_id)
        status = "finished"
    finally:
        with store.database(write=True) as db:
            queue_state.complete(db, run_id, status, "Queue review finished.")


@queue_router.get("", operation_id="read_queue_review")
def read_queue_review() -> dict | None:
    """Read progress for the latest queue review."""
    with store.database() as db:
        return queue_progress(db)


@queue_router.post("", operation_id="start_queue_review", status_code=202)
def start_queue_review(request: Request) -> dict:
    """Start a background review of all waiting claims."""
    return start_queue(request, None)


@queue_router.post("/capped", operation_id="start_capped_queue_review", status_code=202)
def start_capped_review(trial: CappedReview, request: Request) -> dict:
    """Start a background review of up to the requested number of claims."""
    return start_queue(request, trial.max_claims)


def start_queue(request: Request, cap: int | None) -> dict:
    with store.database(write=True) as db:
        if store.has_active_reviews(db):
            raise HTTPException(409, "A review is already running.")
        run_id, target = queue_state.start(db, cap)
    request.app.state.workers.submit(review_queue, run_id)
    return {
        "run_id": run_id,
        "status": "running",
        "total": target,
        "attempted": 0,
        "needs_retry": 0,
        "items": [],
        "summary": None,
    }


@router.post("/run", operation_id="start_review", status_code=202)
def start_review(claim_id: str, request: Request) -> dict:
    """Start a background review of one waiting claim."""
    with store.database(write=True) as db:
        if store.claim_row(db, claim_id)["status"] != "waiting":
            raise HTTPException(409, "Only waiting claims can start a review.")
        if queue_running(db):
            raise HTTPException(409, "The queue is already being processed.")
        thread_id = begin(db, claim_id)
    request.app.state.workers.submit(review, claim_id, thread_id)
    return {"thread_id": thread_id}


@router.get("/activity", operation_id="read_activity")
def read_activity(claim_id: str) -> list[dict]:
    """Read the claim's activity in execution order."""
    with store.database() as db:
        store.claim_row(db, claim_id)
        rows = db.execute(
            "SELECT id, message, recorded_at FROM activity "
            "WHERE claim_id=? ORDER BY id",
            (claim_id,),
        )
        return [dict(row) for row in rows]
