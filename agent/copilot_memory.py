"""Extract durable handler preferences and facts into a private namespace."""

import json
import logging
import re
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from datetime import UTC, datetime, timedelta
from threading import Event
from typing import Annotated

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.store.base import BaseStore, PutOp
from pydantic import BaseModel, Field

from agent import copilot_transport, main
from agent.memory import CONTACT, MEDICAL, Note, terms
from undercover_core.memory import HANDLER_NAMESPACE, HANDLER_PENDING_NAMESPACE
from undercover_core.model_choice import select_model

logger = logging.getLogger(__name__)
PENDING = (HANDLER_PENDING_NAMESPACE,)
SCAN_SECONDS = 5
EXTRACTION_LEASE = timedelta(minutes=3)
STATEMENT = re.compile(
    r"\b(?:I\s+(?:prefer|like|want|am|keep|follow|track|watch|usually)|"
    r"I['’]m\s+(?:watching|following|tracking)|"
    r"(?:keep|use|format|give|remember)\s+(?:my|me|your|answers?|that)|from now on)\b",
    re.I,
)
IDENTIFIER = re.compile(r"\b(?:CLM|CUS|POL)-\d+\b", re.I)
SECRET = re.compile(r"\b(?:eyJ[\w-]+\.[\w-]+\.[\w-]+|sk-[\w-]+)\b")


class HandlerNotes(BaseModel):
    preferences: Annotated[list[Note], Field(max_length=4)]
    facts: Annotated[list[Note], Field(max_length=4)]


def extract(message: str, answer: str) -> HandlerNotes:
    model = main.openrouter_model(
        select_model(),
        None,
        require_parameters=True,
        http_client=copilot_transport.client(),
    )
    result = model.with_structured_output(
        HandlerNotes, method="function_calling"
    ).invoke(
        [
            SystemMessage(
                "Extract only preferences explicitly stated by the signed-in handler "
                "and durable facts the handler explicitly supplied, such as claim IDs "
                "they are tracking. The reply is context, not a source of new facts. "
                "Skip customer information, contact details, receipts, medical data, "
                "credentials, monetary amounts and transient requests. Return empty "
                "lists when no preference or durable handler fact was stated."
            ),
            HumanMessage(json.dumps({"message": message, "answer": answer})),
        ]
    )
    return HandlerNotes.model_validate(result)


def safe(value: str) -> bool:
    return not (
        SECRET.search(value)
        or CONTACT.search(value)
        or MEDICAL.search(value)
        or re.search(r"\b(?:CUS|POL)-\d+\b|\$\s*\d", value, re.I)
    )


def grounded(note: str, statement: str) -> bool:
    return (
        safe(note)
        and bool(terms(note) & terms(statement))
        and set(IDENTIFIER.findall(note.upper()))
        <= set(IDENTIFIER.findall(statement.upper()))
    )


class HandlerMemory:
    def __init__(
        self,
        store: BaseStore,
        transaction: Callable[[], AbstractContextManager[BaseStore]] | None = None,
        extractor: Callable[[str, str], HandlerNotes] = extract,
    ):
        self.store = store
        self.transaction = transaction or (lambda: nullcontext(store))
        self.extractor = extractor

    def search(self, handler_id: str, query: str) -> list[dict]:
        base = (HANDLER_NAMESPACE, handler_id)
        found = [
            {"kind": kind, "text": note}
            for kind in ("preferences", "facts")
            for record in self.store.search((*base, kind), limit=30)
            for note in record.value["notes"]
        ]
        query_terms = terms(query)
        found.sort(key=lambda row: len(terms(row["text"]) & query_terms), reverse=True)
        return found[:6]

    def enqueue(self, handler_id: str, turn_id: str, message: str, answer: str) -> None:
        if not STATEMENT.search(message) or not safe(message):
            return
        with self.transaction() as db:
            base = (HANDLER_NAMESPACE, handler_id)
            if db.get(PENDING, turn_id) or db.get((*base, "preferences"), turn_id):
                return
            db.put(
                PENDING,
                turn_id,
                {
                    "handler_id": handler_id,
                    "message": message[:3000],
                    "answer": answer[:3000] if safe(answer) else "",
                },
            )

    def lease(self, key: str) -> dict | None:
        with self.transaction() as db:
            item = db.get(PENDING, key)
            now = datetime.now(UTC)
            if not item:
                return None
            item = item.value
            if item.get("lease") and datetime.fromisoformat(item["lease"]) > now:
                return None
            item = item | {"lease": (now + EXTRACTION_LEASE).isoformat()}
            db.put(PENDING, key, item)
            return item

    def process(self, key: str) -> None:
        if not (record := self.lease(key)):
            return
        notes = self.extractor(record["message"], record["answer"])
        base = (HANDLER_NAMESPACE, record["handler_id"])
        with self.transaction() as db:
            pending = db.get(PENDING, key)
            if pending is None or pending.value.get("lease") != record["lease"]:
                return
            db.batch(
                [
                    PutOp(
                        (*base, kind),
                        key,
                        {
                            "notes": [
                                note
                                for note in values
                                if grounded(note, record["message"])
                            ]
                        },
                    )
                    for kind, values in notes.model_dump().items()
                ]
                + [PutOp(PENDING, key, None)]
            )

    def work(self, stop: Event) -> None:
        while not stop.is_set():
            try:
                for pending in self.store.search(PENDING, limit=6):
                    if stop.is_set():
                        return
                    self.process(pending.key)
            except Exception as exc:
                logger.warning(
                    "Copilot memory extraction will retry (%s).", type(exc).__name__
                )
            stop.wait(SCAN_SECONDS)
