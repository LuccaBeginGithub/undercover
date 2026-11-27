"""The project file takes priority when selecting a model."""

import os
from pathlib import Path

from dotenv import dotenv_values

DEFAULT_MODEL = "deepseek/deepseek-v4.1-flash-1017"
ENV_PATH = Path(__file__).resolve().parents[1] / ".env"


def select_model(path: Path = ENV_PATH) -> str:
    if os.getenv("PYTHON_DOTENV_DISABLED") == "1":
        return DEFAULT_MODEL
    value = (
        dotenv_values(path, interpolate=False).get("MODEL_NAME")
        if path.is_file()
        else os.getenv("MODEL_NAME")
    )
    return explicit_model((value or "").strip() or DEFAULT_MODEL)


def explicit_model(name: str) -> str:
    slug = name.casefold()
    if "gpt" in slug or slug in {"openrouter/auto", "openrouter/free"}:
        raise ValueError("UnderCover requires an explicit non-GPT model.")
    return name


def free_model(name: str) -> bool:
    return name == "openrouter/free" or name.endswith(":free")
