"""Plan and delegate a queue run."""

import json
from collections.abc import Callable
from http import HTTPStatus

import httpx
from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from agent import main


def queue_tools(client: httpx.Client, path: str, delegate: Callable[[str, str], dict]):
    @tool
    def list_waiting() -> dict:
        """List eligible waiting claim IDs, claim types, and the run target."""
        response = client.get(path + "/waiting")
        response.raise_for_status()
        return response.json()

    @tool
    def write_todos(claim_ids: list[str]) -> dict:
        """Save claim IDs in your chosen order, including every started claim."""
        response = client.put(path + "/plan", json={"claim_ids": claim_ids})
        return result(response)

    @tool
    def work_claim(claim_id: str) -> dict:
        """Delegate one waiting to-do item to a fresh claim agent."""
        response = client.post(path + "/work", json={"claim_id": claim_id})
        ticket = result(response)
        if "error" in ticket:
            return ticket
        return delegate(claim_id, ticket["thread_id"])

    @tool
    def check_remaining() -> dict:
        """Check for unfinished claims and unused slots before finishing."""
        return remaining(client, path)

    return [list_waiting, write_todos, work_claim, check_remaining]


def remaining(client: httpx.Client, path: str) -> dict:
    response = client.get(path + "/remaining")
    response.raise_for_status()
    return response.json()


def result(response: httpx.Response) -> dict:
    if response.status_code == HTTPStatus.CONFLICT:
        return {"error": response.json()["detail"]}
    response.raise_for_status()
    return response.json()


def run(
    run_id: str,
    target: int,
    delegate: Callable[[str, str], dict],
    llm: BaseChatModel | None = None,
    *,
    saved_items: list[dict] | None = None,
) -> None:
    """Run one queue agent with lightweight results from each claim."""
    with main.backend() as client:
        instructions = client.get("/api/instructions/queue")
        instructions.raise_for_status()
        path = f"/api/queue-review/runs/{run_id}"
        agent = create_agent(
            llm or main.model(),
            tools=queue_tools(client, path, delegate),
            system_prompt=instructions.json(),
        )
        config = RunnableConfig(
            configurable={"thread_id": run_id}, recursion_limit=24 + 8 * target
        )
        prompt = "Plan and work the claims queue."
        if saved_items:
            prompt += " Continue in the saved order from these items: " + json.dumps(
                saved_items
            )
        first = agent.invoke(
            {"messages": [HumanMessage(content=prompt)]},
            config=config,
        )
        check = remaining(client, path)
        if not check["complete"]:
            direction = "Continue this run using the remaining work: "
            agent.invoke(
                {
                    "messages": [
                        *first["messages"],
                        HumanMessage(content=direction + json.dumps(check)),
                    ]
                },
                config=config,
            )
