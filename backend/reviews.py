"""Reserve reviews and expose the durable work assigned to the agent."""

from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, select, text

from backend import agent_client, queue_state, schema, settlement, store

router = APIRouter(prefix="/api/claims/{claim_id}")
queue_router = APIRouter(prefix="/api/queue-review")
run_router = APIRouter(prefix="/runs/{run_id}")
agent_router = APIRouter(prefix="/api/agent")
FAILURE_LIMIT = 2
MODEL_CALL_LIMIT = 30


class CappedReview(BaseModel):
    max_claims: Annotated[int, Field(strict=True, gt=0)]


class QueuePlan(BaseModel):
    claim_ids: list[str]


class QueueWork(BaseModel):
    claim_id: str


class FinishReview(BaseModel):
    thread_id: str
    failed: bool


class Activity(BaseModel):
    message: Annotated[str, Field(min_length=1, max_length=1000)]


class FinishQueue(BaseModel):
    interrupted: bool


def undecided(db: Connection, claim_id: str) -> None:
    count = db.execute(
        text("""INSERT INTO review_failures VALUES (:claim_id, 1)
        ON CONFLICT(claim_id) DO UPDATE SET failures=review_failures.failures+1
        RETURNING failures"""),
        {"claim_id": claim_id},
    ).scalar_one()
    if count < FAILURE_LIMIT:
        settlement.set_status(db, claim_id, "waiting")
        store.event(db, claim_id, "No decision saved. Ready to retry.")
    else:
        settlement.set_status(db, claim_id, "needs_handler")
        store.event(
            db, claim_id, "Two reviews ended without a decision. Left for a handler."
        )


def begin(db: Connection, claim_id: str) -> str:
    thread_id = str(uuid4())
    db.execute(schema.reviews.insert().values(claim_id=claim_id, thread_id=thread_id))
    settlement.set_status(db, claim_id, "in_progress")
    store.event(db, claim_id, "Review started.")
    return thread_id


def finish(db: Connection, claim_id: str, failed: bool) -> None:
    record = store.detail(db, claim_id)
    if record["decision"] is None:
        undecided(db, claim_id)
    elif (
        record["decision"]["outcome"] == "approve" and record["status"] == "in_progress"
    ):
        store.event(db, claim_id, "Payment is pending. The agent will resume it.")
        if record["signoff"]:
            queue_state.close_item(db, claim_id, record["status"])
        return

    status = store.claim_row(db, claim_id)["status"]
    queue_state.close_item(db, claim_id, status)
    if status != "waiting_for_sign_off":
        table = schema.reviews
        db.execute(table.delete().where(table.c.claim_id == claim_id))
    store.event(db, claim_id, "Review failed." if failed else "Review finished.")


def pending_claims(db: Connection, claim_id: str | None = None) -> list[dict]:
    result = db.execute(
        text("""
            SELECT c.id AS claim_id, r.thread_id, s.handler_id, s.signed_off_at
            FROM claims c
            JOIN reviews r ON r.claim_id=c.id
            LEFT JOIN signoffs s ON s.claim_id=c.id
            WHERE (
                c.status <> 'waiting_for_sign_off'
                OR EXISTS (
                    SELECT 1 FROM queue_items i
                    WHERE i.claim_id=c.id AND i.state='in_progress'
                )
            ) AND (:all_claims OR c.id=:claim_id)
            ORDER BY c.id
        """),
        {"all_claims": claim_id is None, "claim_id": claim_id or ""},
    ).mappings()
    return [pending_ticket(dict(row)) for row in result]


def pending_ticket(row: dict) -> dict:
    ticket = {key: row[key] for key in ("claim_id", "thread_id")}
    if row["handler_id"] is not None:
        ticket["signoff"] = {key: row[key] for key in ("handler_id", "signed_off_at")}
    return ticket


@agent_router.get("/work", operation_id="read_pending_agent_work")
def pending_work() -> dict:
    """Read reserved claims and the queue run available for recovery."""
    with store.database() as db:
        return {"claims": pending_claims(db), "queue": queue_state.progress(db)}


@agent_router.get("/claims/{claim_id}/work", operation_id="read_pending_claim_work")
def pending_claim(claim_id: str) -> list[dict]:
    """Read an eligible saved thread for one claim."""
    with store.database() as db:
        return pending_claims(db, claim_id)


@agent_router.post("/claims/{claim_id}/finish", operation_id="finish_claim_review")
def finish_claim(claim_id: str, outcome: FinishReview) -> dict:
    """Close a completed claim attempt or record its failure."""
    with store.database(write=True) as db:
        table = schema.reviews
        current = db.execute(
            select(table.c.thread_id).where(table.c.claim_id == claim_id)
        ).scalar_one_or_none()
        if current == outcome.thread_id:
            finish(db, claim_id, outcome.failed)
        saved = store.detail(db, claim_id)
    return delegation_result(claim_id, saved)


def delegation_result(claim_id: str, claim: dict) -> dict:
    status = claim["status"]
    result = "No decision saved. The claim is waiting for a retry."
    if outcome := claim["decision"]:
        result = f"{outcome['outcome']}, ${outcome['payout']:,.2f}."
    elif status == "needs_handler":
        result = "Two reviews ended without a decision. Left for a handler."
    return {"claim_id": claim_id, "status": status, "result": result}


