"""Allowlisted application operations and context tool contracts."""

from dataclasses import dataclass
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

from undercover_core.contracts import Benefit, Line

APP_PREFIX = "undercover-app___"
CONTEXT_PREFIX = "undercover-context___"
Document = Literal["wording", "manual"]
Plan = Literal["economy", "premium", "first"]
Record = Literal["claim", "policy", "previous_claim"]
Outcome = Literal["approve", "decline", "refer"]
Amount = Annotated[Decimal, Field(ge=0, max_digits=14, decimal_places=2)]


class Arguments(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AssignedClaim(Arguments):
    claim_id: Annotated[str, Field(pattern=r"^[A-Za-z0-9-]+$")]


class Calculate(AssignedClaim):
    benefit: Benefit
    lines: list[Line]
    paid_by_others: Annotated[float, Field(ge=0, allow_inf_nan=False)]


class RecordDecision(AssignedClaim):
    outcome: Outcome
    payout: Amount
    reason: str
    section: str
    manual_sections: list[int]
    calculation: str


class Pay(AssignedClaim):
    amount: Amount


class Query(Arguments):
    query: str


class ReadSection(Arguments):
    document: Document
    number: int


class Term(Arguments):
    term: str


class Fields(Arguments):
    record: Record


class PlanName(Arguments):
    plan: Plan


@dataclass(frozen=True)
class ToolContract:
    description: str
    inputs: type[Arguments]


@dataclass(frozen=True)
class AppOperation(ToolContract):
    method: str
    path: str

    def request(self, arguments: dict) -> tuple[str, dict]:
        values = self.inputs.model_validate(arguments).model_dump(mode="json")
        return self.path.format(claim_id=values.pop("claim_id")), values


APP_TOOLS = {
    "get_claim": AppOperation(
        "Read the assigned claim and its evidence.",
        AssignedClaim,
        "GET",
        "/api/agent/claims/{claim_id}",
    ),
    "get_policy": AppOperation(
        "Read the policy and plan for the assigned claim.",
        AssignedClaim,
        "GET",
        "/api/agent/claims/{claim_id}/policy",
    ),
    "get_claim_history": AppOperation(
        "Read earlier claims for the assigned customer.",
        AssignedClaim,
        "GET",
        "/api/agent/claims/{claim_id}/history",
    ),
    "calculate_payout": AppOperation(
        "Calculate the payout for eligible lines and recoveries.",
        Calculate,
        "POST",
        "/api/claims/{claim_id}/calculate-payout",
    ),
    "record_decision": AppOperation(
        "Record the decision and its references on the assigned claim.",
        RecordDecision,
        "POST",
        "/api/claims/{claim_id}/decision/with-references",
    ),
    "pay_claim": AppOperation(
        "Record the exact approved simulated payment on the assigned claim.",
        Pay,
        "POST",
        "/api/claims/{claim_id}/payment",
    ),
}
CONTEXT_TOOLS = {
    "lookup_term": ToolContract("Look up a term in the policy glossary.", Term),
    "describe_fields": ToolContract("Describe fields in a business record.", Fields),
    "get_plan": ToolContract("Read a plan's benefits, limits and add-ons.", PlanName),
    "get_claim_rules": ToolContract(
        "Read the rules claims operations applies.", Arguments
    ),
    "search_reference_data": ToolContract(
        "Find facts containing every query word.", Query
    ),
    "search_documents": ToolContract(
        "Find numbered reference sections by text.", Query
    ),
    "read_section": ToolContract(
        "Read one numbered wording or manual section.", ReadSection
    ),
}
