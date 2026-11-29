"""Typed Copilot inputs and the names it may expose to a model."""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

from undercover_core.contracts import Concurrency
from undercover_core.tool_contracts import Arguments, AssignedClaim, Query, ToolContract

Identifier = Annotated[
    str, StringConstraints(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9-]+$")
]
Message = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=8000)
]
ToolStatus = Literal["working", "done", "refused", "failed"]
ToolKind = Literal["claim", "customer", "context", "work", "memory", "action"]


class RunId(Arguments):
    run_id: Identifier


class PolicyId(Arguments):
    policy_id: Identifier


class QueueRead(Arguments):
    referral_ids: Annotated[list[Identifier], Field(min_length=1)] | None = None


COPILOT_READS = {
    "list_claims": ToolContract(
        "Read the queue, or get the recorded referral reasons for supplied claim IDs.",
        QueueRead,
    ),
    "get_claim": ToolContract(
        "Read a queue claim, its evidence and decision history.", AssignedClaim
    ),
    "get_claim_activity": ToolContract(
        "Read the agent's steps on a queue claim.", AssignedClaim
    ),
    "get_policy": ToolContract("Read a policy by its policy ID.", PolicyId),
    "find_customer": ToolContract("Find a customer by name or customer ID.", Query),
    "latest_dispatch": ToolContract("Read the latest dispatch summary.", Arguments),
    "read_dispatch": ToolContract("Read one dispatch by the run ID.", RunId),
    "list_evaluations": ToolContract("List aggregate evaluation results.", Arguments),
    "read_evaluation": ToolContract(
        "Read aggregate evaluation measures by run ID.", RunId
    ),
    "get_settings": ToolContract(
        "Read approval limit, objectives and concurrency.", Arguments
    ),
}
READ_KINDS: dict[str, ToolKind] = {
    "list_claims": "claim",
    "get_claim": "claim",
    "get_claim_activity": "claim",
    "get_policy": "customer",
    "find_customer": "customer",
    "get_settings": "work",
}

ActionName = Literal[
    "start_dispatch", "start_evaluation", "send_back_claim", "sign_off_claim"
]
COPILOT_ACTIONS: dict[ActionName, ToolContract] = {
    "start_dispatch": ToolContract(
        "Start the dispatch requested by the handler.", Arguments
    ),
    "start_evaluation": ToolContract(
        "Start the evaluation requested by the handler.", Arguments
    ),
    "send_back_claim": ToolContract(
        "Send a held decision back with the handler's note.", Arguments
    ),
    "sign_off_claim": ToolContract(
        "Ask the handler to confirm a held payment.", Arguments
    ),
}


class ReadTool(BaseModel):
    name: str
    inputs: dict


class NewTurn(BaseModel):
    message: Message


class Confirm(BaseModel):
    confirmation_id: Identifier
    approved: bool


class Receipt(BaseModel):
    generation: Identifier


class StepUpdate(Receipt):
    step_id: Identifier
    kind: ToolKind
    name: str = Field(max_length=120)
    main_input: str = Field(max_length=300)
    inputs: str = Field(max_length=2500)
    status: ToolStatus
    result: str | None = Field(max_length=6000)
    reason: str | None = Field(max_length=1000)


class PilotMeasure(BaseModel):
    criterion: str
    target: str
    actual: str | None
    met: bool | None


class PilotReport(BaseModel):
    criteria: list[PilotMeasure]
    evaluation_id: str | None
    detail: str | None
    all_met: bool | None


class PaymentAudit(BaseModel):
    approval_limit_cents: int
    over_limit: int
    matched_signoffs: int


class TurnResult(Receipt):
    answer: str | None = Field(max_length=24000)
    error: str | None = Field(max_length=1000)
    report: PilotReport | None


class ModelUsage(Receipt):
    calls: Annotated[int, Field(ge=0, le=25)]
    cost: Annotated[float, Field(ge=0, allow_inf_nan=False)]


class ActionRequest(Receipt):
    name: ActionName


class ActivityGrant(BaseModel):
    name: ActionName
    claim_id: str | None = None
    note: str | None = None
    concurrency: Concurrency | None = None
    dataset: Literal["evaluation", "held_out"] = "evaluation"
    tiny: bool = False
    wait: bool = False
    report: bool = False
    another: bool = False


class WorkerTurn(Receipt):
    operation: Literal["turn", "confirm"]
    conversation_id: Identifier
    turn_id: Identifier
    handler_id: Identifier
