"""Checkpointed nodes for one claim review."""

import logging
from collections.abc import Callable
from http import HTTPStatus
from typing import Annotated, NotRequired, TypedDict

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode
from langgraph.types import Command, StateSnapshot, interrupt

from agent import screening
from agent.memory import CustomerMemory
from agent.tool_routes import ClaimRoute
from agent.tools import claim_tools, memory_tool
from agent.usage import reported_usage
from undercover_core.activity import ToolEvent
from undercover_core.mcp_client import ToolRefusal

logger = logging.getLogger(__name__)


class ModelBudgetExceeded(RuntimeError):
    """The claim attempt has exhausted its model calls."""


class ClaimState(TypedDict):
    claim_id: str
    thread_id: str
    messages: Annotated[list[AnyMessage], add_messages]
    draft: dict | None
    recorded: dict
    screening: NotRequired[dict]
    screening_reported: NotRequired[bool]
    evaluation: NotRequired[bool]
    revision_id: NotRequired[int]


def after_model(state: ClaimState) -> str:
    if "screening" in state and not state.get("screening_reported"):
        return "screen_result"
    last = state["messages"][-1]
    return "tools" if isinstance(last, AIMessage) and last.tool_calls else END


def after_tools(state: ClaimState) -> str:
    return "record" if state.get("draft") else "model"


def after_record(state: ClaimState) -> str:
    record = state.get("recorded")
    if not record:
        return "model"
    if record["status"] == "waiting_for_sign_off":
        return END if state.get("evaluation") else "approval"
    if record["decision"]["outcome"] != "approve" or record["payment"]:
        return "remember"
    return "pay"


def after_start(state: ClaimState) -> str:
    return after_record(state) if state.get("recorded") else "screen"


def after_screen_result(state: ClaimState) -> str:
    return END if state.get("recorded") else "model"


def wait_for_signoff(state: ClaimState) -> dict:
    answer = interrupt(
        {
            "claim_id": state["claim_id"],
            "payout": state["recorded"]["decision"]["payout"],
        }
    )
    if revision := answer.get("revision"):
        return review_revision(revision)
    return {"recorded": answer}


def review_revision(revision: dict) -> dict:
    return {
        "revision_id": revision["id"],
        "draft": None,
        "recorded": {},
        "messages": [
            HumanMessage(
                id=f"handler-review-{revision['id']}",
                content=(
                    f"Senior handler {revision['handler_name']} "
                    "sent back the decision. "
                    "Review their note against the policy wording and claims manual. "
                    "If the request is unsupported, refer the claim and explain why. "
                    "Read the relevant sections and save a fresh calculation "
                    "for any approval.\n\n"
                    f"Handler note:\n{revision['note']}"
                ),
            )
        ],
    }


def after_approval(state: ClaimState) -> str:
    return "remember" if state["recorded"] else "model"


def after_payment(state: ClaimState) -> str:
    if state["recorded"]["status"] == "waiting_for_sign_off":
        return END if state.get("evaluation") else "approval"
    return "remember"


def settlement_fields(claim: dict) -> dict:
    return {key: claim[key] for key in ("status", "decision", "payment")}


