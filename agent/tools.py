"""Evidence, calculation and decision drafting tools for one claim."""

from collections.abc import Callable
from http import HTTPStatus
from typing import Annotated, Literal, TypedDict

import httpx
from langchain_core.messages import ToolMessage
from langchain_core.tools import InjectedToolCallId, tool
from langgraph.types import Command

from undercover_core.contracts import Benefit, Line


class DecisionBasis(TypedDict):
    manual_sections: list[int]
    calculation: str


def payout_tool(client: httpx.Client, path: str, on_step: Callable[[str], None]):
    @tool
    def calculate_payout(
        benefit: Benefit, lines: list[Line], paid_by_others: float
    ) -> dict:
        """Calculate an approved claim using eligible lines and recoveries in USD."""
        response = client.post(
            f"{path}/calculate-payout",
            json={
                "benefit": benefit,
                "lines": [line.model_dump() for line in lines],
                "paid_by_others": paid_by_others,
            },
        )
        if response.status_code == HTTPStatus.UNPROCESSABLE_ENTITY:
            return {"error": response.json()["detail"]}
        response.raise_for_status()
        on_step("Calculated payout using the policy limits.")
        return response.json()

    return calculate_payout


class DraftDecision(TypedDict):
    outcome: Literal["approve", "decline", "refer"]
    payout: float
    reason: str
    section: str
    basis: DecisionBasis


@tool
def record_decision(
    decision: DraftDecision, call_id: Annotated[str, InjectedToolCallId]
) -> Command:
    """Submit the decision, USD payout, reason, wording citation and calculation."""
    draft = {
        "outcome": decision["outcome"],
        "payout": decision["payout"],
        "reason": decision["reason"],
        "section": decision["section"],
        **decision["basis"],
    }
    return Command(
        update={
            "draft": draft,
            "messages": [
                ToolMessage(content="Decision submitted.", tool_call_id=call_id)
            ],
        }
    )


def claim_tools(client: httpx.Client, claim_id: str, on_step: Callable[[str], None]):
    path = f"/api/claims/{claim_id}"

    @tool
    def read_claim() -> dict:
        """Read the assigned claim, documents, customer history, policy and plan."""
        claim = claim_evidence(client, claim_id)
        policy_id = claim["policy"]["policy_id"]
        plan_name = claim["plan"]["name"]
        on_step(f"Read policy {policy_id} ({plan_name}), documents and history.")
        return claim

    @tool
    def list_reference_sections() -> list[dict]:
        """List the titles and numbers of policy wording and manual sections."""
        response = client.get("/api/reference-sections")
        response.raise_for_status()
        return response.json()

    @tool
    def read_sections(
        document: Literal["wording", "manual"], numbers: list[int]
    ) -> list[dict]:
        """Read the chosen numbered sections of one document from the index."""
        results = []
        label = "policy wording" if document == "wording" else "claims manual"
        for number in dict.fromkeys(numbers):
            response = client.get(f"/api/reference-sections/{document}/{number}")
            if response.status_code == HTTPStatus.NOT_FOUND:
                results.append({"number": number, "error": response.json()["detail"]})
                continue
            response.raise_for_status()
            section = response.json()
            on_step(
                f"Read {label} {section['version']}, section {number}: "
                f"{section['title']}."
            )
            results.append(section)
        return results

    return [
        read_claim,
        list_reference_sections,
        read_sections,
        payout_tool(client, path, on_step),
        record_decision,
    ]


def claim_evidence(client: httpx.Client, claim_id: str) -> dict:
    response = client.get(f"/api/agent/claims/{claim_id}")
    response.raise_for_status()
    return response.json()
