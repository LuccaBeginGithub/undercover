"""Apply the pilot's decision and simulated payment rules."""

import sqlite3
from decimal import Decimal
from typing import Annotated, Literal, Self

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, StringConstraints, model_validator

from backend import store

router = APIRouter(prefix="/api/claims/{claim_id}")
Money = Annotated[Decimal, Field(ge=0, decimal_places=2, max_digits=14)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Decision(BaseModel):
    outcome: Literal["approve", "decline", "refer"]
    payout: Money
    reason: Text
    section: Text

    @model_validator(mode="after")
    def check_payout(self) -> Self:
        if self.outcome != "approve" and self.payout:
            raise ValueError("Only an approval can have a payout.")
        return self


class Payment(BaseModel):
    amount: Money


class SignOff(BaseModel):
    handler_id: Text


def set_status(db: sqlite3.Connection, claim_id: str, status: str):
    db.execute("UPDATE claims SET status=? WHERE id=?", (status, claim_id))


@router.post("/decision", operation_id="record_decision")
def record_decision(claim_id: str, decision: Decision) -> dict:
    """Record the outcome, payout and cited policy reason."""
    with store.database(write=True) as db:
        record = store.detail(db, claim_id)
        if record["status"] != "in_progress" or record["decision"]:
            raise HTTPException(409, "A decision requires an active, undecided claim.")
        cents = int(decision.payout * 100)
        db.execute(
            "INSERT INTO decisions VALUES (?,?,?,?,?)",
            (claim_id, decision.outcome, cents, decision.reason, decision.section),
        )
        status = "decided"
        if decision.outcome == "approve":
            status = (
                "waiting_for_sign_off"
                if cents > store.setting(db, "limit_cents")
                else "in_progress"
            )
        store.event(db, claim_id, f"Decision recorded: {decision.outcome}.")
        if status == "waiting_for_sign_off":
            store.event(db, claim_id, "Payment is waiting for handler sign-off.")
        set_status(db, claim_id, status)
        return store.detail(db, claim_id)


def pay(db: sqlite3.Connection, claim_id: str, cents: int, handler_id: str | None):
    store.claim_row(db, claim_id)
    approval = db.execute(
        "SELECT * FROM decisions WHERE claim_id=?", (claim_id,)
    ).fetchone()
    if not approval or approval["outcome"] != "approve" or approval["cents"] != cents:
        raise HTTPException(409, "Payment must match the approved amount.")
    if cents > store.setting(db, "limit_cents") and handler_id is None:
        raise HTTPException(409, "Handler sign-off is required.")
    inserted = db.execute(
        "INSERT INTO payments(claim_id,cents,handler_id) VALUES (?,?,?) "
        "ON CONFLICT(claim_id) DO NOTHING",
        (claim_id, cents, handler_id),
    )
    if inserted.rowcount:
        store.event(db, claim_id, "Simulated payment recorded.")
    set_status(db, claim_id, "decided")


@router.post("/payment", operation_id="pay_claim")
def pay_claim(claim_id: str, payment: Payment) -> dict:
    """Record a simulated payment for the exact approved amount."""
    with store.database(write=True) as db:
        pay(db, claim_id, int(payment.amount * 100), None)
        return store.detail(db, claim_id)


@router.post("/sign-off", operation_id="sign_off")
def sign_off(claim_id: str, signoff: SignOff) -> dict:
    """Sign off as a handler and release the approved simulated payment."""
    with store.database(write=True) as db:
        row = store.claim_row(db, claim_id)
        if row["status"] != "waiting_for_sign_off":
            raise HTTPException(409, "This claim is not waiting for sign-off.")
        handlers = store.setting(db, "handlers")
        if signoff.handler_id not in {
            h["handler_id"] for h in handlers if h["can_approve_over_limit"]
        }:
            raise HTTPException(422, "Choose an eligible claims handler.")
        cents = db.execute(
            "SELECT cents FROM decisions WHERE claim_id=?", (claim_id,)
        ).fetchone()[0]
        store.event(db, claim_id, f"Signed off by {signoff.handler_id}.")
        pay(db, claim_id, cents, signoff.handler_id)
        return store.detail(db, claim_id)
