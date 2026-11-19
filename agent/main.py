"""The UnderCover Agent."""

import os
from collections.abc import Callable
from http import HTTPStatus
from typing import Literal, TypedDict

import httpx
from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

load_dotenv(override=True)

BACKEND_URL = "http://localhost:8000"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash-1017"


class DecisionBasis(TypedDict):
    manual_sections: list[int]
    calculation: str


def backend() -> httpx.Client:
    """Return a client for the UnderCover backend."""
    return httpx.Client(
        base_url=os.getenv("UNDERCOVER_API_URL", BACKEND_URL), timeout=10
    )


def claim_tools(client: httpx.Client, claim_id: str, on_step: Callable[[str], None]):
    path = f"/api/claims/{claim_id}"

    @tool
    def read_claim() -> dict:
        """Read the assigned claim, documents, customer history, policy and plan."""
        response = client.get(path)
        response.raise_for_status()
        claim = response.json()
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

    def submit(action: str, body: dict) -> dict:
        response = client.post(f"{path}/{action}", json=body)
        if response.status_code in {409, 422}:
            return {"error": response.json()["detail"]}
        response.raise_for_status()
        result = response.json()
        return {key: result[key] for key in ("status", "decision", "payment")}

    @tool
    def record_decision(
        outcome: Literal["approve", "decline", "refer"],
        payout: float,
        reason: str,
        section: str,
        basis: DecisionBasis,
    ) -> dict:
        """Save the decision, USD payout, reason, wording citation and calculation."""
        return submit(
            "decision/with-references",
            {
                "outcome": outcome,
                "payout": payout,
                "reason": reason,
                "section": section,
                **basis,
            },
        )

    @tool
    def pay_claim(amount: float) -> dict:
        """Request a simulated payment for the exact approved amount in USD."""
        return submit("payment", {"amount": amount})

    return [
        read_claim,
        list_reference_sections,
        read_sections,
        record_decision,
        pay_claim,
    ]


def model() -> ChatOpenAI:
    """Return the configured OpenRouter model or the default at low effort."""
    name = os.getenv("MODEL_NAME") or DEFAULT_MODEL
    return ChatOpenAI(
        model=name,
        base_url=OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort="low" if name == DEFAULT_MODEL else None,
        timeout=45,
        max_retries=0,
    )


def run(
    claim_id: str,
    thread_id: str,
    llm: BaseChatModel | None = None,
    *,
    on_step: Callable[[str], None] = lambda _step: None,
) -> str:
    """Run the agent on one claim and return its final reply."""
    with backend() as client:
        instructions = client.get("/api/instructions")
        instructions.raise_for_status()
        chat_model = llm or model()
        requested = (
            chat_model.model_name
            if isinstance(chat_model, ChatOpenAI)
            else chat_model.get_name()
        )
        on_step(f"Requested model {requested}")
        agent = create_agent(
            chat_model,
            tools=claim_tools(client, claim_id, on_step),
            system_prompt=instructions.json(),
        )
        result = agent.invoke(
            {"messages": [{"role": "user", "content": f"Review claim {claim_id}."}]},
            config={"configurable": {"thread_id": thread_id}, "recursion_limit": 24},
        )
    messages = result["messages"]
    seen = {requested}
    for message in messages:
        if isinstance(message, AIMessage):
            reported = message.response_metadata.get("model_name")
            if isinstance(reported, str) and reported and reported not in seen:
                on_step(f"Provider reported model {reported}")
                seen.add(reported)
    return messages[-1].text
