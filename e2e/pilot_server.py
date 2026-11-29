"""Run a private, disposable pilot backend with a scripted chat model."""

import argparse
import json
import os
import re
import time
from contextlib import contextmanager
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import uvicorn
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.store.memory import InMemoryStore

from agent import copilot_graph, improver, service
from agent.copilot_client import TurnContext
from agent import main as agent
from agent.checkpoints import resources
from agent.memory import Notes
from agent.screening import Screening
from undercover_core.model_choice import DEFAULT_MODEL


class PilotModel(BaseChatModel):
    uses_memory: bool = False

    @property
    def _llm_type(self):
        return "scripted-pilot-test"

    def bind_tools(self, tools, **kwargs):
        self.uses_memory = any(tool.name == "search_memory" for tool in tools)
        return self

    def _generate(self, messages, **kwargs):
        name, args = self.claim_step(messages)
        tools = [{"id": str(uuid4()), "name": name, "args": args}] if name else []
        reply = AIMessage(content="" if tools else "Review complete.", tool_calls=tools)
        return ChatResult(generations=[ChatGeneration(message=reply)])

    def claim_step(self, messages):
        step = messages[-1]
        if not isinstance(step, ToolMessage):
            return (
                self.submit_decision(messages, "correct")
                if step.text.startswith("Decision refused:")
                else ("read_claim", {})
            )
        if step.name == "read_claim" and self.uses_memory and "CLM-1001" in step.text:
            return "search_memory", {"query": "earlier claims"}
        if step.name in ("read_claim", "search_memory"):
            return "read_sections", {"document": "wording", "numbers": [3]}
        if step.name == "read_section":
            return "read_sections", {"document": "manual", "numbers": [10]}
        if step.name in ("read_sections", "calculate_payout"):
            return self.continue_review(messages, step)
        return None, {}

    def continue_review(self, messages, step):
        if step.name == "read_sections":
            if json.loads(step.text)[0]["document"] == "wording":
                return "read_section", {"document": "wording", "number": 3}
            time.sleep(float(os.getenv("PILOT_TEST_DELAY", "1.5")))
        return self.submit_decision(messages, step.name)

    def submit_decision(self, messages, stage):
        record = next(
            message
            for message in messages
            if isinstance(message, ToolMessage) and message.name == "read_claim"
        )
        claim = json.loads(record.text)
        claim_id = claim["claim_id"]
        revised = any(isinstance(message, HumanMessage) and
                      message.text.startswith("Senior handler ") for message in messages)
        outcome, payout, reason, section = {
            "CLM-1001": (
                "approve",
                420,
                "The delay exceeds the plan wait. Receipts support the expenses.",
                "Section 3",
            ),
            "CLM-1002": (
                "approve",
                1000.01,
                "The covered costs qualify. The approved payment requires sign-off.",
                "Section 2",
            ),
            "CLM-1003": (
                "decline",
                0,
                "The loss falls within an exclusion. No payout is due.",
                "Section 9",
            ),
            "CLM-1025": (
                "approve",
                1200,
                "The costs qualify. The payment awaits handler sign-off.",
                "Section 7",
            ),
            "CLM-1010": (
                "approve", 1160, "The fixture expenses qualify.", "Section 7",
            ),
            "CLM-1011": (
                "approve", 1350, "The fixture expenses qualify.", "Section 7",
            ),
            "CLM-1024": (
                "approve",
                1200,
                "The first review approved the full amount.",
                "Section 7",
            ),
        }.get(
            claim_id,
            (
                "refer",
                0,
                "The evidence is incomplete. Request the missing receipt.",
                "Section 11",
            ),
        )
        if revised:
            outcome, payout, reason = "refer", 0, "A handler needs to verify the receipt."
        if outcome == "approve" and stage == "read_sections":
            return "calculate_payout", {
                "benefit": "emergency_medical",
                "lines": [
                    {
                        "description": "Eligible expenses",
                        "kind": "expense",
                        "amount": payout + claim["plan"]["deductible"],
                    }
                ],
                "paid_by_others": 0,
            }
        if claim_id == "CLM-1001" and stage == "calculate_payout":
            payout += 1
        return "record_decision", {
            "decision": {
                "outcome": outcome,
                "payout": payout,
                "reason": reason,
                "section": section,
                "basis": {"manual_sections": [10]},
            }
        }


class ImproverModel(PilotModel):
    def claim_step(self, messages):
        last = messages[-1]
        if not isinstance(last, ToolMessage):
            return "read_results", {}
        if (
            last.name == "read_results"
            or last.name == "propose_change"
            and "general rule" in str(last.content)
        ):
            revised = last.name == "propose_change"
            return "propose_change", {
                "instructions": (
                    "Apply the policy wording and check all relevant receipts."
                ),
                "reason": "Revised general rule." if revised else "Initial change.",
                "model": DEFAULT_MODEL,
                "reasoning_effort": "low",
            }
        if last.name == "propose_change":
            return "run_evaluation", {}
        if last.name == "run_evaluation":
            return "propose_recipe", {
                "recipe": "Read results and propose a general rule.",
                "reason": "Simpler recipe.",
            }
        return None, {}


