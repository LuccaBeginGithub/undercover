"""Group trace invocations by claim attempt."""

import os

from langchain_core.runnables import RunnableConfig
from langfuse.langchain import CallbackHandler


def claim_config(
    claim_id: str, thread_id: str, run_id: str | None = None
) -> RunnableConfig:
    config = RunnableConfig(configurable={"thread_id": thread_id}, recursion_limit=100)
    if os.getenv("LANGFUSE_PUBLIC_KEY") and os.getenv("LANGFUSE_SECRET_KEY"):
        config["callbacks"] = [CallbackHandler()]
        metadata = {"langfuse_session_id": f"{claim_id}-{thread_id}"}
        config["metadata"] = {
            **metadata,
            **({"langfuse_tags": [run_id]} if run_id else {}),
        }
    return config
