"""Typed activity entries shown alongside legacy review messages."""

from typing import Literal

from pydantic import BaseModel


class Lookup(BaseModel):
    file: str
    system: str
    owner: str
    reviewed: str
    item: str


class ToolEvent(BaseModel):
    kind: Literal["tool", "lookup", "refusal", "memory_search", "memory_save"]
    message: str
    name: str
    main_input: str
    source: Literal["backend", "gateway", "context", "memory"] | None
    lookups: list[Lookup]