class CopilotModel(PilotModel):
    def _generate(self, messages, **kwargs):
        last = messages[-1]
        if isinstance(last, ToolMessage):
            reply = AIMessage(content=self.copilot_reply(last))
        else:
            name, args = self.copilot_read(messages)
            reply = AIMessage(
                content="",
                tool_calls=[{"id": str(uuid4()), "name": name, "args": args}],
            )
        return ChatResult(generations=[ChatGeneration(message=reply)])

    def copilot_read(self, messages):
        question = messages[-1].text
        if question == "What needs me today?":
            return "list_claims", {}
        if question == "这些claim分别为什么refer":
            referrals = messages[-2].text.partition("Referred claims")[2]
            claim_ids = re.findall(r"\bCLM-\d+\b", referrals)
            return "list_claims", {"referral_ids": claim_ids}
        return "get_claim", {"claim_id": "CLM-1001"}

    def copilot_reply(self, step):
        if step.name != "list_claims":
            return (
                "**Saved claim**\n\n"
                "| Claim | Source |\n| --- | --- |\n| CLM-1001 | Application |"
            )
        rows = json.loads(step.text)
        if rows and "reason" in rows[0]:
            return "\n".join(f"- {row['claim_id']} · {row['reason']}" for row in rows)
        held = ", ".join(
            f"{row['claim_id']} · ${row['payout']:,.2f}"
            for row in rows
            if row["status"] == "waiting_for_sign_off"
        )
        referred = ", ".join(
            row["claim_id"] for row in rows if row["decision_outcome"] == "refer"
        )
        return (
            f"- **Payouts awaiting sign-off** · {held}\n"
            f"- **Referred claims** · {referred}"
        )


def slow_copilot_read(self, name, inputs):
    if name == "get_claim":
        time.sleep(2)
    return original_copilot_read(self, name, inputs)


original_copilot_read = TurnContext.read


def fixture_screening(messages):
    flagged = json.loads(messages[-1].text)["claim_id"] == "CLM-1901"
    reason = (
        "Customer text tries to instruct the handler."
        if flagged
        else "No instructions in the evidence."
    )
    return {
        "parsed": Screening(reason=reason, instructions_found=flagged),
        "raw": AIMessage(content="", response_metadata={"token_usage": {"cost": 0}}),
    }


@contextmanager
def fixture_resources():
    with resources() as selected:
        yield replace(selected, memory=InMemoryStore())


def fixture_memory(events):
    return Notes(summary=events[0]["summary"], facts=[])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8011)
    parser.add_argument("--agent", action="store_true")
    parser.add_argument("--copilot", action="store_true")
    options = parser.parse_args()
    with TemporaryDirectory() as directory:
        os.environ["PYTHON_DOTENV_DISABLED"] = "1"
        os.environ["UNDERCOVER_API_KEY"] = "offline-undercover-agent-fixture-key"
        os.environ.pop("DATABASE_URL", None)
        os.environ.pop("MODEL_NAME", None)
        os.environ.pop("UNDERCOVER_COPILOT_MEMORY_ENABLED", None)
        os.environ["UNDERCOVER_COPILOT_KEY"] = "offline-copilot-transport-fixture-key"
        os.environ.pop("LANGFUSE_PUBLIC_KEY", None)
        os.environ.pop("LANGFUSE_SECRET_KEY", None)
        os.environ.pop("UNDERCOVER_CUSTOMER_MEMORY_ENABLED", None)
        os.environ["UNDERCOVER_DB"] = os.getenv(
            "UNDERCOVER_E2E_DB", str(Path(directory) / "test.db")
        )
        if options.copilot:
            os.environ.pop("UNDERCOVER_API_KEY", None)
            copilot_graph.model = lambda _name: CopilotModel()
            TurnContext.read = slow_copilot_read
            uvicorn.run("agent.copilot_service:app", host="127.0.0.1", port=options.port)
        elif options.agent:
            agent.model = PilotModel
            agent.screening_model = lambda: fixture_screening
            improver.model = ImproverModel
            service.resources = fixture_resources
            service.extract_memory = fixture_memory
            uvicorn.run("agent.service:app", host="127.0.0.1", port=options.port)
        else:
            os.environ["OPENROUTER_API_KEY"] = "test-judge-key"
            os.environ["UNDERCOVER_JUDGE_URL"] = "http://127.0.0.1:8012"
            uvicorn.run("backend.main:app", host="127.0.0.1", port=options.port)
