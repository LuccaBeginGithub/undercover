"""Quote a payout using the assigned claim's policy."""

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from backend import store
from backend.payout import Benefit, Line, Payout, work_out_payout
from undercover_core.service_auth import require_agent

router = APIRouter(
    prefix="/api/claims/{claim_id}", dependencies=[Depends(require_agent)]
)


class PayoutRequest(BaseModel):
    benefit: Benefit
    lines: list[Line]
    paid_by_others: Annotated[float, Field(ge=0, allow_inf_nan=False)]


@router.post("/calculate-payout", operation_id="calculate_payout")
def calculate_payout(claim_id: str, request: PayoutRequest) -> Payout:
    """Calculate the payout for eligible lines under the claim's policy."""
    with store.database() as db:
        policy = {
            **store.detail(db, claim_id)["policy"],
            "payout_rules": store.setting(db, "plan_rules"),
        }
        limit = store.setting(db, "limit_cents") / 100
    return work_out_payout(
        policy, request.benefit, request.lines, request.paid_by_others, limit
    )
