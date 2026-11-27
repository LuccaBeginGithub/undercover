"""Apply the pilot's decision and simulated payment rules."""

import json
from decimal import Decimal
from typing import Annotated, Literal, Self

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StringConstraints, model_validator
from sqlalchemy import Connection, select

from backend import references, schema, store
from backend.auth import Senior
from undercover_core.service_auth import require_agent

router = APIRouter(prefix="/api/claims/{claim_id}")
internal = APIRouter(
    prefix="/api/agent/claims/{claim_id}", dependencies=[Depends(require_agent)]
)
Money = Annotated[Decimal, Field(ge=0, decimal_places=2, max_digits=14)]
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
AGENT_MAKER = "UnderCover Agent"


class Decision(BaseModel):
    outcome: Literal["approve", "decline", "refer"]
    payout: Money
    reason: Text
    section: Text

    @model_validator(mode="after")
    def check_payout(self) -> Self:
        if self.outcome == "approve" and not self.payout:
            raise ValueError("An approval must have a positive payout.")
        if self.outcome != "approve" and self.payout:
            raise ValueError("Only an approval can have a payout.")
        return self


class Payment(BaseModel):
    amount: Money


class AgentDecision(Decision):
    manual_sections: list[int]
    calculation: Text


class ScreeningReferral(BaseModel):
    reason: Text


def set_status(db: Connection, claim_id: str, status: str):
    table = schema.claims
    db.execute(table.update().where(table.c.id == claim_id).values(status=status))


@router.post(
    "/decision",
    operation_id="record_legacy_decision",
    dependencies=[Depends(require_agent)],
)
def record_decision(claim_id: str, decision: Decision) -> dict:
    """Record the outcome, payout and cited policy reason."""
    return save_decision(claim_id, decision)


@router.post(
    "/decision/with-references",
    operation_id="record_decision",
    dependencies=[Depends(require_agent)],
)
def record_agent_decision(claim_id: str, decision: AgentDecision) -> dict:
    """Record the claim agent's decision, calculation and references."""
    with store.database() as db:
        valid = {s["number"] for s in references.sections(db, "manual")}
    if not set(decision.manual_sections) <= valid:
        raise HTTPException(422, "The cited manual section does not exist.")
    return save_decision(claim_id, decision)


@internal.post("/screening-referral", operation_id="record_screening_referral")
def screening_referral(claim_id: str, referral: ScreeningReferral) -> dict:
    """Refer an active claim to a handler after the security check."""
    return save_decision(
        claim_id,
        Decision(
            outcome="refer",
            payout=Decimal(0),
            reason=referral.reason,
            section="Security check",
        ),
        maker="Security check",
    )


def same_decision(saved: dict, incoming: Decision, maker: str) -> bool:
    if not (
        saved["outcome"] == incoming.outcome
        and Decimal(str(saved["payout"])) == incoming.payout
        and saved["reason"] == incoming.reason
        and saved["section"] == incoming.section
    ):
        return False
    if maker != AGENT_MAKER:
        return saved.get("decided_by") == maker
    if isinstance(incoming, AgentDecision):
        return saved.get("calculation") == incoming.calculation and saved.get(
            "manual_sections"
        ) == list(dict.fromkeys(incoming.manual_sections))
    return "calculation" not in saved


def save_references(
    db: Connection,
    claim_id: str,
    decision: Decision,
    maker: str,
) -> None:
    cited = decision.manual_sections if isinstance(decision, AgentDecision) else []
    db.execute(
        schema.decision_references.insert().values(
            claim_id=claim_id,
            manual_version=references.get(db, "manual")["version"],
            manual_sections=json.dumps(list(dict.fromkeys(cited))),
            calculation=decision.calculation
            if isinstance(decision, AgentDecision)
            else "",
            decided_by=maker,
        )
    )


def decision_status(cents: int, limit: int | None) -> str:
    if limit is None:
        return "decided"
    return "waiting_for_sign_off" if cents > limit else "in_progress"


def save_decision(
    claim_id: str, decision: Decision, *, maker: str = AGENT_MAKER
) -> dict:
    with store.database(write=True, claim_id=claim_id) as db:
        current = store.detail(db, claim_id)
        if saved := current["decision"]:
            if same_decision(saved, decision, maker):
                return current
            raise HTTPException(409, "The saved decision is final.")
        if current["status"] != "in_progress":
            raise HTTPException(409, "A decision requires an active, undecided claim.")
        cents = int(decision.payout * 100)
        limit = (
            store.setting(db, "limit_cents") if decision.outcome == "approve" else None
        )
        db.execute(
            schema.decisions.insert().values(
                claim_id=claim_id,
                outcome=decision.outcome,
                cents=cents,
                reason=decision.reason,
                section=decision.section,
                approval_limit_cents=limit,
            )
        )
        if isinstance(decision, AgentDecision) or maker != AGENT_MAKER:
            save_references(db, claim_id, decision, maker)
        status = decision_status(cents, limit)
        store.event(db, claim_id, f"Decision recorded: {decision.outcome}.")
        if status == "waiting_for_sign_off":
            store.event(db, claim_id, "Payment is waiting for handler sign-off.")
        set_status(db, claim_id, status)
        return store.detail(db, claim_id)


