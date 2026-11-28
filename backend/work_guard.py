"""Check a worker's generation inside the transaction that writes its result."""

from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import Connection, select

from backend import schema
from undercover_core.work_identity import WorkIdentity


def threshold(now: str) -> str:
    return (datetime.fromisoformat(now) - timedelta(minutes=5)).isoformat()


def claim(db: Connection, claim_id: str, identity: WorkIdentity, now: str) -> None:
    lease, work, run = schema.claim_leases, schema.work_slices, schema.runs
    row = db.execute(
        select(
            lease.c.work_id,
            lease.c.heartbeat_at,
            lease.c.execution_id,
            work.c.run_id,
            run.c.status,
        )
        .join(work, work.c.id == lease.c.work_id)
        .outerjoin(run, run.c.id == work.c.run_id)
        .where(lease.c.claim_id == claim_id)
        .with_for_update(read=True, of=lease)
    ).first()
    if not row and not identity.claim_work:
        return
    if (
        not row
        or row.work_id != identity.claim_work
        or row.execution_id != identity.execution
        or (not row.execution_id and row.heartbeat_at <= threshold(now))
        or (row.run_id and row.status != "running")
    ):
        raise HTTPException(409, "The claim reservation has expired.")


def execution(db: Connection, identifier: str, now: str, *, lock: bool = True) -> None:
    table = schema.runtime_executions
    query = select(table.c.id).where(
        table.c.id == identifier,
        table.c.released_at.is_(None),
        table.c.accepted_at.is_not(None),
        table.c.heartbeat_at > threshold(now),
    )
    owner = db.scalar(query.with_for_update(read=True) if lock else query)
    if not owner:
        raise HTTPException(409, "This execution no longer owns the work.")
