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

from agent import main as agent


class PilotModel(BaseChatModel):
    @property
    def _llm_type(self):
        return "scripted-pilot-test"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, **kwargs):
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
        elif step.name == "read_sections":
            time.sleep(float(os.getenv("PILOT_TEST_DELAY", "1.5")))
            record = next(
                m
                for m in messages
                if isinstance(m, ToolMessage) and m.name == "read_claim"
            )
            claim_id = json.loads(record.content)["claim_id"]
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
            name, args = (
                "record_decision",
                dict(
                    outcome=outcome, payout=payout, reason=reason, section=section,
                    basis={"manual_sections": [10], "calculation": reason},
                ),
            )
        elif (
            step.name == "record_decision"
            and json.loads(step.content)["status"] == "in_progress"
        ):
            name, args = (
                "pay_claim",
                {"amount": json.loads(step.content)["decision"]["payout"]},
            )
        else:
            return ChatResult(
                generations=[
                    ChatGeneration(message=AIMessage(content="Review complete."))
                ]
            )
        reply = AIMessage(
            content="", tool_calls=[{"id": str(uuid4()), "name": name, "args": args}]
        )
        return ChatResult(generations=[ChatGeneration(message=reply)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8011)
    port = parser.parse_args().port
    with TemporaryDirectory() as directory:
        os.environ["UNDERCOVER_DB"] = str(Path(directory) / "test.db")
        os.environ["UNDERCOVER_API_URL"] = f"http://127.0.0.1:{port}"
        agent.model = PilotModel
        uvicorn.run("backend.main:app", host="127.0.0.1", port=port)
