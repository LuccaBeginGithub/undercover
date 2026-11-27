"""The private agent service's HTTP work contract."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Identifier = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)
]


class Operation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Health(Operation):
    operation: Literal["health"]


class ClaimInvocation(Operation):
    operation: Literal["resume_claim", "review_claim"]
    claim_id: Identifier


class RunInvocation(Operation):
    operation: Literal["work_run"]
    run_id: Identifier


class RoundInvocation(Operation):
    operation: Literal["work_round", "recover_round"]
    round_id: Identifier


class ReviewInvocation(Operation):
    operation: Literal["carry_round_on"]
    round_id: Identifier
    proposal_id: Identifier


Invocation = Annotated[
    Health | ClaimInvocation | RunInvocation | RoundInvocation | ReviewInvocation,
    Field(discriminator="operation"),
]
