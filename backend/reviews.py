"""Reserve reviews and expose the durable work assigned to the agent."""

import json
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, select, text

from backend import (
    claim_work,
    evaluations,
    metrics,
    runtime_schedule,
    schema,
    settlement,
    store,
    work_guard,
    worker_client,
)
from backend.auth import SignedIn
from backend.configuration import for_run
from backend.round_store import TERMINAL, can_start_claim
from backend.round_store import read as read_round
from undercover_core.activity import ToolEvent
from undercover_core.service_auth import require_agent
from undercover_core.work_identity import current_work

router = APIRouter(prefix="/api/claims/{claim_id}")
agent_router = APIRouter(prefix="/api/agent", dependencies=[Depends(require_agent)])
FAILURE_LIMIT = 2
MODEL_CALL_LIMIT = 30


class FinishReview(BaseModel):
    thread_id: str
    failed: bool
    work_id: str
    paused: bool


class WorkLease(BaseModel):
    work_id: str


class Activity(BaseModel):
    message: Annotated[str, Field(min_length=1, max_length=1000)]


class WorkRequest(BaseModel):
    run_id: str | None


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
    with store.batch_writes(db):
        db.execute(
            schema.reviews.insert()
            .inline()
            .values(claim_id=claim_id, thread_id=thread_id)
        )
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
        return

    status = record["status"]
    if status != "waiting_for_sign_off":
        table = schema.reviews
        db.execute(table.delete().where(table.c.claim_id == claim_id))
    store.event(db, claim_id, "Review failed." if failed else "Review finished.")


@agent_router.post("/claims/{claim_id}/work", operation_id="acquire_claim_work")
def acquire_claim(claim_id: str, request: WorkRequest) -> dict | None:
    """Start or resume a single claim and open its work segment."""
    with store.database(write=True, claim_id=claim_id, fenced=False) as db:
        return acquire(db, claim_id, request.run_id)


def acquire(db: Connection, claim_id: str, run_id: str | None) -> dict | None:
    record = store.detail(db, claim_id)
    paid = run_id is None and paid_answer(record)
    if not paid and record["status"] not in {"waiting", "in_progress", "sent_back"}:
        return None
    if not eligible(db, claim_id, run_id) or (
        run_id and not can_start_claim(db, run_id)
    ):
        return None
    execution = current_work().execution
    if run_id:
        runtime_schedule.guard_managed(
            db, execution, runtime_schedule.owner(db, run_id)
        )
    if claim_work.active(db, claim_id):
        if run_id:
            claim_work.skip_taken_claim(db, claim_id, run_id)
        return None
    claim_work.release(db, claim_id)
    thread = db.scalar(
        select(schema.reviews.c.thread_id).where(schema.reviews.c.claim_id == claim_id)
    )
    if thread is None:
        if paid:
            return None
        thread = begin(db, claim_id)
    elif record["status"] == "sent_back":
        settlement.set_status(db, claim_id, "in_progress")
        store.event(db, claim_id, "Review resumed after send-back.")
    revision = claim_work.revision(db, claim_id)
    budget = thread if revision is None else f"{thread}:{revision['id']}"
    work_id = metrics.start(db, claim_id, budget, run_id)
    db.execute(
        schema.claim_leases.insert().values(
            claim_id=claim_id,
            work_id=work_id,
            heartbeat_at=store.utc_now(),
            execution_id=execution,
        )
    )
    return {
        "thread_id": thread,
        "budget": budget,
        "revision": revision,
        "evaluation": record["evaluation_copy"],
        "configuration": for_run(db, run_id),
        "round_id": db.scalar(
            select(schema.run_versions.c.round_id).where(
                schema.run_versions.c.run_id == run_id
            )
        )
        if run_id
        else None,
        "work_id": work_id,
        "execution_id": execution,
        "paid": paid,
    }


def paid_answer(record: dict) -> bool:
    return bool(record["signoff"] and record["payment"])


@agent_router.post("/claims/{claim_id}/resume", operation_id="acquire_claim_resume")
def acquire_resume(claim_id: str) -> dict:
    """Acquire a claim whose handler has saved a sign-off or send-back."""
    with store.database(write=True, claim_id=claim_id, fenced=False) as db:
        record = store.detail(db, claim_id)
        if (record["status"] == "sent_back" or paid_answer(record)) and (
            ticket := acquire(db, claim_id, None)
        ):
            return ticket
        raise HTTPException(
            409, "This claim has no available review with a handler answer."
        )


