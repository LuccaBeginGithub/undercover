"""The UnderCover Agent."""

import os
import re
from collections.abc import Callable
from typing import Literal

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
    def read_wording() -> str:
        """Read the full policy wording used for this review."""
        response = client.get("/api/policy-wording")
        response.raise_for_status()
        wording = response.json()
        version = re.search(r"^Version ([^,\n]+)", wording, re.MULTILINE)
        suffix = f" version {version[1].strip()}" if version else ""
        on_step(f"Read the policy wording{suffix}.")
        return wording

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
    """Return the configured OpenRouter model or the pilot default."""
    return ChatOpenAI(
        model=os.getenv("MODEL_NAME") or DEFAULT_MODEL,
        base_url=OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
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
            config={"configurable": {"thread_id": thread_id}},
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
