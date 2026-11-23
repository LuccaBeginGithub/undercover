"""Read the token and cost fields reported by OpenRouter."""

from langchain_core.messages import AIMessage


def reported_usage(reply: AIMessage) -> dict:
    raw = reply.response_metadata.get("token_usage") or {}
    normalized = reply.usage_metadata or {}
    cost = raw.get("cost")
    return {
        "input_tokens": raw.get("prompt_tokens", normalized.get("input_tokens")),
        "output_tokens": raw.get("completion_tokens", normalized.get("output_tokens")),
        "total_tokens": raw.get("total_tokens", normalized.get("total_tokens")),
        "cost": str(cost) if cost is not None else None,
    }
