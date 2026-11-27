"""Keep the automated suite isolated from hosted services."""

import pytest


@pytest.fixture(autouse=True)
def offline_environment(monkeypatch):
    for name in (
        "DATABASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "OPENROUTER_API_KEY",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PYTHON_DOTENV_DISABLED", "1")
    monkeypatch.setenv("UNDERCOVER_API_KEY", "offline-undercover-agent-fixture-key")
