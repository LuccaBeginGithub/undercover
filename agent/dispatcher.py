"""Fan out claim IDs without a model or a shared claim checkpoint."""

import logging
from collections.abc import Callable
from typing import TypedDict, cast

from langchain_core.exceptions import ModelRateLimitError, ModelTimeoutError
from langchain_core.runnables.config import set_config_context
from langgraph.errors import NodeError
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import StateNode
from langgraph.types import RetryPolicy, Send

TRANSIENT_ERRORS = (ModelRateLimitError, ModelTimeoutError)
logger = logging.getLogger(__name__)


class Dispatch(TypedDict):
    claim_ids: list[str]


class Assignment(TypedDict):
    claim_id: str


def dispatch(
    list_claims: Callable[[], list[str]],
    work_claim: Callable[[str, str], None],
    run_id: str,
    concurrency: int,
) -> None:
    def list_work(state: Dispatch) -> Dispatch:
        return {"claim_ids": list_claims()}

    def fan_out(state: Dispatch) -> list[Send]:
        return [
            Send("worker", Assignment(claim_id=claim_id))
            for claim_id in state["claim_ids"]
        ]

    def worker(state: Assignment) -> dict:
        # The claim graph owns its trace root and checkpoint configuration.
        with set_config_context({}) as context:
            context.run(work_claim, state["claim_id"], run_id)
        return {}

    handled: list[BaseException] = []

    def on_failure(state: Assignment, error: NodeError) -> dict:
        handled.append(error.error)
        logger.warning(
            "Run %s left %s for later (%s).",
            run_id,
            state["claim_id"],
            type(error.error).__name__,
        )
        return {}

    graph = StateGraph(Dispatch)
    graph.add_node("list_work", list_work)
    graph.add_node(
        "worker",
        worker,
        retry_policy=RetryPolicy(
            retry_on=TRANSIENT_ERRORS,
            max_attempts=3,
            initial_interval=1,
        ),
        error_handler=cast(StateNode[Assignment, None], on_failure),
    )
    graph.add_edge(START, "list_work")
    graph.add_conditional_edges("list_work", fan_out, ["worker"])
    graph.add_edge("worker", END)
    try:
        graph.compile().invoke({"claim_ids": []}, {"max_concurrency": concurrency})
    except Exception as exc:
        # The sync executor can re-raise a worker error after its handler ran.
        if not any(exc is error for error in handled):
            raise
