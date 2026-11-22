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
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from agent import main as agent


class PilotModel(BaseChatModel):
    @property
    def _llm_type(self):
        return "scripted-pilot-test"

    def bind_tools(self, tools, **kwargs):
        return self

    def queue_step(self, messages):
        replies = [m for m in messages if isinstance(m, ToolMessage)]
        if not replies:
            return "list_waiting", {}
        listing = json.loads(replies[0].content)
        chosen = [row["claim_id"] for row in listing["waiting"][: listing["target"]]]
        if replies[-1].name == "list_waiting":
            return "write_todos", {"claim_ids": chosen}
        if replies[-1].name == "check_remaining":
            return None, {}
        finished = {json.loads(m.content).get("claim_id") for m in replies[2:]}
        remaining = [claim_id for claim_id in chosen if claim_id not in finished]
        if remaining:
            return "work_claim", {"claim_id": remaining[0]}
        return "check_remaining", {}

    def _generate(self, messages, **kwargs):
        if any(
            isinstance(m, SystemMessage)
            and "Run the UnderCover claims queue" in str(m.content)
            for m in messages
        ):
            name, args = self.queue_step(messages)
        else:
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
                {"decision": {
                    "outcome": outcome, "payout": payout, "reason": reason, "section": section,
                    "basis": {"manual_sections": [10], "calculation": reason},
                }},
            )
        else:
            return None, {}
        return name, args


def delay_signed_off_claims() -> None:
    run = agent.run

    def delayed(claim_id, thread_id, **kwargs):
        with agent.backend() as client:
            claim = client.get(f"/api/claims/{claim_id}").json()
        if claim.get("signoff"):
            time.sleep(1.5)
        return run(claim_id, thread_id, **kwargs)

    agent.run = delayed


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8011)
    parser.add_argument("--agent", action="store_true")
    options = parser.parse_args()
    with TemporaryDirectory() as directory:
        os.environ.pop("DATABASE_URL", None)
        os.environ.pop("LANGFUSE_PUBLIC_KEY", None)
        os.environ.pop("LANGFUSE_SECRET_KEY", None)
        os.environ["UNDERCOVER_DB"] = str(Path(directory) / "test.db")
        if options.agent:
            agent.model = PilotModel
            delay_signed_off_claims()
            uvicorn.run("agent.service:app", host="127.0.0.1", port=options.port)
        else:
            uvicorn.run("backend.main:app", host="127.0.0.1", port=options.port)