@agent_router.post("/claims/{claim_id}/lease", operation_id="heartbeat_claim_review")
def heartbeat(claim_id: str, request: WorkLease) -> dict:
    """Renew a claim reservation while its worker is active."""
    table = schema.claim_leases
    with store.database(write=True, claim_id=claim_id, fenced=False) as db:
        if (
            not claim_work.active(db, claim_id)
            or not db.execute(
                table.update()
                .where(table.c.claim_id == claim_id, table.c.work_id == request.work_id)
                .values(heartbeat_at=store.utc_now())
            ).rowcount
        ):
            raise HTTPException(409, "The claim reservation has expired.")
    return {"owned": True}


@agent_router.post("/claims/{claim_id}/release", operation_id="release_claim_review")
def release_claim(claim_id: str, request: WorkLease) -> dict:
    """Release a claim reservation before retrying its saved checkpoint."""
    with store.database(write=True, claim_id=claim_id, fenced=False) as db:
        claim_work.release(db, claim_id, request.work_id)
    return {"released": True}


def eligible(db: Connection, claim_id: str, run_id: str | None) -> bool:
    if run_id is None:
        return not evaluations.is_copy(db, claim_id)
    table = schema.run_claims
    return (
        db.scalar(
            select(table.c.claim_id)
            .join(schema.runs)
            .where(
                table.c.claim_id == claim_id,
                table.c.run_id == run_id,
                schema.runs.c.status == "running",
            )
        )
        is not None
    )


@agent_router.get(
    "/runs/{run_id}/checkpoints", operation_id="list_evaluation_checkpoints"
)
def evaluation_checkpoints(run_id: str) -> list[str]:
    """List claim threads to clear for this completed evaluation."""
    with store.database() as db:
        return list(
            db.execute(
                text("""
            SELECT DISTINCT w.thread_id FROM claim_work_slices w
            JOIN evaluation_copies c ON c.claim_id=w.claim_id WHERE c.run_id=:run_id
        """),
                {"run_id": run_id},
            ).scalars()
        )


@agent_router.post(
    "/runs/{run_id}/clear-reviews", operation_id="clear_evaluation_reviews"
)
def clear_evaluation_reviews(run_id: str) -> dict:
    """Remove attempt reservations for evaluation copies."""
    with store.database(write=True) as db:
        runtime_schedule.guard_managed(
            db, current_work().execution, runtime_schedule.owner(db, run_id)
        )
        table = schema.reviews
        db.execute(
            table.delete().where(
                table.c.claim_id.in_(
                    select(schema.evaluation_copies.c.claim_id).where(
                        schema.evaluation_copies.c.run_id == run_id
                    )
                )
            )
        )
    return {"cleared": True}


@agent_router.post("/claims/{claim_id}/finish", operation_id="finish_claim_review")
def finish_claim(claim_id: str, outcome: FinishReview, tasks: BackgroundTasks) -> dict:
    """Close a completed claim attempt or record its failure."""
    with store.database(write=True, claim_id=claim_id) as db:
        lease = schema.claim_leases
        owner = db.scalar(select(lease.c.work_id).where(lease.c.claim_id == claim_id))
        table = schema.reviews
        thread = db.scalar(
            select(table.c.thread_id).where(table.c.claim_id == claim_id)
        )
        if (
            owner != outcome.work_id
            or thread != outcome.thread_id
            or not claim_work.active(db, claim_id)
        ):
            raise HTTPException(409, "The claim reservation has expired.")
        saved = store.detail(db, claim_id)
        needs_resume = saved["status"] == "sent_back" or (
            outcome.paused and paid_answer(saved)
        )
        if not needs_resume:
            finish(db, claim_id, outcome.failed)
        claim_work.release(db, claim_id, outcome.work_id)
        saved = store.detail(db, claim_id)
    if needs_resume:
        tasks.add_task(worker_client.claim_notice, claim_id)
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
    return save_activity(claim_id, activity.message)


@agent_router.post(
    "/claims/{claim_id}/tool-activity", operation_id="write_tool_activity"
)
def write_tool_activity(claim_id: str, activity: ToolEvent) -> dict:
    """Record a tool call, lookup, refusal or memory step from the claim agent."""
    return save_activity(claim_id, activity.message, activity)


