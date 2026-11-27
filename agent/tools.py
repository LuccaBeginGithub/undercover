"""Evidence, calculation and decision drafting tools for one claim."""

from collections.abc import Callable
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import ToolMessage
from langchain_core.tools import InjectedToolCallId, tool
from langgraph.types import Command

from agent.tool_routes import ClaimRoute
from undercover_core.contracts import Benefit, Line
from undercover_core.mcp_client import ToolRefusal


class DecisionBasis(TypedDict):
    manual_sections: list[int]
    calculation: str


def payout_tool(route: ClaimRoute, on_step: Callable[[str], None]):
    @tool
    def calculate_payout(
        benefit: Benefit, lines: list[Line], paid_by_others: float
    ) -> dict:
        """Calculate an approved claim using eligible lines and recoveries in USD."""
        try:
            result = route.app(
                "calculate_payout",
                {
                    "benefit": benefit,
                    "lines": [line.model_dump() for line in lines],
                    "paid_by_others": paid_by_others,
                },
            )
        except ToolRefusal as error:
            return {"error": error.reason, "source": error.source}
        on_step("Calculated payout using the policy limits.")
        return result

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


def claim_tools(route: ClaimRoute, on_step: Callable[[str], None]):
    @tool
    def read_claim() -> dict:
        """Read the assigned claim, documents, customer history, policy and plan."""
        try:
            claim = route.app("get_claim", {})
        except ToolRefusal as error:
            return {"error": error.reason, "source": error.source}
        policy_id = claim["policy"]["policy_id"]
        plan_name = claim["plan"]["name"]
        on_step(f"Read policy {policy_id} ({plan_name}), documents and history.")
        return claim

    @tool
    def list_reference_sections():
        """List the titles and numbers of policy wording and manual sections."""
        try:
            return route.context("search_documents", {"query": ""})
        except ToolRefusal as error:
            return {"error": error.reason, "source": error.source}

    @tool
    def read_sections(
        document: Literal["wording", "manual"], numbers: list[int]
    ) -> list[dict]:
        """Read the chosen numbered sections of one document from the index."""
        results = []
        label = "policy wording" if document == "wording" else "claims manual"
        for number in dict.fromkeys(numbers):
            try:
                section = route.context(
                    "read_section", {"document": document, "number": number}
                )
            except ToolRefusal as error:
                results.append(
                    {"number": number, "error": error.reason, "source": error.source}
                )
                continue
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
        payout_tool(route, on_step),
        record_decision,
    ]
