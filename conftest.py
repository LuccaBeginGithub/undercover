"""Keep the automated suite isolated from hosted services."""

import pytest


@pytest.fixture(autouse=True)
def offline_environment(monkeypatch):
    for name in (
        "DATABASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "OPENROUTER_API_KEY",
        "UNDERCOVER_GATEWAY_URL", "UNDERCOVER_CONTEXT", "UNDERCOVER_CUSTOMER_MEMORY_ENABLED",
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
