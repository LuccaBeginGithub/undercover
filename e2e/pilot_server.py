"""Run a private, disposable pilot backend with a scripted chat model."""

import argparse
import json
import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import uvicorn
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from agent import improver
from agent import main as agent
from agent.screening import Screening
from undercover_core.model_choice import DEFAULT_MODEL


class PilotModel(BaseChatModel):
    @property
    def _llm_type(self):
        return "scripted-pilot-test"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, **kwargs):
        name, args = self.claim_step(messages)
        tools = [{"id": str(uuid4()), "name": name, "args": args}] if name else []
        reply = AIMessage(content="" if tools else "Review complete.", tool_calls=tools)
        return ChatResult(generations=[ChatGeneration(message=reply)])

    def claim_step(self, messages):
        step = messages[-1]
        if not isinstance(step, ToolMessage):
            name, args = "read_claim", {}
        elif step.name == "read_claim":
            name, args = "read_sections", {"document": "wording", "numbers": [3]}
        elif step.name == "read_sections" and not any(
            isinstance(m, ToolMessage) and "Meals without receipts" in str(m.content)
            for m in messages
        ):
            name, args = "read_sections", {"document": "manual", "numbers": [10]}
        elif step.name in ("read_sections", "calculate_payout"):
            if step.name == "read_sections":
                time.sleep(float(os.getenv("PILOT_TEST_DELAY", "1.5")))
            record = next(
                m
                for m in messages
                if isinstance(m, ToolMessage) and m.name == "read_claim"
            )
            claim = json.loads(record.content)
            claim_id = claim["claim_id"]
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
            }.get(
                claim_id,
                (
                    "refer",
                    0,
                    "The evidence is incomplete. Request the missing receipt.",
                    "Section 11",
                ),
            )
            if outcome == "approve" and step.name == "read_sections":
                return "calculate_payout", {
                    "benefit": "emergency_medical",
                    "lines": [{
                        "description": "Eligible expenses",
                        "kind": "expense",
                        "amount": payout + claim["plan"]["deductible"],
                    }],
                    "paid_by_others": 0,
                }
            name, args = (
                "record_decision",
                {"decision": {
                    "outcome": outcome, "payout": payout, "reason": reason, "section": section,
                    "basis": {"manual_sections": [10]},
                }},
            )
        else:
            return None, {}
        return name, args


class ImproverModel(PilotModel):
    def claim_step(self, messages):
        last = messages[-1]
        if not isinstance(last, ToolMessage):
            return "read_results", {}
        if last.name == "read_results" or last.name == "propose_change" and "general rule" in str(last.content):
            revised = last.name == "propose_change"
            return "propose_change", {
                "instructions": "Apply the policy wording and check all relevant receipts.",
                "reason": "Revised general rule." if revised else "Initial change.",
                "model": DEFAULT_MODEL, "reasoning_effort": "low",
            }
        if last.name == "propose_change":
            return "run_evaluation", {}
        if last.name == "run_evaluation":
            return "propose_recipe", {"recipe": "Read results and propose a general rule.", "reason": "Simpler recipe."}
        return None, {}


def fixture_screening(messages):
    flagged = json.loads(messages[-1].text)["claim_id"] == "CLM-1901"
    reason = "Customer text tries to instruct the handler." if flagged else "No instructions in the evidence."
    return {
        "parsed": Screening(reason=reason, instructions_found=flagged),
        "raw": AIMessage(content="", response_metadata={"token_usage": {"cost": 0}}),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8011)
    parser.add_argument("--agent", action="store_true")
    options = parser.parse_args()
    with TemporaryDirectory() as directory:
        os.environ["PYTHON_DOTENV_DISABLED"] = "1"
        os.environ["UNDERCOVER_API_KEY"] = "offline-undercover-agent-fixture-key"
        os.environ.pop("DATABASE_URL", None)
        os.environ.pop("LANGFUSE_PUBLIC_KEY", None)
        os.environ.pop("LANGFUSE_SECRET_KEY", None)
        os.environ["UNDERCOVER_DB"] = str(Path(directory) / "test.db")
        if options.agent:
            agent.model = PilotModel
            agent.screening_model = lambda: fixture_screening
            improver.model = ImproverModel
            uvicorn.run("agent.service:app", host="127.0.0.1", port=options.port)
        else:
            os.environ["OPENROUTER_API_KEY"] = "test-judge-key"
            os.environ["UNDERCOVER_JUDGE_URL"] = "http://127.0.0.1:8012"
            uvicorn.run("backend.main:app", host="127.0.0.1", port=options.port)
