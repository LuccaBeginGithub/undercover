"""Plan and delegate a queue run."""

import json
from http import HTTPStatus

import httpx
from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from agent import main

CLAIM_REVIEW_TIMEOUT = 660


def queue_tools(client: httpx.Client, path: str):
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
        response = client.post(
            path + "/work", json={"claim_id": claim_id}, timeout=CLAIM_REVIEW_TIMEOUT
        )
        return result(response)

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


def run(run_id: str, target: int, llm: BaseChatModel | None = None) -> None:
    """Run one queue agent with lightweight results from each claim."""
    with main.backend() as client:
        instructions = client.get("/api/instructions/queue")
        instructions.raise_for_status()
        path = f"/api/queue-review/runs/{run_id}"
        agent = create_agent(
            llm or main.model(),
            tools=queue_tools(client, path),
            system_prompt=instructions.json(),
        )
        config = RunnableConfig(
            configurable={"thread_id": run_id}, recursion_limit=24 + 8 * target
        )
        first = agent.invoke(
            {"messages": [HumanMessage(content="Plan and work the claims queue.")]},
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
