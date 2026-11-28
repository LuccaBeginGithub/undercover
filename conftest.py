"""Keep the automated suite isolated from hosted services."""

import pytest
from functools import cache


@pytest.fixture(autouse=True)
def offline_environment(monkeypatch):
    for name in (
        "DATABASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "OPENROUTER_API_KEY",
        "UNDERCOVER_GATEWAY_URL", "UNDERCOVER_CONTEXT", "UNDERCOVER_CUSTOMER_MEMORY_ENABLED",
        "UNDERCOVER_CONTEXT_KEY", "UNDERCOVER_COPILOT_MEMORY_ENABLED", "UNDERCOVER_COPILOT",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("UNDERCOVER_API_KEY", "offline-undercover-agent-fixture-key")


@pytest.fixture(autouse=True)
def offline_screening(monkeypatch):
    from agent import main
    from agent.screening import Screening
    from langchain_core.messages import AIMessage

    def clean(_messages):
        return {
            "parsed": Screening(reason="The evidence contains no instructions.", instructions_found=False),
            "raw": AIMessage(content="", response_metadata={"token_usage": {"cost": 0}}),
        }

    monkeypatch.setattr(main, "screening_model", lambda: clean)


@cache
def context_catalog():
    from context.catalog import Catalog
    return Catalog()


@pytest.fixture(autouse=True)
def offline_context(monkeypatch):
    from undercover_core.mcp_client import McpRemote

    remote_call = McpRemote.call

    def lookup(remote, name, args):
        if remote.source == "context":
            return context_catalog().invoke(name, args)
        return remote_call(remote, name, args)

    monkeypatch.setattr(McpRemote, "call", lookup)
