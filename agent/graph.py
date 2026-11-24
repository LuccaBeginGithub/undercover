"""Checkpointed nodes for one claim review."""

import json
from collections.abc import Callable
from http import HTTPStatus
from typing import Annotated, TypedDict

import httpx
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.prebuilt import ToolNode
from langgraph.types import Command, interrupt

from agent.tools import claim_tools
from agent.usage import reported_usage


class ModelBudgetExceeded(RuntimeError):
    """The claim attempt has exhausted its model calls."""


class ClaimState(TypedDict):
    claim_id: str
    thread_id: str
    messages: Annotated[list[AnyMessage], add_messages]
    draft: dict | None
    recorded: dict


def after_model(state: ClaimState) -> str:
    last = state["messages"][-1]
    return "tools" if isinstance(last, AIMessage) and last.tool_calls else END


def after_tools(state: ClaimState) -> str:
    return "record" if state.get("draft") else "model"


def after_record(state: ClaimState) -> str:
    record = state.get("recorded")
    if not record:
        return "model"
    if record["decision"]["outcome"] != "approve" or record["payment"]:
        return END
    return "approval" if record["status"] == "waiting_for_sign_off" else "pay"


def after_start(state: ClaimState) -> str:
    return after_record(state) if state.get("recorded") else "model"


def wait_for_signoff(state: ClaimState) -> None:
    interrupt(
        {
            "claim_id": state["claim_id"],
            "payout": state["recorded"]["decision"]["payout"],
        }
    )


def settlement_fields(claim: dict) -> dict:
    return {key: claim[key] for key in ("status", "decision", "payment")}


class ClaimReview:
    def __init__(
        self,
        client: httpx.Client,
        claim_id: str,
        thread_id: str,
        llm: BaseChatModel,
        report: Callable[[str], None],
    ):
        self.client = client
        self.claim_id = claim_id
        self.thread_id = thread_id
        self.path = f"/api/claims/{claim_id}"
        self.report = report
        self.tools = claim_tools(client, claim_id, report)
        self.model = llm.bind_tools(self.tools, parallel_tool_calls=False)
        self.requested_model = getattr(llm, "model_name", None) or llm.get_name()

    def ask_model(self, state: ClaimState, config: RunnableConfig) -> dict:
        reserved = self.client.post(f"/api/agent/threads/{self.thread_id}/model-call")
        if reserved.status_code == HTTPStatus.CONFLICT:
            raise ModelBudgetExceeded("The review used all 30 model calls.")
        reserved.raise_for_status()
        instructions = config.get("configurable", {}).get("instructions")
        if instructions is None:
            response = self.client.get("/api/instructions")
            response.raise_for_status()
            instructions = response.json()
        reply = self.model.invoke(
            [SystemMessage(content=instructions), *state["messages"]], config
        )
        number = reserved.json()["calls"]
        if isinstance(reply, AIMessage):
            if work_id := config.get("configurable", {}).get("work_id"):
                self.client.put(
                    f"/api/agent/work-slices/{work_id}/calls/{number}",
                    json=reported_usage(reply),
                ).raise_for_status()
            reported = reply.response_metadata.get("model_name")
            if reported and reported != self.requested_model:
                self.report(f"Provider reported model {reported}")
        self.report(f"Completed model call {number}.")
        return {"messages": [reply]}

    def record(self, state: ClaimState) -> dict:
        response = self.client.post(
            f"{self.path}/decision/with-references", json=state["draft"]
        )
        if response.status_code in {
            HTTPStatus.CONFLICT,
            HTTPStatus.UNPROCESSABLE_ENTITY,
        }:
            self.report("The backend refused the submitted decision.")
            detail = json.dumps(response.json()["detail"])
            return {
                "draft": None,
                "messages": [HumanMessage(content=f"Decision refused: {detail}")],
            }
        response.raise_for_status()
        return {"recorded": settlement_fields(response.json()), "draft": None}

    def pay(self, state: ClaimState) -> dict:
        payout = state["recorded"]["decision"]["payout"]
        response = self.client.post(f"{self.path}/payment", json={"amount": payout})
        response.raise_for_status()
        return {"recorded": settlement_fields(response.json())}

    def compile(self, saver: BaseCheckpointSaver):
        builder = StateGraph(ClaimState)
        builder.add_node("model", self.ask_model)
        builder.add_node("tools", ToolNode(self.tools))
        builder.add_node("record", self.record)
        builder.add_node("approval", wait_for_signoff)
        builder.add_node("pay", self.pay)
        builder.add_conditional_edges(
            START, after_start, ["model", "approval", "pay", END]
        )
        builder.add_conditional_edges("model", after_model, ["tools", END])
        builder.add_conditional_edges("tools", after_tools, ["record", "model"])
        builder.add_conditional_edges(
            "record", after_record, ["approval", "pay", "model", END]
        )
        builder.add_edge("approval", "pay")
        builder.add_edge("pay", END)
        return builder.compile(checkpointer=saver)

    def read_claim(self) -> dict:
        response = self.client.get(self.path)
        response.raise_for_status()
        return response.json()

    def initial_state(self, claim: dict) -> ClaimState:
        initial = ClaimState(
            claim_id=self.claim_id,
            thread_id=self.thread_id,
            draft=None,
            recorded={},
            messages=[HumanMessage(content=f"Review claim {self.claim_id}.")],
        )
        if claim["decision"]:
            initial["recorded"] = settlement_fields(claim)
        else:
            self.report(f"Requested model {self.requested_model}")
        return initial

    def run(
        self,
        saver: BaseCheckpointSaver,
        config: RunnableConfig,
        *,
        signoff: dict | None = None,
    ) -> str:
        graph = self.compile(saver)
        saved = graph.get_state(config)
        if not saved.values:
            initial = self.initial_state(self.read_claim())
            result = graph.invoke(initial, config, durability="sync")
        elif saved.interrupts:
            signed = signoff or self.read_claim()["signoff"]
            result = (
                graph.invoke(Command(resume=signed), config, durability="sync")
                if signed
                else saved.values
            )
        elif saved.next and not saved.interrupts:
            result = graph.invoke(None, config, durability="sync")
        else:
            result = saved.values

        if result.get("__interrupt__"):
            signoff = self.read_claim()["signoff"]
            if signoff:
                result = graph.invoke(
                    Command(resume=signoff), config, durability="sync"
                )
        messages = result.get("messages", [])
        return messages[-1].text if messages else ""
