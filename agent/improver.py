"""Propose and evaluate changes with durable handler approval."""

import logging
from collections.abc import Callable

from langchain.agents import create_agent
from langchain.agents.middleware import HumanInTheLoopMiddleware, wrap_model_call
from langchain.agents.middleware.types import ModelRequest, ModelResponse
from langchain_core.messages import AIMessage, HumanMessage
from langchain_core.tools import tool
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.types import Command

from agent import main
from agent.improvement_evaluations import Evaluate, evaluate_version
from agent.improver_client import ImproverClient
from agent.tracing import improver_config
from agent.usage import reported_usage

logger = logging.getLogger(__name__)


def model():
    return main.model(parallel_tool_calls=False)


def instructions(recipe: str) -> str:
    return (
        "Improve the claim agent's general accuracy and explanations. It "
        "reads the claim, policy, "
        "prior claims, policy wording and claims manual through tools and "
        "has tools to find or "
        "read sections and calculate payouts. Propose general rules "
        "without naming a claim. "
        "Respect the business objectives and budget. The handler must "
        "approve every proposal. "
        "After an approved configuration change, test it with "
        "run_evaluation before proposing a recipe. "
        "After a recipe is approved, finish. Follow this recipe:\n\n" + recipe
    )


def tools_for(api: ImproverClient, execute: Evaluate):
    @tool
    def read_results() -> dict:
        """Read scores, evaluation mistakes, and weak explanations."""
        return api.request("results", method="GET")

    @tool
    def propose_change(
        instructions: str, model: str, reasoning_effort: str, reason: str
    ) -> str:
        """Propose instructions, an allowed model and effort, and a reason."""
        if api.status()["candidate"] is None:
            return "Choose a model and reasoning effort from the allowed list."
        return "The handler approved the candidate. Call run_evaluation to evaluate it."

    @tool
    def run_evaluation() -> str:
        """Evaluate the approved candidate on the evaluation and held-out sets."""
        state = api.status()
        if not state["candidate"]:
            return "There is no approved candidate to evaluate."
        if state["verdict"]:
            return state["verdict_reason"]
        complete = evaluate_version(api, execute, state["candidate"], baseline=False)
        result = api.request("verdict", {"complete": complete})
        return f"{result['verdict']}: {result['verdict_reason']}"

    @tool
    def propose_recipe(recipe: str, reason: str) -> str:
        """Propose the recipe for the next improvement round and give the reason."""
        if not api.status()["verdict"]:
            return "Finish the candidate evaluations before proposing a recipe."
        return "The handler approved the recipe."

    return [read_results, propose_change, run_evaluation, propose_recipe]


def accounting(api: ImproverClient):
    @wrap_model_call
    def account(
        request: ModelRequest,
        handler: Callable[[ModelRequest], ModelResponse],
    ) -> ModelResponse:
        api.request("reserve-call")
        response = handler(request)
        for reply in response.result:
            if (
                isinstance(reply, AIMessage)
                and (cost := reported_usage(reply)["cost"]) is not None
            ):
                api.request("cost", {"cost": cost})
        return response

    return account


def build(
    api: ImproverClient, execute: Evaluate, saver: BaseCheckpointSaver, recipe: str
):
    return create_agent(
        model=model(),
        system_prompt=instructions(recipe),
        tools=tools_for(api, execute),
        middleware=[
            accounting(api),
            HumanInTheLoopMiddleware(
                interrupt_on={
                    "propose_change": {
                        "allowed_decisions": ["approve", "reject"],
                        "when": lambda request: api.allowed(
                            "validate-change", request.tool_call["args"]
                        ),
                    },
                    "propose_recipe": {
                        "allowed_decisions": ["approve", "reject"],
                        "when": lambda _request: api.status()["verdict"] is not None,
                    },
                }
            ),
        ],
        checkpointer=saver,
    )


def can_resume_evaluation(saver: BaseCheckpointSaver, round_id: str) -> bool:
    """Require the saved evaluation tool call and its pending read timeout."""
    saved = saver.get_tuple({"configurable": {"thread_id": round_id}})
    if saved is None:
        return False
    messages = saved.checkpoint["channel_values"].get("messages", [])
    last = messages[-1] if messages else None
    return (
        isinstance(last, AIMessage)
        and [call["name"] for call in last.tool_calls] == ["run_evaluation"]
        and any(
            channel == "__error__" and str(error).startswith("ReadTimeout(")
            for _, channel, error in saved.pending_writes or []
        )
    )


def run(
    round_id: str,
    execute: Evaluate,
    saver: BaseCheckpointSaver,
    review: dict | None = None,
    *,
    resume_evaluation: bool = False,
) -> None:
    with main.backend() as client:
        api = ImproverClient(client, round_id)
        try:
            if review is None and not resume_evaluation:
                run_baseline(api, execute)
            state = api.status()
            graph = build(api, execute, saver, state["recipe"])
            config = improver_config(round_id)
            if resume_evaluation:
                result = graph.invoke(None, config, durability="sync")
            elif review is None:
                result = graph.invoke(
                    {"messages": [HumanMessage(content="Run the improvement recipe.")]},
                    config,
                    durability="sync",
                )
            else:
                decision = (
                    {"type": "approve"}
                    if review["approved"]
                    else {"type": "reject", "message": review["reason"]}
                )
                result = graph.invoke(
                    Command(resume={"decisions": [decision]}), config, durability="sync"
                )
            pending = result.get("__interrupt__")
            if pending:
                action = pending[0].value["action_requests"][0]
                kind = "change" if action["name"] == "propose_change" else "recipe"
                api.request(kind, action["args"])
            else:
                api.request("verdict", {"complete": False})
                api.progress("finished")
        except Exception:
            logger.exception("Improvement round %s could not continue.", round_id)
            api.request("fail")


def run_baseline(api: ImproverClient, execute: Evaluate) -> None:
    state = api.status()
    if not evaluate_version(api, execute, state["baseline"], baseline=True):
        msg = "The round could not finish its baseline evaluations."
        raise RuntimeError(msg)
    api.progress("working")