def save_activity(claim_id: str, message: str, detail: ToolEvent | None = None) -> dict:
    with store.database(write=True, claim_id=claim_id) as db:
        store.claim_row(db, claim_id)
        store.event(db, claim_id, message, detail)
    return {"recorded": True}


@agent_router.post("/threads/{thread_id}/model-call", operation_id="reserve_model_call")
def reserve_model_call(thread_id: str) -> dict:
    """Reserve one model call against the saved attempt's 30-call budget."""
    with store.database(write=True, serialized=False) as db:
        if work_id := current_work().claim_work:
            validate_budget_owner(db, work_id, thread_id)
        round_id = db.execute(
            text("""
            SELECT v.round_id FROM claim_work_slices w
            JOIN swarm_run_versions v ON v.run_id=w.run_id
            WHERE w.thread_id=:thread AND w.finished_at IS NULL
            ORDER BY w.started_at DESC LIMIT 1
        """),
            {"thread": thread_id},
        ).scalar_one_or_none()
        if round_id and read_round(db, round_id)["status"] in TERMINAL:
            raise HTTPException(409, "The improvement round is closed.")
        count = db.execute(
            text("""INSERT INTO model_calls VALUES (:thread_id, 1)
            ON CONFLICT(thread_id) DO UPDATE SET calls=model_calls.calls+1
            WHERE model_calls.calls < :limit RETURNING calls"""),
            {"thread_id": thread_id, "limit": MODEL_CALL_LIMIT},
        ).scalar_one_or_none()
        if count is None:
            raise HTTPException(409, "The review used all 30 model calls.")
    return {"calls": count}


def validate_budget_owner(db: Connection, work_id: str, thread_id: str) -> None:
    table = schema.work_slices
    claim_id = db.scalar(
        select(table.c.claim_id).where(
            table.c.id == work_id, table.c.thread_id == thread_id
        )
    )
    if not claim_id:
        raise HTTPException(
            409, "The claim reservation does not match the model budget."
        )
    work_guard.claim(db, claim_id, current_work(), store.utc_now())


@router.post("/run", operation_id="start_review", status_code=202)
def start_review(claim_id: str, tasks: BackgroundTasks, _handler: SignedIn) -> dict:
    """Start a background review of one waiting claim."""
    return schedule_review(claim_id, tasks, resume=False)


@agent_router.post(
    "/claims/{claim_id}/review", operation_id="start_agent_review", status_code=202
)
def start_agent_review(claim_id: str, tasks: BackgroundTasks) -> dict:
    """Start or resume one queue claim for the authenticated agent CLI."""
    return schedule_review(claim_id, tasks, resume=True)


def schedule_review(claim_id: str, tasks: BackgroundTasks, *, resume: bool) -> dict:
    with store.database(write=True) as db:
        store.lock_claim(db, claim_id)
        status = store.claim_row(db, claim_id)["status"]
        if evaluations.is_copy(db, claim_id):
            raise HTTPException(
                409, "Evaluation claims are worked by their evaluation."
            )
        if resume and status in {"in_progress", "sent_back"}:
            thread_id = db.scalar(
                select(schema.reviews.c.thread_id).where(
                    schema.reviews.c.claim_id == claim_id
                )
            ) or begin(db, claim_id)
        else:
            thread_id = schedule_waiting(db, claim_id, status)
    tasks.add_task(worker_client.claim_notice, claim_id, "review_claim")
    return {"thread_id": thread_id}


def schedule_waiting(db: Connection, claim_id: str, status: str) -> str:
    if status != "waiting":
        raise HTTPException(409, "Only waiting queue claims can start a review.")
    return begin(db, claim_id)


@router.get("/activity", operation_id="read_activity")
def read_activity(claim_id: str, _handler: SignedIn) -> list[dict]:
    """Read the claim's activity in execution order."""
    with store.database() as db:
        store.claim_row(db, claim_id)
        rows = db.execute(
            text("""SELECT id, message, recorded_at, detail FROM activity
                WHERE claim_id=:claim_id ORDER BY id"""),
            {"claim_id": claim_id},
        ).mappings()
        return [
            {"id": row.id, "message": row.message, "recorded_at": row.recorded_at}
            | ({"detail": json.loads(row.detail)} if row.detail else {})
            for row in rows
        ]
