"""Expose only the Copilot tool manifest and the read-only MCP context."""

import json
import os

from langchain_core.messages import ToolMessage
from langchain_core.tools import StructuredTool
from langgraph.prebuilt import ToolRuntime
from langgraph.types import Command
from pydantic import ValidationError

from agent.copilot_client import TurnContext
from undercover_core.copilot import (
    COPILOT_ACTIONS,
    COPILOT_READS,
    READ_KINDS,
    ActionName,
)
from undercover_core.mcp_client import McpRemote, ToolRefusal
from undercover_core.mcp_server import CONTEXT_URL
from undercover_core.tool_contracts import CONTEXT_PREFIX, CONTEXT_TOOLS, ToolContract


def context_remote() -> tuple[McpRemote, str]:
    if url := os.getenv("UNDERCOVER_GATEWAY_URL"):
        return McpRemote(
            url, os.getenv("UNDERCOVER_GATEWAY_CONTEXT_KEY", ""), "gateway"
        ), CONTEXT_PREFIX
    return McpRemote(
        os.getenv("UNDERCOVER_CONTEXT", CONTEXT_URL),
        os.getenv("UNDERCOVER_CONTEXT_KEY", ""),
    ), ""


def read_tool(name: str, spec: ToolContract) -> StructuredTool:
    def execute(runtime: ToolRuntime[TurnContext], **arguments):
        turn = runtime.context
        return turn.card(
            READ_KINDS.get(name, "work"),
            name,
            arguments,
            lambda: turn.read(name, validated(spec, arguments)),
        )

    return StructuredTool.from_function(
        execute,
        name=name,
        description=spec.description,
        args_schema=spec.inputs.model_json_schema(),
        infer_schema=False,
    )


def context_tool(name: str, spec: ToolContract, remote: McpRemote) -> StructuredTool:
    def execute(runtime: ToolRuntime[TurnContext], **arguments):
        return runtime.context.card(
            "context",
            name,
            arguments,
            lambda: remote.call(name, validated(spec, arguments)),
        )

    return StructuredTool.from_function(
        execute,
        name=name,
        description=spec.description,
        args_schema=spec.inputs.model_json_schema(),
        infer_schema=False,
    )


def validated(spec: ToolContract, arguments: dict) -> dict:
    try:
        return spec.inputs.model_validate(arguments).model_dump()
    except ValidationError as exc:
        raise ToolRefusal("backend", "The tool inputs are invalid.") from exc


def tools() -> list[StructuredTool]:
    remote, prefix = context_remote()
    return (
        [read_tool(name, spec) for name, spec in COPILOT_READS.items()]
        + [
            context_tool(prefix + name, spec, remote)
            for name, spec in CONTEXT_TOOLS.items()
        ]
        + [action_tool(name, spec) for name, spec in COPILOT_ACTIONS.items()]
    )


def action_tool(name: ActionName, spec: ToolContract) -> StructuredTool:
    def execute(runtime: ToolRuntime[TurnContext]):
        turn = runtime.context
        grant = runtime.state.get("grant") or {}
        inputs = {
            key: grant[key]
            for key in ("claim_id", "note", "concurrency")
            if grant.get(key) is not None
        }
        result = turn.card(
            "action",
            name,
            inputs,
            lambda: turn.callback("action", {"name": name}, "POST"),
        )
        return Command(
            update={
                "action": result,
                "messages": [
                    ToolMessage(
                        content=json.dumps(result),
                        tool_call_id=runtime.tool_call_id or "",
                    )
                ],
            }
        )

    return StructuredTool.from_function(
        execute,
        name=name,
        description=spec.description,
        args_schema=spec.inputs.model_json_schema(),
        infer_schema=False,
    )