class ClaimReview:
    def __init__(
        self,
        route: ClaimRoute,
        llm: BaseChatModel,
        report: Callable[[str], None],
        checker: Callable[[], screening.Check],
        *,
        memory: CustomerMemory | None = None,
    ):
        self.route = route
        self.client = route.client
        self.claim_id = route.claim_id
        self.report = report
        self.checker = checker
        self.memory = memory
        self.tools, self.legacy_tools = claim_tools(route, report)
        if memory is not None:
            claim = self.read_claim()
            if claim["evaluation_copy"]:
                self.memory = None
            else:
                actor = claim["customer"]["customer_id"]
                self.tools.append(memory_tool(route, memory, actor))
        self.model = llm.bind_tools(self.tools, parallel_tool_calls=False)
        self.requested_model = getattr(llm, "model_name", None) or llm.get_name()

    def reserve_call(self, config: RunnableConfig) -> int:
        settings = config.get("configurable", {})
        thread_id = settings.get("review_budget") or settings["thread_id"]
        reserved = self.client.post(f"/api/agent/threads/{thread_id}/model-call")
        if reserved.status_code == HTTPStatus.CONFLICT:
            raise ModelBudgetExceeded("The review used all 30 model calls.")
        reserved.raise_for_status()
        return reserved.json()["calls"]

    def screen(self, state: ClaimState, config: RunnableConfig) -> dict:
        try:
            return {"screening": self.check_evidence(config).model_dump()}
        except Exception:
            self.report("Security check failed. The claim model did not review it.")
            raise

    def check_evidence(self, config: RunnableConfig) -> screening.Screening:
        check = self.checker()
        messages = screening.messages_for(self.read_claim())
        for _ in range(screening.MAX_ATTEMPTS):
            number = self.reserve_call(config)
            raw = None
            try:
                result = check(messages)
                raw = result.get("raw")
            finally:
                self.save_usage(
                    config,
                    number,
                    raw if isinstance(raw, AIMessage) else None,
                    ledger="screening-calls",
                )
            parsed = result.get("parsed")
            if isinstance(parsed, screening.Screening) and parsed.reason.strip():
                return parsed
        raise screening.UnreadableScreening(
            "The security check returned no usable answer."
        )

    def screen_result(self, state: ClaimState) -> dict:
        answer = state.get("screening")
        if answer is None:
            raise RuntimeError(
                "A screening result is required before reviewing a claim."
            )
        if answer["instructions_found"]:
            self.report(f"Security check referred the claim. {answer['reason']}"[:1000])
            response = self.client.post(
                f"/api/agent/claims/{self.claim_id}/screening-referral",
                json={"reason": answer["reason"]},
            )
            response.raise_for_status()
            return {
                "recorded": settlement_fields(response.json()),
                "screening_reported": True,
            }
        self.report(f"Security check passed. {answer['reason']}"[:1000])
        self.report(f"Requested model {self.requested_model}")
        return {"screening_reported": True}

    def save_usage(
        self,
        config: RunnableConfig,
        number: int,
        reply: AIMessage | None,
        *,
        ledger: str,
    ) -> None:
        if work_id := config.get("configurable", {}).get("work_id"):
            self.client.put(
                f"/api/agent/work-slices/{work_id}/{ledger}/{number}",
                json=reported_usage(reply),
            ).raise_for_status()

    def ask_model(self, state: ClaimState, config: RunnableConfig) -> dict:
        if "screening" not in state and len(state["messages"]) == 1:
            return self.screen(state, config)
        number = self.reserve_call(config)
        instructions = config.get("configurable", {}).get("instructions")
        if instructions is None:
            response = self.client.get("/api/instructions")
            response.raise_for_status()
            instructions = response.json()
        reply = self.model.invoke(
            [SystemMessage(content=instructions), *state["messages"]], config
        )
        if isinstance(reply, AIMessage):
            self.save_usage(config, number, reply, ledger="calls")
            reported = reply.response_metadata.get("model_name")
            if reported and reported != self.requested_model:
                self.report(f"Provider reported model {reported}")
        self.report(f"Completed model call {number}.")
        return {"messages": [reply]}

    def record(self, state: ClaimState, config: RunnableConfig) -> dict:
        version = config.get("configurable", {}).get("configuration_version")
        if version is None:
            response = self.client.get("/api/agent/configuration")
            response.raise_for_status()
            version = response.json()["id"]
        draft = dict(state.get("draft") or {})
        draft.pop("calculation", None)  # Earlier checkpoints stored agent prose.
        try:
            record = self.route.app(
                "record_decision",
                draft | {"decided_by": f"UnderCover Agent v{version}"},
            )
        except ToolRefusal as error:
            return {
                "draft": None,
                "messages": [HumanMessage(content=f"Decision refused: {error.reason}")],
            }
        return {"recorded": settlement_fields(record), "draft": None}

    def pay(self, state: ClaimState) -> dict:
        payout = state["recorded"]["decision"]["payout"]
        try:
            result = self.route.app("pay_claim", {"amount": payout})
        except ToolRefusal as error:
            hold = {
                ("backend", "403"): "payment-hold",
                ("gateway", "payment_limit"): "gateway-hold",
            }.get((error.source, error.code))
            if not hold:
                raise
            response = self.client.post(f"/api/agent/claims/{self.claim_id}/{hold}")
            response.raise_for_status()
            result = response.json()
        return {"recorded": settlement_fields(result)}

    def remember(self, state: ClaimState) -> dict:
        record = state["recorded"]
        if self.memory is None or record["status"] != "decided":
            return {}
        if record["decision"].get("decided_by") == "Security check":
            return {}
        try:
            if not self.memory.remember(self.read_claim()):
                return {}
            message = "Saved the claim summary and decision for customer memory."
        except Exception as error:
            logger.warning("Customer memory save failed (%s).", type(error).__name__)
            message = "Customer memory was unavailable. The decision was saved."
        self.route.emit(
            ToolEvent(
                kind="memory_save",
                name="save_memory",
                main_input=self.claim_id,
                source="memory",
                message=message,
                lookups=[],
            )
        )
        return {}

    def compile(self, saver: BaseCheckpointSaver):
        builder = StateGraph(ClaimState)
        builder.add_node("screen", self.screen)
        builder.add_node("screen_result", self.screen_result)
        builder.add_node("model", self.ask_model)
        builder.add_node("tools", ToolNode([*self.tools, *self.legacy_tools]))
        builder.add_node("record", self.record)
        builder.add_node("approval", wait_for_signoff)
        builder.add_node("pay", self.pay)
        builder.add_node("remember", self.remember)
        builder.add_conditional_edges(
            START, after_start, ["screen", "pay", "approval", "remember", END]
        )
        builder.add_edge("screen", "screen_result")
        builder.add_conditional_edges(
            "screen_result", after_screen_result, ["model", END]
        )
        builder.add_conditional_edges(
            "model", after_model, ["screen_result", "tools", END]
        )
        builder.add_conditional_edges("tools", after_tools, ["record", "model"])
        builder.add_conditional_edges(
            "record", after_record, ["pay", "model", "approval", "remember", END]
        )
        builder.add_conditional_edges("approval", after_approval, ["remember", "model"])
        builder.add_conditional_edges(
            "pay", after_payment, ["approval", "remember", END]
        )
        builder.add_edge("remember", END)
        return builder.compile(checkpointer=saver)

    def read_claim(self) -> dict:
        return self.route.direct("get_claim", {})

    def initial_state(self, claim: dict, config: RunnableConfig) -> ClaimState:
        initial = ClaimState(
            claim_id=self.claim_id,
            thread_id=config.get("configurable", {})["thread_id"],
            draft=None,
            recorded={},
            messages=[HumanMessage(content=f"Review claim {self.claim_id}.")],
            evaluation=claim["evaluation_copy"],
        )
        if claim["decision"]:
            initial["recorded"] = settlement_fields(claim)
        return initial

    def run(
        self,
        saver: BaseCheckpointSaver,
        config: RunnableConfig,
        *,
        revision: dict | None = None,
    ) -> str:
        graph = self.compile(saver)
        saved = graph.get_state(config)
        if not saved.values:
            initial = self.initial_state(self.read_claim(), config)
            if revision and not initial["recorded"]:
                update = review_revision(revision)
                initial["revision_id"] = update["revision_id"]
                initial["messages"].extend(update["messages"])
            result = graph.invoke(initial, config, durability="sync")
        elif saved.interrupts:
            result = saved.values
        elif saved.next:
            result = self.resume_running(graph, saved, config)
        elif saved.values.get("recorded", {}).get("status") == "waiting_for_sign_off":
            # Context-era checkpoints ended instead of pausing.
            graph.update_state(config, {}, as_node="record")
            result = graph.invoke(None, config, durability="sync")
        else:
            result = saved.values

        if saved.interrupts or result.get("__interrupt__"):
            claim = self.read_claim()
            answer = None
            if claim["signoff"] and claim["payment"]:
                answer = settlement_fields(claim)
            elif revision and revision["id"] > result.get("revision_id", 0):
                answer = {"revision": revision}
            if answer:
                result = graph.invoke(Command(resume=answer), config, durability="sync")
        messages = result.get("messages", [])
        return messages[-1].text if messages else ""

    def resume_running(
        self,
        graph: CompiledStateGraph,
        saved: StateSnapshot,
        config: RunnableConfig,
    ) -> dict:
        if saved.next == ("pay",):
            claim = self.read_claim()
            if claim["payment"]:
                settled = {"recorded": settlement_fields(claim)}
                graph.update_state(config, settled, as_node="pay")
        return graph.invoke(None, config, durability="sync")
