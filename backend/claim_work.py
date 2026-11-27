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
    lease, work, run = schema.claim_leases, schema.work_slices, schema.runs
    row = db.execute(
        select(lease.c.heartbeat_at, work.c.run_id, run.c.status)
        .join(work, work.c.id == lease.c.work_id)
        .outerjoin(run, run.c.id == work.c.run_id)
        .where(lease.c.claim_id == claim_id)
    ).first()
    return bool(
        row
        and live(row.heartbeat_at, store.utc_now())
        and (row.run_id is None or row.status == "running")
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
