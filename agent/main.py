"""The UnderCover model and synchronous claim runner."""

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx
from dotenv import dotenv_values
from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.base import BaseCheckpointSaver
from pydantic import SecretStr

from agent import checkpoints, graph
from agent.tracing import claim_config

BACKEND_URL = "http://127.0.0.1:8000"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash-1017"
MODEL_ENV_PATH = Path(__file__).resolve().parents[1] / ".env"


@dataclass(frozen=True)
class SavedReview:
    saver: BaseCheckpointSaver
    signoff: dict | None
    run_id: str | None = None
    work_id: str | None = None


def backend() -> httpx.Client:
    """Return a client for the UnderCover backend."""
    return httpx.Client(
        base_url=os.getenv("UNDERCOVER_API_URL", BACKEND_URL), timeout=130
    )


def model_settings() -> tuple[str, str]:
    configured = None
    if os.getenv("PYTHON_DOTENV_DISABLED") != "1":
        configured = dotenv_values(MODEL_ENV_PATH, interpolate=False).get("MODEL_NAME")
    name = (configured or "").strip() or DEFAULT_MODEL
    return name, "low" if name == DEFAULT_MODEL else "default"


def model() -> ChatOpenAI:
    """Return the configured OpenRouter model or the default at low effort."""
    name, effort = model_settings()
    return ChatOpenAI(
        model=name,
        base_url=OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=effort if effort == "low" else None,
        timeout=120,
        max_retries=0,
    )


def run(
    claim_id: str,
    thread_id: str,
    llm: BaseChatModel | None = None,
    *,
    on_step: Callable[[str], None] = lambda _step: None,
    saved: SavedReview | None = None,
) -> str:
    """Start or resume the saved graph for one claim attempt."""
    with backend() as client:
        review = graph.ClaimReview(client, claim_id, thread_id, llm or model(), on_step)
        config = claim_config(claim_id, thread_id, saved.run_id if saved else None)
        if saved is not None:
            config.setdefault("configurable", {})["work_id"] = saved.work_id
            return review.run(saved.saver, config, signoff=saved.signoff)
        with checkpoints.open_saver() as checkpoint:
            return review.run(checkpoint, config)