@agent_router.post("/claims/{claim_id}/activity", operation_id="write_claim_activity")
def write_activity(claim_id: str, activity: Activity) -> dict:
    """Record an observable step from the claim agent."""
    with store.database(write=True) as db:
        store.claim_row(db, claim_id)
        store.event(db, claim_id, activity.message)
    return {"recorded": True}


@agent_router.post("/threads/{thread_id}/model-call", operation_id="reserve_model_call")
def reserve_model_call(thread_id: str) -> dict:
    """Reserve one model call against the saved attempt's 30-call budget."""
    with store.database(write=True) as db:
        count = db.execute(
            text("""INSERT INTO model_calls VALUES (:thread_id, 1)
            ON CONFLICT(thread_id) DO UPDATE SET calls=model_calls.calls+1
            WHERE model_calls.calls < :limit RETURNING calls"""),
            {"thread_id": thread_id, "limit": MODEL_CALL_LIMIT},
        ).scalar_one_or_none()
        if count is None:
            raise HTTPException(409, "The review used all 30 model calls.")
    return {"calls": count}


@agent_router.post("/queue/resume", operation_id="resume_saved_queue")
def resume_queue() -> dict | None:
    """Make the saved queue run available for continued work."""
    with store.database(write=True) as db:
        return queue_state.resume(db)


@agent_router.post("/runs/{run_id}/finish", operation_id="finish_queue_review")
def finish_queue(run_id: str, outcome: FinishQueue) -> dict:
    """Save the summary and final status of the queue run."""
    with store.database(write=True) as db:
        queue_state.finish_run(db, run_id, interrupted=outcome.interrupted)
        return queue_state.progress(db) or {}


@run_router.get("/waiting", operation_id="read_run_candidates")
def read_candidates(run_id: str) -> dict:
    """Read the waiting claims eligible for this queue run."""
    with store.database() as db:
        return queue_state.eligible(db, run_id)


@run_router.put("/plan", operation_id="write_queue_plan")
def write_plan(run_id: str, plan: QueuePlan) -> dict:
    """Save the queue agent's ordered claim list."""
    with store.database(write=True) as db:
        queue_state.set_plan(db, run_id, plan.claim_ids)
    return {"planned": len(plan.claim_ids)}


@run_router.get("/remaining", operation_id="check_queue_remaining")
def read_remaining(run_id: str) -> dict:
    """Check for unfinished claims and unfilled slots in the queue run."""
    with store.database() as db:
        return queue_state.remaining(db, run_id)


@run_router.post("/work", operation_id="delegate_queue_claim")
def delegate_claim(run_id: str, work: QueueWork) -> dict:
    """Admit one planned claim and reserve its attempt thread."""
    with store.database(write=True) as db:
        queue_state.admit(db, run_id, work.claim_id)
        return {"claim_id": work.claim_id, "thread_id": begin(db, work.claim_id)}


@queue_router.get("", operation_id="read_queue_review")
def read_queue_review() -> dict | None:
    """Read progress for the latest queue review."""
    with store.database() as db:
        return queue_state.progress(db)


@queue_router.post("", operation_id="start_queue_review", status_code=202)
def start_queue_review(tasks: BackgroundTasks) -> dict:
    """Start a background review of all waiting claims."""
    return start_queue(tasks, None)


@queue_router.post("/capped", operation_id="start_capped_queue_review", status_code=202)
def start_capped_review(trial: CappedReview, tasks: BackgroundTasks) -> dict:
    """Start a background review of up to the requested number of claims."""
    return start_queue(tasks, trial.max_claims)


def start_queue(tasks: BackgroundTasks, cap: int | None) -> dict:
    with store.database(write=True) as db:
        if store.has_active_reviews(db):
            raise HTTPException(409, "A review is already running.")
        if saved := queue_state.resume(db):
            tasks.add_task(agent_client.notify, "/work")
            return saved
        run_id, target = queue_state.start(db, cap)
    tasks.add_task(agent_client.notify, "/work")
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
def start_review(claim_id: str, tasks: BackgroundTasks) -> dict:
    """Start a background review of one waiting claim."""
    with store.database(write=True) as db:
        if store.claim_row(db, claim_id)["status"] != "waiting":
            raise HTTPException(409, "Only waiting claims can start a review.")
        progress = queue_state.progress(db)
        if progress and progress["status"] == "running":
            raise HTTPException(409, "The queue is already being processed.")
        thread_id = begin(db, claim_id)
    tasks.add_task(agent_client.notify, f"/claims/{claim_id}/resume")
    return {"thread_id": thread_id}


@router.get("/activity", operation_id="read_activity")
def read_activity(claim_id: str) -> list[dict]:
    """Read the claim's activity in execution order."""
    with store.database() as db:
        store.claim_row(db, claim_id)
        rows = db.execute(
            text("""SELECT id, message, recorded_at FROM activity
                WHERE claim_id=:claim_id ORDER BY id"""),
            {"claim_id": claim_id},
        ).mappings()
        return [dict(row) for row in rows]


queue_router.include_router(run_router)
