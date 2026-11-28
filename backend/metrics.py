"""Persist work segments and the model usage reported during each segment."""

from datetime import datetime
from decimal import Decimal
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import Connection, select, text

from backend import schema, store, work_guard
from undercover_core.service_auth import require_agent
from undercover_core.work_identity import WorkIdentity, current_work

router = APIRouter(
    prefix="/api/agent/work-slices", dependencies=[Depends(require_agent)]
)
TokenCount = Annotated[int, Field(ge=0)]


class Usage(BaseModel):
    input_tokens: TokenCount | None
    output_tokens: TokenCount | None
    total_tokens: TokenCount | None
    cost: Annotated[Decimal, Field(ge=0)] | None


def start(db: Connection, claim_id: str, thread_id: str, run_id: str | None) -> str:
    work_id = str(uuid4())
    now = store.utc_now()
    db.execute(
        schema.work_slices.insert().values(
            id=work_id,
            claim_id=claim_id,
            thread_id=thread_id,
            run_id=run_id,
            started_at=now,
            last_seen_at=now,
        )
    )
    return work_id


@router.put("/{work_id}/calls/{number}", operation_id="record_model_usage")
def record_usage(work_id: str, number: int, usage: Usage) -> dict:
    """Record usage reported for one reserved model call."""
    return save_usage(work_id, number, usage, kind="claim")


@router.put(
    "/{work_id}/screening-calls/{number}", operation_id="record_screening_usage"
)
def record_screening_usage(work_id: str, number: int, usage: Usage) -> dict:
    """Record usage or an unavailable response for one screening call."""
    return save_usage(work_id, number, usage, kind="screening")


def save_usage(work_id: str, number: int, usage: Usage, *, kind: str) -> dict:
    work = schema.work_slices
    with store.database(write=True, serialized=False) as db:
        segment = owned_slice(db, work_id)
        db.execute(
            text("""INSERT INTO claim_model_usage (
                thread_id, call_number, work_id, input_tokens, output_tokens,
                total_tokens, cost, kind
            )
            VALUES (:thread, :number, :work, :input, :output, :total, :cost, :kind)
            ON CONFLICT (thread_id, call_number) DO NOTHING"""),
            dict(
                thread=segment.thread_id,
                number=number,
                work=work_id,
                input=usage.input_tokens,
                output=usage.output_tokens,
                total=usage.total_tokens,
                cost=str(usage.cost) if usage.cost is not None else None,
                kind=kind,
            ),
        )
        db.execute(
            work.update()
            .where(work.c.id == work_id)
            .values(last_seen_at=store.utc_now())
        )
    return {"recorded": True}


def owned_slice(db: Connection, work_id: str):
    table = schema.work_slices
    row = db.execute(
        select(table.c.thread_id, table.c.claim_id).where(table.c.id == work_id)
    ).first()
    if row is None:
        raise HTTPException(404, "Work segment not found.")
    caller = current_work()
    work_guard.claim(
        db, row.claim_id, WorkIdentity(caller.execution, work_id), store.utc_now()
    )
    return row


@router.post("/{work_id}/finish", operation_id="finish_work_slice")
def finish(work_id: str) -> dict:
    """Close a work segment before waiting for sign-off or retry."""
    work = schema.work_slices
    with store.database(write=True, serialized=False) as db:
        owned_slice(db, work_id)
        db.execute(
            work.update()
            .where(work.c.id == work_id, work.c.finished_at.is_(None))
            .values(finished_at=store.utc_now())
        )
    return {"recorded": True}


def seconds_between(start: str, end: str) -> float:
    return (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()


def summarize(db: Connection, run_id: str) -> dict[str, dict]:
    work, usage = schema.work_slices, schema.model_usage
    totals: dict[str, dict] = {}
    for segment in db.execute(select(work).where(work.c.run_id == run_id)).mappings():
        item = totals.setdefault(
            segment["claim_id"],
            {
                "seconds": 0.0,
                "cost": Decimal(0),
                "started_at": segment["started_at"],
                "missing_usage": 0,
            },
        )
        item["seconds"] += seconds_between(
            segment["started_at"], segment["finished_at"] or segment["last_seen_at"]
        )
        item["started_at"] = min(item["started_at"], segment["started_at"])
    calls = db.execute(
        select(work.c.claim_id, usage.c.cost)
        .join(usage, usage.c.work_id == work.c.id)
        .where(work.c.run_id == run_id)
    )
    for claim_id, cost in calls:
        if cost is None:
            totals[claim_id]["missing_usage"] += 1
        else:
            totals[claim_id]["cost"] += Decimal(cost)
    for item in totals.values():
        item["cost"] = float(item["cost"])
    return totals
