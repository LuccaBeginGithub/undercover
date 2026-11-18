"""Run a review in the background and retain its observable steps."""

import logging
import sqlite3
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request

from agent import main as agent
from backend import settlement, store

router = APIRouter(prefix="/api/claims/{claim_id}")
logger = logging.getLogger(__name__)


def finish(db: sqlite3.Connection, claim_id: str, message: str):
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


def recover_interrupted():
    with store.database(write=True) as db:
        for row in db.execute("SELECT claim_id FROM reviews").fetchall():
            finish(db, row[0], "Review interrupted by backend restart.")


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


@router.post("/run", operation_id="start_review", status_code=202)
def start_review(claim_id: str, request: Request) -> dict:
    """Start a background review of one waiting claim."""
    thread_id = str(uuid4())
    with store.database(write=True) as db:
        if store.claim_row(db, claim_id)["status"] != "waiting":
            raise HTTPException(409, "Only waiting claims can start a review.")
        db.execute("INSERT INTO reviews VALUES (?, ?)", (claim_id, thread_id))
        settlement.set_status(db, claim_id, "in_progress")
        store.event(db, claim_id, "Review started.")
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
