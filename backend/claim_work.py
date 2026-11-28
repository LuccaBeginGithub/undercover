"""Database ownership and handler answers for individual claim reviews."""

import json
from datetime import datetime

from sqlalchemy import Connection, select

from backend import schema, store

STALE_SECONDS = 300


def live(heartbeat: str, now: str) -> bool:
    return (
        datetime.fromisoformat(now) - datetime.fromisoformat(heartbeat)
    ).total_seconds() < STALE_SECONDS


def active(db: Connection, claim_id: str) -> bool:
    return bool(active_ids(db, claim_id))


def active_ids(db: Connection, claim_id: str | None = None) -> set[str]:
    lease, work, run = schema.claim_leases, schema.work_slices, schema.runs
    task = schema.runtime_executions
    query = (
        select(
            lease.c.claim_id,
            lease.c.heartbeat_at,
            work.c.run_id,
            run.c.status,
            lease.c.execution_id,
            task.c.heartbeat_at.label("parent_heartbeat"),
            task.c.released_at,
        )
        .join(work, work.c.id == lease.c.work_id)
        .outerjoin(run, run.c.id == work.c.run_id)
        .outerjoin(task, task.c.id == lease.c.execution_id)
    )
    if claim_id is not None:
        query = query.where(lease.c.claim_id == claim_id)
    now = store.utc_now()
    return {
        row.claim_id
        for row in db.execute(query)
        if row.released_at is None
        and live(row.parent_heartbeat or row.heartbeat_at, now)
        and (row.run_id is None or row.status == "running")
    }


def skip_taken_claim(db: Connection, claim_id: str, run_id: str) -> None:
    lease, member, work = schema.claim_leases, schema.run_claims, schema.work_slices
    standalone = db.scalar(
        select(lease.c.work_id)
        .join(work, work.c.id == lease.c.work_id)
        .where(lease.c.claim_id == claim_id, work.c.run_id.is_(None))
    )
    if standalone:
        db.execute(
            member.delete().where(
                member.c.run_id == run_id,
                member.c.claim_id == claim_id,
                ~select(work.c.id)
                .where(work.c.claim_id == claim_id, work.c.run_id == run_id)
                .exists(),
            )
        )


def release(db: Connection, claim_id: str, work_id: str | None = None) -> None:
    table = schema.claim_leases
    statement = table.delete().where(table.c.claim_id == claim_id)
    db.execute(
        statement if work_id is None else statement.where(table.c.work_id == work_id)
    )


def history(db: Connection, claim_id: str) -> list[dict]:
    table = schema.returned_decisions
    return [
        dict(row) | {"decision": json.loads(row["decision"])}
        for row in db.execute(
            select(table).where(table.c.claim_id == claim_id).order_by(table.c.id)
        ).mappings()
    ]


def revision(db: Connection, claim_id: str) -> dict | None:
    table = schema.returned_decisions
    row = (
        db.execute(
            select(table.c.id, table.c.note, table.c.handler_name)
            .where(table.c.claim_id == claim_id)
            .order_by(table.c.id.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    return dict(row) if row else None


def freeze_held(db: Connection, claim_id: str, cents: int) -> None:
    member, work = schema.run_claims, schema.work_slices
    db.execute(
        member.update()
        .where(
            member.c.claim_id == claim_id,
            member.c.final_status.is_(None),
            member.c.run_id.in_(
                select(work.c.run_id).where(work.c.claim_id == claim_id)
            ),
        )
        .values(
            final_status="waiting_for_sign_off",
            final_outcome="approve",
            final_cents=cents,
        )
    )