def pay(db: Connection, claim_id: str, cents: int) -> dict:
    row = store.detail_row(db, claim_id)
    if row["outcome"] != "approve" or row["decision_cents"] != cents:
        raise HTTPException(409, "Payment must match the approved amount.")
    record = store.claim_detail(row)
    if record["payment"]:
        return record
    handler = row["signing_handler"]
    limit = row["approval_limit_cents"]
    held = row["status"] == "waiting_for_sign_off" or (
        limit is not None and cents > limit
    )
    if handler is None and held:
        raise HTTPException(409, "Handler sign-off is required.")

    paid_at = store.utc_now()
    with store.batch_writes(db):
        db.execute(
            schema.payments.insert()
            .inline()
            .values(
                claim_id=claim_id,
                cents=cents,
                handler_id=handler,
                paid_at=paid_at,
            )
        )
        store.event(db, claim_id, "Simulated payment recorded.")
        set_status(db, claim_id, "decided")
    record.update(
        status="decided",
        payment={
            "amount": cents / 100,
            "handler_id": handler,
            "paid_at": paid_at,
            "signed_off_at": row["signed_off_at"],
        },
    )
    return record


@router.post(
    "/payment", operation_id="pay_claim", dependencies=[Depends(require_agent)]
)
def pay_claim(claim_id: str, payment: Payment) -> dict:
    """Record a simulated payment for the exact approved amount."""
    with store.database(write=True, claim_id=claim_id) as db:
        limit = store.setting(db, "limit_cents")
        cents = int(payment.amount * 100)
        if cents > limit:
            limit_usd = Decimal(limit) / 100
            raise HTTPException(
                403,
                f"Agent payment exceeds the ${limit_usd:,.2f} approval limit.",
            )
        return pay(db, claim_id, cents)


@internal.post("/payment-hold", operation_id="hold_payment_after_limit_change")
def hold_payment(claim_id: str) -> dict:
    """Hold an unpaid approval for a senior handler after the limit changes."""
    with store.database(write=True, claim_id=claim_id) as db:
        row = store.detail_row(db, claim_id)
        if row["outcome"] != "approve" or row["paid_cents"] is not None:
            raise HTTPException(409, "Only an unpaid approval can be held.")
        if row["status"] == "in_progress":
            set_status(db, claim_id, "waiting_for_sign_off")
            store.event(
                db, claim_id, "The approval limit changed. Payment needs sign-off."
            )
        return store.detail(db, claim_id)


@internal.post("/gateway-hold", operation_id="hold_payment_refused_by_gateway")
def hold_gateway_payment(claim_id: str) -> dict:
    """Hold an approved unpaid claim whose payment was refused by the gateway."""
    with store.database(write=True, claim_id=claim_id) as db:
        row = store.detail_row(db, claim_id)
        if row["outcome"] != "approve" or row["paid_cents"] is not None:
            raise HTTPException(409, "Only an unpaid approval can be held.")
        if row["status"] == "in_progress":
            db.execute(
                schema.decisions.update()
                .where(schema.decisions.c.claim_id == claim_id)
                .values(hold_reason="The gateway refused this payment.")
            )
            set_status(db, claim_id, "waiting_for_sign_off")
            store.event(
                db, claim_id, "The gateway refused payment. Sign-off is needed."
            )
        elif not row["hold_reason"]:
            raise HTTPException(
                409, "Only an in-progress approval can be held by the gateway."
            )
        return store.detail(db, claim_id)


def save_signoff(claim_id: str, handler_id: str) -> dict:
    with store.database(write=True, claim_id=claim_id) as db:
        row = store.detail_row(db, claim_id)
        if row["evaluation_copy"]:
            raise HTTPException(409, "Evaluation claims cannot be signed off.")
        if row["status"] != "waiting_for_sign_off":
            raise HTTPException(409, "This claim is not waiting for sign-off.")
        if handler_id not in {
            h["handler_id"]
            for h in json.loads(row["handlers"])
            if h["can_approve_over_limit"]
        }:
            raise HTTPException(422, "Choose an eligible claims handler.")
        signed_off_at = store.utc_now()
        write_signoff(db, claim_id, handler_id, signed_off_at)
        return pay(db, claim_id, row["decision_cents"])


def write_signoff(db: Connection, claim_id: str, handler_id: str, signed_off_at: str):
    with store.batch_writes(db):
        db.execute(
            schema.signoffs.insert()
            .inline()
            .values(
                claim_id=claim_id,
                handler_id=handler_id,
                signed_off_at=signed_off_at,
            )
        )
        store.event(db, claim_id, f"Signed off by {handler_id}.")


def settle_legacy_signoffs() -> None:
    """Finish payments already authorized under the previous workflow."""
    claims, signoffs, payments = schema.claims, schema.signoffs, schema.payments
    with store.database() as db:
        pending = db.scalars(
            select(claims.c.id)
            .join(signoffs, signoffs.c.claim_id == claims.c.id)
            .outerjoin(payments, payments.c.claim_id == claims.c.id)
            .where(claims.c.status == "in_progress", payments.c.claim_id.is_(None))
        ).all()
    for claim_id in pending:
        with store.database(write=True, claim_id=claim_id) as db:
            row = store.detail_row(db, claim_id)
            if (
                row["signing_handler"]
                and row["paid_cents"] is None
                and not row["evaluation_copy"]
            ):
                pay(db, claim_id, row["decision_cents"])


@router.post("/sign-off", operation_id="sign_off")
def sign_off(claim_id: str, handler: Senior) -> dict:
    """Record a senior handler's sign-off and pay the approved amount once."""
    return save_signoff(claim_id, handler.handler_id)
