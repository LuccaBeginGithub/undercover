"""Keep authoritative payout calculations scoped to a review attempt."""

import json
from decimal import Decimal

from sqlalchemy import Connection, select, text

from backend import schema
from backend.payout import Payout


def remember(db: Connection, claim_id: str, payout: Payout) -> None:
    thread = db.scalar(
        select(schema.reviews.c.thread_id).where(schema.reviews.c.claim_id == claim_id)
    )
    if not thread:
        return
    db.execute(
        text("""
            INSERT INTO payout_calculations(thread_id, claim_id, cents, lines)
            VALUES (:thread, :claim, :cents, :lines)
            ON CONFLICT (thread_id) DO UPDATE
            SET cents=excluded.cents, lines=excluded.lines
        """),
        {
            "thread": thread,
            "claim": claim_id,
            "cents": int(Decimal(str(payout["payout"])) * 100),
            "lines": json.dumps(payout["calculation"]),
        },
    )


def latest(db: Connection, claim_id: str) -> tuple[int, str] | None:
    calculations, reviews = schema.payout_calculations, schema.reviews
    row = db.execute(
        select(calculations.c.cents, calculations.c.lines)
        .join(reviews, reviews.c.thread_id == calculations.c.thread_id)
        .where(calculations.c.claim_id == claim_id, reviews.c.claim_id == claim_id)
    ).first()
    return (row.cents, row.lines) if row else None
