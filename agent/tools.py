"""Evidence, calculation and decision drafting tools for one claim."""

from collections.abc import Callable
from typing import Annotated, Literal, TypedDict

from langchain_core.messages import ToolMessage
from langchain_core.tools import InjectedToolCallId, StructuredTool, tool
from langgraph.types import Command

from agent.memory import CustomerMemory
from agent.tool_routes import ClaimRoute
from undercover_core.activity import ToolEvent
from undercover_core.contracts import Benefit, Line
from undercover_core.mcp_client import ToolRefusal
from undercover_core.tool_contracts import (
    APP_TOOLS,
    CONTEXT_TOOLS,
    Arguments,
    ToolContract,
)


class DecisionBasis(TypedDict):
    manual_sections: list[int]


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
    """Submit the decision, USD payout, reason and numbered reference citations."""
    draft = {
        "outcome": decision["outcome"],
        "payout": decision["payout"],
        "reason": decision["reason"],
        "section": decision["section"],
        "manual_sections": decision["basis"]["manual_sections"],
    }
    return Command(
        update={
            "draft": draft,
            "messages": [
                ToolMessage(content="Decision submitted.", tool_call_id=call_id)
            ],
        }
    )


def wrapped_tool(name: str, spec: ToolContract, request: Callable):
    def run(**values):
        try:
            return request(name, values)
        except ToolRefusal as error:
            return {"error": error.reason, "source": error.source}

    return StructuredTool.from_function(
        run,
        name=name,
        description=spec.description,
        args_schema=spec.inputs,
    )


def memory_tool(route: ClaimRoute, memory: CustomerMemory, actor: str):
    @tool
    def search_memory(query: str) -> list[dict] | dict:
        """Search notes about this customer's earlier claims."""
        try:
            results = memory.search(actor, route.claim_id, query)
        except Exception:
            reason = "Customer memory is temporarily unavailable."
            route.emit(
                ToolEvent(
                    kind="refusal",
                    name="search_memory",
                    main_input=query[:200],
                    source="memory",
                    message=reason,
                    lookups=[],
                )
            )
            return {"error": reason, "source": "memory"}
        claims = ", ".join(dict.fromkeys(result["claim_id"] for result in results))
        message = f"Found notes from {claims}." if claims else "Found no earlier notes."
        route.emit(
            ToolEvent(
                kind="memory_search",
                name="search_memory",
                main_input=query[:200],
                source="memory",
                message=message,
                lookups=[],
            )
        )
        return results

    return search_memory


def claim_tools(route: ClaimRoute, on_step: Callable[[str], None]):
    def get_claim() -> dict:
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
            return route.context("search_documents", {"query": ""})["matches"]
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

    visible = [
        tool(get_claim),
        *[
            wrapped_tool(
                name, ToolContract(APP_TOOLS[name].description, Arguments), route.app
            )
            for name in ("get_policy", "get_claim_history")
        ],
        *[
            wrapped_tool(name, spec, route.context)
            for name, spec in CONTEXT_TOOLS.items()
        ],
        payout_tool(route, on_step),
        record_decision,
    ]
    legacy = [
        StructuredTool.from_function(
            get_claim,
            name="read_claim",
            description=APP_TOOLS["get_claim"].description,
            args_schema=Arguments,
        ),
        list_reference_sections,
        read_sections,
    ]
    return visible, legacy
