"""The UnderCover model and synchronous claim runner."""

import os
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import httpx
from langchain_core.language_models import BaseChatModel
from langchain_openai import ChatOpenAI
from langgraph.checkpoint.base import BaseCheckpointSaver
from pydantic import SecretStr

from agent import checkpoints, graph, screening
from agent.memory import CustomerMemory, Notes, extract
from agent.tool_routes import ClaimRoute, ignore_event
from agent.tracing import claim_config
from undercover_core.activity import ToolEvent
from undercover_core.model_choice import DEFAULT_MODEL, select_model
from undercover_core.service_auth import attach_agent_key
from undercover_core.work_identity import (
    NO_WORK,
    WorkIdentity,
    current_work,
    working_as,
)

BACKEND_URL = "http://127.0.0.1:8000"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
MODEL_ENV_PATH = Path(__file__).resolve().parents[1] / ".env"


@dataclass(frozen=True)
class SavedReview:
    saver: BaseCheckpointSaver
    signoff: dict | None
    run_id: str | None = None
    work_id: str | None = None
    configuration: dict | None = None
    round_id: str | None = None
    on_event: Callable[[ToolEvent], None] = ignore_event
    memory: CustomerMemory | None = None
    evaluation: bool = False
    revision: dict | None = None
    budget: str | None = None
    worker: WorkIdentity = WorkIdentity()


def backend() -> httpx.Client:
    """Return a client for the UnderCover backend."""
    return httpx.Client(
        base_url=os.getenv("UNDERCOVER_API_URL", BACKEND_URL),
        timeout=130,
        headers=current_work().headers(),
        event_hooks={"request": [attach_agent_key]},
    )


def model_settings() -> tuple[str, str]:
    name = select_model(MODEL_ENV_PATH)
    return name, "low" if name == DEFAULT_MODEL else "default"


def model(
    effort_override: str | None = None, *, parallel_tool_calls: bool | None = None
) -> ChatOpenAI:
    """Return the configured OpenRouter model or the default at low effort."""
    name, effort = model_settings()
    effort = effort_override or effort
    return openrouter_model(
        name,
        effort if effort != "default" else None,
        parallel_tool_calls=parallel_tool_calls,
    )


def openrouter_model(
    name: str,
    effort: str | None,
    *,
    parallel_tool_calls: bool | None = None,
    require_parameters: bool = False,
    http_client: httpx.Client | None = None,
) -> ChatOpenAI:
    return ChatOpenAI(
        model=name,
        base_url=OPENROUTER_BASE_URL,
        api_key=SecretStr(os.environ["OPENROUTER_API_KEY"]),
        reasoning_effort=effort,
        timeout=http_client.timeout if http_client is not None else 120,
        http_client=http_client,
        max_retries=0,
        model_kwargs=(
            {}
            if parallel_tool_calls is None
            else {"parallel_tool_calls": parallel_tool_calls}
        ),
        extra_body={"provider": {"require_parameters": True}}
        if require_parameters
        else None,
    )


def screening_model() -> screening.Check:
    model = openrouter_model(
        select_model(MODEL_ENV_PATH), None, require_parameters=True
    )
    return screening.structured_check(model)


def extract_memory(events: tuple[dict, dict]) -> Notes:
    model = openrouter_model(
        select_model(MODEL_ENV_PATH), None, require_parameters=True
    )
    return extract(model, events)


def claim_model(saved: SavedReview | None) -> BaseChatModel:
    effort = (
        saved.configuration.get("reasoning_effort")
        if saved and saved.configuration
        else None
    )
    return model(effort) if effort not in (None, "low") else model()


def run(
    claim_id: str,
    thread_id: str,
    llm: BaseChatModel | None = None,
    *,
    on_step: Callable[[str], None] = lambda _step: None,
    saved: SavedReview | None = None,
) -> str:
    """Start or resume the saved graph for one claim attempt."""
    with working_as(saved.worker if saved else NO_WORK), backend() as client:
        if saved is not None:
            client.headers.update(saved.worker.headers())
        review = graph.ClaimReview(
            ClaimRoute(client, claim_id, saved.on_event if saved else ignore_event),
            llm or claim_model(saved),
            on_step,
            screening_model,
            memory=saved.memory if saved and not saved.evaluation else None,
        )
        config = claim_config(claim_id, thread_id, saved.run_id if saved else None)
        if saved and saved.configuration:
            config.setdefault("configurable", {}).update(
                instructions=saved.configuration["instructions"],
                configuration_version=saved.configuration["id"],
            )
        if (
            saved
            and saved.round_id
            and (metadata := config.get("metadata")) is not None
        ):
            metadata["langfuse_tags"] = [saved.run_id, saved.round_id]
        if saved is not None:
            config.setdefault("configurable", {})["work_id"] = saved.work_id
            config.setdefault("configurable", {})["review_budget"] = saved.budget
            return review.run(saved.saver, config, revision=saved.revision)
        with checkpoints.open_saver() as checkpoint:
            return review.run(checkpoint, config)
