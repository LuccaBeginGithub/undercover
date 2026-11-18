"""The UnderCover Agent."""

import os
from collections.abc import Callable
from typing import Literal

import httpx
from dotenv import load_dotenv
from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from pydantic import SecretStr

load_dotenv(override=True)

BACKEND_URL = "http://localhost:8000"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "openai/gpt-6-luna"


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
        on_step("Read claim, documents, policy and history.")
        return response.json()

    @tool
    def read_wording() -> str:
        """Read the full policy wording used for this review."""
        response = client.get("/api/policy-wording")
        response.raise_for_status()
        on_step("Read the policy wording.")
        return response.json()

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
    ) -> dict:
        """Save the outcome, USD payout, explanation and cited policy section."""
        return submit(
            "decision",
            {
                "outcome": outcome,
                "payout": payout,
                "reason": reason,
                "section": section,
            },
        )

    @tool
    def pay_claim(amount: float) -> dict:
        """Request a simulated payment for the exact approved amount in USD."""
        return submit("payment", {"amount": amount})

    return [read_claim, read_wording, record_decision, pay_claim]


def model() -> ChatOpenAI:
    """Return the model named in MODEL_NAME, or GPT-6 Luna by default."""
    name = os.getenv("MODEL_NAME")
    return ChatOpenAI(
        model=name or DEFAULT_MODEL,
        base_url=OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=None if name else "low",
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
        agent = create_agent(
            llm or model(),
            tools=claim_tools(client, claim_id, on_step),
            system_prompt=instructions.json(),
        )
        result = agent.invoke(
            {"messages": [{"role": "user", "content": f"Review claim {claim_id}."}]},
            config={"configurable": {"thread_id": thread_id}},
        )
    return result["messages"][-1].text
